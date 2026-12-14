"""WAV helpers shared by the daemon, the CLI and the tests.

Two rules shape this module:

* the file written to `out/` keeps full level, while the copy handed to the
  speaker is scaled — volume is a playback property, never a render property;
* scaling widens int16 samples to int32 before multiplying, which is what keeps
  a quiet line quiet instead of wrapping it into noise.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

try:  # numpy and soundfile are runtime-only; `dafiyu --help` needs neither.
    import numpy as np
except Exception as _error:  # pragma: no cover - exercised by doctor
    np = None  # type: ignore[assignment]
    _numpy_error: Exception | None = _error
else:
    _numpy_error = None

try:
    import soundfile as sf
except Exception as _error:  # pragma: no cover - exercised by doctor
    sf = None  # type: ignore[assignment]
    _soundfile_error: Exception | None = _error
else:
    _soundfile_error = None

IMPORT_ERROR = _numpy_error or _soundfile_error


class AudioError(RuntimeError):
    """Audio cannot be decoded or encoded in this environment."""


def _require_numpy() -> None:
    if np is None:
        raise AudioError(
            "audio support needs numpy; "
            f"install it in this interpreter ({_numpy_error})"
        )


def require() -> None:
    _require_numpy()
    if sf is None:
        raise AudioError(
            "audio support needs numpy and soundfile; "
            f"install them in this interpreter ({_soundfile_error})"
        )


def to_mono(samples):
    """Down-mix an (n, channels) array to one channel."""
    _require_numpy()
    data = np.asarray(samples, dtype=np.float32)
    if data.ndim == 2:
        data = data.mean(axis=1)
    return data.reshape(-1)


def wav_image(samples, rate: int) -> bytes:
    """Encode samples as a PCM-16 WAV held entirely in memory."""
    require()
    buffer = io.BytesIO()
    sf.write(buffer, to_mono(samples), int(rate), format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def read_image(image: bytes) -> tuple:
    """Decode a WAV image to (float32 mono, sample rate)."""
    require()
    data, rate = sf.read(io.BytesIO(image), dtype="float32", always_2d=True)
    return data.mean(axis=1), int(rate)


def scale_image(image: bytes, gain: float) -> bytes:
    """Apply a 0..1 playback gain to a WAV image.

    `read_image` returns normalized floats, so scaling stays in float space.
    Casting those floats to int32 first would truncate every sample to zero.
    """
    if gain is None or gain >= 0.999:
        return image
    require()
    data, rate = read_image(image)
    quiet = np.clip(data * float(max(0.0, gain)), -1.0, 1.0).astype(np.float32)
    return wav_image(quiet, rate)


def save_wav(path: str | os.PathLike[str], samples, rate: int) -> Path:
    """Write full-level audio, creating the parent directory."""
    require()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    sf.write(target, to_mono(samples), int(rate), subtype="PCM_16")
    return target


def load_wav(path: str | os.PathLike[str]) -> tuple:
    """Read any soundfile-supported file as mono float32."""
    require()
    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    return data.mean(axis=1), int(rate)


def duration(samples, rate: int) -> float:
    return float(len(samples)) / float(rate or 1)


def peak(samples) -> float:
    _require_numpy()
    data = np.asarray(samples)
    return float(np.abs(data).max()) if data.size else 0.0


def resample(samples, source_rate: int, target_rate: int):
    """Linear resampling; good enough for 44.1 kHz stems at 32 kHz."""
    _require_numpy()
    data = to_mono(samples)
    if source_rate == target_rate or data.size == 0:
        return data
    count = int(round(len(data) * target_rate / source_rate))
    if count <= 0:
        return np.zeros(0, dtype=np.float32)
    index = np.linspace(0, len(data) - 1, count)
    return np.interp(index, np.arange(len(data)), data).astype(np.float32)


def trim_silence(samples, rate: int, threshold_ratio: float = 0.02, pad_ms: int = 40):
    """Trim leading/trailing near-silence, keeping `pad_ms` of margin."""
    _require_numpy()
    data = to_mono(samples)
    if data.size == 0:
        return data
    envelope = np.abs(data)
    threshold = float(envelope.max()) * threshold_ratio
    voiced = np.where(envelope > threshold)[0]
    if voiced.size == 0:
        return data
    pad = int(rate * pad_ms / 1000)
    return data[max(0, voiced[0] - pad): min(len(data), voiced[-1] + pad)]


def normalize_peak(samples, target: float = 0.7):
    """Scale so the loudest sample sits at `target` (0..1)."""
    _require_numpy()
    data = to_mono(samples)
    highest = peak(data)
    return data if highest <= 0 else (data / highest * target).astype(np.float32)
