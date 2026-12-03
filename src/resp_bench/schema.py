"""Schema and semantic integrity validation for resp-bench result JSON files."""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path
from typing import Any

import jsonschema

from resp_bench.config import default_repo_root


def load_schema(root: Path | None = None) -> dict[str, Any]:
    schema_path = (root or default_repo_root()) / "schemas" / "result.schema.json"
    return json.loads(schema_path.read_text(encoding="utf-8"))


def validate_result(data: dict[str, Any], root: Path | None = None) -> list[str]:
    """Validate a result object against the JSON Schema and integrity rules.

    Returns a list of error strings (empty list means valid).
    """
    errors: list[str] = []
    schema = load_schema(root)
    validator = jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.FormatChecker()
    )
    for err in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
        path = ".".join(str(p) for p in err.path) or "<root>"
        errors.append(f"schema:{path}: {err.message}")
    if errors:
        return errors

    # Semantic integrity checks
    rounds = data["rounds"]
    expected_rounds = data["execution"]["rounds"]
    if len(rounds) != expected_rounds:
        errors.append(
            f"integrity: rounds length ({len(rounds)}) != execution.rounds ({expected_rounds})"
        )

    round_numbers = [r["round"] for r in rounds]
    if round_numbers != list(range(1, len(rounds) + 1)):
        errors.append(f"integrity: round numbers must be 1..N, got {round_numbers}")

    med_ops = statistics.median(r["ops_per_sec"] for r in rounds)
    reported_ops = data["summary"]["median_ops_per_sec"]
    if not math.isclose(med_ops, reported_ops, rel_tol=0.01, abs_tol=1.0):
        errors.append(
            f"integrity: summary.median_ops_per_sec ({reported_ops}) != computed median ({med_ops:.2f})"
        )

    med_p99 = statistics.median(r["p99_ms"] for r in rounds)
    reported_p99 = data["summary"]["median_p99_ms"]
    if not math.isclose(med_p99, reported_p99, rel_tol=0.02, abs_tol=0.01):
        errors.append(
            f"integrity: summary.median_p99_ms ({reported_p99}) != computed median ({med_p99:.4f})"
        )

    if data["passed"]:
        for r in rounds:
            if r["errors"] != 0:
                errors.append(f"integrity: passed=true but round {r['round']} has {r['errors']} errors")
            if r["misses"] != 0:
                errors.append(f"integrity: passed=true but round {r['round']} has {r['misses']} misses")

        is_durable = data["track"] in ("durable-async", "durable-sync")
        is_qual = bool(data.get("qualification_only", False))
        if is_durable and not is_qual and not data["verification"]["restart_verified"]:
            errors.append(
                "integrity: non-qualification durable track result must have verification.restart_verified=true"
            )

    return errors


def validate_file(path: Path, root: Path | None = None) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"read:{path}: {exc}"]
    if not isinstance(data, dict):
        return [f"read:{path}: top-level JSON must be an object"]
    return validate_result(data, root=root)
