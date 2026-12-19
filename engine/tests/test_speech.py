from __future__ import annotations

import pytest

from src import speech


def test_normalize_drops_markdown_but_keeps_sentence_punctuation():
    assert speech.normalize("**你好**，世界！") == "你好,世界!"
    assert speech.normalize("a  b") == "a b"
    assert speech.normalize("") == ""


def test_short_neighbours_merge_into_one_part():
    assert speech.split_parts("你好。世界", min_chars=12, max_chars=26) == ["你好。世界"]


def test_a_long_sentence_splits_at_a_clause_mark():
    text = "这是一个很长很长的句子，需要在这里切开，然后再继续说完。"
    parts = speech.split_parts(text, min_chars=8, max_chars=16)
    assert len(parts) >= 3
    assert all(len(part) <= 16 for part in parts)
    assert "".join(parts) == speech.normalize(text)


def test_unpunctuated_text_is_hard_split():
    parts = speech.split_parts("汉" * 30, min_chars=4, max_chars=10)
    assert all(len(part) <= 10 for part in parts)
    assert "".join(parts) == "汉" * 30


def test_estimates_follow_cjk_and_latin_rates():
    assert speech.estimate_seconds("你" * 10) == pytest.approx(1.68)
    assert speech.estimate_seconds("a" * 10) == pytest.approx(0.525)
    assert speech.estimate_seconds("") == 0.5


def test_language_runs_separate_chinese_and_japanese():
    runs = speech.language_runs("Hello！ 我是大肥鱼，今天也在这里陪你, 仕事、頑張ろう！")
    assert [language for language, _ in runs] == ["en", "zh", "ja"]
    assert runs[0][1] == "Hello!"
    assert "我是大肥鱼" in runs[1][1]
    assert "仕事" in runs[2][1]


def test_language_runs_keep_pure_chinese_together():
    assert speech.language_runs("你好，世界！") == [("zh", "你好,世界!")]


def test_language_runs_treat_kanji_with_kana_as_japanese():
    assert speech.language_runs("東京へ行こう") == [("ja", "東京へ行こう")]


def test_close_sentence_makes_a_clause_cut_speakable():
    assert speech.close_sentence("我是大肥鱼,今天也在这里陪你,") == "我是大肥鱼,今天也在这里陪你。"
    assert speech.close_sentence("你好!") == "你好!"
    assert speech.close_sentence("") == ""


def test_language_detection_and_reference_fallback():
    assert speech.detect_lang("こんにちは") == "ja"
    assert speech.detect_lang("안녕하세요") == "ko"
    assert speech.detect_lang("你好") == "zh"
    assert speech.detect_lang("hello") == "en"
    assert speech.text_lang("nonsense") == "auto"
    assert speech.ref_lang("auto", "こんにちは", {"zh"}) == "zh"


def test_stats_shape():
    stats = speech.stats("你好，世界。")
    assert stats["parts"] == 1
    assert stats["lang"] == "zh"
    assert stats["chars"] > 0


def test_english_boundaries_preserve_spaces_and_decimals():
    assert speech.split_parts("Hi! Test 2.5. Done.") == ["Hi! Test 2.5. Done."]
    assert speech.close_sentence("Done.") == "Done."
    assert speech.split_parts("Hello there. Next line.", 4, 16) == ["Hello there.", "Next line."]


def test_punctuation_never_becomes_an_extra_inference():
    assert speech.split_parts("?! ...") == []
    assert speech.split_parts("12345678。", 4, 8) == ["12345678"]

