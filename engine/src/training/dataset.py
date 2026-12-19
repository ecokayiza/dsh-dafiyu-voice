"""Turn a raw recording into a GPT-SoVITS training list.

The input is a small JSON file with a source recording, a language and
time-coded lines. The output is the layout GPT-SoVITS expects: 32 kHz mono
wavs plus `train.list` in `path|speaker|language|text` form.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .. import audio
from ..workspace import Workspace, WorkspaceError, write_json

TARGET_RATE = 32000


@dataclass(slots=True)
class Segment:
    start: float
    end: float
    text: str


@dataclass(slots=True)
class Dataset:
    root: Path
    list_path: Path
    wavs: Path
    count: int
    seconds: float
    language: str
    speaker: str


def read_plan(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise WorkspaceError(f"cannot read segment plan {path}: {error}") from error
    if not isinstance(data, dict):
        raise WorkspaceError("segment plan must be a JSON object")
    return data


def build(
    workspace: Workspace,
    plan_path: str | Path,
    *,
    output: str | Path | None = None,
    force: bool = False,
) -> Dataset:
    """Slice, resample, trim and normalise the plan into a dataset folder."""
    plan = read_plan(plan_path)
    source = plan.get("source")
    if not isinstance(source, str) or not source:
        raise WorkspaceError("segment plan needs a `source` audio path")
    source_path = Path(source).expanduser()
    if not source_path.is_absolute():
        source_path = Path(plan_path).resolve().parent / source_path
    if not source_path.is_file():
        raise WorkspaceError(f"source audio not found: {source_path}")

    language = str(plan.get("lang") or "zh")
    speaker = str(plan.get("speaker") or "dafiyu")
    raw_segments = plan.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise WorkspaceError("segment plan needs a non-empty `segments` array")
    segments: list[Segment] = []
    for index, item in enumerate(raw_segments, 1):
        if not isinstance(item, Mapping):
            raise WorkspaceError(f"segment {index} must be an object")
        try:
            start = float(item["start"])
            end = float(item["end"])
        except (KeyError, TypeError, ValueError) as error:
            raise WorkspaceError(f"segment {index} needs numeric start/end") from error
        text = str(item.get("text") or "").strip()
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start or not text:
            raise WorkspaceError(f"segment {index} has an empty range or transcript")
        if any(char in text for char in "|\r\n"):
            raise WorkspaceError(f"segment {index} transcript contains a training-list delimiter")
        segments.append(Segment(start, end, text))

    root = (
        Path(output).expanduser()
        if output
        else workspace.work / "training" / "dataset"
    )
    if not root.is_absolute():
        root = workspace.root / root
    list_path = root / "train.list"
    if list_path.exists() and not force:
        raise WorkspaceError(f"dataset already exists: {root} (pass --force to rebuild)")
    wavs = root / "wavs"
    samples, rate = audio.load_wav(source_path)
    if rate != TARGET_RATE:
        samples = audio.resample(samples, rate, TARGET_RATE)
        rate = TARGET_RATE
    total_seconds = audio.duration(samples, rate)

    # Validate every range and destination before touching a previously built dataset.
    clips = []
    for index, segment in enumerate(segments, 1):
        if segment.end > total_seconds + 0.05:
            raise WorkspaceError(
                f"segment {index} ends at {segment.end:.2f}s but the source is "
                f"{total_seconds:.2f}s"
            )
        begin = max(0, int(segment.start * rate))
        finish = min(len(samples), int(segment.end * rate))
        piece = audio.trim_silence(samples[begin:finish], rate)
        if not audio.peak(piece):
            raise WorkspaceError(f"segment {index} is silent")
        target = wavs / f"seg_{index:03d}.wav"
        if target.exists() and (not force or target.samefile(source_path)):
            raise WorkspaceError(f"refusing to overwrite existing audio: {target}")
        clips.append((target, piece, segment))

    rows: list[str] = []
    kept_seconds = 0.0
    for target, piece, segment in clips:
        audio.save_wav(target, audio.normalize_peak(piece, 0.7), rate)
        rows.append(f"{target}|{speaker}|{language}|{segment.text}")
        kept_seconds += audio.duration(piece, rate)

    list_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    write_json(
        root / "dataset.json",
        {
            "source": str(source_path),
            "language": language,
            "speaker": speaker,
            "count": len(rows),
            "seconds": round(kept_seconds, 2),
            "plan": str(Path(plan_path).resolve()),
        },
    )
    return Dataset(
        root=root,
        list_path=list_path,
        wavs=wavs,
        count=len(rows),
        seconds=round(kept_seconds, 2),
        language=language,
        speaker=speaker,
    )
