"""Text preparation: normalise, split for streaming, estimate duration.

GPT-SoVITS splits and prosodises on sentence punctuation, so punctuation is
kept while markdown, emoji and control characters are removed. The splitter is
the only thing that decides where a line becomes several synthesis calls: the
first piece plays while the rest are still rendering.
"""

from __future__ import annotations

import functools
import re
import unicodedata

#: Letters, digits, CJK, kana, Hangul, apostrophes, spaces and sentence marks.
KEEP = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af'’ ，。、！？；：,.!?;:…]+")

TERMINALS = "。！？!?；;…"
CLAUSES = "，,、：:"
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
_ALPHA = re.compile(r"[A-Za-z]")
_LATIN = re.compile(r"[0-9A-Za-z]")
_PUNCT = re.compile(r"[，。、！？；：,.!?;:…]")


def sanitize(text: str) -> str:
    """Drop symbols and markdown, keep words, spaces and sentence punctuation."""
    if not text:
        return ""
    cleaned = KEEP.sub(" ", text)
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"\s+([，。、！？；：,.!?;:…])", r"\1", cleaned)
    return cleaned.strip()


@functools.lru_cache(maxsize=1024)
def normalize(text: str) -> str:
    """NFKC-fold full-width forms, then sanitise. Pure, so it is cached."""
    if not text:
        return ""
    return sanitize(unicodedata.normalize("NFKC", text))


def _hard_split(part: str, limit: int) -> list[str]:
    """Split a part that has no usable punctuation, preferring a space break."""
    pieces: list[str] = []
    while len(part) > limit:
        cut = part.rfind(" ", limit // 2, limit + 1)
        if cut < limit // 2:
            cut = limit
        pieces.append(part[:cut].strip())
        part = part[cut:].strip()
    if part:
        pieces.append(part)
    return pieces


def split_parts(text: str, min_chars: int = 12, max_chars: int = 26) -> list[str]:
    """Cut a line into pieces that are cheap to stream.

    Sentence ends always split. A long sentence may additionally split at a
    comma once the piece is at least `min_chars`. Neighbouring pieces shorter
    than `min_chars` merge when the result still fits `max_chars`; anything
    left longer than `max_chars` is cut at a word boundary.
    """
    if not text:
        return []
    cleaned = normalize(text)
    if not cleaned:
        return []

    sentences: list[str] = []
    buffer = ""
    for index, char in enumerate(cleaned):
        buffer += char
        if char in TERMINALS or (char == "." and cleaned[index + 1:index + 2].isspace()):
            sentences.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        sentences.append(buffer.strip())

    clauses: list[str] = []
    for sentence in sentences:
        if len(sentence) <= max_chars or not any(mark in sentence for mark in CLAUSES):
            clauses.append(sentence)
            continue
        buffer = ""
        for char in sentence:
            buffer += char
            if char in CLAUSES and len(buffer) >= min_chars:
                clauses.append(buffer.strip())
                buffer = ""
        if buffer.strip():
            clauses.append(buffer.strip())

    merged: list[str] = []
    for clause in clauses:
        separator = " " if merged and _ALPHA.match(clause) else ""
        if (
            merged
            and (len(merged[-1]) < min_chars or len(clause) < min_chars)
            and len(merged[-1]) + len(separator) + len(clause) <= max_chars
        ):
            merged[-1] += separator + clause
        else:
            merged.append(clause)

    parts: list[str] = []
    for clause in merged:
        parts.extend(_hard_split(clause, max_chars) if len(clause) > max_chars else [clause])
    return [part for part in parts if any(char.isalnum() for char in part)]


def language_runs(text: str) -> list[tuple[str, str]]:
    """Split a line into ordered runs of the language each run should use.

    Kana makes a clause Japanese. A kanji-only clause is Japanese when it is
    followed by ``、`` and the next clause contains kana (the common
    ``仕事、頑張ろう`` shape); otherwise it is Chinese. Latin letters are English.
    Punctuation and digits stay with the run before them.
    """
    cleaned = normalize(text)
    if not cleaned:
        return []

    marks = set(TERMINALS + CLAUSES)
    spans: list[tuple[int, int]] = []
    start = 0
    for index, char in enumerate(cleaned):
        if char in marks:
            spans.append((start, index + 1))
            start = index + 1
    if start < len(cleaned):
        spans.append((start, len(cleaned)))

    labels: list[str | None] = [None] * len(cleaned)
    for index, (begin, end) in enumerate(spans):
        clause = cleaned[begin:end]
        has_kana = bool(_KANA.search(clause))
        next_has_kana = False
        if index + 1 < len(spans):
            next_begin, next_end = spans[index + 1]
            next_has_kana = bool(_KANA.search(cleaned[next_begin:next_end]))
        han_lang = "ja" if has_kana or (clause.rstrip().endswith("、") and next_has_kana) else "zh"
        for position in range(begin, end):
            char = cleaned[position]
            if _KANA.match(char):
                labels[position] = "ja"
            elif _CJK.match(char):
                labels[position] = han_lang
            elif _ALPHA.match(char):
                labels[position] = "en"
            elif _HANGUL.match(char):
                labels[position] = "zh"
            # digits, apostrophes, spaces and punctuation stay neutral

    runs: list[tuple[str, str]] = []
    current: str | None = None
    buffer: list[str] = []
    for char, label in zip(cleaned, labels):
        if label is None:
            buffer.append(char)
            continue
        if current is None:
            current = label
            buffer.append(char)
        elif label == current:
            buffer.append(char)
        else:
            piece = "".join(buffer).strip()
            if piece:
                runs.append((current, piece))
            buffer = [char]
            current = label
    piece = "".join(buffer).strip()
    if piece:
        runs.append((current or "zh", piece))
    return runs


def language_parts(
    text: str, min_chars: int = 12, max_chars: int = 26
) -> list[tuple[str, str]]:
    """Split a line into ``(part, language)`` pairs for per-language synthesis."""
    parts: list[tuple[str, str]] = []
    for language, run in language_runs(text):
        for part in split_parts(run, min_chars, max_chars):
            parts.append((part, language))
    return parts


def close_sentence(text: str) -> str:
    """Give a synthesis part a terminal mark.

    A piece cut at a comma can make GPT-SoVITS emit a very short, quiet take;
    replacing that trailing clause mark with ``。`` keeps the model speaking to
    the end. Display text is unaffected.
    """
    cleaned = text.strip()
    if not cleaned:
        return ""
    if cleaned[-1] in TERMINALS or cleaned.endswith("."):
        return cleaned
    if cleaned[-1] in CLAUSES:
        cleaned = cleaned[:-1].rstrip()
    return cleaned + "。"


def count_cjk(text: str) -> int:
    return len(_CJK.findall(text)) + len(_KANA.findall(text)) + len(_HANGUL.findall(text))


def count_latin(text: str) -> int:
    return len(_LATIN.findall(text))


def estimate_seconds(text: str) -> float:
    """A conservative lower bound for how long `text` should take to say.

    Renders that come back shorter than this are the known silent/collapsed
    takes, so the backend retries instead of shipping them.
    """
    cjk = count_cjk(text)
    latin = count_latin(text)
    return max(0.5, 0.7 * (0.24 * cjk + 0.075 * latin))


def detect_lang(text: str) -> str:
    """Best-effort language for reference-clip selection."""
    if _KANA.search(text):
        return "ja"
    if _HANGUL.search(text):
        return "ko"
    if _CJK.search(text):
        return "zh"
    return "en"


def text_lang(requested: str | None) -> str:
    """Map the plugin's `lang` onto a GPT-SoVITS `text_lang`."""
    value = (requested or "auto").lower()
    if value in {"zh", "en", "ja", "auto"}:
        return value
    return "auto"


def ref_lang(requested: str | None, text: str, available: set[str]) -> str:
    """Pick the reference sample language for this line."""
    wanted = (requested or "").lower()
    if wanted == "auto" or wanted not in available:
        wanted = detect_lang(text)
    if wanted in available:
        return wanted
    if "zh" in available:
        return "zh"
    return sorted(available)[0] if available else "zh"


def stats(text: str) -> dict[str, float | int]:
    """Small diagnostics block used by the settings page."""
    cleaned = normalize(text)
    return {
        "chars": len(cleaned),
        "cjk": count_cjk(cleaned),
        "latin": count_latin(cleaned),
        "seconds": round(estimate_seconds(cleaned), 2),
        "parts": len(split_parts(cleaned)),
        "lang": detect_lang(cleaned),
        "punctuation": len(_PUNCT.findall(cleaned)),
    }
