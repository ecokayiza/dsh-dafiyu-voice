"""Playback with a look-ahead queue.

The daemon synthesises one piece at a time and enqueues it immediately: the
first piece starts playing while the next is still rendering, so a long answer
opens its mouth in ~3 s instead of waiting for the whole take.

`winsound` is used on Windows because it plays a WAV image from memory without
a temporary file or an audio library. Everywhere else playback is a no-op; the
daemon still writes `out/` for the caller.
"""

from __future__ import annotations

import logging
import os
import queue
import threading

logger = logging.getLogger("dafiyu.playback")


def play_wav(image: bytes) -> bool:
    """Play one WAV image synchronously. Returns whether sound was produced."""
    if os.name != "nt":
        return False
    try:
        import winsound

        winsound.PlaySound(image, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
        return True
    except Exception as error:  # no sound device, malformed image, ...
        logger.warning("playback failed: %s", error)
        return False


class Speaker:
    """Stream one line at a time. Only explicit cancellation discards pieces."""

    def __init__(self, player=play_wav, on_state=None):
        self._player = player
        self._on_state = on_state or (lambda state, text: None)
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._generation = 0
        self._open = False
        self._closed = False
        self._idle = threading.Event()
        self._idle.set()
        self._thread = threading.Thread(target=self._run, name="dafiyu-speaker", daemon=True)
        self._thread.start()

    def _publish(self, state: str, text: str = "") -> None:
        try:
            self._on_state(state, text)
        except Exception:  # subtitle trouble must never stop playback
            logger.debug("subtitle publish failed", exc_info=True)

    def begin(self) -> None:
        """The serial synthesis thread must not interrupt the previous line."""
        self._idle.wait()
        with self._lock:
            if self._closed:
                raise RuntimeError("speaker is closed")
            self._generation += 1
            self._open = True
            self._idle.clear()

    def enqueue(self, image: bytes, text: str = "") -> None:
        """Queue one already-scaled WAV image for this generation."""
        with self._lock:
            if self._open:
                self._queue.put((self._generation, image, text))

    def finish(self) -> None:
        """No more pieces for this line; the worker clears the subtitle when done."""
        with self._lock:
            if self._open:
                self._open = False
                self._queue.put((self._generation, None, ""))

    def wait(self, timeout: float | None = None) -> bool:
        """Wait until the queue has played out. Returns False on timeout."""
        return self._idle.wait(timeout)

    def stop(self) -> None:
        """Cut the current line and go idle."""
        with self._lock:
            self._generation += 1
            self._open = False
            self._drain()
            self._publish("idle", "")
            self._idle.set()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._open = False
            self._idle.set()
            self._drain()
        self._queue.put(None)
        self._thread.join(timeout=1.0)

    def _drain(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            generation, image, text = item
            with self._lock:
                if self._closed or generation != self._generation:
                    continue
                if image is None:
                    self._publish("idle", "")
                    self._idle.set()
                    continue
                self._publish("speaking", text)
            self._player(image)
