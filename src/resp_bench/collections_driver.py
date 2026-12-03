"""Engine-neutral collection benchmark driver (Hash, List, Set, Sorted Set)."""

from __future__ import annotations

import concurrent.futures
import math
import time
from typing import Any

from resp_bench.resp_client import RespClient

SEED_VALUE = b"seed" + b"x" * 60
SUPPORTED_OPS = ("hset", "hget", "lset", "lindex", "set-churn", "sismember", "zincrby", "zscore")
WRITE_OPS = {"hset", "lset", "set-churn", "zincrby"}


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(idx))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def seed_collections(host: str, port: int, op: str, clients: int, cardinality: int) -> None:
    """Seed one fixed-size collection per client key (`bench:<i>`)."""
    with RespClient(host, port, timeout=30.0) as client:
        for i in range(clients):
            key = f"bench:{i}"
            cmds: list[tuple[Any, ...]] = [("DEL", key)]
            for start in range(0, cardinality, 200):
                members = [f"f{j}" for j in range(start, min(start + 200, cardinality))]
                if op.startswith("h"):
                    args: list[Any] = ["HSET", key]
                    for m in members:
                        args.extend([m, SEED_VALUE])
                    cmds.append(tuple(args))
                elif op.startswith("l"):
                    cmds.append(("RPUSH", key, *(SEED_VALUE for _ in members)))
                elif op in ("set-churn", "sismember"):
                    cmds.append(("SADD", key, *members))
                else:
                    zargs: list[Any] = ["ZADD", key]
                    for m in members:
                        zargs.extend(["0", m])
                    cmds.append(tuple(zargs))
            client.pipeline(cmds)


def verify_collections(
    host: str, port: int, op: str, cardinality: int, counts: list[tuple[int, int]]
) -> int:
    """Verify exact final state of all mutated collection keys. Returns verified key count."""
    if op not in WRITE_OPS:
        return len(counts)
    with RespClient(host, port, timeout=30.0) as client:
        for client_id, n in counts:
            key = f"bench:{client_id}"
            members = [f"f{j}" for j in range(cardinality)]
            if op in ("hset", "lset"):
                expected = []
                for j in range(cardinality):
                    last = ((n - 1 - j) // cardinality) * cardinality + j
                    expected.append(
                        f"{last:016x}".encode("ascii") + b"x" * 48 if last >= 0 else SEED_VALUE
                    )
                if op == "hset":
                    actual: list[Any] = []
                    for start in range(0, cardinality, 200):
                        batch = members[start : start + 200]
                        actual.extend(client.command("HMGET", key, *batch))
                else:
                    actual = client.command("LRANGE", key, 0, -1)
                if actual != expected:
                    raise AssertionError(f"Collection mismatch for {op} key={key} ops={n}")
            elif op == "set-churn":
                actual_set = set(client.command("SMEMBERS", key))
                expected_set = {m.encode("ascii") for m in members}
                if actual_set != expected_set:
                    raise AssertionError(f"Set membership mismatch for {key}")
            elif op == "zincrby":
                actual_scores: list[float] = []
                for start in range(0, cardinality, 200):
                    batch = members[start : start + 200]
                    replies = client.command("ZMSCORE", key, *batch)
                    actual_scores.extend(float(v) for v in replies)
                expected_scores = [
                    float((n - 1 - j) // cardinality + 1) if n > j else 0.0
                    for j in range(cardinality)
                ]
                if actual_scores != expected_scores:
                    raise AssertionError(f"Sorted set score mismatch for {key} ops={n}")
    return len(counts)


def _worker_run(
    host: str,
    port: int,
    op: str,
    client_ids: list[int],
    cardinality: int,
    pipeline_depth: int,
    duration_seconds: float,
) -> tuple[list[tuple[int, int]], list[float], int, int]:
    """Run pipelined collection operations across assigned client IDs."""
    conns = [(cid, RespClient(host, port, timeout=15.0)) for cid in client_ids]
    counters = {cid: 0 for cid in client_ids}
    latencies_ms: list[float] = []
    errors = 0
    misses = 0
    total_cmds = 0
    deadline = time.monotonic() + duration_seconds
    try:
        while time.monotonic() < deadline:
            for cid, conn in conns:
                key = f"bench:{cid}"
                n = counters[cid]
                cmds: list[tuple[Any, ...]] = []
                for _ in range(pipeline_depth):
                    idx = n % cardinality
                    field = f"f{idx}"
                    if op == "hset":
                        val = f"{n:016x}".encode("ascii") + b"x" * 48
                        cmds.append(("HSET", key, field, val))
                    elif op == "hget":
                        cmds.append(("HGET", key, field))
                    elif op == "lset":
                        val = f"{n:016x}".encode("ascii") + b"x" * 48
                        cmds.append(("LSET", key, idx, val))
                    elif op == "lindex":
                        cmds.append(("LINDEX", key, idx))
                    elif op == "set-churn":
                        cmds.append(("SREM", key, field))
                        cmds.append(("SADD", key, field))
                    elif op == "sismember":
                        cmds.append(("SISMEMBER", key, field))
                    elif op == "zincrby":
                        cmds.append(("ZINCRBY", key, "1", field))
                    elif op == "zscore":
                        cmds.append(("ZSCORE", key, field))
                    n += 1
                t0 = time.monotonic()
                try:
                    replies = conn.pipeline(cmds)
                except Exception:
                    errors += len(cmds)
                    continue
                latencies_ms.append((time.monotonic() - t0) * 1000.0)
                counters[cid] = n
                total_cmds += len(cmds)
                for r in replies:
                    if r is None:
                        misses += 1
    finally:
        for _, conn in conns:
            conn.close()
    return [(cid, counters[cid]) for cid in client_ids], latencies_ms, errors, misses


def run_collection_round(
    host: str,
    port: int,
    op: str,
    *,
    clients: int = 50,
    threads: int = 2,
    cardinality: int = 128,
    pipeline: int = 16,
    duration_seconds: float = 10.0,
) -> tuple[dict[str, Any], list[tuple[int, int]]]:
    """Seed, execute one timed collection round, verify final state, and return metrics."""
    if op not in SUPPORTED_OPS:
        raise ValueError(f"Unsupported collection op '{op}'; expected one of {SUPPORTED_OPS}")

    seed_collections(host, port, op, clients, cardinality)

    buckets: list[list[int]] = [[] for _ in range(max(1, min(threads, clients)))]
    for cid in range(clients):
        buckets[cid % len(buckets)].append(cid)

    start = time.monotonic()
    all_counts: list[tuple[int, int]] = []
    all_latencies: list[float] = []
    total_errors = 0
    total_misses = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(buckets)) as pool:
        futs = [
            pool.submit(_worker_run, host, port, op, bucket, cardinality, pipeline, duration_seconds)
            for bucket in buckets
        ]
        for fut in futs:
            counts, lats, errs, miss = fut.result()
            all_counts.extend(counts)
            all_latencies.extend(lats)
            total_errors += errs
            total_misses += miss

    wall = time.monotonic() - start
    all_counts.sort(key=lambda x: x[0])
    total_ops = sum(n * (2 if op == "set-churn" else 1) for _, n in all_counts)
    all_latencies.sort()

    metrics = {
        "ops_per_sec": round(total_ops / max(wall, 1e-6), 2),
        "p50_ms": round(_percentile(all_latencies, 50.0), 4),
        "p99_ms": round(_percentile(all_latencies, 99.0), 4),
        "p999_ms": round(_percentile(all_latencies, 99.9), 4),
        "errors": total_errors,
        "misses": total_misses,
        "total_ops": total_ops,
        "wall_seconds": round(wall, 3),
        "raw": {
            "operation": op,
            "cardinality": cardinality,
            "pipeline": pipeline,
            "clients": clients,
            "threads": len(buckets),
            "batches_recorded": len(all_latencies),
        },
    }
    return metrics, all_counts
