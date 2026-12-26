"""Tests for Docker command builder, memtier JSON parsing, and static leaderboard build."""

from pathlib import Path

from resp_bench.config import discover_engines, discover_workloads
from resp_bench.docker_runner import (
    EngineContainer,
    build_memtier_args,
    build_round_schedule,
    parse_memtier_json,
)
from resp_bench.leaderboard import build_site, render_page

ROOT = Path(__file__).resolve().parents[1]


def test_round_schedule_alternates() -> None:
    sched = build_round_schedule(["pg-flaro", "redis", "valkey"], rounds=3, alternate=True)
    assert sched == [
        (1, "pg-flaro"), (1, "redis"), (1, "valkey"),
        (2, "valkey"), (2, "redis"), (2, "pg-flaro"),
        (3, "pg-flaro"), (3, "redis"), (3, "valkey"),
    ]


def test_docker_run_cmd_and_memtier_args() -> None:
    engines = discover_engines(ROOT)
    workloads = discover_workloads(ROOT)
    box = EngineContainer(
        engines["pg-flaro"],
        engines["pg-flaro"].track("durable-async"),
        host_port=16380,
        server_cpus="0-1",
    )
    cmd = box.build_run_cmd()
    assert "--cpuset-cpus" in cmd and "0-1" in cmd
    assert "127.0.0.1:16380:6380" in cmd
    assert any("pg_flaro.journal=on" in x for x in cmd)

    margs = build_memtier_args("127.0.0.1", 16380, workloads["strings-mixed-32b"], json_out_path="/tmp/out.json")
    assert "--pipeline" in margs and "10" in margs
    assert "--ratio" in margs and "1:1" in margs


def test_parse_memtier_json() -> None:
    sample = {
        "run information": {"Seconds": 10, "Threads": 4, "Connections per thread": 25},
        "ALL STATS": {
            "Sets": {"Count": 50000},
            "Gets": {"Count": 50000, "Misses/sec": 0.0},
            "Totals": {
                "Count": 100000,
                "Ops/sec": 10000.5,
                "Connection Errors": 0,
                "Percentile Latencies": {"p50.00": 0.5, "p99.00": 2.1, "p99.90": 4.8},
            },
        },
    }
    parsed = parse_memtier_json(sample)
    assert parsed["ops_per_sec"] == 10000.5
    assert parsed["p99_ms"] == 2.1
    assert parsed["errors"] == 0
    assert parsed["misses"] == 0
    assert parsed["total_ops"] == 100000


def test_build_site(tmp_path: Path) -> None:
    count = build_site(ROOT / "results", tmp_path, root=ROOT)
    assert count >= 2
    assert (tmp_path / "data.json").exists()
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "resp-bench Leaderboard" in html
    assert "pg_flaro" in html
    assert "Redis" in html
    assert "{{" not in html
    for name in ("imbue.woff2", "piazzolla.woff2", "redhatmono.woff2", "OFL-Imbue.txt"):
        assert (tmp_path / "fonts" / name).exists()


def test_page_escapes_submitted_text() -> None:
    html = render_page([{"notes": ["</script><script>alert(1)</script>"]}], [])
    assert "</script><script>alert(1)" not in html
