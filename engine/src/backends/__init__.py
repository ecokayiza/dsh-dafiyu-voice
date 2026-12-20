"""Model-agnostic backend seam.

`src` owns the protocol, configuration and audio plumbing. Model code lives in
`models/adapters/<name>.py`, outside the public source tree, and is discovered
at runtime. An adapter is a small module with:

* ``NAME``, ``TITLE`` and ``DESCRIPTION`` constants;
* ``BACKEND``: a class constructed with ``model_root``, ``device``,
  ``engine_root``, ``options`` and ``python`` keyword arguments;
* ``check()``, ``warm()``, ``render(...)`` and optional ``close()`` /
  ``check_voice(voice, config)`` / ``warm_voice(voice, config)`` / ``train(...)`` methods.
* Set ``native_mixed = True`` to accept mixed sentences with ``text_lang="auto"``.
  Other adapters receive one explicit language per part.

Adding a model therefore never edits ``src``.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Mapping, Protocol, runtime_checkable

from .. import model_options


class BackendError(RuntimeError):
    """The adapter cannot load or cannot produce usable audio."""


@runtime_checkable
class Backend(Protocol):
    name: str
    title: str

    def check(self) -> list[str]: ...

    def warm(self) -> None: ...

    def render(self, **request: Any) -> tuple[Any, int]: ...


def adapters_dir(engine_root: str | Path) -> Path:
    return Path(engine_root).expanduser().resolve() / "models" / "adapters"


def _module(engine_root: Path, path: Path):
    name = f"dafiyu_adapter_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise BackendError(f"cannot load adapter {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def _scan(engine_root: Path):
    directory = adapters_dir(engine_root)
    if not directory.is_dir():
        return
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            module = _module(engine_root, path)
        except Exception as error:  # a broken adapter must not hide the others
            yield path.stem, None, f"{type(error).__name__}: {error}"
            continue
        yield str(getattr(module, "NAME", path.stem)), module, None


def catalog(engine_root: str | Path) -> list[dict[str, Any]]:
    """Every adapter file, including broken ones, for the sidebar and doctor."""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name, module, error in _scan(Path(engine_root)):
        if name in seen:
            continue
        seen.add(name)
        items.append(
            {
                "name": name,
                "title": str(getattr(module, "TITLE", name)) if module else name,
                "description": str(getattr(module, "DESCRIPTION", "")) if module else "",
                "options": model_options.normalize(getattr(module, "OPTIONS", []))
                if module
                else [],
                "error": error,
            }
        )
    return items


def schema(name: str, engine_root: str | Path) -> list[dict[str, Any]]:
    """The option fields declared by one adapter, in display order."""
    for adapter_name, module, error in _scan(Path(engine_root)):
        if adapter_name != name:
            continue
        if error is not None or module is None:
            raise BackendError(f"adapter {name!r} is broken: {error}")
        return model_options.normalize(getattr(module, "OPTIONS", []))
    raise BackendError(f"unknown backend {name!r}")


def create(
    name: str,
    *,
    engine_root: str | Path,
    model_root: str | Path,
    device: str = "cpu",
    options: Mapping[str, Any] | None = None,
    python: str | None = None,
):
    """Instantiate the adapter named in the voice or configuration."""
    known: list[str] = []
    for adapter_name, module, error in _scan(Path(engine_root)):
        known.append(adapter_name)
        if adapter_name != name:
            continue
        if error is not None or module is None:
            raise BackendError(f"adapter {name!r} is broken: {error}")
        factory = getattr(module, "BACKEND", None)
        if factory is None:
            raise BackendError(f"adapter {name!r} does not expose BACKEND")
        try:
            return factory(
                engine_root=Path(engine_root).expanduser().resolve(),
                model_root=Path(model_root).expanduser().resolve(),
                device=device,
                options=dict(options or {}),
                python=python,
            )
        except BackendError:
            raise
        except Exception as error:
            raise BackendError(f"cannot create backend {name!r}: {error}") from error
    names = ", ".join(sorted(set(known))) or "none"
    raise BackendError(f"unknown backend {name!r} (installed adapters: {names})")


__all__ = ["Backend", "BackendError", "adapters_dir", "catalog", "create", "schema"]
