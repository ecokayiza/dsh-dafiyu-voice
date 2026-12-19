"""F5-TTS adapter.

F5 lives in its own Python environment on this machine, so the adapter keeps a
small worker process (`_f5_tts_worker.py`) alive and talks to it with JSON lines.
That isolation is deliberate: `src` never imports torch, transformers or F5.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from src import audio
from src.backends import BackendError
from src.config import Config
from src.workspace import Voice

NAME = "f5-tts"
TITLE = "F5-TTS"
DESCRIPTION = "Flow-matching TTS with zero-shot cloning; needs its own f5_tts environment."

#: Model-scoped knobs, stored beside this adapter as `f5-tts.json`.
OPTIONS = [
    {
        "key": "nfe",
        "label": "NFE 步数",
        "type": "int",
        "default": 32,
        "min": 8,
        "max": 64,
        "step": 1,
        "help": "Flow-matching 采样步数；32 是质量/速度默认值。",
    },
    {
        "key": "cfg",
        "label": "CFG 强度",
        "type": "float",
        "default": 2.0,
        "min": 0.0,
        "max": 5.0,
        "step": 0.1,
        "help": "参考音色的贴合强度；越高越像，过高会发紧。",
    },
    {
        "key": "model",
        "label": "F5 模型",
        "type": "choice",
        "default": "F5TTS_v1_Base",
        "choices": ["F5TTS_v1_Base"],
        "help": "f5_tts 包中的模型名。",
    },
]


class F5Backend:
    name = NAME
    title = TITLE

    def __init__(
        self,
        *,
        model_root: str | os.PathLike[str],
        device: str = "cpu",
        engine_root: str | os.PathLike[str] | None = None,
        options: dict | None = None,
        python: str | None = None,
    ):
        self.root = Path(model_root).expanduser().resolve()
        self.engine_root = Path(engine_root).expanduser().resolve() if engine_root else None
        self.device = device
        self.options = dict(options or {})
        self.python = python or sys.executable
        self._process: subprocess.Popen | None = None
        self._ready = False
        self._lock = threading.Lock()
        self._log = None

    @property
    def loaded(self) -> bool:
        return self._ready and self._process is not None and self._process.poll() is None

    # ------------------------------------------------------------------ checks

    def check(self) -> list[str]:
        missing: list[str] = []
        worker = Path(__file__).with_name("_f5_tts_worker.py")
        if not worker.is_file():
            missing.append(f"worker not found: {worker}")
        if os.sep in self.python or (os.altsep and os.altsep in self.python):
            if not Path(self.python).is_file():
                missing.append(f"interpreter not found: {self.python}")
        if not self.root.is_dir():
            missing.append(
                f"F5 model cache not found: {self.root} (set backendRoot to the HF cache)"
            )
        return missing

    def check_voice(self, voice: Voice, config: Config) -> list[str]:
        if config.model == "finetuned":
            return ["f5-tts currently supports zero-shot voices only"]
        return []

    def warm(self) -> None:
        self._request({"op": "warm", "device": self.device, "model": self.options.get("model")})

    # ------------------------------------------------------------------ worker

    def _start(self):
        if self.loaded:
            return
        self.close()
        worker = Path(__file__).with_name("_f5_tts_worker.py")
        environment = os.environ.copy()
        environment["HF_HOME"] = str(self.root)
        environment["PYTHONIOENCODING"] = "utf-8"
        if self.engine_root is not None:
            logs = self.engine_root / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            self._log = open(logs / "f5-tts.log", "a", encoding="utf-8", errors="replace")
            stderr = self._log
        else:
            stderr = subprocess.DEVNULL
        try:
            self._process = subprocess.Popen(
                [self.python, str(worker)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(self.engine_root or worker.parent),
                env=environment,
            )
        except OSError as error:
            self.close()
            raise BackendError(f"cannot start F5 worker: {error}") from error

    def _request(self, payload: dict) -> dict:
        with self._lock:
            self._start()
            process = self._process
            if process is None or process.stdin is None or process.stdout is None:
                raise BackendError("F5 worker is not available")
            if process.poll() is not None:
                raise BackendError(f"F5 worker exited with code {process.returncode}")
            try:
                process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                process.stdin.flush()
                line = process.stdout.readline()
            except (BrokenPipeError, OSError) as error:
                raise BackendError(f"F5 worker died: {error}") from error
            if not line:
                raise BackendError("F5 worker closed its output")
            try:
                reply = json.loads(line)
            except json.JSONDecodeError as error:
                raise BackendError(f"unreadable F5 reply: {line[:200]!r}") from error
            if not reply.get("ok"):
                raise BackendError(str(reply.get("error") or "F5 failed"))
            self._ready = True
            return reply

    # ------------------------------------------------------------------- audio

    def render(
        self,
        *,
        text: str,
        text_lang: str,
        reference,
        prompt_lang: str,
        voice: Voice,
        config: Config,
    ):
        if config.model == "finetuned":
            raise BackendError("f5-tts currently supports zero-shot voices only")
        if not reference.exists:
            raise BackendError(f"reference audio missing: {reference.audio}")
        root = self.engine_root or Path.cwd()
        out = root / "work" / "f5" / f"{uuid.uuid4().hex}.wav"
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._request({
                "op": "say",
                "text": text,
                "ref_file": str(reference.audio),
                "ref_text": reference.text,
                "out": str(out),
                "speed": config.speed,
                "nfe": int(self.options.get("nfe", 32)),
                "cfg": float(self.options.get("cfg", 2.0)),
                "device": self.device,
                "model": self.options.get("model", "F5TTS_v1_Base"),
            })
            return audio.load_wav(out)
        finally:
            out.unlink(missing_ok=True)

    def close(self) -> None:
        self._ready = False
        process, self._process = self._process, None
        if process is not None:
            try:
                if process.stdin is not None:
                    process.stdin.write('{"op":"shutdown"}\n')
                    process.stdin.flush()
                    process.wait(timeout=5)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
        if self._log is not None:
            try:
                self._log.close()
            except Exception:
                pass
            self._log = None


BACKEND = F5Backend
