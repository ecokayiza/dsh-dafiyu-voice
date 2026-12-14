"""The subtitle feed the whale widget reads.

The widget runs in the Harness page and polls a loopback HTTP endpoint:
`GET /speech.json?since=<rev>` long-polls for up to two seconds, so a new
sentence reaches the bubble within tens of milliseconds.

The feed lives in the daemon process, alongside the synth port. That removes
the old second Python process (and its race on the state file); the state file
is still written for debugging.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

logger = logging.getLogger("dafiyu.subtitles")

IDLE = {"state": "idle", "text": "", "rev": "", "ts": 0, "pid": 0}
WAIT_MAX = 2.0


class SubtitleState:
    """The latest (state, text, revision) with a condition for long-polling."""

    def __init__(self, path: str | os.PathLike[str] | None = None):
        self._path = Path(path) if path else None
        self._condition = threading.Condition()
        self._state = dict(IDLE)
        self._state["pid"] = os.getpid()
        self._rev = 0

    def _snapshot_locked(self) -> dict:
        return dict(self._state)

    def snapshot(self) -> dict:
        with self._condition:
            return self._snapshot_locked()

    def publish(self, state: str, text: str = "") -> dict:
        with self._condition:
            self._rev += 1
            stamp = time.time_ns()
            payload = {
                "state": str(state or "idle"),
                "text": str(text or ""),
                "rev": str(self._rev),
                "ts": stamp,
                "pid": os.getpid(),
            }
            self._state = payload
            self._condition.notify_all()
        self._write(payload)
        return payload

    def wait(self, since: str, timeout: float = WAIT_MAX) -> dict:
        """Return the current state, waiting only while `rev` equals `since`."""
        deadline = time.monotonic() + max(0.0, timeout)
        with self._condition:
            while self._state["rev"] == since:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(remaining)
            return self._snapshot_locked()

    def _write(self, payload: dict) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(
                prefix=f"{self._path.name}.", suffix=".tmp", dir=self._path.parent
            )
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False)
            os.replace(temporary, self._path)
        except OSError:
            logger.debug("subtitle state file not written", exc_info=True)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: SubtitleState

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Cache-Control", "no-store")

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self._cors()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_OPTIONS(self) -> None:  # noqa: N802 - http.server API
        try:
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        parts = urlsplit(self.path)
        if parts.path != "/speech.json":
            self._send(404, {"ok": False, "error": "not found"})
            return
        since = (parse_qs(parts.query).get("since") or [""])[0]
        state = self.state.wait(since) if since else self.state.snapshot()
        body = {"ok": True}
        body.update(state)
        self._send(200, body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - API name
        logger.debug("subtitle %s", format % args)


class SubtitleFeed:
    """Owns the HTTP server thread; failures are logged and disable the feed."""

    def __init__(self, state: SubtitleState, port: int):
        self.state = state
        self.port = int(port)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def bound_port(self) -> int:
        if self._server is None:
            return 0
        return int(self._server.server_address[1])

    def start(self) -> bool:
        if self.port <= 0:
            return False
        handler = type("BoundSubtitleHandler", (_Handler,), {"state": self.state})
        try:
            server = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        except OSError as error:
            logger.warning("subtitle feed not started on %s: %s", self.port, error)
            return False
        server.daemon_threads = True
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.2},
            name="dafiyu-subtitles",
            daemon=True,
        )
        self._thread.start()
        logger.info("subtitle feed on http://127.0.0.1:%s/speech.json", self.bound_port)
        return True

    def stop(self) -> None:
        server, thread = self._server, self._thread
        self._server, self._thread = None, None
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=1.0)

    def publish(self, state: str, text: str = "") -> None:
        self.state.publish(state, text)
