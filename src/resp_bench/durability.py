"""Readiness probes, durability barriers, and dataset verification."""

from __future__ import annotations

import json
import time
from typing import Any

from resp_bench.resp_client import RespClient, RespError


def wait_ready(
    host: str,
    port: int,
    command: list[str] | None = None,
    expect: str = "PONG",
    timeout: float = 30.0,
) -> float:
    """Poll the RESP endpoint until it responds with the expected reply. Returns wait ms."""
    cmd = command or ["PING"]
    deadline = time.monotonic() + timeout
    start = time.monotonic()
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with RespClient(host, port, timeout=2.0) as client:
                reply = client.command(*cmd)
                text = reply.decode("utf-8", errors="replace") if isinstance(reply, bytes) else str(reply)
                if text == expect:
                    return round((time.monotonic() - start) * 1000.0, 3)
        except (OSError, ConnectionError, RespError) as exc:
            last_err = exc
        time.sleep(0.1)
    raise TimeoutError(f"Server at {host}:{port} did not become ready within {timeout}s (last error: {last_err})")


def run_barrier(host: str, port: int, barrier: str, timeout: float = 120.0) -> float | None:
    """Execute an engine-specific durability barrier and return elapsed milliseconds."""
    if barrier == "none":
        return None

    start = time.monotonic()
    with RespClient(host, port, timeout=timeout) as client:
        if barrier == "waitaof-local":
            reply = client.command("WAITAOF", 1, 0, int(timeout * 1000))
            if not isinstance(reply, list) or len(reply) < 1 or int(reply[0]) < 1:
                raise RuntimeError(f"WAITAOF local durability barrier failed: {reply!r}")
        elif barrier == "save":
            reply = client.command("SAVE")
            if reply not in ("OK", b"OK"):
                raise RuntimeError(f"SAVE barrier failed: {reply!r}")
        elif barrier == "commit-aof":
            reply = client.command("COMMITAOF")
            if reply not in ("OK", b"OK"):
                raise RuntimeError(f"COMMITAOF barrier failed: {reply!r}")
        elif barrier == "pg-flaro-stats":
            deadline = time.monotonic() + timeout
            while True:
                raw = client.command("PGFLARO.STATS")
                payload = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
                st = json.loads(payload)
                if (
                    st.get("accepted_sequence") == st.get("committed_sequence")
                    and int(st.get("pending_bytes", 0)) == 0
                ):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"pg_flaro durability drain timed out: {st}")
                time.sleep(0.05)
        else:
            raise ValueError(f"Unknown durability barrier: {barrier!r}")
    return round((time.monotonic() - start) * 1000.0, 3)


def verify_string_dataset(
    host: str,
    port: int,
    key_prefix: str,
    key_min: int,
    key_max: int,
    expected_value: bytes,
    batch_size: int = 256,
) -> dict[str, Any]:
    """Verify every key in [key_min, key_max] matches expected_value using pipelined GETs."""
    verified = 0
    with RespClient(host, port, timeout=30.0) as client:
        for first in range(key_min, key_max + 1, batch_size):
            last = min(first + batch_size - 1, key_max)
            cmds = [("GET", f"{key_prefix}{i}") for i in range(first, last + 1)]
            replies = client.pipeline(cmds)
            for idx, reply in enumerate(replies):
                if reply != expected_value:
                    key_num = first + idx
                    raise AssertionError(
                        f"Dataset mismatch at key {key_prefix}{key_num}: "
                        f"expected {len(expected_value)}B, got {reply!r}"
                    )
            verified += len(replies)
    return {"verified_keys": verified, "value_bytes": len(expected_value)}
