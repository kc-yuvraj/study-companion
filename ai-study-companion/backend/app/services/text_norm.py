"""Text cleanup helpers shared by ingestion, indexing, retrieval, and matching.

PDF text extraction and older datasets often contain UTF-8 sequences that were decoded
as Windows-1252/Latin-1 (for example ``Aliceâ€™s`` instead of ``Alice’s``), control
characters, ligatures, and non-breaking spaces. Normalizing these once at the model
boundary keeps the Qdrant payloads, BM25 tokens, reranker inputs, and lexical checks
consistent without rewriting stored user data on disk.
"""
from __future__ import annotations

import re
import unicodedata

_MOJIBAKE_MARKERS = ("Ã", "Â", "â€", "â\x80", "ï»¿", "\ufffd")

_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\u00ad": "",  # soft hyphen
    "\u200b": "",  # zero-width space
    "\u200c": "",
    "\u200d": "",
    "\ufeff": "",
    "\u00a0": " ",
}


def _mojibake_score(text: str) -> int:
    return sum(text.count(marker) for marker in _MOJIBAKE_MARKERS)


def repair_mojibake(text: str) -> str:
    """Undo common UTF-8-decoded-as-cp1252/latin-1 mojibake when it clearly improves text."""
    if not text:
        return text
    best = text
    best_score = _mojibake_score(text)
    if best_score == 0:
        return text
    for encoding in ("cp1252", "latin-1"):
        try:
            candidate = best.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        score = _mojibake_score(candidate)
        if score < best_score:
            best, best_score = candidate, score
    return best


def clean_extracted_text(text: str) -> str:
    """Normalize extracted PDF/slide/note text into clean searchable UTF-8."""
    if not text:
        return ""
    value = repair_mojibake(str(text))
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    for bad, good in _LIGATURES.items():
        value = value.replace(bad, good)
    # Drop remaining control characters except newline and tab.
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value)
    value = unicodedata.normalize("NFKC", value)
    # Use straight punctuation so BM25, the reranker, and display all agree.
    value = (
        value.replace("’", "'").replace("‘", "'")
        .replace("“", '"').replace("”", '"')
        .replace("–", "-").replace("—", "-")
    )
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r" *\n *", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def normalize_for_match(text: str) -> str:
    """Lowercase, cleaned text used for lexical coverage / overlap calculations."""
    return re.sub(r"\s+", " ", clean_extracted_text(text).lower()).strip()
