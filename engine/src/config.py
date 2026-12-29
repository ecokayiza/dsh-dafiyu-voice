"""Global engine configuration.

`config.json` lives at the engine root and contains only settings that make
sense for every model: which voice/backend to use, where the model tree and
interpreter live, ports, playback and language segmentation.

The knobs a specific model actually understands (sampling steps, CFG, NFE, ...)
are declared by that adapter and stored beside it in
`models/adapters/<backend>.json`; see `src/model_options.py`. This object
deliberately has no model-specific sampling fields.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Mapping


class ConfigError(ValueError):
    """A config file exists but cannot be read as a JSON object."""


#: Keys the old (camelCase) config used, mapped to the current spelling.
ALIASES = {
    "subtitlePort": "subtitle_port",
    "backendRoot": "backend_root",
    "backendPython": "backend_python",
    "partMin": "part_min",
    "partMax": "part_max",
}


def _number(value: Any, fallback: float, low: float, high: float, *, integer: bool = False) -> Any:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if number != number:  # NaN
        return fallback
    number = min(high, max(low, number))
    return int(round(number)) if integer else number


def _text(value: Any, fallback: str) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else fallback


def _flag(value: Any, fallback: bool) -> bool:
    return bool(value) if isinstance(value, bool) else fallback


@dataclass(slots=True)
class Config:
    """Effective settings for one engine process.

    Names are snake_case in JSON and in Python; the plugin maps its camelCase
    settings onto this shape in one place (`plugin/lib/config.js`).
    """

    voice: str = ""
    backend: str = "auto"
    model: str = "auto"
    device: str = "cpu"
    port: int = 8792
    subtitle_port: int = 8793
    play: bool = True
    volume: float = 0.5
    speed: float = 1.0
    part_min: int = 12
    part_max: int = 26
    backend_root: str = ""
    backend_python: str = ""
    version: str = "v5turbo"

    def __post_init__(self) -> None:
        self.normalize()

    def normalize(self) -> None:
        """Clamp and canonicalise every field in place."""
        # Empty means "auto": the engine uses the master voice, then any voice.
        self.voice = self.voice.strip() if isinstance(self.voice, str) else ""
        self.backend = _text(self.backend, "auto").lower()
        self.model = _text(self.model, "auto").lower()
        if self.model not in {"auto", "finetuned", "pretrained"}:
            self.model = "auto"
        self.device = _text(self.device, "cpu").lower()
        if self.device not in {"cpu", "cuda"}:
            self.device = "cpu"
        self.port = _number(self.port, 8792, 1, 65535, integer=True)
        self.subtitle_port = _number(self.subtitle_port, 8793, 0, 65535, integer=True)
        self.play = _flag(self.play, True)
        self.volume = _number(self.volume, 0.5, 0.0, 1.0)
        self.speed = _number(self.speed, 1.0, 0.5, 2.0)
        self.part_min = _number(self.part_min, 12, 4, 60, integer=True)
        self.part_max = _number(self.part_max, 26, 8, 120, integer=True)
        if self.part_min > self.part_max:
            self.part_min = self.part_max
        self.backend_root = self.backend_root.strip() if isinstance(self.backend_root, str) else ""
        self.backend_python = (
            self.backend_python.strip() if isinstance(self.backend_python, str) else ""
        )
        self.version = _text(self.version, "v5turbo").lower()

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None, *, base: "Config | None" = None) -> "Config":
        """Merge a mapping onto `base` (or defaults), accepting legacy aliases."""
        values = asdict(base) if base is not None else {}
        if isinstance(data, Mapping):
            for key, value in data.items():
                name = ALIASES.get(key, key)
                if name in {field.name for field in fields(cls)}:
                    values[name] = value
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def for_request(self, request: Mapping[str, Any]) -> "Config":
        """Apply the per-request overrides the speak endpoint accepts."""
        return Config.from_mapping(request, base=self)


def load(path: str | os.PathLike[str]) -> Config:
    """Read a config file; a missing file means "all defaults"."""
    target = Path(path)
    if not target.exists():
        return Config()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise ConfigError(f"cannot read {target}: {error}") from error
    if not isinstance(data, Mapping):
        raise ConfigError(f"{target} must contain a JSON object")
    return Config.from_mapping(data)


def save(path: str | os.PathLike[str], config: Config) -> Path:
    """Write `config` atomically, creating the parent directory."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=f"{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(config.to_dict(), stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return target
