"""Minimal zero-dependency RESP2 TCP client with pipelining support."""

from __future__ import annotations

import socket
from typing import Any


class RespError(RuntimeError):
    """Raised when the server returns a RESP error frame (`-ERR ...`)."""


def encode_command(*args: str | bytes | int | float) -> bytes:
    """Encode a RESP2 array command."""
    parts = [f"*{len(args)}\r\n".encode("ascii")]
    for arg in args:
        if isinstance(arg, bytes):
            raw = arg
        else:
            raw = str(arg).encode("utf-8")
        parts.append(f"${len(raw)}\r\n".encode("ascii"))
        parts.append(raw)
        parts.append(b"\r\n")
    return b"".join(parts)


class RespClient:
    """Blocking RESP2 client with buffered reader and batch pipelining."""

    def __init__(self, host: str = "127.0.0.1", port: int = 6379, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._reader = self._sock.makefile("rb", buffering=65536)

    def close(self) -> None:
        try:
            self._reader.close()
        finally:
            self._sock.close()

    def __enter__(self) -> RespClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def command(self, *args: str | bytes | int | float) -> Any:
        self._sock.sendall(encode_command(*args))
        return self.read_reply()

    def pipeline(self, commands: list[tuple[Any, ...]]) -> list[Any]:
        if not commands:
            return []
        payload = b"".join(encode_command(*cmd) for cmd in commands)
        self._sock.sendall(payload)
        return [self.read_reply() for _ in commands]

    def read_reply(self) -> Any:
        line = self._reader.readline()
        if not line:
            raise ConnectionError("Unexpected EOF reading RESP reply")
        prefix = line[:1]
        body = line[1:-2] if line.endswith(b"\r\n") else line[1:].rstrip(b"\r\n")

        if prefix == b"+":
            return body.decode("utf-8", errors="replace")
        if prefix == b"-":
            raise RespError(body.decode("utf-8", errors="replace"))
        if prefix == b":":
            return int(body)
        if prefix == b"$":
            length = int(body)
            if length < 0:
                return None
            data = self._reader.read(length + 2)
            if len(data) < length + 2:
                raise ConnectionError("Truncated bulk string in RESP reply")
            return data[:length]
        if prefix == b"*":
            count = int(body)
            if count < 0:
                return None
            return [self.read_reply() for _ in range(count)]
        raise ValueError(f"Unsupported RESP prefix byte: {prefix!r}")
