"""Model-scoped options are data, independent of the global Config."""

from __future__ import annotations

from pathlib import Path

import pytest

from src import model_options
from src.backends import catalog, schema
from src.workspace import Workspace, WorkspaceError

ENGINE = Path(__file__).resolve().parents[1]

SCHEMA = [
    {"key": "steps", "type": "int", "default": 16, "min": 4, "max": 64},
    {"key": "cfg", "type": "float", "default": 2.0, "min": 0.0, "max": 5.0},
    {"key": "mode", "type": "choice", "default": "a", "choices": ["a", "b"]},
    {"key": "enabled", "type": "bool", "default": True},
]


def test_clean_coerces_clamps_and_choices():
    values = model_options.clean(
        SCHEMA,
        {"steps": "200", "cfg": "-1", "mode": "b", "enabled": "false", "unknown": 1},
    )
    assert values == {"steps": 64, "cfg": 0.0, "mode": "b", "enabled": False}
    assert "unknown" not in values


def test_missing_file_returns_adapter_defaults(tmp_path):
    path = tmp_path / "gpt-sovits.json"
    assert model_options.load(path, SCHEMA) == {
        "steps": 16,
        "cfg": 2.0,
        "mode": "a",
        "enabled": True,
    }


def test_save_is_atomic_and_returns_cleaned_values(tmp_path):
    path = tmp_path / "gpt-sovits.json"
    cleaned = model_options.save(path, SCHEMA, {"steps": 20, "mode": "nope"})
    assert cleaned["steps"] == 20
    assert cleaned["mode"] == "a"
    assert model_options.load(path, SCHEMA) == cleaned


def test_broken_file_does_not_break_the_page(tmp_path):
    path = tmp_path / "gpt-sovits.json"
    path.write_text("{not json", encoding="utf-8")
    assert model_options.load(path, SCHEMA)["steps"] == 16


def test_adapter_catalog_exposes_its_schema():
    items = {item["name"]: item for item in catalog(ENGINE)}
    assert items["gpt-sovits"]["options"]
    assert items["f5-tts"]["options"]
    keys = {field["key"] for field in schema("gpt-sovits", ENGINE)}
    assert {"steps", "temperature", "top_p", "top_k", "seed"} <= keys


def test_option_file_lives_beside_the_adapter(workspace: Workspace):
    path = workspace.model_options_path("gpt-sovits")
    assert path == workspace.root / "models" / "adapters" / "gpt-sovits.json"
    with pytest.raises(WorkspaceError):
        workspace.model_options_path("../escape")
