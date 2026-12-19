"""GPT-SoVITS inference.

The heavy import (`torch`, the GPT-SoVITS tree) happens on first use, inside
`_build`, so `dafiyu doctor` and the CLI can report a missing environment
instead of crashing at import time.

Two behaviours are inherited from the working 0.5 daemon because they matter
for perceived quality:

* a line is synthesised in pieces, and each piece is retried with more sampling
  steps when it comes back too short or too quiet;
* fine-tuned weights are preferred, but a voice without them still works with
  the stock v2 pair (auto mode).
"""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from src import audio, speech
from src.backends import BackendError
from src.config import Config
from src.workspace import Sample, WorkspaceError, Voice

logger = logging.getLogger("dafiyu.backend.gpt_sovits")

NAME = "gpt-sovits"
TITLE = "GPT-SoVITS v2"
DESCRIPTION = "Zero-shot and fine-tuned Chinese/Japanese/English voice cloning."

#: Model-scoped knobs. This list, not `src/config.py`, is the editable truth for
#: this model; values are stored beside this file as `gpt-sovits.json`.
OPTIONS = [
    {
        "key": "steps",
        "label": "采样步数",
        "type": "int",
        "default": 16,
        "min": 4,
        "max": 64,
        "step": 1,
        "help": "扩散步数；16 是速度与相似度的折中，重试时会自动增加。",
    },
    {
        "key": "temperature",
        "label": "温度",
        "type": "float",
        "default": 1.0,
        "min": 0.1,
        "max": 2.0,
        "step": 0.05,
        "help": "越低越稳，越高越有起伏，也更容易跑偏。",
    },
    {
        "key": "top_p",
        "label": "topP",
        "type": "float",
        "default": 0.9,
        "min": 0.1,
        "max": 1.0,
        "step": 0.05,
        "help": "核采样截断；0.9 是默认值。",
    },
    {
        "key": "top_k",
        "label": "topK",
        "type": "int",
        "default": 15,
        "min": 1,
        "max": 100,
        "step": 1,
        "help": "每一步只在最可能的 K 个候选里采样。",
    },
    {
        "key": "repetition_penalty",
        "label": "重复惩罚",
        "type": "float",
        "default": 1.35,
        "min": 1.0,
        "max": 2.0,
        "step": 0.05,
        "help": "大于 1 会压住复读；太高会让句子一顿一顿的。",
    },
    {
        "key": "seed",
        "label": "随机种子",
        "type": "int",
        "default": -1,
        "min": -1,
        "max": 4294967295,
        "step": 1,
        "help": "-1 表示每次换一个声音细节；固定数字可复现同一句。",
    },
    {
        "key": "retries",
        "label": "重试次数",
        "type": "int",
        "default": 3,
        "min": 1,
        "max": 5,
        "step": 1,
        "help": "一段话太短或太轻时最多重跑几次。",
    },
]

STOCK_GPT = Path("GPT_SoVITS/pretrained_models/gsv-v2final-pretrained") / (
    "s1bert25hz-5kh-longer-epoch=12-step=369668.ckpt"
)
STOCK_SOVITS = Path("GPT_SoVITS/pretrained_models/gsv-v2final-pretrained") / "s2G2333k.pth"


_SIBLINGS: dict[str, object] = {}


def _sibling(name: str):
    """Load a private helper from this adapter directory, once."""
    module = _SIBLINGS.get(name)
    if module is not None:
        return module
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"dafiyu_adapter_{name}", path)
    if spec is None or spec.loader is None:
        raise BackendError(f"training helper not found: {path}")
    module_name = f"dafiyu_adapter_{name}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    _SIBLINGS[name] = module
    return module


@contextmanager
def _at_tree(path: Path):
    """GPT-SoVITS resolves several paths against its own tree."""
    previous = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


class GptSovitsBackend:
    name = NAME
    title = TITLE

    def __init__(
        self,
        *,
        model_root: str | os.PathLike[str],
        device: str = "cpu",
        engine_root: str | os.PathLike[str] | None = None,
        options: dict | None = None,
        python: str | None = None,
    ):
        self.root = Path(model_root).expanduser().resolve()
        self.engine_root = Path(engine_root).expanduser().resolve() if engine_root else None
        self.device = device
        self.options = dict(options or {})
        self.python = python
        self._tts = None
        self._weights_key: tuple[str, str] | None = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._tts is not None

    def close(self) -> None:
        with self._lock:
            self._tts = None
            self._weights_key = None

    # --------------------------------------------------------------- training

    def prepare(
        self,
        workspace,
        *,
        dataset=None,
        experiment: str = "dafiyu",
        python: str | None = None,
    ):
        """Run the upstream preprocessing passes for a prepared dataset."""
        return _sibling("_gpt_sovits_prepare").prepare(
            workspace,
            backend_root=self.root,
            dataset=dataset,
            experiment=experiment,
            python=python or self.python,
        )

    def fit(
        self,
        workspace,
        voice_id: str,
        *,
        epochs_s2: int = 200,
        epochs_s1: int = 30,
        batch: int = 4,
        python: str | None = None,
        dry_run: bool = False,
    ):
        """Write the trainer configs and run them; dry-run only writes configs."""
        return _sibling("_gpt_sovits_fit").fit(
            workspace,
            voice_id,
            backend_root=self.root,
            epochs_s2=epochs_s2,
            epochs_s1=epochs_s1,
            batch=batch,
            python=python or self.python,
            dry_run=dry_run,
        )

    # ------------------------------------------------------------------ paths

    @property
    def tree(self) -> Path:
        return self.root

    @property
    def pretrained(self) -> Path:
        return self.tree / "GPT_SoVITS" / "pretrained_models"

    def weight_pair(self, voice: Voice, version: str, model: str) -> tuple[Path, Path]:
        """Fine-tuned pair when complete, otherwise the stock v2 pair."""
        try:
            pair = voice.weights_for(version, model)
        except WorkspaceError as error:
            raise BackendError(str(error)) from error
        if pair is not None:
            return pair
        return self.tree / STOCK_GPT, self.tree / STOCK_SOVITS

    def check(self) -> list[str]:
        """Missing prerequisites, as human-readable lines."""
        missing: list[str] = []
        if not self.tree.is_dir():
            missing.append(f"GPT-SoVITS tree not found: {self.tree}")
            return missing
        for name in (
            "GPT_SoVITS/pretrained_models/chinese-hubert-base",
            "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large",
            str(STOCK_GPT),
            str(STOCK_SOVITS),
        ):
            if not (self.tree / name).exists():
                missing.append(f"missing {self.tree / name}")
        return missing

    def check_voice(self, voice: Voice, config: Config) -> list[str]:
        """Validate the checkpoints a voice asks this adapter to load."""
        try:
            pair = self.weight_pair(voice, config.version, config.model)
        except BackendError as error:
            return [str(error)]
        missing = [str(path) for path in pair if not Path(path).is_file()]
        return [f"weights not found: {path}" for path in missing]

    # --------------------------------------------------------------- lifecycle

    def warm(self) -> None:
        """Load the model now instead of on the first spoken line."""
        with self._lock:
            self._build()

    def _build(self):
        if self._tts is not None:
            return self._tts
        missing = self.check()
        if missing:
            raise BackendError("; ".join(missing))

        python_path = str(self.tree)
        for entry in (python_path, str(self.tree / "GPT_SoVITS")):
            if entry not in sys.path:
                sys.path.insert(0, entry)

        is_half = self.device == "cuda"
        settings = {
            "device": self.device,
            "is_half": is_half,
            "version": "v2",
            "t2s_weights_path": str(self.tree / STOCK_GPT),
            "vits_weights_path": str(self.tree / STOCK_SOVITS),
            "cnhuhbert_base_path": str(self.pretrained / "chinese-hubert-base"),
            "bert_base_path": str(self.pretrained / "chinese-roberta-wwm-ext-large"),
        }
        try:
            with _at_tree(self.tree):
                from TTS_infer_pack.TTS import TTS, TTS_Config

                self._tts = TTS(TTS_Config({"custom": settings}))
                self._weights_key = (settings["t2s_weights_path"], settings["vits_weights_path"])
            logger.info("GPT-SoVITS loaded on %s", self.device)
        except Exception as error:
            raise BackendError(f"cannot load GPT-SoVITS from {self.tree}: {error}") from error
        return self._tts

    # ------------------------------------------------------------------ render

    def _activate(self, tts, gpt: Path, sovits: Path) -> None:
        """Switch the loaded TTS to a weight pair, if it is not already active."""
        key = (str(gpt), str(sovits))
        if self._weights_key == key:
            return
        self._weights_key = None
        with _at_tree(self.tree):
            tts.init_t2s_weights(str(gpt))
            tts.init_vits_weights(str(sovits))
        self._weights_key = key

    def _attempt(
        self,
        tts,
        *,
        text: str,
        text_lang: str,
        reference: Sample,
        prompt_lang: str,
        config: Config,
        base_steps: int,
        attempts: int,
    ) -> tuple | None:
        """Try one loaded weight pair; return an acceptable take or None."""
        need = speech.estimate_seconds(text) / config.speed
        options = self.options
        best = None
        for attempt in range(attempts):
            steps = min(64, base_steps + attempt * 8)
            request = {
                "text": text,
                "text_lang": text_lang,
                "ref_audio_path": str(reference.audio),
                "prompt_text": reference.text or "",
                "prompt_lang": prompt_lang,
                "top_k": int(options.get("top_k", 15)),
                "top_p": float(options.get("top_p", 0.9)),
                "temperature": float(options.get("temperature", 1.0)),
                "text_split_method": "cut0",
                "batch_size": 1,
                "speed_factor": config.speed,
                "return_fragment": False,
                "fragment_interval": 0.3,
                "seed": int(options.get("seed", -1)),
                "parallel_infer": True,
                "repetition_penalty": float(
                    options.get("repetition_penalty", 1.35)
                ),
                "sample_steps": steps,
                "super_sampling": False,
            }
            try:
                with _at_tree(self.tree):
                    result = tts.run(request)
                    samples, rate = _collect(result)
            except Exception as error:
                logger.warning("attempt %d failed: %s", attempt + 1, error)
                continue
            seconds = audio.duration(samples, rate)
            level = audio.peak(samples)
            usable = seconds >= need and level >= 3000 / 32768
            logger.info(
                "part %.1fs / need %.1fs, peak %.3f, steps %d%s",
                seconds,
                need,
                level,
                steps,
                "" if usable else " (retry)",
            )
            if usable:
                return samples, rate
            if best is None or seconds > audio.duration(best[0], best[1]):
                best = (samples, rate)
        if best is not None and audio.peak(best[0]) >= 3000 / 32768:
            if audio.duration(best[0], best[1]) >= 0.6 * need:
                return best
        return None

    def render(
        self,
        *,
        text: str,
        text_lang: str,
        reference: Sample,
        prompt_lang: str,
        voice: Voice,
        config: Config,
    ) -> tuple:
        """Synthesise one part. Returns (float32 mono, sample rate)."""
        with self._lock:
            tts = self._build()
            gpt, sovits = self.weight_pair(voice, config.version, config.model)
            if not gpt.is_file() or not sovits.is_file():
                raise BackendError(f"weights not found: {gpt} / {sovits}")

            options = self.options
            attempts = max(1, int(options.get("retries", 3)))
            base_steps = int(options.get("steps", 16))

            self._activate(tts, gpt, sovits)
            result = self._attempt(
                tts,
                text=text,
                text_lang=text_lang,
                reference=reference,
                prompt_lang=prompt_lang,
                config=config,
                base_steps=base_steps,
                attempts=attempts,
            )
            if result is not None:
                return result

            # Fine-tuned GPT checkpoints can collapse to a short EOS take on
            # unseen text. The fine-tuned SoVITS carries the timbre, while the
            # stock GPT carries much more stable prosody, so retry the line with
            # that hybrid pair before giving up.
            stock_gpt = self.tree / STOCK_GPT
            if config.model != "pretrained" and Path(gpt) != stock_gpt:
                logger.warning(
                    "fine-tuned GPT produced no usable take; retrying with "
                    "stock GPT + fine-tuned SoVITS"
                )
                self._activate(tts, stock_gpt, sovits)
                result = self._attempt(
                    tts,
                    text=text,
                    text_lang=text_lang,
                    reference=reference,
                    prompt_lang=prompt_lang,
                    config=config,
                    base_steps=max(24, base_steps),
                    attempts=attempts,
                )
                if result is not None:
                    return result
            raise BackendError("no usable audio after retries")


def _samples(value) -> np.ndarray:
    """Normalize either PCM-16 or float samples to [-1, 1].

    GPT-SoVITS returns int16 PCM from `tts.run`; treating those integers as
    floats makes every output clip into noise when it is written to disk.
    """
    data = np.asarray(value)
    if np.issubdtype(data.dtype, np.integer):
        data = data.astype(np.float32) / 32768.0
    else:
        data = data.astype(np.float32)
    return np.clip(data, -1.0, 1.0)


def _collect(result) -> tuple:
    """Accept both a (rate, samples) pair and the generator GPT-SoVITS returns."""
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], (int, float)):
        rate, samples = int(result[0]), _samples(result[1])
        return audio.to_mono(samples), rate

    pieces: list = []
    rate = 0
    for piece in result:
        if not isinstance(piece, tuple) or len(piece) != 2:
            continue
        piece_rate, piece_samples = int(piece[0]), _samples(piece[1])
        rate = piece_rate or rate
        pieces.append(piece_samples)
    if not pieces:
        raise BackendError("backend returned no audio")
    return audio.to_mono(np.concatenate(pieces)), rate or 32000


BACKEND = GptSovitsBackend
