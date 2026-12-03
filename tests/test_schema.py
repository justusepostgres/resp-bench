"""Tests for JSON Schema and semantic integrity validation."""

import copy
import json
from pathlib import Path

from resp_bench.schema import validate_file, validate_result

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "results" / "oci-a1-arm64-4c-24g" / "2026-11-02" / "pg-flaro-durable-async-strings-mixed-32b.json"


def test_seeded_results_pass_validation() -> None:
    files = list((ROOT / "results").rglob("*.json"))
    assert len(files) >= 2
    for f in files:
        assert validate_file(f, root=ROOT) == [], f"Unexpected errors in {f}"


def test_rejects_cherry_picked_median() -> None:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    bad = copy.deepcopy(data)
    bad["summary"]["median_ops_per_sec"] = 999999.0
    errs = validate_result(bad, root=ROOT)
    assert any("median_ops_per_sec" in e for e in errs)


def test_rejects_errors_when_passed() -> None:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    bad = copy.deepcopy(data)
    bad["rounds"][0]["errors"] = 3
    errs = validate_result(bad, root=ROOT)
    assert any("errors" in e for e in errs)


def test_rejects_unverified_durable_track() -> None:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    bad = copy.deepcopy(data)
    bad["verification"]["restart_verified"] = False
    errs = validate_result(bad, root=ROOT)
    assert any("restart_verified" in e for e in errs)
