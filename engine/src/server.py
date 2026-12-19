"""The TCP daemon: bind, accept one JSON line, answer one JSON line.

Request handling is serialised. Speech is a long job and two concurrent takes
would fight over the same GPT-SoVITS instance and the same speaker queue, so a
second `speak` waits its turn. `ping`/`status` are cheap but also wait; the
plugin must verify the returned protocol and workspace before sending speech.
"""

from __future__ import annotations

import ctypes
import logging
import os
import signal
import socket
import sys
import threading
import time

from . import PROTOCOL, __version__, protocol
from .engine import VoiceEngine

logger = logging.getLogger("dafiyu.server")

HOST = "127.0.0.1"
MAX_REQUEST = 1024 * 1024
CLIENT_TIMEOUT = 15.0


class Server:
    def __init__(
        self,
        engine: VoiceEngine,
        port: int,
        *,
        host: str = HOST,
        parent_pid: int | None = None,
        idle_timeout: float = 0.0,
    ):
        self.engine = engine
        self.port = int(port)
        self.host = host
        self.parent_pid = parent_pid
        self.idle_timeout = float(idle_timeout or 0)
        self._stop = threading.Event()
        self._last_activity = time.monotonic()

    # ------------------------------------------------------------------ sockets

    def serve_forever(self) -> int:
        if self.parent_pid:
            self._watch_parent(self.parent_pid)
        self.engine.start()
        self._install_signals()
        try:
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            reuse = socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR
            listener.setsockopt(socket.SOL_SOCKET, reuse, 1)
            listener.bind((self.host, self.port))
            listener.listen(8)
            listener.settimeout(1.0)
        except OSError as error:
            logger.error("cannot listen on %s:%s: %s", self.host, self.port, error)
            self.engine.close()
            return 1

        logger.info("dafiyu %s listening on %s:%s", __version__, self.host, self.port)
        try:
            self._loop(listener)
        finally:
            listener.close()
            self.engine.close()
            logger.info("dafiyu stopped")
        return 0

    def _loop(self, listener: socket.socket) -> None:
        while not self._stop.is_set():
            try:
                connection, _ = listener.accept()
            except socket.timeout:
                if self._should_idle():
                    logger.info("idle timeout; stopping")
                    return
                continue
            except OSError:
                return
            self._last_activity = time.monotonic()
            with connection:
                self._handle(connection)
            if self._stop.is_set():
                return

    def _handle(self, connection: socket.socket) -> None:
        connection.settimeout(CLIENT_TIMEOUT)
        try:
            raw = _read_line(connection)
        except OSError:
            return
        except protocol.ProtocolError as error:
            _reply(connection, {"ok": False, "error": str(error)})
            return
        if not raw.strip():
            # Readiness probe: accepting and closing is the whole contract.
            return
        try:
            request = protocol.decode(raw)
            if request.get("protocol") != PROTOCOL:
                raise protocol.ProtocolError(f"expected protocol {PROTOCOL}")
            if not isinstance(request.get("payload", {}), dict):
                raise protocol.ProtocolError("payload must be an object")
        except protocol.ProtocolError as error:
            _reply(connection, {"ok": False, "error": str(error)})
            return

        method = str(request.get("method") or "").strip()
        reply = self.engine.handle(request)
        _reply(connection, reply)
        if method == "shutdown":
            self._stop.set()

    def _should_idle(self) -> bool:
        if self.idle_timeout <= 0 or self.engine.busy:
            return False
        return (time.monotonic() - self._last_activity) >= self.idle_timeout

    def _install_signals(self) -> None:
        def stop(_signum, _frame):
            logger.info("signal received; stopping")
            self._stop.set()

        for name in ("SIGINT", "SIGTERM"):
            candidate = getattr(signal, name, None)
            if candidate is None:
                continue
            try:
                signal.signal(candidate, stop)
            except (ValueError, OSError):  # not the main thread
                pass

    def _watch_parent(self, pid: int) -> None:
        def watch() -> None:
            if os.name == "nt":
                _watch_windows_parent(pid)
            else:
                while True:
                    try:
                        os.kill(pid, 0)
                    except OSError:
                        os._exit(0)
                    time.sleep(2.0)

        threading.Thread(target=watch, name="dafiyu-parent", daemon=True).start()


def _watch_windows_parent(pid: int) -> None:
    synchronize = 0x00100000
    infinite = 0xFFFFFFFF
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(synchronize, False, int(pid))
    if not handle:
        os._exit(0)
    try:
        kernel32.WaitForSingleObject(handle, infinite)
    finally:
        kernel32.CloseHandle(handle)
    os._exit(0)


def _read_line(connection: socket.socket) -> bytes:
    data = bytearray()
    while len(data) <= MAX_REQUEST:
        chunk = connection.recv(65536)
        if not chunk:
            break
        data.extend(chunk)
        if b"\n" in data:
            break
    if len(data) > MAX_REQUEST:
        raise protocol.ProtocolError("request too large")
    return bytes(data)


def _reply(connection: socket.socket, payload: dict) -> None:
    try:
        connection.sendall(protocol.encode({**payload, "protocol": PROTOCOL, "version": __version__}))
    except OSError:
        logger.debug("client went away before the reply", exc_info=True)


def run(engine: VoiceEngine, port: int, **options) -> int:
    return Server(engine, port, **options).serve_forever()


def main() -> int:  # pragma: no cover - kept for `python -m src.server`
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    print("use `python -m src serve`", file=sys.stderr)
    return 2
