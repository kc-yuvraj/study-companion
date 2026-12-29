"""Shared lightweight text matching helpers for offline/demo evaluation and grading.

Uses conservative synonym/math canonicalization so paraphrases and equivalent formulas
match rubric points, while unsupported or vague answers still score low.
"""
from __future__ import annotations

import math
import re

from app.services.text_norm import normalize_for_match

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
    "because", "since", "due", "thus", "therefore", "however", "although", "though",
    "using", "used", "uses", "use", "one", "two", "three", "make", "makes", "made", "i",
}

# Instructional lead-ins in rubric points ("Identifies...", "States...") are not content.
_RUBRIC_VERBS = {
    "identify", "identifies", "identified", "state", "states", "stated", "mention",
    "mentions", "mentioned", "explain", "explains", "explained", "describe",
    "describes", "described", "note", "notes", "noted", "connect", "connects",
    "connected", "define", "defines", "defined", "list", "lists", "listed", "show",
    "shows", "shown", "give", "gives", "given", "include", "includes", "included",
    "recognize", "recognizes", "recognise", "recognises", "indicate", "indicates",
    "name", "names", "named", "say", "says", "said", "correct", "corrects",
    "corrected", "explanation", "answer", "response",
}

_IRREGULAR = {
    "took": "take", "taken": "take", "ran": "run", "said": "say", "saw": "see",
    "seen": "see", "went": "go", "gone": "go", "found": "find", "thought": "think",
    "told": "tell", "gave": "give", "given": "give", "came": "come", "became": "become",
    "left": "leave", "felt": "feel", "kept": "keep", "began": "begin", "begun": "begin",
    "brought": "bring", "bought": "buy", "caught": "catch", "taught": "teach",
    "drank": "drink", "ate": "eat", "eaten": "eat", "wrote": "write", "written": "write",
    "heard": "hear", "held": "hold", "stood": "stand", "sat": "sit", "knew": "know",
    "known": "know", "grew": "grow", "grown": "grow", "drew": "draw", "drawn": "draw",
    "flew": "fly", "flown": "fly", "threw": "throw", "thrown": "throw",
    "rose": "increase", "risen": "increase", "fell": "decrease", "fallen": "decrease",
}

_MATH_SINGLE = set("abcdefghijklmnopqrstuvwxyz")

# Phrase-level canonicalization (applied to lowercase cleaned text, longest rules first).
_PHRASE_SYNONYMS: list[tuple[str, str]] = [
    (r"\bgibbs\s+free\s+energy\b", " free_energy gibbs_free_energy "),
    (r"\bhelmholtz\s+free\s+energy\b", " free_energy helmholtz_free_energy "),
    (r"\bfree\s+energy\b", " free_energy "),
    (r"\bsystem\s+plus\s+(?:its\s+)?surroundings\b", " system_surroundings surroundings "),
    (r"\b(?:below|under|less\s+than)\s+(?:zero|0)\b", " negative "),
    (r"\b(?:above|greater\s+than|more\s+than)\s+(?:zero|0)\b", " positive "),
    (r"\bgo(?:es)?\s+up\b|\bwent\s+up\b|\bincreas(?:e|es|ed|ing)\b|\bgrow(?:s|ing)?\b|\bgrew\b|\bgrown\b", " increase "),
    (r"\bgo(?:es)?\s+down\b|\bwent\s+down\b|\bdecreas(?:e|es|ed|ing)\b|\bdrop(?:s|ped|ping)?\b|\bfall(?:s|ing|en)?\b|\bfell\b|\breduc(?:e|es|ed|ing)\b|\blow(?:er|ers|ered|ering)\b", " decrease "),
    (r"\bon\s+its\s+own\b|\bby\s+itself\b|\bspontane(?:ous|ously)\b|\bfavou?rable\b|\bfeasible\b", " spontaneous "),
    (r"\benergy\s+dispersal\b|\bdispersal\s+of\s+energy\b|\bspread(?:s|ing)?\s+out\b|\bdispers(?:e|es|ed|ing|ion)?\b|\bdisorder\b|\brandomness\b", " dispersal "),
    (r"\bnumber\s+of\s+(?:ways|arrangements|microstates)\b|\bmicrostates?\b|\barrangements?\b|\barrang(?:e|es|ed|ing)\b", " arrangements "),
    (r"\bcannot\s+decrease\b|\bnever\s+decreases?\b|\bdoes\s+not\s+decrease\b|\bdoesn't\s+decrease\b|\bcannot\s+go\s+down\b|\bnever\s+go(?:es)?\s+down\b", " cannot_decrease "),
    (r"\bopen\s+systems?\b", " open_system "),
    (r"\bclosed\s+systems?\b", " closed_system "),
    (r"\belectrical\s+work\b|\belectric\s+work\b|\belectricity\b|\belectrical\b", " electrical_work work energy "),
    (r"\brefrigerat(?:or|ors|ion)\b|\bfridges?\b", " refrigerator "),
    (r"\bsurroundings?\b|\benvironments?\b|\boutside\b", " surroundings "),
    (r"\bthermal\s+energy\b|\bheat\s+energy\b", " heat "),
    (r"\bwork\s+input\b|\binput\s+work\b|\bwork\s+done\b|\binput\s+of\s+work\b", " work "),
    (r"\b(?:extra|excess|waste)\s+heat\b", " extra heat "),
    (r"\bdump(?:s|ed|ing)?\b|\bexpel(?:s|led|ling)?\b|\breleas(?:e|es|ed|ing)\b|\bemit(?:s|ted|ting)?\b", " release "),
    (r"\bexchang(?:e|es|ed|ing)\b", " exchange "),
    (r"\bdefin(?:e|es|ed|ing)\b|\bdefinition\b", " define "),
    (r"\btotal\b|\boverall\b|\bcombined\b", " total "),
    (r"\bwork\b", " work energy "),
    (r"\bheat\b", " heat "),
]


def norm_text(text: str) -> str:
    return normalize_for_match(text)


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", norm_text(text))


def _stem(token: str) -> str:
    # Cheap stemmer: enough for synonym tolerance in offline demo mode.
    if "_" in token:
        return token
    if len(token) > 5 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 4 and token.endswith("es"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s"):
        return token[:-1]
    return token


def canonical_text(text: str) -> str:
    """Cleaned lowercase text with symbols and common paraphrases canonicalized."""
    s = normalize_for_match(text)
    s = s.replace("δ", " delta ").replace("∆", " delta ")
    s = re.sub(r"\bdelta\s+g\b", " free_energy delta_g ", s)
    s = re.sub(r"\bdelta\s+h\b", " enthalpy delta_h ", s)
    s = re.sub(r"\bdelta\s+s\b", " entropy delta_s ", s)
    s = re.sub(r"\bdelta\s+u\b", " internal_energy delta_u ", s)
    s = re.sub(r"\bg\b", " free_energy g_symbol ", s)
    s = re.sub(r"\bnegative\b|\bminus\b", " negative ", s)
    s = re.sub(r"\bpositive\b", " positive ", s)
    for pattern, replacement in _PHRASE_SYNONYMS:
        s = re.sub(pattern, replacement, s)
    return s


def semantic_terms(text: str) -> set[str]:
    """Canonical content terms for paraphrase-tolerant semantic matching."""
    out: set[str] = set()
    for token in re.findall(r"[a-z0-9_]+", canonical_text(text)):
        if token in STOPWORDS or token in _RUBRIC_VERBS:
            continue
        if len(token) == 1 and not token.isdigit() and token not in _MATH_SINGLE:
            continue
        token = _IRREGULAR.get(token, token)
        out.add(_stem(token))
    return out


def content_stems(text: str) -> set[str]:
    return {_stem(w) for w in words(text) if len(w) > 2 and w not in STOPWORDS}


def keyword_hit(answer: str, keyword: str) -> bool:
    """True if a keyword/phrase (or its canonical synonyms) appears in the answer."""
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
    k_terms = semantic_terms(keyword)
    if not k_terms:
        return False
    a_terms = semantic_terms(answer)
    if len(k_terms) == 1:
        return next(iter(k_terms)) in a_terms
    hits = len(k_terms & a_terms)
    return hits >= math.ceil(len(k_terms) * 0.6)


def rubric_point_present(answer: str, point: str) -> bool:
    """Generous offline check that a rubric point is covered by a short answer."""
    k_terms = semantic_terms(point)
    if not k_terms:
        return False
    a_terms = semantic_terms(answer)
    hits = len(k_terms & a_terms)
    if len(k_terms) <= 2:
        required = 1
    else:
        required = max(2, math.ceil(len(k_terms) * 0.5))
    return hits >= required


def overlap_score(answer: str, reference: str) -> float:
    a, b = semantic_terms(answer), semantic_terms(reference)
    if not a or not b:
        return 0.0
    return len(a & b) / len(b)


def lexical_coverage(question: str, passage: str) -> tuple[float, int]:
    """Fraction and count of the question's content terms present in a passage."""
    q_terms = semantic_terms(question)
    if not q_terms:
        return 0.0, 0
    p_terms = semantic_terms(passage)
    matched = len(q_terms & p_terms)
    return matched / len(q_terms), matched
