"""Fine-tune a voice with GPT-SoVITS' own training scripts.

The heavy lifting belongs to the backend tree; this module only builds the two
config files (SoVITS `s2.json`, GPT `s1longer-v2.yaml`), runs the trainers and
copies the newest weights into the voice folder. `--dry-run` writes both
configs without starting a multi-hour job, which is also what the tests use.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from src.workspace import Workspace, WorkspaceError, write_json

S2_EPOCHS = 200
S1_EPOCHS = 30
BATCH = 4


@dataclass(slots=True)
class FitResult:
    experiment: str
    s2_config: Path
    s1_config: Path
    gpt: Path | None = None
    sovits: Path | None = None


def fit(
    workspace: Workspace,
    voice_id: str,
    *,
    backend_root: str | Path,
    epochs_s2: int = S2_EPOCHS,
    epochs_s1: int = S1_EPOCHS,
    batch: int = BATCH,
    python: str | None = None,
    dry_run: bool = False,
) -> FitResult:
    tree = Path(backend_root).expanduser().resolve()
    if not (tree / "GPT_SoVITS").is_dir():
        raise WorkspaceError(f"GPT-SoVITS tree not found: {tree}")
    try:
        voice = workspace.voice(voice_id)
    except WorkspaceError as error:
        raise WorkspaceError(f"voice must be imported before training: {error}") from error
    log_dir = tree / "Logs" / voice_id
    experiment_dir = workspace.work / "training" / voice_id
    experiment_dir.mkdir(parents=True, exist_ok=True)
    # The v2 trainer moves both checkpoints here without creating the directory.
    (log_dir / "logs_s2_v2").mkdir(parents=True, exist_ok=True)

    s2_config = _build_s2(
        tree,
        experiment_dir / "s2.json",
        experiment=voice_id,
        epochs=epochs_s2,
        batch=batch,
        log_dir=log_dir,
    )
    s1_config = _build_s1(
        tree,
        experiment_dir / "s1.yaml",
        experiment=voice_id,
        epochs=epochs_s1,
        batch=batch,
        log_dir=log_dir,
    )
    result = FitResult(experiment=voice_id, s2_config=s2_config, s1_config=s1_config)
    if dry_run:
        return result

    runner = python or sys.executable
    environment = _environment(tree)
    gpt_dir = tree / "GPT_weights_v2"
    sovits_dir = tree / "SoVITS_weights_v2"
    gpt_dir.mkdir(exist_ok=True)
    sovits_dir.mkdir(exist_ok=True)
    gpt_before = _checkpoints(gpt_dir, voice_id, r"-e\d+\.ckpt")
    sovits_before = _checkpoints(sovits_dir, voice_id, r"_e\d+_s\d+\.pth")
    subprocess.run(
        [runner, "-s", "GPT_SoVITS/s2_train.py", "--config", str(s2_config)],
        cwd=tree,
        env=environment,
        check=True,
    )
    subprocess.run(
        [runner, "-s", "GPT_SoVITS/s1_train.py", "--config_file", str(s1_config)],
        cwd=tree,
        env=environment | {"hz": "25hz"},
        check=True,
    )

    gpt = _newest_changed(gpt_before, _checkpoints(gpt_dir, voice_id, r"-e\d+\.ckpt"))
    sovits = _newest_changed(sovits_before, _checkpoints(sovits_dir, voice_id, r"_e\d+_s\d+\.pth"))
    if gpt is None or sovits is None:
        raise WorkspaceError(
            f"training finished but no new weight pair for {voice_id!r} was found under {tree} "
            "(GPT_weights_v2 / SoVITS_weights_v2)"
        )
    target = voice.root / "weights" / "v2"
    target.mkdir(parents=True, exist_ok=True)
    gpt_target = target / "gpt.ckpt"
    sovits_target = target / "sovits.pth"
    shutil.copyfile(gpt, gpt_target)
    shutil.copyfile(sovits, sovits_target)

    manifest = json.loads((voice.root / "voice.json").read_text(encoding="utf-8"))
    weights = manifest.setdefault("weights", {})
    weights["v2"] = {
        "gpt": "weights/v2/gpt.ckpt",
        "sovits": "weights/v2/sovits.pth",
    }
    write_json(voice.root / "voice.json", manifest)
    result.gpt = gpt_target
    result.sovits = sovits_target
    return result


def _build_s2(
    tree: Path,
    target: Path,
    *,
    experiment: str,
    epochs: int,
    batch: int,
    log_dir: Path,
) -> Path:
    source = tree / "GPT_SoVITS" / "configs" / "s2.json"
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise WorkspaceError(f"cannot read {source}: {error}") from error
    train = data.setdefault("train", {})
    pretrained = tree / "GPT_SoVITS" / "pretrained_models" / "gsv-v2final-pretrained"
    train.update(
        {
            "batch_size": int(batch),
            "epochs": int(epochs),
            "text_low_lr_rate": 0.4,
            "pretrained_s2G": str(pretrained / "s2G2333k.pth"),
            "pretrained_s2D": str(pretrained / "s2D2333k.pth"),
            "if_save_latest": True,
            "if_save_every_weights": True,
            "save_every_epoch": max(1, int(epochs) // 4),
            "gpu_numbers": "0",
            "grad_ckpt": False,
            "fp16_run": True,
        }
    )
    data.setdefault("model", {})["version"] = "v2"
    data.setdefault("data", {})["exp_dir"] = str(log_dir)
    data["s2_ckpt_dir"] = str(log_dir)
    data["save_weight_dir"] = "SoVITS_weights_v2"
    data["name"] = experiment
    data["version"] = "v2"
    write_json(target, data)
    return target


def _build_s1(
    tree: Path,
    target: Path,
    *,
    experiment: str,
    epochs: int,
    batch: int,
    log_dir: Path,
) -> Path:
    try:
        import yaml
    except ImportError as error:
        raise WorkspaceError("training needs PyYAML: pip install 'dafiyu-engine[train]'") from error
    source = tree / "GPT_SoVITS" / "configs" / "s1longer-v2.yaml"
    try:
        data = yaml.load(source.read_text(encoding="utf-8"), Loader=yaml.FullLoader)
    except (OSError, yaml.YAMLError) as error:
        raise WorkspaceError(f"cannot read {source}: {error}") from error
    if not isinstance(data, dict):
        raise WorkspaceError(f"{source} did not parse as a mapping")
    train = data.setdefault("train", {})
    pretrained = tree / "GPT_SoVITS" / "pretrained_models" / "gsv-v2final-pretrained"
    train.update(
        {
            "batch_size": int(batch),
            "epochs": int(epochs),
            "save_every_n_epoch": max(1, int(epochs) // 3),
            "if_save_every_weights": True,
            "if_save_latest": True,
            "if_dpo": False,
            "half_weights_save_dir": "GPT_weights_v2",
            "exp_name": experiment,
        }
    )
    data["pretrained_s1"] = str(
        pretrained / "s1bert25hz-5kh-longer-epoch=12-step=369668.ckpt"
    )
    data["train_semantic_path"] = str(log_dir / "6-name2semantic.tsv")
    data["train_phoneme_path"] = str(log_dir / "2-name2text.txt")
    data["output_dir"] = str(log_dir / "logs_s1_v2")
    target.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return target


def _environment(tree: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "utf-8"
    parts = [str(tree / "GPT_SoVITS"), str(tree)]
    if environment.get("PYTHONPATH"):
        parts.append(environment["PYTHONPATH"])
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    return environment


def _checkpoints(directory: Path, voice_id: str, suffix: str) -> dict[Path, int]:
    pattern = re.compile(re.escape(voice_id) + suffix)
    return {
        path: path.stat().st_mtime_ns
        for path in directory.iterdir()
        if pattern.fullmatch(path.name) and path.is_file()
    }


def _newest_changed(before: dict[Path, int], after: dict[Path, int]) -> Path | None:
    changed = (path for path, stamp in after.items() if before.get(path) != stamp)
    return max(changed, key=after.get, default=None)

