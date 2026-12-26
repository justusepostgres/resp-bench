"""Build a static, filterable HTML leaderboard from validated result JSON files."""

from __future__ import annotations

import base64
import json
import re
import shutil
from pathlib import Path
from typing import Any

from resp_bench.config import discover_engines
from resp_bench.schema import validate_result

WEB_DIR = Path(__file__).resolve().parent / "web"
PLACEHOLDER = re.compile(r"\{\{([a-z]+(?:\.[a-z]+)?)\}\}")
ROUND_FIELDS = ("round", "ops_per_sec", "p50_ms", "p99_ms", "p999_ms", "barrier_ms", "cpu_cores")


def collect_results(results_dir: Path, root: Path | None = None) -> list[dict[str, Any]]:
    """Load and validate all passed result JSON files under results_dir."""
    entries: list[dict[str, Any]] = []
    if not results_dir.exists():
        return entries
    for path in sorted(results_dir.rglob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema_version") != "1.0":
            continue
        errs = validate_result(data, root=root)
        if errs:
            raise ValueError(f"Invalid result file {path}:\n  " + "\n  ".join(errs))
        rel = path.relative_to(results_dir).as_posix()
        entries.append(
            {
                "file": rel,
                "run_id": data["run_id"],
                "timestamp_utc": data["timestamp_utc"],
                "qualification_only": bool(data.get("qualification_only", False)),
                "engine": data["engine"]["name"],
                "engine_display": data["engine"].get("display_name", data["engine"]["name"]),
                "engine_version": data["engine"]["version"],
                "durability_mechanism": data["engine"].get("durability_mechanism", ""),
                "track": data["track"],
                "workload": data["workload"]["name"],
                "workload_kind": data["workload"]["kind"],
                "pipeline": data["workload"]["pipeline"],
                "host_profile": data["host"]["profile"],
                "arch": data["host"]["arch"],
                "cpu_count": data["host"]["cpu_count"],
                "memory_gib": data["host"]["memory_gib"],
                "rounds": data["execution"]["rounds"],
                "duration_seconds": data["execution"]["duration_seconds"],
                "median_ops_per_sec": data["summary"]["median_ops_per_sec"],
                "median_p50_ms": data["summary"]["median_p50_ms"],
                "median_p99_ms": data["summary"]["median_p99_ms"],
                "median_p999_ms": data["summary"]["median_p999_ms"],
                "median_barrier_ms": data["summary"].get("median_barrier_ms"),
                "median_cpu_cores": data["summary"].get("median_cpu_cores"),
                "median_memory_rss_mib": data["summary"].get("median_memory_rss_mib"),
                "restart_verified": data["verification"]["restart_verified"],
                "passed": data["passed"],
                # What a reader needs to check or repeat the run.
                "preload_verified": data["verification"]["preload_verified"],
                "key_count": data["workload"].get("key_count"),
                "data_size_bytes": data["workload"].get("data_size_bytes"),
                "ratio": data["workload"].get("ratio"),
                "cpu_model": data["host"].get("cpu_model"),
                "storage": data["host"].get("storage"),
                "clients": data["execution"]["clients"],
                "threads": data["execution"]["threads"],
                "image": data["engine"]["image"],
                "command": data["engine"].get("command", []),
                "round_records": [{k: r.get(k) for k in ROUND_FIELDS} for r in data["rounds"]],
                "notes": [*data["verification"].get("notes", []), *data.get("notes", [])],
            }
        )
    entries.sort(key=lambda e: e["median_ops_per_sec"], reverse=True)
    return entries


def collect_engines(root: Path | None = None) -> list[dict[str, Any]]:
    """Describe which pinned engine offers which track, so open slots can be shown."""
    return [
        {
            "name": e.name,
            "display_name": e.display_name,
            "tracks": {
                t.name: {
                    "supported": t.supported,
                    "durability_mechanism": t.durability_mechanism,
                    "reason": t.reason,
                }
                for t in e.tracks.values()
            },
        }
        for e in discover_engines(root).values()
    ]


def _inline_json(value: Any) -> str:
    """JSON that cannot close the surrounding <script> element."""
    return json.dumps(value, separators=(",", ":")).replace("<", "\\u003c")


def render_page(entries: list[dict[str, Any]], engines: list[dict[str, Any]]) -> str:
    """Fill web/page.html. Everything the page needs is inlined, so it paints once, complete."""

    def fill(match: re.Match[str]) -> str:
        name = match[1]
        if name == "data":
            return _inline_json(entries)
        if name == "engines":
            return _inline_json(engines)
        if "." in name:
            return PLACEHOLDER.sub(fill, (WEB_DIR / name).read_text(encoding="utf-8")).strip()
        return base64.b64encode((WEB_DIR / "fonts" / f"{name}.woff2").read_bytes()).decode("ascii")

    return PLACEHOLDER.sub(fill, (WEB_DIR / "page.html").read_text(encoding="utf-8"))


def build_site(results_dir: Path, out_dir: Path, root: Path | None = None) -> int:
    """Generate the static site (index.html, data.json, icon, fonts). Returns number of published entries."""
    entries = collect_results(results_dir, root=root)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "data.json").write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    (out_dir / "index.html").write_text(render_page(entries, collect_engines(root)), encoding="utf-8")
    shutil.copyfile(WEB_DIR / "icon.svg", out_dir / "icon.svg")
    shutil.copytree(WEB_DIR / "fonts", out_dir / "fonts", dirs_exist_ok=True)
    return len(entries)
