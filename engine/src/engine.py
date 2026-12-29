"""Application logic behind the wire protocol.

`VoiceEngine` owns the workspace, the selected voice, the backend, the speaker and
the subtitle feed. `server.py` only moves JSON lines; `cli.py` only parses
arguments. That split keeps every behaviour testable without a socket.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import numpy as np

from . import PROTOCOL, __version__, audio, model_options, speech
from .backends import BackendError, catalog, create, schema
from .config import Config, ConfigError
from .playback import Speaker
from .workspace import Sample, Workspace, WorkspaceError, Voice
from .subtitles import SubtitleFeed, SubtitleState

logger = logging.getLogger("dafiyu.engine")


class EngineError(RuntimeError):
    """A request cannot be satisfied; the message is safe to show a user."""


class VoiceEngine:
    def __init__(
        self,
        workspace: str | os.PathLike[str],
        config: Config | None = None,
        *,
        follow_disk: bool = True,
    ):
        self.workspace = Workspace(workspace).ensure()
        self.config = config or self.workspace.load_config()
        self.follow_disk = follow_disk
        self._stamp = self._config_stamp()

        self.state = SubtitleState(self.workspace.work / "subtitle.json")
        self.feed = SubtitleFeed(self.state, self.config.subtitle_port)
        self.speaker = Speaker(on_state=self._on_state)
        self._backend = None
        self._backend_key: tuple[Any, ...] | None = None
        self._busy = False

    @property
    def busy(self) -> bool:
        return self._busy or not self.speaker.wait(0)

    # ------------------------------------------------------------------ config

    def _config_stamp(self) -> int | None:
        try:
            return self.workspace.config_path.stat().st_mtime_ns
        except OSError:
            return None

    def sync(self) -> None:
        """Reload config.json when the settings page has written a newer one."""
        if not self.follow_disk:
            return
        stamp = self._config_stamp()
        if stamp is None or stamp == self._stamp:
            return
        try:
            self.config = self.workspace.load_config()
        except ConfigError as error:
            logger.warning("config.json ignored: %s", error)
            return
        self._stamp = stamp

    # ------------------------------------------------------------------ backend

    def backend_name(self, voice: Voice | None = None) -> str:
        """Configured adapter, else the adapter a voice was cloned for."""
        configured = (self.config.backend or "auto").strip()
        if configured and configured != "auto":
            return configured
        if voice is not None and voice.backend:
            return voice.backend
        return "gpt-sovits"

    def _drop_backend(self) -> None:
        backend, self._backend = self._backend, None
        self._backend_key = None
        close = getattr(backend, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                logger.exception("backend close failed")

    def model_options(self, name: str) -> tuple[list[dict], dict, Path]:
        """Schema and current values for one adapter, stored beside its code."""
        path = self.workspace.model_options_path(name)
        try:
            fields = schema(name, self.workspace.root)
        except BackendError as error:
            raise EngineError(str(error)) from error
        return fields, model_options.load(path, fields), path

    def backend(self, voice: Voice | None = None):
        config = self.config
        name = self.backend_name(voice)
        root = self.workspace.backend_root(config, name)
        options_path = self.workspace.model_options_path(name)
        try:
            stamp = options_path.stat().st_mtime_ns
        except OSError:
            stamp = None
        key = (name, str(root), config.device, config.backend_python, stamp, config.version)
        if self._backend is not None and self._backend_key == key:
            return self._backend
        try:
            _, values, _ = self.model_options(name)
        except EngineError:
            # create() reports which adapters are installed for an unknown name.
            values = {}
        self._drop_backend()
        try:
            self._backend = create(
                name,
                engine_root=self.workspace.root,
                model_root=root,
                device=config.device,
                options=values,
                python=config.backend_python or None,
            )
        except (BackendError, OSError) as error:
            raise EngineError(str(error)) from error
        self._backend_key = key
        return self._backend

    def voice(self, voice_id: str | None = None) -> Voice:
        """Selected voice, else the master voice, else the first installed one.

        Voices are discovered from `<engine>/voices/*/voice.json`; a missing
        selection is never fatal, which keeps the engine usable after a voice
        folder is renamed or removed.
        """
        requested = (voice_id or "").strip() or (self.config.voice or "").strip()
        try:
            voice = self.workspace.resolve(requested or None)
        except WorkspaceError as error:
            raise EngineError(str(error)) from error
        if requested and voice.id != requested:
            logger.info("voice %r is not installed; using %r", requested, voice.id)
        return voice

    # ------------------------------------------------------------------- status

    def status(self) -> dict[str, Any]:
        self.sync()
        config = self.config
        voices, errors = self.workspace.voices()
        backend = None
        missing: list[str] = []

        voice_info: dict[str, Any] | None = None
        voice_error: str | None = None
        selected: Voice | None = None
        try:
            selected = self.voice()
            voice_info = selected.to_dict()
            samples = {lang: sample.exists for lang, sample in selected.samples.items()}
            voice_info["samples_ready"] = samples
            if not voice_info["ready"]:
                voice_error = f"voice {selected.id!r} needs reference audio and a transcript"
        except EngineError as error:
            voice_error = str(error)

        name = self.backend_name(selected)
        if name == "gpt-sovits" and selected and config.model == "auto" and selected.weights:
            voice_info["weights_fallback"] = selected.weights_for(config.version, "auto") is None
        try:
            backend = self.backend(selected)
            check_version = getattr(backend, "check_version", None)
            missing = list(check_version(config.version) if callable(check_version) else backend.check())
            check_voice = getattr(backend, "check_voice", None)
            if selected is not None and callable(check_voice):
                try:
                    missing.extend(check_voice(selected, config))
                except Exception as error:
                    missing.append(f"{type(error).__name__}: {error}")
        except (EngineError, WorkspaceError) as error:
            missing = [str(error)]

        model_options_info: dict[str, Any] | None = None
        try:
            fields, values, options_path = self.model_options(name)
            model_options_info = {
                "backend": name,
                "path": str(options_path),
                "schema": fields,
                "values": values,
            }
        except (EngineError, WorkspaceError) as error:
            model_options_info = {"backend": name, "error": str(error), "schema": [], "values": {}}

        return {
            "ok": True,
            "protocol": PROTOCOL,
            "version": __version__,
            "pid": os.getpid(),
            "root": str(self.workspace.root),
            "config": config.to_dict(),
            "backend": {
                "name": name,
                "root": str(self.workspace.backend_root(config, name)),
                "device": config.device,
                "loaded": bool(getattr(backend, "loaded", False)),
                "missing": missing,
            },
            "model_options": model_options_info,
            "voice": voice_info,
            "voice_error": voice_error,
            "voice_auto": not (config.voice or "").strip(),
            "voice_master": self.workspace.master_dir() is not None,
            "adapters": catalog(self.workspace.root),
            "voices": [item.to_dict() for item in voices],
            "voice_errors": errors,
            "subtitle_port": self.feed.bound_port,
            "playback_error": self.speaker.last_error,
            "busy": self.busy,
        }

    def warm(self) -> dict[str, Any]:
        report = self.status()
        if report["voice_error"]:
            raise EngineError(report["voice_error"])
        if report["backend"]["missing"]:
            raise EngineError("; ".join(report["backend"]["missing"]))
        try:
            warm_voice = getattr(self._backend, "warm_voice", None)
            if callable(warm_voice):
                warm_voice(self.voice(), self.config)
            else:
                self._backend.warm()
        except (BackendError, EngineError) as error:
            raise EngineError(str(error)) from error
        report["backend"]["loaded"] = bool(getattr(self._backend, "loaded", False))
        return report

    def save_model_options(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist one adapter's options beside its code, then refresh status."""
        requested = str(payload.get("backend") or "").strip()
        voice = self.voice()
        name = requested if requested and requested != "auto" else self.backend_name(voice)
        try:
            fields = schema(name, self.workspace.root)
        except BackendError as error:
            raise EngineError(str(error)) from error
        values = payload.get("values")
        if not isinstance(values, dict):
            raise EngineError("model values must be a JSON object")
        path = self.workspace.model_options_path(name)
        cleaned = model_options.save(path, fields, values)
        self._drop_backend()
        logger.info("saved %s model options to %s: %s", name, path, cleaned)
        return self.status()

    # --------------------------------------------------------------------- speak

    def speak(self, request: dict[str, Any]) -> dict[str, Any]:
        self.sync()
        text = request.get("text")
        if not isinstance(text, str):
            raise EngineError("`text` must be a string")
        text = text.strip()
        if not text:
            raise EngineError("nothing to say: `text` is empty")
        display = request.get("display", "")
        if not isinstance(display, str):
            raise EngineError("`display` must be a string")
        display = display.strip()
        # Older clients echo text in display. Only a distinct caption overrides it.
        if display == text:
            display = ""
        lang = speech.text_lang(str(request.get("lang") or "auto"))

        voice = self.voice(str(request.get("voice") or "") or None)
        config = self.config
        play = bool(request.get("play", config.play))
        gain = config.volume
        if "volume" in request:
            gain = max(0.0, min(1.0, float(request["volume"])))
        out = self._output_path(request.get("out"))

        backend = self.backend(voice)
        parts = speech.language_parts(
            text, config.part_min, config.part_max, lang=lang,
            native_mixed=getattr(backend, "native_mixed", False),
        )
        if not parts:
            raise EngineError("nothing speakable after normalisation")

        # Validate references before playback and reuse them for the whole line.
        cache: dict[str, Sample] = {}
        plan: list[tuple[str, str, Sample]] = []
        for part, part_lang in parts:
            language = part_lang
            if language == "auto":
                # Anchor the sentence to its first Chinese or Japanese run.
                language = next(lang for lang, _ in speech.language_runs(part) if lang != "en")
            if language not in cache:
                candidate = voice.sample(language)
                if not candidate.exists:
                    raise EngineError(f"reference audio missing: {candidate.audio}")
                if not candidate.text.strip():
                    raise EngineError(f"reference transcript missing for voice {voice.id!r}")
                cache[language] = candidate
            plan.append((part, part_lang, cache[language]))

        engine_name = str(getattr(backend, "name", self.backend_name(voice)))
        self._busy = True
        pieces: list = []
        rate = 0
        opened = False
        try:
            for index, (part, part_lang, sample) in enumerate(plan):
                prompt_lang = sample.lang if sample.lang in ("zh", "ja", "en") else "zh"
                try:
                    samples, part_rate = backend.render(
                        text=speech.close_sentence(part, part_lang),
                        text_lang=part_lang,
                        reference=sample,
                        prompt_lang=prompt_lang,
                        voice=voice,
                        config=config,
                    )
                    if part_rate <= 0 or (rate and rate != part_rate):
                        raise EngineError("invalid or inconsistent sample rate")
                    if not np.isfinite(samples).all() or not audio.peak(samples):
                        raise EngineError("empty, silent or non-finite audio")
                except (BackendError, EngineError, audio.AudioError) as error:
                    raise EngineError(f"{engine_name} part {index + 1}/{len(parts)} ({part_lang}): {error}") from error
                rate = part_rate
                pieces.append(samples)
                if play:
                    if not opened:
                        self.speaker.begin()
                        opened = True
                    self.speaker.enqueue(
                        audio.wav_image(samples * gain if gain != 1 else samples, rate),
                        display or part,
                    )
            merged = pieces[0] if len(pieces) == 1 else np.concatenate(pieces)
            path = audio.save_wav(out, merged, rate)
            return {
                "ok": True,
                "path": str(path),
                "dur": round(audio.duration(merged, rate), 3),
                "engine": engine_name,
                "lang": lang,
                "voice": voice.id,
                "parts": len(parts),
                "play": play,
            }
        finally:
            # Seal even an incomplete line. Cancelling here discards valid pieces
            # still in the queue, including the end of the preceding line.
            if opened:
                self.speaker.finish()
            self._busy = False

    def _output_path(self, value: Any) -> Path:
        if isinstance(value, str) and value.strip():
            candidate = Path(value).expanduser()
            if not candidate.is_absolute():
                candidate = self.workspace.root / candidate
        else:
            candidate = self.workspace.out / "say.wav"
        if candidate.suffix.lower() != ".wav":
            candidate = candidate.with_suffix(".wav")
        return candidate

    # ------------------------------------------------------------------ lifecycle

    def _on_state(self, state: str, text: str) -> None:
        self.feed.publish(state, text)

    def start(self) -> None:
        self.feed.start()

    def wait_playback(self, timeout: float | None = None) -> bool:
        """Block until queued audio has been played (used by the CLI)."""
        return self.speaker.wait(timeout)

    def close(self) -> None:
        try:
            self.speaker.close()
        finally:
            self._drop_backend()
            self.feed.stop()
            self.state.publish("idle", "")

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        """Dispatch one decoded protocol request."""
        method = str(request.get("method") or "").strip()
        payload = request.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        try:
            if method == "ping":
                result = {"ok": True, "pid": os.getpid(), "root": str(self.workspace.root)}
            elif method == "status":
                result = self.status()
            elif method == "warm":
                result = self.warm()
                result["warmed"] = True
            elif method == "model.save":
                result = self.save_model_options(payload)
            elif method == "speak":
                result = self.speak(payload)
                result["spoken"] = True
            elif method == "shutdown":
                result = {"ok": True, "bye": True}
            else:
                raise EngineError(f"unknown method {method!r}")
        except (EngineError, BackendError, WorkspaceError, ConfigError) as error:
            result = {"ok": False, "error": str(error)}
        except Exception as error:  # never leak a traceback to the plugin
            logger.exception("request %s failed", method)
            result = {"ok": False, "error": f"{type(error).__name__}: {error}"}

        # Every reply carries the wire contract, so an older daemon on the same
        # port is detected instead of being mistaken for this engine.
        result.setdefault("protocol", PROTOCOL)
        result.setdefault("version", __version__)
        return result
