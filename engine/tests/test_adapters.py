"""The public source tree only knows the adapter protocol."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.backends import BackendError, catalog, create

ENGINE = Path(__file__).resolve().parents[1]


def test_catalog_lists_the_installed_adapters():
    items = {item["name"]: item for item in catalog(ENGINE)}
    assert "gpt-sovits" in items
    assert "f5-tts" in items
    assert items["gpt-sovits"]["title"] == "GPT-SoVITS v2"
    assert items["gpt-sovits"]["error"] is None


def test_unknown_adapter_names_the_installed_ones():
    with pytest.raises(BackendError, match="installed adapters"):
        create("does-not-exist", engine_root=ENGINE, model_root=ENGINE / "models")


def test_adapter_construction_does_not_import_heavy_model_code(tmp_path):
    adapter = create(
        "gpt-sovits",
        engine_root=ENGINE,
        model_root=tmp_path,
        device="cpu",
    )
    assert adapter.name == "gpt-sovits"
    assert adapter.loaded is False


def test_f5_warm_uses_the_selected_device_and_model(tmp_path, monkeypatch):
    adapter = create("f5-tts", engine_root=ENGINE, model_root=tmp_path,
                     device="cpu", options={"model": "configured"})
    requests = []
    monkeypatch.setattr(adapter, "_request", requests.append)
    adapter.warm()
    assert requests == [{"op": "warm", "device": "cpu", "model": "configured"}]
