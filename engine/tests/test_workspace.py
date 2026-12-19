from __future__ import annotations

import json
import zipfile

import pytest

from src.workspace import WorkspaceError, Voice, export_voice, import_voice


def test_import_copies_the_reference_and_writes_a_manifest(workspace, voice, tmp_path):
    assert voice.id == "tester"
    assert voice.name == "Tester"
    assert voice.languages == ["zh"]
    assert voice.sample("zh").exists
    assert voice.sample("ja").audio == voice.sample("zh").audio
    manifest = json.loads((voice.root / "voice.json").read_text(encoding="utf-8"))
    assert manifest["samples"]["zh"]["audio"].startswith("refs/")
    assert (voice.root / manifest["samples"]["zh"]["audio"]).is_file()


def test_import_copies_finetuned_weights_into_the_voice(workspace, tmp_path):
    source = tmp_path / "ref.wav"
    gpt = tmp_path / "gpt.ckpt"
    sovits = tmp_path / "sovits.pth"
    source.write_bytes(b"RIFF")
    gpt.write_bytes(b"gpt")
    sovits.write_bytes(b"sovits")
    voice = import_voice(
        workspace,
        "tester",
        "Tester",
        {"zh": (source, "hi")},
        weights={"v2": (gpt, sovits)},
    )
    assert (voice.root / "weights" / "v2" / "gpt.ckpt").read_bytes() == b"gpt"
    assert voice.weights_for("v2", "finetuned") == (
        voice.root / "weights" / "v2" / "gpt.ckpt",
        voice.root / "weights" / "v2" / "sovits.pth",
    )


def test_voice_payload_reports_ready_for_an_existing_reference(voice):
    assert voice.to_dict()["ready"] is True
    voice.sample("zh").audio.unlink()
    assert Voice.load(voice.root).to_dict()["ready"] is False


def test_import_rejects_a_second_voice_unless_forced(workspace, tmp_path):
    source = tmp_path / "ref.wav"
    source.write_bytes(b"RIFF")
    import_voice(workspace, "tester", "Tester", {"zh": (source, "hi")})
    with pytest.raises(WorkspaceError, match="already exists"):
        import_voice(workspace, "tester", "Again", {"zh": (source, "hi")})
    replaced = import_voice(
        workspace, "tester", "Again", {"zh": (source, "hello")}, force=True
    )
    assert replaced.name == "Again"


def test_finetuned_weights_must_be_complete(voice):
    assert voice.weights_for("v2", "auto") is None
    assert voice.weights_for("v2", "pretrained") is None
    with pytest.raises(WorkspaceError, match="no complete v2 fine-tune"):
        voice.weights_for("v2", "finetuned")


def test_finetuned_weights_resolve_relative_to_the_voice(voice):
    weights = voice.root / "weights" / "v2"
    weights.mkdir(parents=True)
    (weights / "gpt.ckpt").write_bytes(b"gpt")
    (weights / "sovits.pth").write_bytes(b"sovits")
    manifest = json.loads((voice.root / "voice.json").read_text(encoding="utf-8"))
    manifest["weights"] = {"v2": {"gpt": "weights/v2/gpt.ckpt", "sovits": "weights/v2/sovits.pth"}}
    (voice.root / "voice.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    loaded = Voice.load(voice.root)
    pair = loaded.weights_for("v2", "finetuned")
    assert pair == (weights / "gpt.ckpt", weights / "sovits.pth")


def test_catalog_reports_broken_manifests_without_hiding_good_ones(workspace, voice):
    broken = workspace.voices_dir / "broken"
    broken.mkdir()
    (broken / "voice.json").write_text("{", encoding="utf-8")
    voices, errors = workspace.voices()
    assert [item.id for item in voices] == ["tester"]
    assert len(errors) == 1
    assert "broken" in errors[0]


def test_export_is_a_portable_voice_archive(workspace, voice, tmp_path):
    target = export_voice(workspace, voice.id, tmp_path / "release.zip")
    assert target.is_file()
    with zipfile.ZipFile(target) as archive:
        names = set(archive.namelist())
    assert "tester/voice.json" in names
    assert any(name.startswith("tester/refs/") for name in names)


def test_voice_ids_are_validated(workspace):
    with pytest.raises(WorkspaceError, match="voice id"):
        workspace.resolve("../escape")
    with pytest.raises(WorkspaceError, match="voice id"):
        workspace.voice("../escape")
    with pytest.raises(WorkspaceError, match="not found"):
        workspace.voice("missing")


def test_import_checks_every_input_before_copying(workspace, voice, tmp_path):
    replacement = tmp_path / "new.wav"
    replacement.write_bytes(b"new")
    original = voice.sample("zh").audio.read_bytes()
    with pytest.raises(WorkspaceError, match="not found"):
        import_voice(workspace, voice.id, "Tester", {
            "zh": (replacement, "new"), "ja": (tmp_path / "missing.wav", "missing"),
        }, force=True)
    assert voice.sample("zh").audio.read_bytes() == original
    with pytest.raises(WorkspaceError, match="language"):
        import_voice(workspace, "other", "", {"../other": (replacement, "hello")})
    assert not (workspace.voices_dir / "other").exists()


def test_export_rejects_an_archive_inside_the_voice(workspace, voice):
    with pytest.raises(WorkspaceError, match="outside"):
        export_voice(workspace, voice.id, voice.root / "release.zip")


def test_bad_encoding_does_not_hide_other_voices(workspace, voice):
    broken = workspace.voices_dir / "broken"
    broken.mkdir()
    (broken / "voice.json").write_bytes(b"\xff")
    voices, errors = workspace.voices()
    assert [item.id for item in voices] == [voice.id]
    assert len(errors) == 1

