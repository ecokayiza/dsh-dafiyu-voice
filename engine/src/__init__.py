"""dafiyu-engine — the local voice project behind the DSH plugin.

The package is deliberately split along the same seam as the product:

* the **plugin** (JavaScript) owns the Harness surface: the speak tool, the
  sidebar page, the system prompt and the lifetime of this daemon;
* this **engine** owns everything that needs Python: the voice catalog, backend
  models, prepared weights, the speaker, subtitles and training.

The plugin talks to this package over one JSON-line protocol. It never reads a
voice manifest or a checkpoint itself; it may name a voice by id, and the
engine resolves it — falling back to `voices/master`, then to any installed
voice, so no voice has to be registered anywhere.
"""

from __future__ import annotations

__version__ = "0.7.6"

#: Bumped whenever a request/response shape changes.
PROTOCOL = 2

#: Fallback when neither the config nor the voice names an adapter.
DEFAULT_BACKEND = "gpt-sovits"

__all__ = ["__version__", "PROTOCOL", "DEFAULT_BACKEND"]
