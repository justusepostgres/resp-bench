"""End-to-end tests for RESP2 client, durability barriers, dataset verify, and collection driver."""

from __future__ import annotations

import json
import socket
import threading
from typing import Any

from resp_bench.collections_driver import run_collection_round, verify_collections
from resp_bench.durability import run_barrier, verify_string_dataset, wait_ready
from resp_bench.resp_client import RespClient


class _MiniRespServer:
    """In-memory single-process RESP2 server for testing client/durability/collections."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = int(self._sock.getsockname()[1])
        self._sock.listen(64)
        self._sock.settimeout(0.2)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._kv: dict[bytes, Any] = {}
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)

    def __enter__(self) -> _MiniRespServer:
        self._thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._sock.close()

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _read_cmd(self, rfile: Any) -> list[bytes] | None:
        line = rfile.readline()
        if not line:
            return None
        assert line.startswith(b"*")
        argc = int(line[1:].strip())
        args: list[bytes] = []
        for _ in range(argc):
            hdr = rfile.readline()
            length = int(hdr[1:].strip())
            data = rfile.read(length + 2)
            args.append(data[:length])
        return args

    def _encode_bulk(self, val: bytes | None) -> bytes:
        if val is None:
            return b"$-1\r\n"
        return f"${len(val)}\r\n".encode("ascii") + val + b"\r\n"

    def _encode_array(self, items: list[bytes]) -> bytes:
        return f"*{len(items)}\r\n".encode("ascii") + b"".join(items)

    def _handle(self, conn: socket.socket) -> None:
        rfile = conn.makefile("rb", buffering=65536)
        try:
            while not self._stop.is_set():
                args = self._read_cmd(rfile)
                if args is None:
                    break
                conn.sendall(self._dispatch(args))
        except OSError:
            pass
        finally:
            rfile.close()
            conn.close()

    def _dispatch(self, args: list[bytes]) -> bytes:
        cmd = args[0].upper()
        with self._lock:
            if cmd == b"PING":
                return b"+PONG\r\n"
            if cmd == b"SET":
                self._kv[args[1]] = args[2]
                return b"+OK\r\n"
            if cmd == b"GET":
                return self._encode_bulk(self._kv.get(args[1]))
            if cmd == b"DEL":
                removed = sum(1 for k in args[1:] if self._kv.pop(k, None) is not None)
                return f":{removed}\r\n".encode("ascii")
            if cmd == b"HSET":
                h = self._kv.setdefault(args[1], {})
                added = 0
                for i in range(2, len(args), 2):
                    if args[i] not in h:
                        added += 1
                    h[args[i]] = args[i + 1]
                return f":{added}\r\n".encode("ascii")
            if cmd == b"HGET":
                h = self._kv.get(args[1], {})
                return self._encode_bulk(h.get(args[2]))
            if cmd == b"HMGET":
                h = self._kv.get(args[1], {})
                return self._encode_array([self._encode_bulk(h.get(f)) for f in args[2:]])
            if cmd == b"RPUSH":
                lst = self._kv.setdefault(args[1], [])
                lst.extend(args[2:])
                return f":{len(lst)}\r\n".encode("ascii")
            if cmd == b"LSET":
                self._kv[args[1]][int(args[2])] = args[3]
                return b"+OK\r\n"
            if cmd == b"LINDEX":
                lst = self._kv.get(args[1], [])
                idx = int(args[2])
                return self._encode_bulk(lst[idx] if 0 <= idx < len(lst) else None)
            if cmd == b"LRANGE":
                lst = self._kv.get(args[1], [])
                return self._encode_array([self._encode_bulk(v) for v in lst])
            if cmd == b"SADD":
                s = self._kv.setdefault(args[1], set())
                before = len(s)
                s.update(args[2:])
                return f":{len(s) - before}\r\n".encode("ascii")
            if cmd == b"SREM":
                s = self._kv.get(args[1], set())
                before = len(s)
                for m in args[2:]:
                    s.discard(m)
                return f":{before - len(s)}\r\n".encode("ascii")
            if cmd == b"SISMEMBER":
                return f":{1 if args[2] in self._kv.get(args[1], set()) else 0}\r\n".encode("ascii")
            if cmd == b"SMEMBERS":
                s = self._kv.get(args[1], set())
                return self._encode_array([self._encode_bulk(m) for m in s])
            if cmd == b"ZADD":
                z = self._kv.setdefault(args[1], {})
                added = 0
                for i in range(2, len(args), 2):
                    if args[i + 1] not in z:
                        added += 1
                    z[args[i + 1]] = float(args[i])
                return f":{added}\r\n".encode("ascii")
            if cmd == b"ZINCRBY":
                z = self._kv.setdefault(args[1], {})
                z[args[3]] = z.get(args[3], 0.0) + float(args[2])
                return self._encode_bulk(str(z[args[3]]).encode("ascii"))
            if cmd == b"ZSCORE":
                z = self._kv.get(args[1], {})
                v = z.get(args[2])
                return self._encode_bulk(None if v is None else str(v).encode("ascii"))
            if cmd == b"ZMSCORE":
                z = self._kv.get(args[1], {})
                return self._encode_array([
                    self._encode_bulk(None if f not in z else str(z[f]).encode("ascii"))
                    for f in args[2:]
                ])
            if cmd == b"WAITAOF":
                return b"*2\r\n:1\r\n:0\r\n"
            if cmd in (b"SAVE", b"COMMITAOF"):
                return b"+OK\r\n"
            if cmd == b"PGFLARO.STATS":
                payload = json.dumps({"accepted_sequence": 42, "committed_sequence": 42, "pending_bytes": 0}).encode()
                return self._encode_bulk(payload)
            return b"-ERR unknown command\r\n"


def test_readiness_barriers_and_string_verify() -> None:
    with _MiniRespServer() as srv:
        assert wait_ready("127.0.0.1", srv.port) >= 0
        assert run_barrier("127.0.0.1", srv.port, "none") is None
        assert run_barrier("127.0.0.1", srv.port, "waitaof-local") is not None
        assert run_barrier("127.0.0.1", srv.port, "save") is not None
        assert run_barrier("127.0.0.1", srv.port, "commit-aof") is not None
        assert run_barrier("127.0.0.1", srv.port, "pg-flaro-stats") is not None

        with RespClient("127.0.0.1", srv.port) as c:
            c.pipeline([("SET", f"memtier-{i}", b"x" * 32) for i in range(1, 51)])
        res = verify_string_dataset("127.0.0.1", srv.port, "memtier-", 1, 50, b"x" * 32, batch_size=16)
        assert res == {"verified_keys": 50, "value_bytes": 32}


def test_collection_driver_end_to_end() -> None:
    with _MiniRespServer() as srv:
        for op in ("hset", "hget", "lset", "lindex", "set-churn", "sismember", "zincrby", "zscore"):
            metrics, counts = run_collection_round(
                "127.0.0.1", srv.port, op,
                clients=4, threads=2, cardinality=8, pipeline=4, duration_seconds=0.15,
            )
            assert metrics["errors"] == 0
            assert metrics["misses"] == 0
            assert metrics["ops_per_sec"] > 0
            assert verify_collections("127.0.0.1", srv.port, op, 8, counts) == 4
