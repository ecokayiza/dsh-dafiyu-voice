"""File handling only. All audio I/O and backend commands are mocked."""

import json

import numpy as np
import pytest

from _gpt_sovits_fit import _checkpoints, _newest_changed
from _gpt_sovits_prepare import prepare
from src import cli
from src.training import dataset
from src.workspace import WorkspaceError


def test_invalid_plan_preserves_existing_files(tmp_path, workspace, monkeypatch):
    wavs = tmp_path / "wavs"
    wavs.mkdir()
    source = wavs / "original.wav"
    source.write_bytes(b"original")
    existing = wavs / "seg_001.wav"
    existing.write_bytes(b"previous")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"source": str(source), "segments": [
        {"start": 0, "end": 1, "text": "one"},
        {"start": 1, "end": 3, "text": "past end"},
    ]}), encoding="utf-8")
    monkeypatch.setattr(dataset.audio, "load_wav", lambda path: (np.ones(32000), 32000))
    monkeypatch.setattr(dataset.audio, "save_wav", lambda *args: pytest.fail("premature write"))
    with pytest.raises(WorkspaceError, match="ends at"):
        dataset.build(workspace, plan, output=tmp_path, force=True)
    assert source.read_bytes() == b"original"
    assert existing.read_bytes() == b"previous"


def test_checkpoint_selection_excludes_other_voices_and_old_files(tmp_path):
    def checkpoints():
        return _checkpoints(tmp_path, "voice.a", r"-e\d+\.ckpt")

    (tmp_path / "voice.a-e50.ckpt").touch()
    before = checkpoints()
    (tmp_path / "voice.a-alt-e9.ckpt").touch()
    (tmp_path / "voicexa-e2.ckpt").touch()
    assert _newest_changed(before, checkpoints()) is None
    updated = tmp_path / "voice.a-e2.ckpt"
    updated.touch()
    assert _newest_changed(before, checkpoints()) == updated


def test_prepare_preserves_first_semantic_row(workspace, monkeypatch):
    tree = workspace.models_dir / "fake"
    scripts = tree / "GPT_SoVITS" / "prepare_datasets"
    scripts.mkdir(parents=True)
    for name in ("1-get-text.py", "2-get-hubert-wav32k.py", "3-get-semantic.py"):
        (scripts / name).touch()
    root = workspace.work / "training" / "tester" / "dataset"
    (root / "wavs").mkdir(parents=True)
    (root / "train.list").touch()
    outputs = tree / "Logs" / "tester"
    outputs.mkdir(parents=True)
    (outputs / "2-name2text-0.txt").write_text("clip", encoding="utf-8")
    (outputs / "6-name2semantic-0.tsv").write_text("clip\t123", encoding="utf-8")
    monkeypatch.setattr("_gpt_sovits_prepare.subprocess.run", lambda *args, **kwargs: None)
    prepared = prepare(workspace, backend_root=tree, experiment="tester")
    assert prepared.semantic.read_text(encoding="utf-8") == "item_name\tsemantic_audio\nclip\t123"


def test_config_only_path_never_builds_a_dataset(workspace, voice, monkeypatch):
    from types import SimpleNamespace

    def fit(*args, **kwargs):
        assert kwargs["dry_run"]
        return SimpleNamespace(s1_config="mock", s2_config="mock")

    monkeypatch.setattr(cli, "create", lambda *a, **kw: SimpleNamespace(fit=fit))
    monkeypatch.setattr(cli, "build_dataset", lambda *a, **kw: pytest.fail("unexpected dataset"))
    args = cli._parser().parse_args([
        "--engine", str(workspace.root), "train", "--voice", voice.id, "--plan", "unused", "--dry-run",
    ])
    assert cli._cmd_train(args) == 0
