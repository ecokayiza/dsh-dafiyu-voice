"""One JSON object per line over loopback TCP.

The protocol is intentionally tiny and versioned: a client sends
`{"method": "...", "payload": {...}}\\n`, the daemon answers one JSON line.
Blank lines are readiness probes (the old daemon ignored them, and so does
this one), which lets a caller test the port without spending a model load.
"""

from __future__ import annotations

import json
import socket
from typing import Any

from . import PROTOCOL

DEFAULT_TIMEOUT = 300.0
MAX_REPLY = 8 * 1024 * 1024


class ProtocolError(RuntimeError):
    """The peer is unreachable or sent something that is not our protocol."""


def encode(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")


def decode(line: bytes | str) -> dict[str, Any]:
    try:
        text = line.decode("utf-8") if isinstance(line, bytes) else line
    except UnicodeDecodeError as error:
        raise ProtocolError("invalid UTF-8") from error
    text = text.strip()
    if not text:
        raise ProtocolError("empty reply")
    try:
        value = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise ProtocolError(f"not JSON: {text[:200]!r}") from error
    if not isinstance(value, dict):
        raise ProtocolError("reply must be a JSON object")
    return value


def probe(port: int, timeout: float = 0.4) -> bool:
    """True when something accepts a TCP connection on loopback."""
    if not port:
        return False
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def exchange(
    port: int,
    method: str,
    payload: dict[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Send one request and return the decoded reply."""
    request = {"protocol": PROTOCOL, "method": method, "payload": payload or {}}
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout) as sock:
            sock.sendall(encode(request))
            raw = _read_line(sock)
    except OSError as error:
        raise ProtocolError(f"cannot reach the voice engine on port {port}: {error}") from error
    reply = decode(raw)
    if reply.get("protocol") != PROTOCOL:
        raise ProtocolError(f"protocol mismatch: engine speaks {reply.get('protocol')}")
    return reply


def _read_line(sock: socket.socket) -> bytes:
    data = bytearray()
    while len(data) <= MAX_REPLY:
        chunk = sock.recv(65536)
        if not chunk:
            break
        data.extend(chunk)
        if b"\n" in data:
            break
    if len(data) > MAX_REPLY:
        raise ProtocolError("reply too large")
    return bytes(data)
