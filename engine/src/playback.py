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
    """A generation-aware queue that drops stale pieces when a new line starts."""

    def __init__(self, player=play_wav, on_state=None):
        self._player = player
        self._on_state = on_state or (lambda state, text: None)
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._generation = 0
        self._open = False
        self._closed = False
        self._speaking = False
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
        """Start a new line: discard whatever was queued or playing."""
        with self._lock:
            self._generation += 1
            self._open = True
            self._speaking = False
            self._idle.set()
            self._drain()
        self._publish("idle", "")

    def enqueue(self, image: bytes, text: str = "") -> None:
        """Queue one already-scaled WAV image for this generation."""
        with self._lock:
            generation = self._generation
            opened = self._open
        if opened:
            self._queue.put((generation, image, text))

    def finish(self) -> None:
        """No more pieces for this line; the worker clears the subtitle when done."""
        with self._lock:
            self._open = False

    def wait(self, timeout: float | None = None) -> bool:
        """Wait until the queue has played out. Returns False on timeout."""
        return self._idle.wait(timeout)

    def stop(self) -> None:
        """Cut the current line and go idle."""
        with self._lock:
            self._generation += 1
            self._open = False
            self._speaking = False
            self._idle.set()
            self._drain()
        self._publish("idle", "")

    def close(self) -> None:
        with self._lock:
            self._closed = True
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
            try:
                item = self._queue.get(timeout=0.2)
            except queue.Empty:
                with self._lock:
                    if self._closed:
                        return
                    if self._speaking and not self._open and self._queue.empty():
                        self._speaking = False
                        self._idle.set()
                        self._publish("idle", "")
                continue
            if item is None:
                return
            generation, image, text = item
            with self._lock:
                current = generation == self._generation and not self._closed
                if current:
                    self._speaking = True
                    self._idle.clear()
            if not current:
                continue
            self._publish("speaking", text)
            self._player(image)
            with self._lock:
                if generation != self._generation:
                    continue
                if not self._open and self._queue.empty():
                    self._speaking = False
                    self._idle.set()
                    self._publish("idle", "")
