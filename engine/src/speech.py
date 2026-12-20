"""Text preparation: normalise, split for streaming, estimate duration.

GPT-SoVITS splits and prosodises on sentence punctuation, so punctuation is
kept while markdown, emoji and control characters are removed. The splitter is
source of playback boundaries. A backend can retry a failed piece in smaller
chunks, but must return the complete piece before playback advances.
"""

from __future__ import annotations

import functools
import re
import unicodedata

#: Letters, digits, CJK, kana, Hangul, apostrophes, spaces and sentence marks.
KEEP = re.compile(r"[^0-9A-Za-z\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af'’ ，。、！？；：,.!?;:…]+")

TERMINALS = "。！？!?；;…"
CLAUSES = "，,、：:"
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
_CJK_CHAR = rf"(?:{_CJK.pattern}|{_KANA.pattern}|{_HANGUL.pattern})"
_SENTENCE = re.compile(rf"(?<=[{TERMINALS}])|(?<=\.)(?=\s)")
_BREAK = re.compile(
    rf"{_SENTENCE.pattern}|(?<={_CJK_CHAR},)(?= *{_CJK_CHAR})"
)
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
    # NFKC turns a Chinese ellipsis into three periods. Treat a run as one
    # pause, including when a closing quote separates it from the next clause.
    folded = unicodedata.normalize("NFKC", text)
    return sanitize(re.sub(r"\.{3,}", "…", folded))


def _hard_split(part: str, limit: int) -> list[str]:
    """Keep words intact where possible and avoid orphaning a very short tail."""
    pieces: list[str] = []
    start = 0
    while len(part) - start > limit:
        end = start + limit
        cut = part.rfind(" ", start + 1, end + 1)
        if cut < 0:
            cut = end
            if len(part) - end < limit // 2 and any(c.isalnum() for c in part[end:]):
                cut = (start + len(part) + 1) // 2
        pieces.append(part[start:cut].strip())
        start = cut + 1 if part[cut] == " " else cut
    if start < len(part):
        pieces.append(part[start:].strip())
    return pieces


def _separate(left: str, right: str) -> bool:
    """Keep substantial clauses independent, whichever one comes first."""
    if left[-1] not in TERMINALS + ",":
        return False
    before, after = count_cjk(left), count_cjk(right)
    if before == 1 and left.endswith(","):
        # A lone interjection often produces only a click in isolation.
        return False
    return min(before, after) >= 4 or (min(before, after) > 0 and max(before, after) >= 6)


def split_parts(text: str, min_chars: int = 12, max_chars: int = 26) -> list[str]:
    """Cut a line into pieces that are cheap to stream.

    Check each substantial CJK clause independently of its neighbours.
    Prefer punctuation, merge small neighbours and balance long wordless runs.
    """
    if not text:
        return []
    cleaned = normalize(text)
    if not cleaned:
        return []

    clauses: list[str] = []
    for piece in _BREAK.split(cleaned):
        piece = piece.strip()
        if len(piece) <= max_chars:
            if piece:
                clauses.append(piece)
            continue
        start = 0
        for end, char in enumerate(piece, 1):
            if char in CLAUSES and end - start >= min_chars:
                clauses.append(piece[start:end].strip())
                start = end
        if start < len(piece):
            clauses.append(piece[start:].strip())

    merged: list[str] = []
    for clause in clauses:
        separator = " " if _LATIN.match(clause) else ""
        if (
            merged
            and min(len(merged[-1]), len(clause)) < min_chars
            and len(merged[-1]) + len(separator) + len(clause) <= max_chars
            and not _separate(merged[-1], clause)
        ):
            merged[-1] += separator + clause
            continue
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


def _split_runs(
    runs: list[tuple[str, str]], min_chars: int, max_chars: int
) -> list[tuple[str, str]]:
    parts = []
    for language, run in runs:
        # English takes roughly three letters per CJK character at equal
        # duration (see estimate_seconds). Keep the global 120-character cap.
        limit = min(120, max_chars * 3) if language == "en" else max_chars
        for part in split_parts(run, min_chars, limit):
            parts.append((part, language))
    return parts


def language_parts(
    text: str, min_chars: int = 12, max_chars: int = 26, *,
    lang: str = "auto", native_mixed: bool = False,
) -> list[tuple[str, str]]:
    """Reserve the auto tag for a mixed sentence the backend can speak in one pass."""
    if lang != "auto":
        return _split_runs([(lang, text)], min_chars, max_chars)
    runs = language_runs(text)
    if not native_mixed or len(runs) < 2:
        return _split_runs(runs, min_chars, max_chars)

    cleaned = normalize(text)
    parts = []
    for sentence in _SENTENCE.split(cleaned):
        sentence = sentence.strip()
        if not sentence:
            continue
        fragments = runs if sentence == cleaned else language_runs(sentence)
        # Keep the same streaming budget across scripts. A language switch
        # alone is not a reason to insert a pause or change the voice.
        units = 3 * count_cjk(sentence) + count_latin(sentence)
        if len(fragments) > 1 and len(sentence) <= 120 and units <= 3 * max_chars:
            parts.append((sentence, "auto"))
        else:
            parts.extend(_split_runs(fragments, min_chars, max_chars))
    return parts


def close_sentence(text: str, lang: str = "zh") -> str:
    """Give a synthesis part a terminal mark.

    A piece cut at a comma can make GPT-SoVITS emit a very short, quiet take;
    replacing that trailing clause mark with ``。`` keeps the model speaking to
    the end. Display text is unaffected.
    """
    cleaned = text.strip()
    if not cleaned:
        return ""
    if lang == "auto":
        # The English normalizer drops these marks at script boundaries.
        cleaned = re.sub(r"(?<=[A-Za-z])[:、]", ",", cleaned)
    if cleaned.endswith("…"):
        return cleaned[:-1] + ("." if lang == "en" else "。")
    if lang == "en" and cleaned.endswith("。"):
        return cleaned[:-1] + "."
    if cleaned[-1] in TERMINALS or cleaned.endswith("."):
        return cleaned
    if cleaned[-1] in CLAUSES:
        cleaned = cleaned[:-1].rstrip()
    return cleaned + ("." if lang == "en" else "。")


def count_cjk(text: str) -> int:
    return len(_CJK.findall(text)) + len(_KANA.findall(text)) + len(_HANGUL.findall(text))


def count_latin(text: str) -> int:
    return len(_LATIN.findall(text))


def estimate_seconds(text: str, *, minimum: float = 0.5) -> float:
    """A conservative lower bound for how long `text` should take to say.

    Renders that come back shorter than this are the known silent/collapsed
    takes, so the backend retries instead of shipping them.
    """
    cjk = count_cjk(text)
    latin = count_latin(text)
    return max(minimum, 0.7 * (0.24 * cjk + 0.075 * latin))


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
        "parts": len(language_parts(cleaned, native_mixed=True)),
        "lang": detect_lang(cleaned),
        "punctuation": len(_PUNCT.findall(cleaned)),
    }
