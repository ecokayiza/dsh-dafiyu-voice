"""Shared fixtures: a disposable engine tree and a voice with a dummy reference."""

from __future__ import annotations

import shutil
import sys
import uuid
from pathlib import Path

import pytest

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))
ADAPTERS = ENGINE_ROOT / "models" / "adapters"
if str(ADAPTERS) not in sys.path:
    sys.path.append(str(ADAPTERS))

from src.workspace import Workspace, import_voice  # noqa: E402


@pytest.fixture()
def tmp_path() -> Path:
    """A normal directory, not `tempfile.mkdtemp`: its 0700 ACL is unreadable
    inside the Windows sandbox."""
    path = Path(__file__).resolve().parent / ".work" / uuid.uuid4().hex
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture()
def workspace(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "engine").ensure()


@pytest.fixture()
def voice(workspace: Workspace, tmp_path: Path):
    source = tmp_path / "reference.wav"
    source.write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt ")
    return import_voice(
        workspace,
        "tester",
        "Tester",
        {"zh": (source, "你好，世界。")},
    )

