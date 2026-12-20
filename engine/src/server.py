"""The TCP daemon: bind, accept one JSON line, answer one JSON line.

One FIFO worker owns the model, config and playback queue. The listener
answers stateless pings immediately so a slow render cannot make another
client time out while verifying the workspace.
"""

from __future__ import annotations

import ctypes
import logging
import os
import queue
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
        warm: bool = False,
    ):
        self.engine = engine
        self.port = int(port)
        self.host = host
        self.parent_pid = parent_pid
        self.idle_timeout = float(idle_timeout or 0)
        self._stop = threading.Event()
        self._warm = warm
        self._working = False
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
        jobs = queue.Queue(maxsize=8)
        worker = threading.Thread(target=self._work, args=(jobs,), name="dafiyu-synth")
        worker.start()
        try:
            while not self._stop.is_set():
                try:
                    connection, _ = listener.accept()
                except socket.timeout:
                    if jobs.empty() and self._should_idle():
                        logger.info("idle timeout; stopping")
                        return
                    continue
                except OSError:
                    return
                self._last_activity = time.monotonic()
                request = self._receive(connection)
                if request is None:
                    connection.close()
                    continue
                method = str(request.get("method") or "").strip()
                if method == "ping":
                    with connection:
                        _reply(connection, self.engine.handle(request))
                    continue
                try:
                    jobs.put_nowait((connection, request))
                except queue.Full:
                    with connection:
                        _reply(connection, {"ok": False, "error": "voice queue is full"})
                    continue
                if method == "shutdown":
                    self._stop.set()
                    return
        finally:
            jobs.put(None)
            worker.join()

    def _work(self, jobs: queue.Queue) -> None:
        # Bind the port and install the parent watcher before allocating GPU
        # memory. Warm and render on the same thread, in order.
        if self._warm:
            self._working = True
            result = self.engine.handle({"method": "warm"})
            if not result["ok"]:
                logger.warning("warm-up failed: %s", result["error"])
            self._last_activity = time.monotonic()
            self._working = False
        while (job := jobs.get()) is not None:
            connection, request = job
            self._working = True
            with connection:
                _reply(connection, self.engine.handle(request))
            self._last_activity = time.monotonic()
            self._working = False

    @staticmethod
    def _receive(connection: socket.socket) -> dict | None:
        try:
            connection.settimeout(CLIENT_TIMEOUT)
            raw = _read_line(connection)
            if not raw.strip():
                return None  # TCP readiness probe
            request = protocol.decode(raw)
            if request.get("protocol") != PROTOCOL:
                raise protocol.ProtocolError(f"expected protocol {PROTOCOL}")
            if not isinstance(request.get("payload", {}), dict):
                raise protocol.ProtocolError("payload must be an object")
            return request
        except OSError:
            return None
        except protocol.ProtocolError as error:
            _reply(connection, {"ok": False, "error": str(error)})
            return None

    def _should_idle(self) -> bool:
        if self.idle_timeout <= 0 or self._working or self.engine.busy:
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
    except UnicodeEncodeError:
        _reply(connection, {"ok": False, "error": "invalid Unicode in reply"})
    except OSError:
        logger.debug("client went away before the reply", exc_info=True)


def run(engine: VoiceEngine, port: int, **options) -> int:
    return Server(engine, port, **options).serve_forever()


def main() -> int:  # pragma: no cover - kept for `python -m src.server`
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    print("use `python -m src serve`", file=sys.stderr)
    return 2
