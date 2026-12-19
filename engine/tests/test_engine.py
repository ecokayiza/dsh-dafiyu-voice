from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import src.engine as engine_module
from src.config import Config
from src.engine import VoiceEngine


class FakeBackend:
    name = "fake"

    def __init__(self):
        self.calls = 0
        self.warmed = False
        self.languages: list[str] = []
        self.texts: list[str] = []

    def check(self):
        return []

    def warm(self):
        self.warmed = True

    def render(self, *, text, text_lang, reference, prompt_lang, voice, config):
        self.calls += 1
        self.languages.append(text_lang)
        self.texts.append(text)
        assert reference.exists
        assert voice.id == "tester"
        rate = 16000
        return np.ones(rate, dtype=np.float32) * 0.1, rate


def test_status_ping_and_unknown_method_carry_the_wire_contract(workspace, voice, monkeypatch):
    monkeypatch.setattr(engine_module, "create", lambda *args, **kwargs: FakeBackend())
    engine = VoiceEngine(workspace.root, Config(voice="tester", play=False))

    ping = engine.handle({"method": "ping", "payload": {}})
    assert ping["ok"] is True
    assert ping["protocol"] == 2
    assert ping["version"]
    assert ping["root"] == str(workspace.root)

    status = engine.handle({"method": "status", "payload": {}})
    assert status["ok"] is True
    assert status["voice"]["id"] == "tester"
    assert status["backend"]["missing"] == []
    assert status["busy"] is False

    bad = engine.handle({"method": "wat", "payload": {}})
    assert bad["ok"] is False
    assert "unknown method" in bad["error"]
    assert bad["protocol"] == 2


def test_speak_renders_parts_and_writes_the_output(workspace, voice, monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(engine_module, "create", lambda *args, **kwargs: backend)

    def fake_save(path, samples, rate):
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"RIFF")
        return target

    monkeypatch.setattr(engine_module.audio, "save_wav", fake_save)
    engine = VoiceEngine(workspace.root, Config(voice="tester", play=False, part_min=4, part_max=8))

    result = engine.handle(
        {
            "method": "speak",
            "payload": {"text": "你好世界。再见世界。", "play": False, "out": "out/test.wav"},
        }
    )
    assert result["ok"] is True
    assert result["engine"] == "fake"
    assert result["voice"] == "tester"
    assert result["parts"] == 2
    assert Path(result["path"]).is_file()
    assert result["dur"] > 0
    assert backend.calls == 2


def test_speak_uses_a_reference_and_g2p_for_each_language_run(workspace, voice, monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(engine_module, "create", lambda *args, **kwargs: backend)

    def fake_save(path, samples, rate):
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"RIFF")
        return target

    monkeypatch.setattr(engine_module.audio, "save_wav", fake_save)
    engine = VoiceEngine(workspace.root, Config(voice="tester", play=False, part_min=4, part_max=60))

    result = engine.handle(
        {
            "method": "speak",
            "payload": {"text": "你好，仕事、頑張ろう！", "play": False, "out": "out/mixed.wav"},
        }
    )
    assert result["ok"] is True
    assert backend.languages == ["zh", "ja"]
    assert backend.texts[0].startswith("你好")
    assert "仕事" in backend.texts[1]


def test_speak_enqueues_the_original_display_text(workspace, voice, monkeypatch):
    class FakeSpeaker:
        def __init__(self):
            self.lines = []

        def begin(self):
            self.lines = []

        def enqueue(self, image, text):
            self.lines.append(text)

        def finish(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(engine_module, "create", lambda *args, **kwargs: FakeBackend())
    monkeypatch.setattr(engine_module.audio, "wav_image", lambda samples, rate: b"")
    monkeypatch.setattr(engine_module.audio, "scale_image", lambda image, gain: image)

    def fake_save(path, samples, rate):
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"RIFF")
        return target

    monkeypatch.setattr(engine_module.audio, "save_wav", fake_save)
    engine = VoiceEngine(workspace.root, Config(voice="tester", play=True, part_min=4, part_max=60))
    speaker = FakeSpeaker()
    engine.speaker = speaker
    result = engine.handle(
        {
            "method": "speak",
            "payload": {
                "text": "Hello！我是大肥鱼，仕事、頑張ろう！",
                "play": True,
                "out": "out/display.wav",
            },
        }
    )
    assert result["ok"] is True
    assert speaker.lines[0].startswith("Hello")
    assert "大肥鱼" in speaker.lines[1]
    assert "仕事" in speaker.lines[2]


def test_speak_rejects_empty_and_missing_reference(workspace, voice, monkeypatch):
    monkeypatch.setattr(engine_module, "create", lambda *args, **kwargs: FakeBackend())
    engine = VoiceEngine(workspace.root, Config(voice="tester", play=False))

    empty = engine.handle({"method": "speak", "payload": {"text": "  "}})
    assert empty["ok"] is False
    assert "nothing to say" in empty["error"]

    voice.sample("zh").audio.unlink()
    missing = engine.handle({"method": "speak", "payload": {"text": "你好"}})
    assert missing["ok"] is False
    assert "reference audio missing" in missing["error"]


def test_model_options_are_saved_beside_the_selected_adapter(workspace, voice, monkeypatch):
    adapters = workspace.models_dir / "adapters"
    adapters.mkdir(parents=True, exist_ok=True)
    (adapters / "gpt-sovits.py").write_text(
        "\n".join(
            [
                "NAME = 'gpt-sovits'",
                "TITLE = 'Fake GPT'",
                "OPTIONS = [",
                "    {'key': 'steps', 'type': 'int', 'default': 16, 'min': 4, 'max': 64},",
                "    {'key': 'temperature', 'type': 'float', 'default': 1.0, 'min': 0.1, 'max': 2.0},",
                "]",
                "class BACKEND:",
                "    pass",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(engine_module, "create", lambda *args, **kwargs: FakeBackend())
    engine = VoiceEngine(workspace.root, Config(voice="tester", play=False))

    saved = engine.handle(
        {
            "method": "model.save",
            "payload": {"backend": "gpt-sovits", "values": {"steps": 24, "temperature": 0.4}},
        }
    )
    assert saved["ok"] is True
    assert saved["model_options"]["values"] == {"steps": 24, "temperature": 0.4}
    on_disk = json.loads((adapters / "gpt-sovits.json").read_text(encoding="utf-8"))
    assert on_disk == {"steps": 24, "temperature": 0.4}


def test_config_changes_on_disk_are_reloaded(workspace, voice, monkeypatch):
    monkeypatch.setattr(engine_module, "create", lambda *args, **kwargs: FakeBackend())
    engine = VoiceEngine(workspace.root, Config(voice="tester", play=False))
    assert engine.config.volume == 0.5

    changed = Config(voice="tester", play=False, volume=0.2)
    workspace.save_config(changed)
    engine.sync()
    assert engine.config.volume == 0.2


def test_missing_transcript_prevents_false_ready_and_warm(workspace, voice, monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(engine_module, "create", lambda *args, **kwargs: backend)
    manifest = voice.root / "voice.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["samples"]["zh"]["text"] = " "
    manifest.write_text(json.dumps(data), encoding="utf-8")
    engine = VoiceEngine(workspace.root)
    try:
        assert not engine.status()["voice"]["ready"]
        reply = engine.handle({"method": "warm"})
        assert not reply["ok"] and "transcript" in reply["error"]
        assert not backend.warmed
    finally:
        engine.close()

