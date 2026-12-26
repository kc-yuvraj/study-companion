"""Shared lightweight text matching helpers for offline/demo evaluation."""
from __future__ import annotations

import math
import re

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "then", "than", "so", "because",
    "of", "to", "in", "on", "at", "for", "from", "by", "with", "about", "as",
    "is", "are", "was", "were", "be", "been", "being", "it", "its", "this", "that",
    "these", "those", "can", "could", "should", "would", "will", "shall", "may",
    "might", "must", "do", "does", "did", "done", "have", "has", "had", "not",
    "no", "yes", "you", "your", "we", "our", "they", "their", "he", "she", "his",
    "her", "them", "there", "here", "when", "where", "which", "who", "what", "why",
    "how", "also", "into", "over", "under", "while", "during", "more", "most",
    "some", "any", "each", "other", "such", "only", "own", "same", "too", "very",
}


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", norm_text(text))


def _stem(token: str) -> str:
    # Cheap stemmer: enough for synonym tolerance in offline demo mode.
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 4 and token.endswith("es"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s"):
        return token[:-1]
    return token


def content_stems(text: str) -> set[str]:
    return {_stem(w) for w in words(text) if len(w) > 2 and w not in STOPWORDS}


def keyword_hit(answer: str, keyword: str) -> bool:
    """True if a keyword/phrase (or its stemmed content words) appears in answer."""
    a_norm = norm_text(answer)
    k_norm = norm_text(keyword)
    if not k_norm:
        return False
    if k_norm in a_norm:
        return True
    raw = words(k_norm)
    # Short/numeric keywords such as "3" or "x = 0": use whole-word checks.
    if raw and all(len(w) <= 2 or w in STOPWORDS for w in raw):
        return all(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", a_norm) for w in raw)
    k_tokens = [w for w in raw if len(w) > 2 and w not in STOPWORDS]
    if not k_tokens:
        return False
    a_stems = content_stems(answer)
    k_stems = {_stem(w) for w in k_tokens}
    if len(k_stems) == 1:
        return next(iter(k_stems)) in a_stems
    # Multi-word keywords: accept if most content stems are present.
    hits = len(k_stems & a_stems)
    return hits >= math.ceil(len(k_stems) * 0.6)


def rubric_point_present(answer: str, point: str) -> bool:
    """Generous offline check that a rubric point is covered by a short answer."""
    k_stems = content_stems(point)
    if not k_stems:
        return False
    a_stems = content_stems(answer)
    hits = len(k_stems & a_stems)
    threshold = max(1, math.ceil(len(k_stems) * 0.34))
    return hits >= threshold


def overlap_score(answer: str, reference: str) -> float:
    a, b = content_stems(answer), content_stems(reference)
    if not a or not b:
        return 0.0
    return len(a & b) / len(b)
