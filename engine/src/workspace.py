"""The engine workspace: source, models, voices and generated audio in one tree.

`engine/` is the project. It has three managed directories:

* `src/` — the Python package, tests and docs;
* `models/` — shared backend trees such as `models/gpt-sovits`;
* `voices/` — portable voice packages.

Generated runtime data (out, logs, work) stays directly under `engine/`
so `src/` contains only code. A voice package (`voices/<id>/`) is the portable
release: copy it into another engine's `voices/` and it is immediately usable.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from . import config as config_module

VOICE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
MANIFEST = "voice.json"
#: Folder name of the default voice. Any voice folder is discovered on its own;
#: the master is only the one the engine falls back to when nothing is selected.
MASTER_ID = "master"
WeightPair = tuple[str | os.PathLike[str], str | os.PathLike[str]]


class WorkspaceError(RuntimeError):
    """The workspace layout or a voice manifest is unusable."""


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise WorkspaceError(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise WorkspaceError(f"{path} must contain a JSON object")
    return data


def write_json(path: Path, data: Mapping[str, Any]) -> Path:
    """Write JSON atomically so a reader never sees a half-written manifest."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return path


def _resolve(base: Path, value: Any) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path)


@dataclass(slots=True)
class Sample:
    lang: str
    audio: Path
    text: str

    @property
    def exists(self) -> bool:
        return self.audio.is_file()

    def to_dict(self) -> dict[str, Any]:
        return {
            "audio": str(self.audio),
            "text": self.text,
            "lang": self.lang,
            "exists": self.exists,
        }


@dataclass(slots=True)
class Voice:
    id: str
    name: str
    backend: str
    root: Path
    description: str = ""
    languages: list[str] = field(default_factory=list)
    samples: dict[str, Sample] = field(default_factory=dict)
    weights: dict[str, dict[str, Path]] = field(default_factory=dict)

    @classmethod
    def load(cls, directory: str | os.PathLike[str]) -> "Voice":
        root = Path(directory)
        manifest = _read_json(root / MANIFEST)
        # The folder is the voice: copying or renaming it is all that is
        # needed. A manifest id is descriptive only and cannot redirect lookups.
        voice_id = root.name
        if not VOICE_ID.fullmatch(voice_id):
            raise WorkspaceError(f"invalid voice id {voice_id!r} from folder {root}")

        raw_samples = manifest.get("samples")
        samples: dict[str, Sample] = {}
        if isinstance(raw_samples, Mapping):
            for lang, entry in raw_samples.items():
                if not isinstance(entry, Mapping):
                    continue
                audio = _resolve(root, entry.get("audio"))
                if audio is None:
                    continue
                samples[str(lang)] = Sample(
                    lang=str(lang),
                    audio=audio,
                    text=str(entry.get("text") or ""),
                )

        raw_weights = manifest.get("weights")
        weights: dict[str, dict[str, Path]] = {}
        if isinstance(raw_weights, Mapping):
            for version, entry in raw_weights.items():
                if not isinstance(entry, Mapping):
                    continue
                gpt = _resolve(root, entry.get("gpt"))
                sovits = _resolve(root, entry.get("sovits"))
                weights[str(version)] = {
                    key: path for key, path in (("gpt", gpt), ("sovits", sovits)) if path is not None
                }

        raw_languages = manifest.get("languages")
        languages = (
            [str(item) for item in raw_languages if isinstance(item, str)]
            if isinstance(raw_languages, list)
            else sorted(samples)
        )
        for lang in samples:
            if lang not in languages:
                languages.append(lang)

        return cls(
            id=voice_id,
            name=str(manifest.get("name") or voice_id),
            backend=str(manifest.get("backend") or "gpt-sovits"),
            root=root,
            description=str(manifest.get("description") or ""),
            languages=languages,
            samples=samples,
            weights=weights,
        )

    def sample(self, lang: str | None) -> Sample:
        """Select a reference for normal synthesis and per-language recovery."""
        if lang and lang in self.samples:
            return self.samples[lang]
        if lang == "en" and "ja" in self.samples:
            return self.samples["ja"]
        if "zh" in self.samples:
            return self.samples["zh"]
        if not self.samples:
            raise WorkspaceError(f"voice {self.id!r} has no reference sample")
        return self.samples[sorted(self.samples)[0]]

    def weights_for(self, version: str, model: str) -> tuple[Path, Path] | None:
        """Fine-tuned (GPT, SoVITS) weights, or None to use the backend's stock pair."""
        if model == "pretrained":
            return None
        # A fine-tune belongs to the version that produced it. Never fall back
        # to v2: its GPT and SoVITS checkpoints cannot load as V5 Turbo.
        entry = self.weights.get(version) or {}
        gpt = entry.get("gpt")
        sovits = entry.get("sovits")
        complete = bool(gpt and sovits and gpt.is_file() and sovits.is_file())
        if model == "finetuned" and not complete:
            raise WorkspaceError(
                f"voice {self.id!r} has no complete {version} fine-tune; "
                "add weights or choose model=auto"
            )
        return (gpt, sovits) if complete else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "backend": self.backend,
            "description": self.description,
            "languages": self.languages,
            "samples": {lang: sample.to_dict() for lang, sample in self.samples.items()},
            "weights": {
                version: {kind: str(path) for kind, path in entry.items()}
                for version, entry in self.weights.items()
            },
            "root": str(self.root),
            "master": self.is_master,
            "ready": self.ready,
        }

    @property
    def ready(self) -> bool:
        return any(sample.exists and sample.text.strip() for sample in self.samples.values())

    @property
    def is_master(self) -> bool:
        """True for the voice the engine falls back to when nothing is selected."""
        return self.root.name == MASTER_ID


class Workspace:
    """Paths and catalog for one engine project directory."""

    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root).expanduser().resolve()

    @property
    def config_path(self) -> Path:
        return self.root / "config.json"

    @property
    def work(self) -> Path:
        return self.root / "work"

    @property
    def out(self) -> Path:
        return self.root / "out"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def voices_dir(self) -> Path:
        return self.root / "voices"

    @property
    def models_dir(self) -> Path:
        return self.root / "models"

    @property
    def adapters_dir(self) -> Path:
        return self.models_dir / "adapters"

    def model_options_path(self, backend: str) -> Path:
        """Where one adapter's values live: beside its code, not in config.json."""
        if not backend or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", backend):
            raise WorkspaceError(f"invalid backend name {backend!r}")
        return self.adapters_dir / f"{backend}.json"

    def ensure(self) -> "Workspace":
        for directory in (
            self.root, self.work, self.out, self.logs,
            self.voices_dir, self.models_dir, self.adapters_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        return self

    def load_config(self) -> config_module.Config:
        return config_module.load(self.config_path)

    def save_config(self, config: config_module.Config) -> Path:
        return config_module.save(self.config_path, config)

    def backend_root(self, config: config_module.Config, backend: str | None = None) -> Path:
        if config.backend_root:
            candidate = Path(config.backend_root).expanduser()
            return candidate if candidate.is_absolute() else self.root / candidate
        name = backend or config.backend
        if not name or name == "auto":
            name = "gpt-sovits"
        return self.models_dir / name

    def voice_dirs(self) -> list[Path]:
        if not self.voices_dir.is_dir():
            return []
        return sorted(
            path for path in self.voices_dir.iterdir()
            if path.is_dir() and (path / MANIFEST).is_file()
        )

    def voices(self) -> tuple[list[Voice], list[str]]:
        """Every readable voice plus one error line per unreadable manifest."""
        voices: list[Voice] = []
        errors: list[str] = []
        for directory in self.voice_dirs():
            try:
                voices.append(Voice.load(directory))
            except WorkspaceError as error:
                errors.append(str(error))
        return voices, errors

    def voice(self, voice_id: str) -> Voice:
        if not VOICE_ID.fullmatch(voice_id or ""):
            raise WorkspaceError(f"invalid voice id {voice_id!r}")
        directory = self.voices_dir / voice_id
        if not (directory / MANIFEST).is_file():
            raise WorkspaceError(f"voice {voice_id!r} not found under {self.voices_dir}")
        return Voice.load(directory)

    def master_dir(self) -> Path | None:
        """The `voices/master/` folder, when it holds a manifest."""
        directory = self.voices_dir / MASTER_ID
        return directory if (directory / MANIFEST).is_file() else None

    def resolve(self, voice_id: str | None = None) -> Voice:
        """Best available voice: the requested one, else master, else any.

        Voices are discovered from `voices/*/voice.json`, so dropping a folder
        in is enough — nothing is registered anywhere else.
        """
        if voice_id:
            if not VOICE_ID.fullmatch(voice_id):
                raise WorkspaceError(f"invalid voice id {voice_id!r}")
            directory = self.voices_dir / voice_id
            if (directory / MANIFEST).is_file():
                return Voice.load(directory)
        master = self.master_dir()
        if master is not None:
            return Voice.load(master)
        voices, _ = self.voices()
        if voices:
            return voices[0]
        raise WorkspaceError(
            f"no voice under {self.voices_dir}: drop a voice package folder in, "
            "or run `import-voice` once"
        )


def import_voice(
    workspace: Workspace,
    voice_id: str,
    name: str,
    samples: Mapping[str, tuple[str | os.PathLike[str], str]],
    *,
    backend: str = "gpt-sovits",
    force: bool = False,
    weights: Mapping[str, WeightPair] | None = None,
) -> Voice:
    """Copy reference clips into the workspace and write the voice manifest.

    `samples` maps a language (zh/ja/en) to (audio path, transcript). This is
    the zero-shot path: no training, usable as soon as the files are copied.

    `weights` optionally maps a GPT-SoVITS version (for example "v2") to the
    (GPT, SoVITS) checkpoint pair. The files are copied into the voice so a
    workspace stays self-contained when it is moved.
    """
    if not VOICE_ID.fullmatch(voice_id or ""):
        raise WorkspaceError("voice id must match [A-Za-z0-9][A-Za-z0-9_.-]*")
    if not samples:
        raise WorkspaceError("at least one reference sample is required")
    directory = workspace.voices_dir / voice_id
    if directory.exists() and not force:
        raise WorkspaceError(f"voice {voice_id!r} already exists (use --force to replace)")
    # Check the entire import before creating a folder or replacing any reference.
    for lang, (source, transcript) in samples.items():
        if not VOICE_ID.fullmatch(lang):
            raise WorkspaceError(f"invalid sample language {lang!r}")
        if not transcript.strip():
            raise WorkspaceError(f"reference transcript missing for {lang}")
        if not Path(source).expanduser().is_file():
            raise WorkspaceError(f"reference audio not found: {source}")
    for version, (gpt, sovits) in (weights or {}).items():
        if not VOICE_ID.fullmatch(version):
            raise WorkspaceError(f"invalid weights version {version!r}")
        if not Path(gpt).expanduser().is_file():
            raise WorkspaceError(f"GPT weights not found: {gpt}")
        if not Path(sovits).expanduser().is_file():
            raise WorkspaceError(f"SoVITS weights not found: {sovits}")
    refs = directory / "refs"
    refs.mkdir(parents=True, exist_ok=True)

    manifest_samples: dict[str, dict[str, str]] = {}
    for lang, (source, transcript) in samples.items():
        source_path = Path(source).expanduser()
        target = refs / f"{lang}{source_path.suffix.lower() or '.wav'}"
        shutil.copyfile(source_path, target)
        manifest_samples[lang] = {
            "audio": f"refs/{target.name}",
            "text": transcript,
            "lang": lang,
        }

    manifest_weights: dict[str, dict[str, str]] = {}
    for version, pair in (weights or {}).items():
        gpt_source, sovits_source = Path(pair[0]).expanduser(), Path(pair[1]).expanduser()
        target_dir = directory / "weights" / version
        target_dir.mkdir(parents=True, exist_ok=True)
        gpt_target = target_dir / f"gpt{gpt_source.suffix.lower() or '.ckpt'}"
        sovits_target = target_dir / f"sovits{sovits_source.suffix.lower() or '.pth'}"
        shutil.copyfile(gpt_source, gpt_target)
        shutil.copyfile(sovits_source, sovits_target)
        manifest_weights[version] = {
            "gpt": f"weights/{version}/{gpt_target.name}",
            "sovits": f"weights/{version}/{sovits_target.name}",
        }

    manifest = {
        "schema": 1,
        "id": voice_id,
        "name": name or voice_id,
        "backend": backend,
        "languages": sorted(manifest_samples),
        "samples": manifest_samples,
        "weights": manifest_weights,
    }
    write_json(directory / MANIFEST, manifest)
    return Voice.load(directory)


def export_voice(
    workspace: Workspace,
    voice_id: str,
    output: str | os.PathLike[str] | None = None,
) -> Path:
    """Zip one voice package — the portable release a plugin can use immediately.

    The archive contains `voice.json`, references, prepared weights and the
    optional dataset, all rooted at `<voice-id>/`. Unzip it under another
    engine's `voices/` directory and the engine can select it without training.
    """
    voice = workspace.voice(voice_id)
    target = Path(output).expanduser() if output else workspace.out / f"{voice.id}-voice.zip"
    if target.is_dir() or target.suffix.lower() != ".zip":
        target = target / f"{voice.id}-voice.zip"
    if target.resolve().is_relative_to(voice.root.resolve()):
        raise WorkspaceError("export destination must be outside the voice folder")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(voice.root.rglob("*")):
            if path.is_file():
                archive.write(path, Path(voice.id) / path.relative_to(voice.root))
    return target
