"""Regression tests for the two audio boundaries that used to destroy sound."""

from __future__ import annotations

import numpy as np
import pytest

from src import audio
from gpt_sovits import _collect


def test_collect_normalizes_pcm16_instead_of_treating_it_as_float():
    samples, rate = _collect(
        (32000, np.array([-32768, -16384, 0, 16384, 32767], dtype=np.int16))
    )

    assert rate == 32000
    assert samples.dtype == np.float32
    assert np.allclose(samples, [-1.0, -0.5, 0.0, 0.5, 32767 / 32768], atol=1e-6)


def test_collect_concatenates_generator_pieces_and_keeps_them_quiet():
    pieces = [
        (32000, np.full(8, 8192, dtype=np.int16)),
        (32000, np.full(4, -8192, dtype=np.int16)),
    ]

    samples, rate = _collect(pieces)

    assert rate == 32000
    assert len(samples) == 12
    assert float(np.abs(samples).max()) == pytest.approx(0.25)


def test_scale_image_keeps_the_signal_instead_of_truncating_to_zero():
    pytest.importorskip("soundfile")

    samples = np.array([0.4, -0.2, 0.0, -0.8], dtype=np.float32)
    scaled = audio.scale_image(audio.wav_image(samples, 32000), 0.5)
    result, rate = audio.read_image(scaled)

    assert rate == 32000
    assert np.allclose(result, samples * 0.5, atol=1e-3)

