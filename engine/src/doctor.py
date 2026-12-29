"""Diagnostics for the local install.

`dafiyu doctor` answers one question before the user opens an issue: which part
is broken — the Python environment, an adapter, the engine root, or the selected
voice? It never hard-codes a model name.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

from . import PROTOCOL, __version__
from .backends import BackendError, catalog, create
from .config import ConfigError
from .workspace import Workspace, WorkspaceError


def check(engine_root: str | Path | None = None) -> dict:
    workspace = Workspace(engine_root or _default_engine()).ensure()
    checks: list[dict] = []

    checks.append(_item("python", sys.version.split()[0], sys.version_info >= (3, 10)))
    for module in ("numpy", "soundfile"):
        checks.append(
            _item(
                f"python:{module}",
                _module_version(module),
                importlib.util.find_spec(module) is not None,
            )
        )

    try:
        config = workspace.load_config()
    except ConfigError as error:
        checks.append(_item("config.json", str(error), False))
        config = None
    if config is not None:
        checks.append(_item("config.json", str(workspace.config_path), True))

    checks.append(_item("engine", str(workspace.root), workspace.root.is_dir()))

    adapters = catalog(workspace.root)
    good = [item for item in adapters if not item["error"]]
    checks.append(
        _item(
            "adapters",
            ", ".join(item["name"] for item in good) or "none installed",
            bool(good),
        )
    )
    for item in adapters:
        if item["error"]:
            checks.append(_item("adapter", f"{item['name']}: {item['error']}", False))

    voices, errors = workspace.voices()
    checks.append(
        _item(
            "voices",
            f"{len(voices)} installed" + (f", {len(errors)} broken" if errors else ""),
            not errors,
        )
    )
    for line in errors:
        checks.append(_item("voice", line, False))

    voice = None
    if config is not None:
        try:
            voice = workspace.voice(config.voice) if config.voice else workspace.resolve(None)
            ready = voice.ready
            prefix = "" if config.voice else "auto -> "
            checks.append(
                _item(
                    "selected voice",
                    f"{prefix}{voice.id} ({voice.name}), languages {','.join(voice.languages) or 'none'}",
                    ready,
                )
            )
            if not ready:
                checks.append(_item("selected voice", "reference audio or transcript missing", False))
        except WorkspaceError as error:
            checks.append(_item("selected voice", str(error), False))

    if config is not None:
        name = config.backend
        if name == "auto" and voice is not None:
            name = voice.backend or "gpt-sovits"
        root = workspace.backend_root(config, name)
        try:
            backend = create(
                name,
                engine_root=workspace.root,
                model_root=root,
                device=config.device,
                python=config.backend_python or None,
            )
            check_version = getattr(backend, "check_version", None)
            missing = list(check_version(config.version) if callable(check_version) else backend.check())
            if voice is not None:
                check_voice = getattr(backend, "check_voice", None)
                if callable(check_voice):
                    missing.extend(check_voice(voice, config))
            checks.append(_item("backend", f"{name} at {root}", not missing))
            for line in missing:
                checks.append(_item("backend", line, False))
        except (BackendError, OSError) as error:
            checks.append(_item("backend", f"{name}: {error}", False))

    ok = all(item["ok"] for item in checks)
    return {
        "ok": ok,
        "version": __version__,
        "protocol": PROTOCOL,
        "checks": checks,
        "hints": [
            "The engine is pure Python: run it from the project's engine/ directory (or point the plugin at it).",
            "Adapters live in engine/models/adapters; each model keeps its own tree under engine/models/<name>.",
            "Import a voice first: `dafiyu import-voice <id> --sample zh ref.wav \"transcript\"`.",
        ],
    }


def _default_engine() -> Path:
    value = os.environ.get("DAFIYU_ENGINE")
    return Path(value).expanduser() if value else Path(__file__).resolve().parents[1]


def _module_version(name: str) -> str:
    try:
        module = __import__(name)
    except Exception:
        return "missing"
    return str(getattr(module, "__version__", "installed"))


def _item(name: str, detail: str, ok: bool) -> dict:
    return {"name": name, "detail": detail, "ok": bool(ok)}
