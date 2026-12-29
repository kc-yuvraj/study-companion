"""
app/assessment/grade.py
Grade student answers against the question key.

Supports three question types:
  - mcq       : exact option-id match
  - numerical : float comparison with configurable tolerance
  - short     : LLM rubric scoring
"""
from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Optional

from pydantic import BaseModel

from app.config import settings
from app.llm import chat_json, llm_available
from app.schemas import QuestionFull
from app.services.text_match import rubric_point_present, semantic_terms
from app.services.text_norm import clean_extracted_text

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
# Internal LLM output model
# ------------------------------------------------------------------ #

class _GradePoint(BaseModel):
    """One rubric point with the exact student quote that proves it."""
    present: int                         # 0 or 1
    quote: str = ""                      # verbatim substring from the student's answer


class _GradeOut(BaseModel):
    """Quote-backed LLM response for short-answer grading."""
    points: list[_GradePoint]
    misconception: Optional[str] = None


class GradingServiceError(RuntimeError):
    """Raised when LLM grading is unavailable or returns unusable output."""


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #

# These patterns are matched against the WHOLE stripped answer so words like
# "natural", "signal", "conservation", "Na+", or "low-pass filter" are never
# mistaken for a blank / skip / "n/a" reply.
_DONT_KNOW_PATTERNS: list[str] = [
    r"i\s+don'?t\s+know",
    r"i\s+do\s+not\s+know",
    r"i\s+don'?t\s+understand",
    r"don'?t\s+know",
    r"no\s+idea",
    r"no\s+clue",
    r"not\s+sure",
    r"idk",
    r"n\s*/?\s*a",
    r"skip",
    r"skip\s+(?:this|it)",
    r"pass",
    r"pass\s+(?:this|it)",
    r"unknown",
    r"none",
    r"nothing",
]
_DONT_KNOW_RE = re.compile(
    r"^(?:" + "|".join(_DONT_KNOW_PATTERNS) + r")[.!?…]*$",
    re.IGNORECASE,
)

_GIBBERISH_MESSAGE = "Please write a clear explanation in your own words."


def _is_dont_know(answer: str) -> bool:
    """True only for an empty answer or an exact whole-answer 'don't know' reply."""
    text = (answer or "").strip()
    if not text:
        return True
    return bool(_DONT_KNOW_RE.fullmatch(text))


def _looks_like_gibberish(answer: str) -> bool:
    """Reject obvious keyboard mash, repeated junk, or incoherent short answers.

    Deliberately conservative: real technical answers can contain repeated terms
    (e.g. 'limit' twice) or unusual words, so only strong signals trigger this.
    """
    text = (answer or "").strip()
    if len(text) < 3:
        return False

    low = text.lower()
    letters = re.findall(r"[a-z]+", low)
    ns = re.sub(r"\s+", "", low)

    # Repeated character runs (e.g. "aaaaaaaa", "sooooo") or almost no variety.
    if re.search(r"([a-z])\1{4,}", low):
        return True
    # Character variety only makes sense for a solid mash token; normal prose
    # (even long explanations) naturally has low character diversity.
    if not any(ch.isspace() for ch in low) and len(ns) >= 24 and len(set(ns)) / len(ns) < 0.16:
        return True

    # Mostly symbols / no real words.
    if len(letters) == 0:
        return True if len(text) >= 4 else False

    # Mostly vowel-less tokens (e.g. "asdf qwer zxcv") -> keyboard mash.
    vowelless = [t for t in letters if len(t) >= 3 and not re.search(r"[aeiouy]", t)]
    if vowelless and len(vowelless) * 2 >= len(letters):
        return True

    # No spaces and a very long single token with low vowel density -> mash.
    if len(letters) == 1 and len(letters[0]) >= 30:
        token = letters[0]
        vowel_ratio = sum(ch in "aeiouy" for ch in token) / len(token)
        if vowel_ratio < 0.2:
            return True

    # Single long token that uses consonants only (keyboard mash like "asdfghjkl").
    for token in letters:
        if len(token) >= 8:
            vowel_ratio = sum(ch in "aeiouy" for ch in token) / len(token)
            longest_consonants = max((len(m.group(0)) for m in re.finditer(r"[^aeiouy]+", token)), default=0)
            if vowel_ratio < 0.16 and longest_consonants >= 6:
                return True

    # Very low lexical diversity in a multi-word answer (copy/repeat junk).
    if len(letters) >= 8:
        unique_ratio = len(set(letters)) / len(letters)
        most_common = max(letters.count(w) for w in set(letters))
        if unique_ratio < 0.34 or most_common / len(letters) > 0.38:
            return True

    # Repeated two-word chunks ("function must function must ...").
    if len(letters) >= 12:
        bigrams = list(zip(letters, letters[1:]))
        top_bigram = max(bigrams.count(b) for b in set(bigrams))
        if top_bigram / len(bigrams) > 0.22:
            return True

    return False


def _normalize_for_quote(text: str) -> str:
    """Case/whitespace-insensitive normalisation for verifying LLM evidence quotes."""
    cleaned = clean_extracted_text(text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned.strip(" .,;:!?\"'`")


def _quote_is_valid(quote: str, answer: str) -> bool:
    """A quote must be grounded in the student's answer and substantive enough to prove a point.

    Exact (normalized) substrings pass immediately. A lightly reordered/inflected quote also
    passes when almost all of its canonical content terms and every number occur in the answer,
    which avoids penalizing a correct paraphrase because the model normalized punctuation or
    grammar. Unsupported or reference-only quotes still fail.
    """
    q = _normalize_for_quote(quote)
    a = _normalize_for_quote(answer)
    if not q or not a:
        return False
    words = re.findall(r"[a-z0-9]+", q)
    # Do not let one-word/keyword echoes count as proof, but allow a
    # substantive one-word answer when the quote is the whole answer.
    if len(words) < 2:
        return q in a and (len(q) >= 8 or (q == a and len(a) >= 3))
    if q in a:
        return True
    q_terms = semantic_terms(quote)
    a_terms = semantic_terms(answer)
    if len(q_terms) < 2:
        return False
    q_nums = set(re.findall(r"\d+(?:\.\d+)?", q))
    a_nums = set(re.findall(r"\d+(?:\.\d+)?", a))
    if not q_nums.issubset(a_nums):
        return False
    matched = len(q_terms & a_terms)
    return matched >= 2 and matched / len(q_terms) >= 0.8


def _enforce_quote_backed_points(points: list[_GradePoint], rubric: list[str], answer: str) -> list[int]:
    """Force present=0 for any rubric point without a valid verbatim quote from the answer."""
    present: list[int] = []
    for i in range(len(rubric)):
        if i >= len(points):
            present.append(0)
            continue
        pt = points[i]
        supported = int(pt.present) == 1 and _quote_is_valid(pt.quote, answer)
        present.append(1 if supported else 0)
    return present

# Patterns for scientific notation:  2.3e4  |  2.3x10^4  |  2.3*10^4
_SCI_CROSS = re.compile(
    r"([+-]?\d+(?:\.\d+)?)\s*[x*]\s*10\s*\^?\s*([+-]?\d+)",
    re.IGNORECASE,
)
# Also handle unicode cross: 2.3x10^4 (covers ASCII x already above)
_SCI_UNICODE = re.compile(
    r"([+-]?\d+(?:\.\d+)?)\s*\u00d7\s*10\s*\^?\s*([+-]?\d+)",
)
# Strip trailing unit labels after the number (e.g. "9.8 m/s^2")
_NUM_RE = re.compile(r"([+-]?\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?)")


def _parse_float(raw: str) -> Optional[float]:
    """
    Parse a numeric value from a student's free-text answer.

    Handles:
      - plain floats / ints
      - comma-thousands separators (1,024.5)
      - scientific notation: 2.3e4, 2.3E4
      - cross notation: 2.3x10^4, 2.3*10^4, 2.3x10^4 (unicode times)
    Returns None on failure.
    """
    text = raw.strip()

    # Try unicode times notation first (e.g. 2.3x10^4 with actual x char)
    m = _SCI_UNICODE.search(text)
    if m:
        try:
            return float(m.group(1)) * (10 ** float(m.group(2)))
        except ValueError:
            pass

    # Try ASCII cross / * notation
    m = _SCI_CROSS.search(text)
    if m:
        try:
            return float(m.group(1)) * (10 ** float(m.group(2)))
        except ValueError:
            pass

    # Find first numeric token, remove commas
    m2 = _NUM_RE.search(text)
    if m2:
        try:
            return float(m2.group(1).replace(",", ""))
        except ValueError:
            pass

    return None


def _extract_value_and_unit(raw: str) -> tuple[Optional[float], str]:
    """Split a numerical answer into a numeric value and a trailing/leading unit."""
    text = raw.strip().replace("−", "-").replace("–", "-").replace("×", "x")
    if not text:
        return None, ""
    m = _SCI_UNICODE.search(text) or _SCI_CROSS.search(text)
    if m:
        value = float(m.group(1)) * (10 ** float(m.group(2)))
    else:
        m = re.search(r"[+-]?\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?", text)
        if not m:
            return None, ""
        try:
            value = float(m.group(0).replace(",", ""))
        except ValueError:
            return None, ""
    unit = (text[:m.start()] + " " + text[m.end():]).strip()
    unit = re.sub(r"^[=:,\s]+|[=:,\s]+$", "", unit)
    unit = unit.strip("()[]{}")
    return value, unit


@lru_cache(maxsize=1)
def _ureg():
    """Pint unit registry. Returns None if pint is unavailable."""
    try:
        import pint
        return pint.UnitRegistry()
    except Exception:
        return None


def _quantity(value: float, unit: str):
    ureg = _ureg()
    if ureg is None or not unit:
        return None
    try:
        # Common aliases that pint does not always parse from plain text.
        aliases = {
            "%": "percent", "percent": "percent", "percentage": "percent",
            "°c": "degC", "celsius": "degC", "℃": "degC",
            "kelvin": "K", "joules": "J", "joule": "J", "j": "J",
            "j/k": "J/K", "j/mol": "J/mol", "j/(mol k)": "J/(mol*K)",
            "j/(mol·k)": "J/(mol*K)", "j mol-1 k-1": "J/(mol*K)",
        }
        cleaned = re.sub(r"\s+", " ", unit).strip()
        # Normalize "J / (mol K)" -> "J/(mol*K)" only for comparison; pint handles most others.
        cleaned = aliases.get(cleaned.lower(), cleaned)
        if "/" in cleaned and "(" not in cleaned:
            left, right = cleaned.split("/", 1)
            right_parts = right.split()
            if len(right_parts) > 1:
                cleaned = f"{left}/({'*'.join(right_parts)})"
        return ureg.Quantity(value, cleaned)
    except Exception:
        return None


def _grade_numerical(q: QuestionFull, raw: str) -> tuple[float, bool, Optional[str]]:
    student_val, unit_text = _extract_value_and_unit(raw)
    if student_val is None:
        return 0.0, False, "Could not find a number. Enter the value and unit, e.g. 400 J."
    key_val = _parse_float(q.answer)
    if key_val is None:
        logger.warning("grade_answer: unparseable key answer %r for question %s", q.answer, q.id)
        return 0.0, False, None
    expected_unit = (q.unit or "").strip()

    # Legacy/unitless questions: old tolerance behavior.
    if not expected_unit:
        tol = max(q.tolerance * abs(key_val), 1e-6)
        correct = abs(student_val - key_val) <= tol
        return (1.0 if correct else 0.0), correct, None

    unit_text = unit_text.strip()
    raw_tol = max(q.tolerance * abs(key_val), 1e-6)
    raw_number_matches = abs(student_val - key_val) <= raw_tol

    # Right number but no unit -> partial credit only. Wrong number -> zero.
    if not unit_text:
        if raw_number_matches:
            return 0.5, False, f"Unit missing. Include the unit with your answer (expected {expected_unit})."
        return 0.0, False, f"Numerical value is off. Recheck the calculation and include the unit ({expected_unit})."

    student_q = _quantity(student_val, unit_text)
    if student_q is None:
        if raw_number_matches:
            return 0.5, False, f"Unrecognized unit '{unit_text}'. Expected a unit compatible with {expected_unit}."
        return 0.0, False, f"Numerical value is off and the unit '{unit_text}' is not recognized (expected {expected_unit})."

    key_q = _quantity(key_val, expected_unit)
    if key_q is None:
        # Expected unit cannot be parsed by pint: fall back to a strict same-unit check.
        same_unit = unit_text.lower() == expected_unit.lower()
        if raw_number_matches and same_unit:
            return 1.0, True, None
        if raw_number_matches:
            return 0.5, False, f"Unit should be {expected_unit}."
        return 0.0, False, f"Numerical value is off. Recheck the calculation and unit ({expected_unit})."

    try:
        compatible = student_q.is_compatible_with(key_q)
    except Exception:
        compatible = False
    if not compatible:
        if raw_number_matches:
            return 0.5, False, f"Unit mismatch. Expected a unit compatible with {expected_unit}."
        return 0.0, False, f"Numerical value is off and the unit should be compatible with {expected_unit}."

    try:
        converted = float(student_q.to(key_q.units).magnitude)
    except Exception:
        if raw_number_matches:
            return 0.5, False, f"Unit mismatch. Expected a unit compatible with {expected_unit}."
        return 0.0, False, f"Numerical value is off and the unit should be compatible with {expected_unit}."

    tol = max(q.tolerance * abs(float(key_q.magnitude)), 1e-6)
    if abs(converted - float(key_q.magnitude)) <= tol:
        return 1.0, True, None
    return 0.0, False, f"Numerical value is off. Recheck the calculation and unit ({expected_unit})."


# ------------------------------------------------------------------ #
# Public API
# ------------------------------------------------------------------ #

def grade_answer(
    q: QuestionFull,
    answer: str,
) -> tuple[float, bool, Optional[str]]:
    """
    Grade a student answer against the question key.

    Parameters
    ----------
    q      : Full question with answer key, rubric, tolerances, etc.
    answer : Raw student answer string.

    Returns
    -------
    (score, correct, misconception)
      score        : float 0.0 - 1.0 (partial credit for short answers)
      correct      : bool  (True if score >= 0.6 for short, exact for others)
      misconception: str | None  -- hint about the error used for feedback
    """
    qtype = q.type

    # ---------------------------------------------------------------- #
    # MCQ
    # ---------------------------------------------------------------- #
    if qtype == "mcq":
        student = answer.strip().upper()
        key = q.answer.strip().upper()
        if student == key:
            return 1.0, True, None
        # Wrong -- look up misconception by original casing or uppercased key
        misconception = (
            q.option_misconceptions.get(answer.strip())
            or q.option_misconceptions.get(student)
            or None
        )
        return 0.0, False, misconception

    # ---------------------------------------------------------------- #
    # Numerical
    # ---------------------------------------------------------------- #
    if qtype == "numerical":
        return _grade_numerical(q, answer)

    # ---------------------------------------------------------------- #
    # Short answer
    # ---------------------------------------------------------------- #
    if qtype == "short":
        answer = (answer or "").strip()
        # Guard: empty / exact "I don't know" replies -- no LLM call.
        if _is_dont_know(answer):
            logger.debug("grade_answer: short answer is blank / 'don't know', skipping LLM")
            return 0.0, False, None

        # Guard: obvious nonsense / copied repetition -- no LLM call.
        if _looks_like_gibberish(answer):
            logger.info("grade_answer: rejected gibberish short answer (len=%d)", len(answer))
            return 0.0, False, _GIBBERISH_MESSAGE

        rubric = q.rubric or []
        if not rubric:
            # No rubric defined -- treat the reference answer itself as one rubric point
            rubric = [q.answer]

        if not llm_available("gen"):
            present = [1 if rubric_point_present(answer, pt) else 0 for pt in rubric]
            score = sum(present) / len(rubric) if rubric else 0.0
            missing = [pt for pt, ok in zip(rubric, present) if not ok]
            misconception = ("Missing key idea(s): " + "; ".join(missing[:2])) if missing else None
            return score, score >= 0.6, misconception

        rubric_text = "\n".join(f"  {i + 1}. {pt}" for i, pt in enumerate(rubric))
        n = len(rubric)
        prompt = (
            f"Question: {q.question}\n"
            f"Reference answer: {q.answer}\n"
            f"Rubric key points:\n{rubric_text}\n\n"
            f"Student answer:\n{answer}\n\n"
            "Grade the MEANING of the student's answer, not its exact wording. For every rubric point, return one object:\n"
            '  {"present": 0 or 1, "quote": "<exact verbatim quote from the Student answer>"}\n\n'
            "GRADING RULES:\n"
            "- Judge whether the student's answer expresses the IDEA in the rubric point. Accept correct paraphrases, common synonyms, simpler wording, and mathematically equivalent statements or formulas (for example 'below zero' = 'negative', 'on its own' = 'spontaneous', 'overall disorder goes up' = 'total entropy increases', or a rearranged but equivalent equation). Do not require the reference answer's vocabulary.\n"
            "- If present=1, quote MUST be copied word-for-word from the Student answer (not the reference answer, not paraphrased in the quote field).\n"
            "- The quoted words must genuinely support the rubric point, not merely contain a keyword or repeat the question without explaining it.\n"
            "- If the answer is repetitive, incoherent, off-topic, nonsensical, or just lists technical terms without a clear explanation, set present=0 for every point.\n"
            "- If a rubric point is absent, missing a required cause/effect, or only a bare keyword with no supporting explanation, set present=0 and quote=\"\".\n"
            "- Return exactly one object per rubric point, in the same order.\n"
            "Also identify the main misconception if any, or null.\n"
            'Return JSON exactly: {"points":[{"present":0,"quote":""}, ...],"misconception":"...or null"}'
        )

        try:
            result: _GradeOut = chat_json(
                prompt,
                _GradeOut,
                role="gen",
                system=(
                    "You are a fair, strict grading assistant. Judge the student's meaning against each "
                    "rubric point: accept correct paraphrases, synonyms, and equivalent formulas. Never "
                    "award a rubric point without a verbatim supporting quote from the student's answer. "
                    "Vague, unsupported, off-topic, or nonsensical answers must score zero."
                ),
                temperature=0.0,
            )
        except Exception as exc:
            logger.exception("Short-answer LLM grading failed: %s", exc)
            raise GradingServiceError(
                "Short-answer grading is temporarily unavailable. Please try again."
            ) from exc

        present = _enforce_quote_backed_points(result.points, rubric, answer)
        score = sum(present) / n if n else 0.0
        # Require at least 60% of rubric points for "correct".
        correct = score >= 0.6
        # Partial credit can still reveal a real misconception, so keep it.
        misconception = (result.misconception or "").strip() or None
        if not correct and not misconception:
            missing = [pt for pt, ok in zip(rubric, present) if not ok]
            misconception = ("Missing key idea(s): " + "; ".join(missing[:2])) if missing else None
        return score, correct, misconception

    logger.error("grade_answer: unknown question type %r", qtype)
    return 0.0, False, None


# ------------------------------------------------------------------ #
# Smoke test
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    import logging as _logging
    _logging.basicConfig(level=_logging.WARNING)

    _base: dict = dict(
        id="q_test0001",
        question="What is the SI unit of force?",
        topic="mechanics",
        concept_ids=["force"],
        difficulty=1,
        source_chunk_ids=["ck001"],
        explanation="Force is measured in Newtons.",
        verified=True,
    )

    # 1. MCQ correct
    mcq = QuestionFull(
        **_base,
        type="mcq",
        answer="B",
        options=[
            {"id": "A", "text": "Joule"},
            {"id": "B", "text": "Newton"},
            {"id": "C", "text": "Pascal"},
            {"id": "D", "text": "Watt"},
        ],
        option_misconceptions={
            "A": "Joule is energy, not force.",
            "C": "Pascal is pressure, not force.",
        },
    )
    score, correct, misc = grade_answer(mcq, "B")
    print(f"MCQ correct  : score={score}, correct={correct}, misconception={misc}")
    assert score == 1.0 and correct, "FAIL: MCQ correct"

    # 2. MCQ wrong
    score, correct, misc = grade_answer(mcq, "A")
    print(f"MCQ wrong    : score={score}, correct={correct}, misconception={misc}")
    assert score == 0.0 and not correct and misc is not None, "FAIL: MCQ wrong"

    # 3. Numerical correct (with units)
    num_q = QuestionFull(
        **_base,
        type="numerical",
        question="What is the acceleration due to gravity? (m/s^2)",
        answer="9.81",
        tolerance=0.01,
        unit="m/s^2",
    )
    score, correct, misc = grade_answer(num_q, "9.80 m/s^2")
    print(f"Numerical ok : score={score}, correct={correct}")
    assert correct, "FAIL: Numerical correct"

    score, correct, misc = grade_answer(num_q, "10.5 m/s^2")
    print(f"Numerical bad: score={score}, correct={correct}")
    assert not correct, "FAIL: Numerical wrong"

    # 4. Short -- guard (no LLM call)
    short_q = QuestionFull(
        **_base,
        type="short",
        question="Explain Newton's second law.",
        answer="Force equals mass times acceleration (F=ma).",
        rubric=["mentions F=ma", "mentions mass", "mentions acceleration"],
    )
    score, correct, misc = grade_answer(short_q, "i don't know")
    print(f"Short (guard): score={score}, correct={correct}")
    assert score == 0.0 and not correct, "FAIL: Short guard"

    # 5. Short -- LLM path (may warn if LLM unavailable)
    score, correct, misc = grade_answer(short_q, "F=ma: force equals mass times acceleration")
    print(f"Short (LLM)  : score={score}, correct={correct}, misc={misc}")
    # LLM may not be configured; just ensure function returns without exception

    print("PASS")
