"""Tests for engine and workload YAML configuration discovery."""

from pathlib import Path

import pytest

from resp_bench.config import discover_engines, discover_workloads

ROOT = Path(__file__).resolve().parents[1]


def test_discover_all_v1_engines() -> None:
    engines = discover_engines(ROOT)
    assert set(engines) == {"redis", "valkey", "dragonfly", "garnet", "pg-flaro"}
    for name, eng in engines.items():
        assert eng.track("ephemeral").supported
        assert eng.track("durable-async").supported
        assert eng.port > 0
        assert eng.readiness_command == ["PING"]


def test_unsupported_tracks_raise() -> None:
    engines = discover_engines(ROOT)
    with pytest.raises(ValueError, match="does not support track 'durable-sync'"):
        engines["dragonfly"].track("durable-sync")
    with pytest.raises(ValueError, match="does not support track 'durable-sync'"):
        engines["pg-flaro"].track("durable-sync")


def test_discover_workloads() -> None:
    workloads = discover_workloads(ROOT)
    assert "strings-mixed-32b" in workloads
    assert "collections-hash" in workloads
    assert "collections-zset" in workloads
    assert workloads["strings-mixed-32b"].kind == "memtier"
    assert workloads["strings-mixed-32b"].pipeline == 10
    assert workloads["collections-hash"].kind == "collection"
    assert len(workloads["strings-mixed-32b"].sha256) == 64
