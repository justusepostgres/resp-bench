"""Command-line interface for resp-bench."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics
import sys
import uuid
from pathlib import Path
from typing import Any

from resp_bench.collections_driver import run_collection_round, verify_collections
from resp_bench.config import (
    VALID_TRACKS,
    EngineConfig,
    WorkloadConfig,
    default_repo_root,
    discover_engines,
    discover_workloads,
)
from resp_bench.docker_runner import EngineContainer, build_round_schedule, run_memtier
from resp_bench.durability import verify_string_dataset
from resp_bench.host import collect_host_info
from resp_bench.leaderboard import build_site
from resp_bench.schema import validate_file, validate_result


def _summarize_rounds(round_records: list[dict[str, Any]]) -> dict[str, Any]:
    barriers = [r["barrier_ms"] for r in round_records if r.get("barrier_ms") is not None]
    cpus = [r["cpu_cores"] for r in round_records if r.get("cpu_cores") is not None]
    mems = [r["memory_rss_mib"] for r in round_records if r.get("memory_rss_mib") is not None]
    return {
        "median_ops_per_sec": round(statistics.median(r["ops_per_sec"] for r in round_records), 2),
        "median_p50_ms": round(statistics.median(r["p50_ms"] for r in round_records), 4),
        "median_p99_ms": round(statistics.median(r["p99_ms"] for r in round_records), 4),
        "median_p999_ms": round(statistics.median(r["p999_ms"] for r in round_records), 4),
        "median_barrier_ms": round(statistics.median(barriers), 3) if barriers else None,
        "median_cpu_cores": round(statistics.median(cpus), 3) if cpus else None,
        "median_memory_rss_mib": round(statistics.median(mems), 2) if mems else None,
    }


def _run_memtier_engine(
    engine: EngineConfig,
    track_name: str,
    workload: WorkloadConfig,
    *,
    rounds: int,
    duration_override: float | None,
    server_cpus: str | None,
    client_cpus: str | None,
    memtier_bin: Path | None,
    image_override: str | None,
    host_info: dict[str, Any],
    skip_restart_check: bool,
    qualification_only: bool,
) -> dict[str, Any]:
    track = engine.track(track_name)
    cfg = workload.raw
    verify_cfg = cfg.get("verify", {})
    expected_value = str(verify_cfg.get("expected_byte", "x")).encode("ascii") * int(cfg["data_size_bytes"])
    duration = float(duration_override if duration_override is not None else cfg["duration_seconds"])
    round_records: list[dict[str, Any]] = []
    restart_verified = False
    restart_recovery_ms: float | None = None
    verified_keys = 0

    with EngineContainer(
        engine, track, server_cpus=server_cpus, image_override=image_override
    ) as box:
        # 1. Preload dataset
        run_memtier(
            "127.0.0.1", box.host_port, workload, preload=True,
            client_cpus=client_cpus, memtier_bin=memtier_bin,
        )
        box.barrier()
        if verify_cfg:
            v = verify_string_dataset(
                "127.0.0.1",
                box.host_port,
                key_prefix=str(verify_cfg["key_prefix"]),
                key_min=int(verify_cfg["key_min"]),
                key_max=int(verify_cfg["key_max"]),
                expected_value=expected_value,
            )
            verified_keys = v["verified_keys"]

        # 2. Timed rounds
        for r in range(1, rounds + 1):
            metrics, wall = run_memtier(
                "127.0.0.1", box.host_port, workload,
                duration_override=duration,
                client_cpus=client_cpus,
                memtier_bin=memtier_bin,
            )
            stats = box.sample_stats()
            barrier_ms = box.barrier()
            round_records.append(
                {
                    "round": r,
                    "ops_per_sec": metrics["ops_per_sec"],
                    "p50_ms": metrics["p50_ms"],
                    "p99_ms": metrics["p99_ms"],
                    "p999_ms": metrics["p999_ms"],
                    "errors": metrics["errors"],
                    "misses": metrics["misses"],
                    "total_ops": metrics["total_ops"],
                    "wall_seconds": wall,
                    "barrier_ms": barrier_ms,
                    "cpu_cores": stats.cpu_cores,
                    "memory_rss_mib": stats.memory_rss_mib,
                    "raw": metrics["raw"],
                }
            )

        # 3. Restart durability verification on durable tracks
        if track_name in ("durable-async", "durable-sync") and not skip_restart_check:
            restart_recovery_ms = box.restart()
            if verify_cfg:
                v = verify_string_dataset(
                    "127.0.0.1",
                    box.host_port,
                    key_prefix=str(verify_cfg["key_prefix"]),
                    key_min=int(verify_cfg["key_min"]),
                    key_max=int(verify_cfg["key_max"]),
                    expected_value=expected_value,
                )
                verified_keys = v["verified_keys"]
            restart_verified = True

        image_digest = box.image_digest

    passed = all(r["errors"] == 0 and r["misses"] == 0 for r in round_records)
    return {
        "schema_version": "1.0",
        "run_id": f"{engine.name}-{track_name}-{workload.name}-{uuid.uuid4().hex[:8]}",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "qualification_only": qualification_only or duration < float(cfg["duration_seconds"]) or rounds < int(cfg["rounds"]),
        "engine": {
            "name": engine.name,
            "display_name": engine.display_name,
            "version": engine.version,
            "image": image_override or track.image or "",
            "image_digest": image_digest,
            "command": track.command,
            "durability_mechanism": track.durability_mechanism,
        },
        "track": track_name,
        "workload": {
            "name": workload.name,
            "kind": "memtier",
            "pipeline": int(cfg["pipeline"]),
            "key_count": int(cfg["key_count"]),
            "data_size_bytes": int(cfg["data_size_bytes"]),
            "ratio": str(cfg["ratio"]),
            "operation": None,
            "cardinality": None,
            "upstream_spec_commit": cfg.get("upstream_spec_commit"),
            "spec_sha256": workload.sha256,
        },
        "host": host_info,
        "execution": {
            "duration_seconds": duration,
            "rounds": rounds,
            "clients": int(cfg["clients_per_thread"]) * int(cfg["threads"]),
            "threads": int(cfg["threads"]),
            "server_cpus": server_cpus,
            "client_cpus": client_cpus,
            "driver": "memtier_benchmark",
            "driver_version": str(cfg.get("memtier_image", "native")),
            "alternating_order": False,
        },
        "rounds": round_records,
        "summary": _summarize_rounds(round_records),
        "verification": {
            "preload_verified": bool(verify_cfg),
            "verified_keys": verified_keys,
            "restart_verified": restart_verified,
            "restart_recovery_ms": restart_recovery_ms,
            "notes": [],
        },
        "passed": passed,
        "notes": [],
    }


def _run_collection_engine(
    engine: EngineConfig,
    track_name: str,
    workload: WorkloadConfig,
    *,
    op: str,
    rounds: int,
    duration_override: float | None,
    server_cpus: str | None,
    image_override: str | None,
    host_info: dict[str, Any],
    skip_restart_check: bool,
    qualification_only: bool,
) -> dict[str, Any]:
    track = engine.track(track_name)
    cfg = workload.raw
    duration = float(duration_override if duration_override is not None else cfg["duration_seconds"])
    clients = int(cfg["clients"])
    threads = int(cfg["threads"])
    cardinality = int(cfg["cardinality"])
    pipeline = int(cfg["pipeline"])
    round_records: list[dict[str, Any]] = []
    last_counts: list[tuple[int, int]] = []
    restart_verified = False
    restart_recovery_ms: float | None = None

    with EngineContainer(
        engine, track, server_cpus=server_cpus, image_override=image_override
    ) as box:
        for r in range(1, rounds + 1):
            metrics, counts = run_collection_round(
                "127.0.0.1",
                box.host_port,
                op,
                clients=clients,
                threads=threads,
                cardinality=cardinality,
                pipeline=pipeline,
                duration_seconds=duration,
            )
            stats = box.sample_stats()
            barrier_ms = box.barrier()
            verify_collections("127.0.0.1", box.host_port, op, cardinality, counts)
            last_counts = counts
            round_records.append(
                {
                    "round": r,
                    "ops_per_sec": metrics["ops_per_sec"],
                    "p50_ms": metrics["p50_ms"],
                    "p99_ms": metrics["p99_ms"],
                    "p999_ms": metrics["p999_ms"],
                    "errors": metrics["errors"],
                    "misses": metrics["misses"],
                    "total_ops": metrics["total_ops"],
                    "wall_seconds": metrics["wall_seconds"],
                    "barrier_ms": barrier_ms,
                    "cpu_cores": stats.cpu_cores,
                    "memory_rss_mib": stats.memory_rss_mib,
                    "raw": metrics["raw"],
                }
            )

        if track_name in ("durable-async", "durable-sync") and not skip_restart_check:
            restart_recovery_ms = box.restart()
            verify_collections("127.0.0.1", box.host_port, op, cardinality, last_counts)
            restart_verified = True

        image_digest = box.image_digest

    passed = all(r["errors"] == 0 and r["misses"] == 0 for r in round_records)
    return {
        "schema_version": "1.0",
        "run_id": f"{engine.name}-{track_name}-{workload.name}-{op}-{uuid.uuid4().hex[:8]}",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "qualification_only": qualification_only or duration < float(cfg["duration_seconds"]) or rounds < int(cfg["rounds"]),
        "engine": {
            "name": engine.name,
            "display_name": engine.display_name,
            "version": engine.version,
            "image": image_override or track.image or "",
            "image_digest": image_digest,
            "command": track.command,
            "durability_mechanism": track.durability_mechanism,
        },
        "track": track_name,
        "workload": {
            "name": f"{workload.name}:{op}",
            "kind": "collection",
            "pipeline": pipeline,
            "key_count": clients,
            "data_size_bytes": int(cfg["data_size_bytes"]),
            "ratio": None,
            "operation": op,
            "cardinality": cardinality,
            "upstream_spec_commit": None,
            "spec_sha256": workload.sha256,
        },
        "host": host_info,
        "execution": {
            "duration_seconds": duration,
            "rounds": rounds,
            "clients": clients,
            "threads": threads,
            "server_cpus": server_cpus,
            "client_cpus": None,
            "driver": "resp-bench-collections",
            "driver_version": "0.1.0",
            "alternating_order": False,
        },
        "rounds": round_records,
        "summary": _summarize_rounds(round_records),
        "verification": {
            "preload_verified": True,
            "verified_keys": len(last_counts),
            "restart_verified": restart_verified,
            "restart_recovery_ms": restart_recovery_ms,
            "notes": [],
        },
        "passed": passed,
        "notes": [],
    }


def cmd_list(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else default_repo_root()
    engines = discover_engines(root)
    workloads = discover_workloads(root)
    print("Engines:")
    for e in engines.values():
        supported = [t for t, cfg in e.tracks.items() if cfg.supported]
        print(f"  - {e.name:12s} {e.display_name} {e.version}  tracks={','.join(supported)}")
    print("\nWorkloads:")
    for w in workloads.values():
        print(f"  - {w.name:26s} ({w.kind}, p{w.pipeline}, {int(w.duration_seconds)}s x {w.rounds})")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else default_repo_root()
    engines_map = discover_engines(root)
    workloads_map = discover_workloads(root)

    if args.engine not in engines_map:
        print(f"Unknown engine '{args.engine}'. Available: {', '.join(engines_map)}", file=sys.stderr)
        return 2
    if args.workload not in workloads_map:
        print(f"Unknown workload '{args.workload}'. Available: {', '.join(workloads_map)}", file=sys.stderr)
        return 2

    engine = engines_map[args.engine]
    workload = workloads_map[args.workload]
    host_info = collect_host_info(profile=args.host_profile, storage=args.storage)
    rounds = args.rounds or workload.rounds

    if workload.kind == "memtier":
        result = _run_memtier_engine(
            engine,
            args.track,
            workload,
            rounds=rounds,
            duration_override=args.duration,
            server_cpus=args.server_cpus,
            client_cpus=args.client_cpus,
            memtier_bin=Path(args.memtier_bin) if args.memtier_bin else None,
            image_override=args.image,
            host_info=host_info,
            skip_restart_check=args.skip_restart_check,
            qualification_only=args.qualification_only,
        )
        results = [result]
    else:
        ops = [args.op] if args.op else list(workload.raw["operations"])
        results = [
            _run_collection_engine(
                engine,
                args.track,
                workload,
                op=op,
                rounds=rounds,
                duration_override=args.duration,
                server_cpus=args.server_cpus,
                image_override=args.image,
                host_info=host_info,
                skip_restart_check=args.skip_restart_check,
                qualification_only=args.qualification_only,
            )
            for op in ops
        ]

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for res in results:
        errs = validate_result(res, root=root)
        if errs:
            print("Result failed validation:\n  " + "\n  ".join(errs), file=sys.stderr)
            return 1
        fname = f"{res['run_id']}.json"
        dest = out_dir / fname
        dest.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
        s = res["summary"]
        print(
            f"[OK] {res['engine']['name']} ({res['track']}) {res['workload']['name']}: "
            f"{s['median_ops_per_sec']:,.0f} ops/s | p99={s['median_p99_ms']:.3f}ms -> {dest}"
        )
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else default_repo_root()
    targets: list[Path] = []
    for raw in args.paths:
        p = Path(raw)
        if p.is_dir():
            targets.extend(sorted(p.rglob("*.json")))
        else:
            targets.append(p)
    if not targets:
        print("No JSON files found to validate.", file=sys.stderr)
        return 1
    failed = 0
    for path in targets:
        errs = validate_file(path, root=root)
        if errs:
            failed += 1
            print(f"[FAIL] {path}")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"[PASS] {path}")
    return 1 if failed else 0


def cmd_build_site(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else default_repo_root()
    results_dir = Path(args.results_dir) if args.results_dir else root / "results"
    out_dir = Path(args.out_dir) if args.out_dir else root / "site"
    count = build_site(results_dir, out_dir, root=root)
    print(f"Built leaderboard with {count} result(s) at {out_dir / 'index.html'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="resp-bench", description="Durability-aware RESP benchmark suite")
    p.add_argument("--root", default=None, help="Repository root containing engines/, workloads/, schemas/")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_list = sub.add_parser("list", help="List available engines and workloads")
    sp_list.set_defaults(func=cmd_list)

    sp_run = sub.add_parser("run", help="Run a benchmark against one engine and track")
    sp_run.add_argument("--engine", required=True)
    sp_run.add_argument("--track", required=True, choices=VALID_TRACKS)
    sp_run.add_argument("--workload", required=True)
    sp_run.add_argument("--op", default=None, help="Single operation for collection workloads")
    sp_run.add_argument("--rounds", type=int, default=None)
    sp_run.add_argument("--duration", type=float, default=None, help="Override round duration (seconds)")
    sp_run.add_argument("--server-cpus", default=None, help="Docker --cpuset-cpus for engine container")
    sp_run.add_argument("--client-cpus", default=None, help="Docker --cpuset-cpus for memtier container")
    sp_run.add_argument("--memtier-bin", default=None, help="Use native memtier_benchmark binary instead of Docker")
    sp_run.add_argument("--image", default=None, help="Override engine Docker image")
    sp_run.add_argument("--host-profile", default=None, help="Human-readable host profile label")
    sp_run.add_argument("--storage", default=None, help="Storage description (e.g. '500 GiB OCI Balanced')")
    sp_run.add_argument("--output-dir", default="results/local", help="Directory for output JSON files")
    sp_run.add_argument("--skip-restart-check", action="store_true")
    sp_run.add_argument("--qualification-only", action="store_true")
    sp_run.set_defaults(func=cmd_run)

    sp_val = sub.add_parser("validate", help="Validate result JSON files against schema and integrity rules")
    sp_val.add_argument("paths", nargs="+", help="Files or directories to validate")
    sp_val.set_defaults(func=cmd_validate)

    sp_site = sub.add_parser("build-site", help="Build static HTML leaderboard from results/")
    sp_site.add_argument("--results-dir", default=None)
    sp_site.add_argument("--out-dir", default=None)
    sp_site.set_defaults(func=cmd_build_site)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
