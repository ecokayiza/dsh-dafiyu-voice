from __future__ import annotations

import socket
import threading

import pytest

from src import protocol
from src.server import Server


class FakeEngine:
    busy = False

    def __init__(self):
        self.seen = []
        self.started = False
        self.closed = False

    def start(self):
        self.started = True

    def close(self):
        self.closed = True

    def handle(self, request):
        self.seen.append(request)
        method = request.get("method")
        if method == "shutdown":
            return {"ok": True, "bye": True}
        return {"ok": True, "method": method, "protocol": 2, "version": "test"}


def _serve_one(server, client: socket.socket) -> None:
    def run():
        try:
            server._handle(client)
        finally:
            client.close()

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def test_blank_line_is_a_readiness_probe_and_gets_no_reply():
    server = Server(FakeEngine(), 0)
    local, remote = socket.socketpair()
    try:
        thread = _serve_one(server, local)
        remote.sendall(b"\n")
        remote.settimeout(0.5)
        assert remote.recv(1) == b""
        thread.join(2)
    finally:
        local.close()
        remote.close()


def test_a_request_is_answered_with_one_json_line():
    engine = FakeEngine()
    server = Server(engine, 0)
    local, remote = socket.socketpair()
    try:
        thread = _serve_one(server, local)
        remote.sendall(protocol.encode({"protocol": 2, "method": "ping", "payload": {}}))
        remote.settimeout(2)
        reply = protocol.decode(remote.recv(65536))
        assert reply["ok"] is True
        assert reply["method"] == "ping"
        assert engine.seen[0]["method"] == "ping"
        thread.join(2)
    finally:
        local.close()
        remote.close()


def test_shutdown_stops_the_server():
    engine = FakeEngine()
    server = Server(engine, 0)
    local, remote = socket.socketpair()
    try:
        thread = _serve_one(server, local)
        remote.sendall(protocol.encode({"protocol": 2, "method": "shutdown", "payload": {}}))
        remote.settimeout(2)
        reply = protocol.decode(remote.recv(65536))
        assert reply["bye"] is True
        thread.join(2)
        assert server._stop.is_set()
    finally:
        local.close()
        remote.close()


def test_malformed_request_gets_an_error_reply():
    server = Server(FakeEngine(), 0)
    local, remote = socket.socketpair()
    try:
        thread = _serve_one(server, local)
        remote.sendall(b"{nope\n")
        remote.settimeout(2)
        reply = protocol.decode(remote.recv(65536))
        assert reply["ok"] is False
        assert "not JSON" in reply["error"]
        assert reply["protocol"] == 2 and reply["version"]
        thread.join(2)
    finally:
        local.close()
        remote.close()


@pytest.mark.parametrize("fields", [{}, {"protocol": 1}, {"protocol": 2, "payload": []}])
def test_invalid_envelopes_are_rejected_before_dispatch(fields):
    engine = FakeEngine()
    server = Server(engine, 0)
    local, remote = socket.socketpair()
    with local, remote:
        thread = _serve_one(server, local)
        remote.sendall(protocol.encode({"method": "shutdown", **fields}))
        remote.settimeout(2)
        reply = protocol.decode(remote.recv(65536))
        thread.join(2)
    assert not reply["ok"]
    assert reply["protocol"] == 2 and reply["version"]
    assert not server._stop.is_set()
    assert engine.seen == []

