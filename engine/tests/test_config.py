from __future__ import annotations

import json

import pytest

from src.config import Config, ConfigError, load, save


def test_defaults_are_the_documented_values():
    config = Config()
    assert config.voice == ""
    assert config.backend == "auto"
    assert config.model == "auto"
    assert config.device == "cpu"
    assert config.port == 8792
    assert config.subtitle_port == 8793
    assert config.part_min == 12
    assert config.part_max == 26


def test_normalize_clamps_and_repairs_order():
    config = Config(
        port=99999,
        volume=2.0,
        speed=0.1,
        part_min=50,
        part_max=10,
        model="MAGIC",
        device="TPU",
    )
    assert config.port == 65535
    assert config.volume == 1.0
    assert config.speed == 0.5
    assert config.part_min == 10
    assert config.part_max == 10
    assert config.model == "auto"
    assert config.device == "cpu"


def test_from_mapping_accepts_old_camel_case_aliases():
    config = Config.from_mapping(
        {"subtitlePort": 9000, "partMin": 20, "unknown": 1, "steps": 99},
        base=Config(port=9001),
    )
    assert config.subtitle_port == 9000
    assert config.part_min == 20
    assert config.port == 9001
    assert not hasattr(config, "steps")


def test_request_overrides_do_not_mutate_the_base():
    base = Config(volume=0.5)
    request = base.for_request({"volume": 0.2, "speed": 1.4})
    assert request.volume == 0.2
    assert request.speed == 1.4
    assert base.volume == 0.5


def test_missing_file_means_defaults(tmp_path):
    assert load(tmp_path / "nope.json").port == 8792


def test_bad_json_is_an_explicit_error(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError):
        load(path)


def test_save_round_trips_atomically(tmp_path):
    path = tmp_path / "nested" / "config.json"
    original = Config(voice="tester", volume=0.25)
    save(path, original)
    again = load(path)
    assert again.voice == "tester"
    assert again.volume == 0.25
    assert list(path.parent.glob("*.tmp")) == []
    assert json.loads(path.read_text(encoding="utf-8"))["voice"] == "tester"

