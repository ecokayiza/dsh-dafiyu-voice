"""Run GPT-SoVITS' three preprocessing passes.

These are the upstream scripts, run in the backend tree with the environment
variables they expect. Keeping them as subprocesses (rather than importing
their internals) means a backend upgrade stays a backend concern.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from src.workspace import Workspace, WorkspaceError

STEPS = (
    ("1-get-text.py", "text"),
    ("2-get-hubert-wav32k.py", "hubert"),
    ("3-get-semantic.py", "semantic"),
)


@dataclass(slots=True)
class Prepared:
    experiment: str
    opt_dir: Path
    text: Path
    semantic: Path


def prepare(
    workspace: Workspace,
    *,
    backend_root: str | Path,
    dataset: str | Path | None = None,
    experiment: str = "dafiyu",
    version: str = "v5turbo",
    python: str | None = None,
) -> Prepared:
    tree = Path(backend_root).expanduser().resolve()
    if not (tree / "GPT_SoVITS").is_dir():
        raise WorkspaceError(f"GPT-SoVITS tree not found: {tree}")
    dataset_root = Path(dataset).expanduser() if dataset else workspace.work / "training" / experiment / "dataset"
    if not dataset_root.is_absolute():
        dataset_root = workspace.root / dataset_root
    list_path = dataset_root / "train.list"
    wav_dir = dataset_root / "wavs"
    if not list_path.is_file():
        raise WorkspaceError(f"training list not found: {list_path}")
    if not wav_dir.is_dir():
        raise WorkspaceError(f"training wavs not found: {wav_dir}")

    opt_dir = tree / "Logs" / experiment
    opt_dir.mkdir(parents=True, exist_ok=True)
    pretrained = tree / "GPT_SoVITS" / "pretrained_models"
    environment = os.environ.copy()
    environment.update(
        {
            "inp_text": str(list_path),
            "inp_wav_dir": str(wav_dir),
            "exp_name": experiment,
            "opt_dir": str(opt_dir),
            "i_part": "0",
            "all_parts": "1",
            "is_half": "True",
            "version": version,
            "PYTHONPATH": os.pathsep.join(
                [str(tree / "GPT_SoVITS"), str(tree)] + (
                    [environment["PYTHONPATH"]] if environment.get("PYTHONPATH") else []
                )
            ),
        }
    )
    extra = {
        "1-get-text.py": {
            "bert_pretrained_dir": str(pretrained / "chinese-roberta-wwm-ext-large"),
        },
        "2-get-hubert-wav32k.py": {
            "cnhubert_base_dir": str(pretrained / "chinese-hubert-base"),
            "sv_path": str(pretrained / "sv" / "pretrained_eres2netv2w24s4ep4.ckpt"),
        },
        "3-get-semantic.py": {
            "pretrained_s2G": str(
                pretrained / "gsv-v5-pretrained" / "s2Gv5turbo.pth"
                if version == "v5turbo"
                else pretrained / "gsv-v2final-pretrained" / "s2G2333k.pth"
            ),
            "s2config_path": "GPT_SoVITS/configs/s2.json",
        },
    }
    runner = python or sys.executable
    prepare_dir = tree / "GPT_SoVITS" / "prepare_datasets"
    for script, _label in STEPS:
        path = prepare_dir / script
        if not path.is_file():
            raise WorkspaceError(f"preprocessing script missing: {path}")
        step_env = environment | extra.get(script, {})
        subprocess.run(
            [runner, "-s", str(path)],
            cwd=tree,
            env=step_env,
            check=True,
        )

    text_source = opt_dir / "2-name2text-0.txt"
    semantic_source = opt_dir / "6-name2semantic-0.tsv"
    text = opt_dir / "2-name2text.txt"
    semantic = opt_dir / "6-name2semantic.tsv"
    if not text_source.is_file() or not semantic_source.is_file():
        raise WorkspaceError(f"preprocessing did not produce {text_source} and {semantic_source}")
    shutil.copyfile(text_source, text)
    # The upstream trainer reads a header row. The per-worker TSV has none.
    semantic.write_text(
        "item_name\tsemantic_audio\n" + semantic_source.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    return Prepared(experiment=experiment, opt_dir=opt_dir, text=text, semantic=semantic)
