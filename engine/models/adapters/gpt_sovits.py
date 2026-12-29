"""GPT-SoVITS inference (V5 Turbo and v2).

The heavy import (`torch`, the GPT-SoVITS tree) happens on first use, inside
`_build`, so `dafiyu doctor` and the CLI can report a missing environment
instead of crashing at import time.

Each piece is checked before playback. If the accelerated decoder stops early,
retry through the regular decoder before changing checkpoints.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from src import audio, speech
from src.backends import BackendError
from src.config import Config
from src.workspace import Sample, WorkspaceError, Voice

logger = logging.getLogger("dafiyu.backend.gpt_sovits")

NAME = "gpt-sovits"
TITLE = "GPT-SoVITS v5 Turbo"
DESCRIPTION = "Zero-shot and fine-tuned Chinese/Japanese/English voice cloning."

#: Model-scoped knobs. This list, not `src/config.py`, is the editable truth for
#: this model; values are stored beside this file as `gpt-sovits.json`.
OPTIONS = [
    {
        "key": "steps",
        "label": "采样步数",
        "type": "int",
        "default": 4,
        "min": 4,
        "max": 64,
        "step": 1,
        "help": "V5 Turbo 默认 4 步，步数越多越慢。v2 解码不使用此参数。",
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
        "label": "最大尝试次数",
        "type": "int",
        "default": 3,
        "min": 1,
        "max": 5,
        "step": 1,
        "help": "每组权重的尝试上限，含首次合成。异常短音频会切换解码方式。",
    },
]

STOCK_GPT = Path("GPT_SoVITS/pretrained_models/gsv-v2final-pretrained") / (
    "s1bert25hz-5kh-longer-epoch=12-step=369668.ckpt"
)
STOCK_SOVITS = Path("GPT_SoVITS/pretrained_models/gsv-v2final-pretrained") / "s2G2333k.pth"
DEFAULT_VERSION = "v5turbo"
#: (stock GPT, stock SoVITS, vocoder). v2 voices keep working when selected.
STOCKS = {
    "v5turbo": (
        Path("GPT_SoVITS/pretrained_models/s1v3.ckpt"),
        Path("GPT_SoVITS/pretrained_models/gsv-v5-pretrained/s2Gv5turbo.pth"),
        Path("GPT_SoVITS/pretrained_models/gsv-v5-pretrained/vocoder.pth"),
    ),
    "v2": (STOCK_GPT, STOCK_SOVITS, None),
}


_SIBLINGS: dict[str, object] = {}


def _english_data(tree: Path, work: Path) -> Path | None:
    """Use GPT-SoVITS' bundled NLTK resources without a network download."""
    for root in (tree / "nltk_data", tree / "runtime" / "nltk_data"):
        if (root / "corpora" / "cmudict.zip").is_file():
            return root
    bundle = tree / "nltk_data.zip"
    if not bundle.is_file():
        return None
    # NLTK can read the individual packages, but not an archive inside an archive.
    target = work / "nltk_data"
    names = ("corpora/cmudict.zip", "taggers/averaged_perceptron_tagger.zip",
             "taggers/averaged_perceptron_tagger_eng.zip")
    with zipfile.ZipFile(bundle) as archive:
        for name in names:
            member = f"nltk_data/{name}"
            if member not in archive.namelist():
                continue
            path = target / name
            if path.is_file() and path.stat().st_size == archive.getinfo(member).file_size:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_bytes(archive.read(member))
            os.replace(temporary, path)
    return target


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
    native_mixed = True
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
        self._version = DEFAULT_VERSION
        self._weights_key: tuple[str, str] | None = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._tts is not None

    def close(self) -> None:
        with self._lock:
            accel = getattr(self._tts, "t2s_accel", None)
            if accel is not None:
                accel.close()
            self._tts = None
            self._weights_key = None

    # --------------------------------------------------------------- training

    def prepare(
        self,
        workspace,
        *,
        dataset=None,
        experiment: str = "dafiyu",
        version: str = DEFAULT_VERSION,
        python: str | None = None,
    ):
        """Run the upstream preprocessing passes for a prepared dataset."""
        return _sibling("_gpt_sovits_prepare").prepare(
            workspace,
            backend_root=self.root,
            dataset=dataset,
            experiment=experiment,
            version=version,
            python=python or self.python,
        )

    def fit(
        self,
        workspace,
        voice_id: str,
        *,
        epochs_s2: int | None = None,
        epochs_s1: int | None = None,
        batch: int | None = None,
        version: str = DEFAULT_VERSION,
        lora_rank: int = 32,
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
            version=version,
            lora_rank=lora_rank,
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

    def _stock(self, version: str) -> tuple[Path, Path, Path | None]:
        try:
            gpt, sovits, vocoder = STOCKS[version]
        except KeyError as error:
            raise BackendError(
                f"unsupported GPT-SoVITS version {version!r}; expected {', '.join(STOCKS)}"
            ) from error
        return self.tree / gpt, self.tree / sovits, (self.tree / vocoder if vocoder else None)

    def weight_pair(self, voice: Voice, version: str, model: str) -> tuple[Path, Path]:
        """Fine-tuned pair when complete, otherwise the stock pair for that version."""
        try:
            pair = voice.weights_for(version, model)
        except WorkspaceError as error:
            raise BackendError(str(error)) from error
        if pair is not None:
            return pair
        gpt, sovits, _ = self._stock(version)
        return gpt, sovits

    def check(self) -> list[str]:
        """Missing prerequisites, as human-readable lines."""
        return self.check_version(DEFAULT_VERSION)

    def check_version(self, version: str) -> list[str]:
        """Missing prerequisites for one GPT-SoVITS weight version."""
        missing: list[str] = []
        if not self.tree.is_dir():
            missing.append(f"GPT-SoVITS tree not found: {self.tree}")
            return missing
        for name in (
            "GPT_SoVITS/pretrained_models/chinese-hubert-base",
            "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large",
        ):
            if not (self.tree / name).exists():
                missing.append(f"missing {self.tree / name}")
        try:
            gpt, sovits, vocoder = self._stock(version)
        except BackendError as error:
            return missing + [str(error)]
        for path in (gpt, sovits, vocoder):
            if path is not None and not path.exists():
                missing.append(f"missing {path}")
        return missing

    def check_voice(self, voice: Voice, config: Config) -> list[str]:
        """Validate the checkpoints a voice asks this adapter to load."""
        try:
            pair = self.weight_pair(voice, config.version, config.model)
        except BackendError as error:
            return [str(error)]
        missing = [f"weights not found: {path}" for path in pair if not Path(path).is_file()]
        try:
            _, _, vocoder = self._stock(config.version)
        except BackendError as error:
            return missing + [str(error)]
        if vocoder is not None and not vocoder.is_file():
            missing.append(f"vocoder not found: {vocoder}")
        return missing

    # --------------------------------------------------------------- lifecycle

    def warm(self) -> None:
        """Load the model now instead of on the first spoken line."""
        with self._lock:
            self._build()

    def warm_voice(self, voice: Voice, config: Config) -> None:
        with self._lock:
            self._version = config.version
            pair = self.weight_pair(voice, config.version, config.model)
            self._activate(self._build(pair), *pair)

    def _build(self, pair: tuple[Path, Path] | None = None):
        if self._tts is not None:
            return self._tts
        missing = self.check_version(self._version)
        if missing:
            raise BackendError("; ".join(missing))

        python_path = str(self.tree)
        for entry in (python_path, str(self.tree / "GPT_SoVITS")):
            if entry not in sys.path:
                sys.path.insert(0, entry)

        gpt, sovits = pair or self._stock(self._version)[:2]
        is_half = self.device == "cuda"
        settings = {
            "device": self.device,
            "is_half": is_half,
            "version": self._version,
            "t2s_weights_path": str(gpt),
            "vits_weights_path": str(sovits),
            "cnhuhbert_base_path": str(self.pretrained / "chinese-hubert-base"),
            "bert_base_path": str(self.pretrained / "chinese-roberta-wwm-ext-large"),
        }
        work = (self.engine_root or self.tree) / "work"
        try:
            data = _english_data(self.tree, work)
            if data:
                import nltk

                if str(data) not in nltk.data.path:
                    nltk.data.path.append(str(data))
        except (OSError, zipfile.BadZipFile, ImportError) as error:
            logger.warning("English pronunciation data unavailable: %s", error)
        try:
            with _at_tree(self.tree):
                from TTS_infer_pack.TTS import TTS, TTS_Config

                # Upstream writes this file on every switch. Keep it out of the
                # model installation, which may also be in use by another app.
                work.mkdir(parents=True, exist_ok=True)
                tts_config = TTS_Config({"custom": settings})
                tts_config.configs_path = str(work / "tts_infer.yaml")

                class StreamingTTS(TTS):
                    # Upstream runs a full Python GC and flushes CUDA after
                    # every fragment. Reuse allocations during a burst of v2
                    # speech, retaining periodic cleanup and failure cleanup.
                    _last_cleanup = time.monotonic()

                    def empty_cache(self):
                        if (
                            self.configs.version != "v2"
                            or sys.exc_info()[0] is not None
                            or time.monotonic() - self._last_cleanup >= 10
                        ):
                            super().empty_cache()
                            self._last_cleanup = time.monotonic()

                self._tts = StreamingTTS(tts_config)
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
        previous = self._weights_key
        self._weights_key = None
        with _at_tree(self.tree):
            if not previous or previous[0] != key[0]:
                tts.init_t2s_weights(str(gpt))
            if not previous or previous[1] != key[1]:
                tts.init_vits_weights(str(sovits))
                # Reference features belong to the SoVITS encoder that produced them.
                tts.prompt_cache["ref_audio_path"] = None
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
        attempt_offset: int = 0,
    ) -> tuple | None:
        """Retry a short take without reloading the model or replaying its prefix."""
        options = self.options
        attempts = max(1, int(options.get("retries", 3)))
        seed = int(options.get("seed", -1))
        request = {
            "text_lang": text_lang,
            "ref_audio_path": str(reference.audio),
            "prompt_text": reference.text,
            "prompt_lang": prompt_lang,
            "top_k": int(options.get("top_k", 15)),
            "top_p": float(options.get("top_p", 0.9)),
            "temperature": float(options.get("temperature", 1.0)),
            "text_split_method": "cut0",
            "batch_size": 1,
            "speed_factor": config.speed,
            "return_fragment": False,
            "fragment_interval": 0.12,
            "repetition_penalty": float(options.get("repetition_penalty", 1.35)),
            "sample_steps": int(options.get("steps", 16)),
            "super_sampling": False,
        }
        for attempt in range(attempt_offset, attempts):
            # The accelerated v2 decoder can emit EOS after a single token.
            # Its ordinary decoder masks EOS for the first several tokens.
            accelerated = attempt == attempt_offset
            parts = [text]
            if not accelerated and attempt == attempts - 1:
                parts = _resegment(text, text_lang)
            rendered = []
            rate = None
            for index, part in enumerate(parts):
                inputs = dict(
                    request, text=part, parallel_infer=accelerated,
                    use_cuda_graph=accelerated, use_flash_attention=accelerated,
                    seed=-1 if seed == -1 else (seed + attempt + index) % (2**32),
                )
                try:
                    with _at_tree(self.tree):
                        samples, sr = _collect(tts.run(inputs))
                except Exception as error:
                    # Retrying configuration, file or model errors wastes the
                    # whole budget. Only short or silent takes are recoverable.
                    raise BackendError(f"{type(error).__name__}: {error}") from error
                if rate is not None and sr != rate:
                    raise BackendError("inconsistent sample rates within a phrase")
                rate = sr
                if not _usable(samples, sr, part, config.speed, text_lang):
                    # Recover a failed mixed sentence with explicit languages
                    # instead of repeatedly guessing the same boundaries.
                    if text_lang == "auto":
                        return None
                    break
                rendered.append(samples)
            else:
                return (rendered[0] if len(rendered) == 1 else np.concatenate(rendered)), rate
        return None

    def _recover_mixed(self, tts, text: str, voice: Voice, config: Config) -> tuple | None:
        """Spend the remaining attempts per run. Publish only a complete sentence."""
        parts = speech.language_parts(text, config.part_min, config.part_max)
        rendered = []
        rate = None
        for part, language in parts:
            sample = voice.sample(language)
            if not sample.exists or not sample.text.strip():
                raise BackendError(f"missing {sample.lang} reference audio or transcript")
            result = self._attempt(
                tts, text=speech.close_sentence(part, language), text_lang=language,
                reference=sample, prompt_lang=sample.lang, config=config, attempt_offset=1,
            )
            if result is None:
                return None
            audio_part, sr = result
            if rate is not None and sr != rate:
                raise BackendError("inconsistent sample rates within a mixed sentence")
            rendered.append(audio_part)
            rate = sr
        return np.concatenate(rendered), rate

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
            self._version = config.version
            gpt, sovits = self.weight_pair(voice, config.version, config.model)
            if not gpt.is_file() or not sovits.is_file():
                raise BackendError(f"weights not found: {gpt} / {sovits}")

            tts = self._build((gpt, sovits))
            # Only switch the GPT component if ordinary decoding also failed.
            candidates = [gpt]
            stock = self._stock(config.version)[0]
            if gpt != stock and stock.is_file():
                candidates.append(stock)
            for checkpoint in candidates:
                if checkpoint != gpt:
                    logger.warning("retrying with stock GPT and the selected SoVITS weights")
                self._activate(tts, checkpoint, sovits)
                result = self._attempt(
                    tts, text=text, text_lang=text_lang, reference=reference,
                    prompt_lang=prompt_lang, config=config,
                )
                if result is None and text_lang == "auto" and int(self.options.get("retries", 3)) > 1:
                    result = self._recover_mixed(tts, text, voice, config)
                if result is not None:
                    return result
            raise BackendError("speech was silent or too short after all attempts")


def _usable(samples: np.ndarray, rate: int, text: str, speed: float, lang: str = "zh") -> bool:
    """Ignore edge silence and cap the contribution of internal pauses."""
    if not samples.size or rate <= 0:
        return False
    # A click before a long silence must not make a few closing syllables
    # count as the entire clause. Allow normal short pauses between words.
    frame = max(1, round(rate * 0.02))
    peaks = np.maximum.reduceat(np.abs(samples), np.arange(0, len(samples), frame))
    level = float(peaks.max())
    if not np.isfinite(level) or level < 0.01:
        return False
    active = np.flatnonzero(peaks >= level * 0.02)
    gaps = (np.diff(active) - 1) * frame
    end = min((active[-1] + 1) * frame, len(samples))
    span = (end - active[0] * frame - np.maximum(gaps - 0.2 * rate, 0).sum()) / rate
    # A fluent standalone Chinese clause can run at seven syllables/sec.
    # Keep the stricter guard for mixed runs, very short words and compound
    # phrases where one clause could mask the loss of another.
    body = text.rstrip(speech.TERMINALS + ".")
    if lang == "zh" and len(body) >= 4 and speech.count_cjk(body) == len(body):
        need = len(body) / (7 * speed)
    else:
        need = speech.estimate_seconds(text, minimum=0.16) / speed
        # Kana and kanji counts only approximate spoken length. Allow a
        # small margin for fluent Japanese, bounded even on long phrases.
        if lang == "ja" and speech.count_cjk(body) >= 6:
            need -= min(0.12, need * 0.05)
    if span < need:
        logger.warning("speech span %.2fs below %.2fs; peak %.3f", span, need, level)
        return False
    return True


def _resegment(text: str, lang: str) -> list[str]:
    """One bounded split for a failed take. Keep both halves or neither."""
    middle = len(text) // 2
    cuts = [i + 1 for i, c in enumerate(text) if c in speech.CLAUSES + speech.TERMINALS or c.isspace()]
    cuts = [i for i in cuts if any(c.isalnum() for c in text[:i]) and any(c.isalnum() for c in text[i:])]
    if cuts:
        cut = min(cuts, key=lambda i: abs(i - middle))
    elif (
        speech.count_cjk(text[:middle]) >= 4
        and speech.count_cjk(text[middle:]) >= 4
        and speech.count_cjk(text[middle - 1:middle + 1]) == 2
    ):
        # Use the same tokenizer as the installed GPT-SoVITS Chinese front
        # end. Avoid cutting compounds such as 早上 and 笔记本 in half.
        if lang == "zh" and "jieba_fast" in sys.modules:
            boundaries = [end for _, _, end in sys.modules["jieba_fast"].tokenize(text)
                          if speech.count_cjk(text[:end]) >= 3 and speech.count_cjk(text[end:]) >= 3]
            if not boundaries:
                return [text]
            cut = min(boundaries, key=lambda i: abs(i - middle))
        else:
            cut = middle
    else:
        return [text]
    return [speech.close_sentence(half.strip(), lang) for half in (text[:cut], text[cut:])]


def _samples(value) -> np.ndarray:
    """Normalize either PCM-16 or float samples to [-1, 1].

    GPT-SoVITS returns int16 PCM from `tts.run`; treating those integers as
    floats makes every output clip into noise when it is written to disk.
    """
    data = np.asarray(value)
    if np.issubdtype(data.dtype, np.integer):
        data = data.astype(np.float32)
        data /= 32768.0
    else:
        data = data.astype(np.float32)
        if not np.isfinite(data).all():
            raise BackendError("non-finite GPT-SoVITS samples")
    return np.clip(data, -1.0, 1.0, out=data)


def _collect(result) -> tuple:
    """Accept both a (rate, samples) pair and the generator GPT-SoVITS returns."""
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], (int, float)):
        result = (result,)

    pieces: list = []
    rate = 0
    for piece in result:
        if not isinstance(piece, tuple) or len(piece) != 2:
            raise BackendError("invalid GPT-SoVITS audio fragment")
        piece_rate, piece_samples = int(piece[0]), _samples(piece[1])
        if piece_rate <= 0 or (rate and rate != piece_rate):
            raise BackendError("inconsistent GPT-SoVITS sample rates")
        rate = piece_rate
        pieces.append(audio.to_mono(piece_samples))
    if not pieces:
        raise BackendError("backend returned no audio")
    return (pieces[0] if len(pieces) == 1 else np.concatenate(pieces)), rate


BACKEND = GptSovitsBackend
