"""Per-model options: schema, defaults, persistence and validation.

Model quality is not driven by one global settings object. Each adapter owns the
knobs its model actually understands (steps, CFG, NFE, temperature, ...), declares
them as ``OPTIONS`` next to its code, and stores the selected values beside it in
``models/adapters/<name>.json``. The engine therefore never needs a branch for a
particular TTS implementation, and a new model can add or remove knobs without
editing ``src``.

This module deliberately knows nothing about torch, a model tree or audio. It is
pure data management so it can be tested and documented in isolation.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Iterable, Mapping


class ModelOptionsError(ValueError):
    """A model option schema or value file is malformed."""


def _number(value: Any, fallback: float, low: float | None, high: float | None) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(number):
        return fallback
    if low is not None:
        number = max(low, number)
    if high is not None:
        number = min(high, number)
    return number


def _flag(value: Any, fallback: bool) -> bool:
    """Accept the shapes JSON and an HTML form actually produce."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off", ""}:
            return False
    return fallback


def normalize(schema: Iterable[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Validate and canonicalise an adapter's declared option list.

    A schema entry is a small dictionary:

    ``{"key": "steps", "label": "采样步数", "type": "int", "default": 16,
       "min": 4, "max": 64, "help": "..."}``

    ``type`` may be ``int``, ``float``, ``bool`` or ``choice``. Bad entries are
    ignored rather than making the whole model unusable.
    """
    fields: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in schema or []:
        if not isinstance(raw, Mapping):
            continue
        key = str(raw.get("key") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        kind = str(raw.get("type") or "float").lower()
        if kind not in {"int", "float", "bool", "choice"}:
            kind = "float"
        field: dict[str, Any] = {
            "key": key,
            "label": str(raw.get("label") or key),
            "type": kind,
            "help": str(raw.get("help") or ""),
        }
        if kind == "bool":
            field["default"] = _flag(raw.get("default"), False)
        elif kind == "choice":
            choices = [str(item) for item in raw.get("choices") or [] if str(item)]
            field["choices"] = choices
            default = str(raw.get("default") or (choices[0] if choices else ""))
            field["default"] = default if default in choices else (choices[0] if choices else "")
        else:
            default = _number(raw.get("default"), 0, None, None)
            low = _number(raw.get("min"), default, None, None) if raw.get("min") is not None else None
            high = _number(raw.get("max"), default, None, None) if raw.get("max") is not None else None
            field["default"] = int(round(default)) if kind == "int" else default
            if low is not None:
                field["min"] = int(round(low)) if kind == "int" else low
            if high is not None:
                field["max"] = int(round(high)) if kind == "int" else high
            if raw.get("step") is not None:
                step = _number(raw.get("step"), 1, 0.0001, None)
                field["step"] = int(round(step)) if kind == "int" else step
        fields.append(field)
    return fields


def defaults(schema: Iterable[Mapping[str, Any]] | None) -> dict[str, Any]:
    """Default values for a schema, in declaration order."""
    return {field["key"]: field["default"] for field in normalize(schema)}


def clean(schema: Iterable[Mapping[str, Any]] | None, values: Mapping[str, Any] | None) -> dict[str, Any]:
    """Merge stored values onto defaults and coerce every value to its type."""
    result = defaults(schema)
    if not isinstance(values, Mapping):
        return result
    for field in normalize(schema):
        key = field["key"]
        if key not in values:
            continue
        value = values[key]
        kind = field["type"]
        if kind == "bool":
            result[key] = _flag(value, field["default"])
        elif kind == "choice":
            text = str(value)
            result[key] = text if text in field["choices"] else field["default"]
        elif kind == "int":
            number = _number(value, float(field["default"]), field.get("min"), field.get("max"))
            result[key] = int(round(number))
        else:
            result[key] = _number(value, float(field["default"]), field.get("min"), field.get("max"))
    return result


def load(path: str | os.PathLike[str], schema: Iterable[Mapping[str, Any]] | None) -> dict[str, Any]:
    """Read one model's values; missing or broken files mean "use defaults"."""
    target = Path(path)
    if not target.is_file():
        return defaults(schema)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return defaults(schema)
    return clean(schema, data if isinstance(data, Mapping) else None)


def save(
    path: str | os.PathLike[str],
    schema: Iterable[Mapping[str, Any]] | None,
    values: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Validate, then write values atomically; returns the effective values."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    cleaned = clean(schema, values)
    temporary = target.with_suffix(target.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, target)
    return cleaned
