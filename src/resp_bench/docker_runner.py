"""Docker container orchestration for engines and memtier_benchmark."""

from __future__ import annotations

import json
import socket
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from resp_bench.config import EngineConfig, TrackConfig, WorkloadConfig
from resp_bench.durability import run_barrier, wait_ready
from resp_bench.resp_client import RespClient


def allocate_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def build_round_schedule(
    engines: list[str], rounds: int, alternate: bool = True
) -> list[tuple[int, str]]:
    """Build (round_number, engine_name) schedule, reversing order on even rounds."""
    schedule: list[tuple[int, str]] = []
    for r in range(1, rounds + 1):
        order = list(reversed(engines)) if (alternate and r % 2 == 0) else list(engines)
        for eng in order:
            schedule.append((r, eng))
    return schedule


def parse_memtier_json(raw: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized throughput, percentiles, errors, and misses from memtier JSON output."""
    all_stats = raw.get("ALL STATS", {})
    totals = all_stats.get("Totals", {})
    sets = all_stats.get("Sets", {})
    gets = all_stats.get("Gets", {})
    pct = totals.get("Percentile Latencies", {})

    def _pct(keys: tuple[str, ...]) -> float:
        for k in keys:
            if k in pct:
                return float(pct[k])
        return 0.0

    errors = int(totals.get("Connection Errors", 0))
    misses_per_sec = float(gets.get("Misses/sec", 0.0))
    run_info = raw.get("run information", {})
    seconds = float(run_info.get("Seconds", 0.0)) or 1.0
    misses = int(round(misses_per_sec * seconds))
    total_ops = int(totals.get("Count", 0)) or int(sets.get("Count", 0)) + int(gets.get("Count", 0))

    return {
        "ops_per_sec": round(float(totals.get("Ops/sec", 0.0)), 2),
        "p50_ms": round(_pct(("p50.00", "p50.0", "p50")), 4),
        "p99_ms": round(_pct(("p99.00", "p99.0", "p99")), 4),
        "p999_ms": round(_pct(("p99.90", "p99.9")), 4),
        "errors": errors,
        "misses": misses,
        "total_ops": total_ops,
        "raw": {
            "run_information": run_info,
            "totals": totals,
            "sets": sets,
            "gets": gets,
        },
    }


def _parse_docker_mem_mib(mem_usage: str) -> float | None:
    """Parse docker stats MemUsage like '142.5MiB / 15.6GiB' into MiB."""
    first = mem_usage.split("/", 1)[0].strip()
    units = [("GiB", 1024.0), ("MiB", 1.0), ("KiB", 1.0 / 1024.0), ("GB", 953.674), ("MB", 0.953674), ("B", 1.0 / (1024 * 1024))]
    for suffix, mult in units:
        if first.endswith(suffix):
            try:
                return round(float(first[: -len(suffix)].strip()) * mult, 2)
            except ValueError:
                return None
    return None


def _parse_docker_cpu_cores(cpu_perc: str) -> float | None:
    text = cpu_perc.strip().rstrip("%")
    try:
        return round(float(text) / 100.0, 3)
    except ValueError:
        return None


@dataclass
class ContainerStats:
    cpu_cores: float | None = None
    memory_rss_mib: float | None = None


class EngineContainer:
    """Lifecycle manager for one benchmarked RESP engine container + persistent data volume."""

    def __init__(
        self,
        engine: EngineConfig,
        track: TrackConfig,
        *,
        host_port: int | None = None,
        server_cpus: str | None = None,
        image_override: str | None = None,
    ) -> None:
        self.engine = engine
        self.track = track
        self.image = image_override or track.image
        if not self.image:
            raise ValueError(f"No Docker image configured for {engine.name}:{track.name}")
        self.host_port = host_port or allocate_local_port()
        self.server_cpus = server_cpus
        token = uuid.uuid4().hex[:10]
        self.container_name = f"resp-bench-{engine.name}-{token}"
        self.volume_name = f"resp-bench-vol-{engine.name}-{token}"
        self.image_digest: str | None = None

    def build_run_cmd(self) -> list[str]:
        cmd = [
            "docker",
            "run",
            "-d",
            "--name",
            self.container_name,
            "-p",
            f"127.0.0.1:{self.host_port}:{self.engine.port}",
            "-v",
            f"{self.volume_name}:{self.engine.data_dir}",
        ]
        if self.server_cpus:
            cmd.extend(["--cpuset-cpus", self.server_cpus])
        for k, v in self.track.env.items():
            cmd.extend(["-e", f"{k}={v}"])
        cmd.extend(self.engine.docker_extra_args)
        cmd.append(self.image)
        cmd.extend(self.track.command)
        return cmd

    def _inspect_image_digest(self) -> str | None:
        try:
            out = subprocess.check_output(
                ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", self.image],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            return out or None
        except subprocess.CalledProcessError:
            return None

    def _apply_post_start(self) -> None:
        if not self.track.post_start_resp:
            return
        with RespClient("127.0.0.1", self.host_port, timeout=10.0) as client:
            for cmd in self.track.post_start_resp:
                client.command(*cmd)

    def start(self) -> float:
        subprocess.run(["docker", "volume", "create", self.volume_name], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(self.build_run_cmd(), check=True, stdout=subprocess.DEVNULL)
        self.image_digest = self._inspect_image_digest()
        ready_ms = wait_ready(
            "127.0.0.1",
            self.host_port,
            command=self.engine.readiness_command,
            expect=self.engine.readiness_expect,
            timeout=float(self.engine.readiness_timeout_seconds),
        )
        self._apply_post_start()
        return ready_ms

    def restart(self) -> float:
        """Stop and restart the container with the same data volume. Returns recovery ms."""
        subprocess.run(["docker", "restart", self.container_name], check=True, stdout=subprocess.DEVNULL)
        recovery_ms = wait_ready(
            "127.0.0.1",
            self.host_port,
            command=self.engine.readiness_command,
            expect=self.engine.readiness_expect,
            timeout=float(self.engine.readiness_timeout_seconds),
        )
        self._apply_post_start()
        return recovery_ms

    def barrier(self) -> float | None:
        return run_barrier("127.0.0.1", self.host_port, self.track.barrier)

    def sample_stats(self) -> ContainerStats:
        try:
            out = subprocess.check_output(
                [
                    "docker",
                    "stats",
                    "--no-stream",
                    "--format",
                    "{{.CPUPerc}}|{{.MemUsage}}",
                    self.container_name,
                ],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            parts = out.split("|", 1)
            if len(parts) == 2:
                return ContainerStats(
                    cpu_cores=_parse_docker_cpu_cores(parts[0]),
                    memory_rss_mib=_parse_docker_mem_mib(parts[1]),
                )
        except subprocess.CalledProcessError:
            pass
        return ContainerStats()

    def cleanup(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.container_name], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        subprocess.run(["docker", "volume", "rm", "-f", self.volume_name], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

    def __enter__(self) -> EngineContainer:
        self.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.cleanup()


def build_memtier_args(
    host: str,
    port: int,
    workload: WorkloadConfig,
    *,
    json_out_path: str,
    duration_override: float | None = None,
    preload: bool = False,
) -> list[str]:
    cfg = workload.raw
    if preload:
        pl = cfg["preload"]
        return [
            "-s", host,
            "-p", str(port),
            "--protocol", "redis",
            "--data-size", str(cfg["data_size_bytes"]),
            "--ratio", str(pl["ratio"]),
            "--key-pattern", str(pl["key_pattern"]),
            "-c", str(pl["clients_per_thread"]),
            "-t", str(pl["threads"]),
            "--key-minimum", "1",
            "--key-maximum", str(cfg["key_count"]),
            "-n", "allkeys",
            "--pipeline", str(pl["pipeline"]),
            "--hide-histogram",
            "--json-out-file", json_out_path,
        ]
    duration = int(duration_override if duration_override is not None else cfg["duration_seconds"])
    return [
        "-s", host,
        "-p", str(port),
        "--protocol", "redis",
        "--data-size", str(cfg["data_size_bytes"]),
        "--distinct-client-seed",
        "--ratio", str(cfg["ratio"]),
        "--key-pattern", "R:R",
        "--key-minimum", "1",
        "--key-maximum", str(cfg["key_count"]),
        "--test-time", str(duration),
        "-c", str(cfg["clients_per_thread"]),
        "-t", str(cfg["threads"]),
        "--pipeline", str(cfg["pipeline"]),
        "--hide-histogram",
        "--json-out-file", json_out_path,
    ]


def run_memtier(
    host: str,
    port: int,
    workload: WorkloadConfig,
    *,
    preload: bool = False,
    duration_override: float | None = None,
    client_cpus: str | None = None,
    memtier_bin: Path | None = None,
) -> tuple[dict[str, Any], float]:
    """Run memtier_benchmark (via native binary or Docker image) and return (parsed_metrics, wall_seconds)."""
    with tempfile.TemporaryDirectory(prefix="resp-bench-memtier-") as tmp:
        out_file = Path(tmp) / "memtier.json"
        if memtier_bin is not None:
            args = [str(memtier_bin), *build_memtier_args(
                host, port, workload, json_out_path=str(out_file),
                duration_override=duration_override, preload=preload,
            )]
        else:
            image = str(workload.raw.get("memtier_image", "redislabs/memtier_benchmark:2.1.4"))
            # Use host.docker.internal on macOS/Windows or --network host on Linux
            target_host = "host.docker.internal" if host in ("127.0.0.1", "localhost") else host
            args = [
                "docker", "run", "--rm",
                "--add-host=host.docker.internal:host-gateway",
                "-v", f"{tmp}:/out",
            ]
            if client_cpus:
                args.extend(["--cpuset-cpus", client_cpus])
            args.append(image)
            args.extend(build_memtier_args(
                target_host, port, workload, json_out_path="/out/memtier.json",
                duration_override=duration_override, preload=preload,
            ))

        start = time.monotonic()
        proc = subprocess.run(args, capture_output=True, text=True)
        wall = time.monotonic() - start
        if proc.returncode != 0:
            raise RuntimeError(f"memtier_benchmark failed (rc={proc.returncode}): {proc.stderr.strip()}")
        raw = json.loads(out_file.read_text(encoding="utf-8"))
        return parse_memtier_json(raw), round(wall, 3)
