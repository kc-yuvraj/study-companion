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
from app.services.text_match import rubric_point_present

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
# Internal LLM output model
# ------------------------------------------------------------------ #

class _GradeOut(BaseModel):
    """LLM response for short-answer grading."""
    present: list[int]                  # 0 or 1 per rubric point
    misconception: Optional[str] = None


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #

_DONT_KNOW_PATTERNS: list[str] = [
    r"^\s*$",
    r"i\s+don'?t\s+know",
    r"i\s+do\s+not\s+know",
    r"no\s+idea",
    r"not\s+sure",
    r"idk",
    r"n/?a",
    r"^\s*\.\s*$",
    r"skip",
    r"pass",
]

_DONT_KNOW_RE = re.compile(
    "|".join(_DONT_KNOW_PATTERNS), re.IGNORECASE
)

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

    if not unit_text:
        return 0.5, False, f"Unit missing. Include the unit with your answer (expected {expected_unit})."

    student_q = _quantity(student_val, unit_text)
    key_q = _quantity(key_val, expected_unit)
    if student_q is None:
        return 0.5, False, f"Unrecognized unit '{unit_text}'. Expected a unit compatible with {expected_unit}."
    if key_q is None:
        # Key unit cannot be parsed — fall back to numeric comparison plus simple text check.
        same_unit = unit_text.lower().strip() == expected_unit.lower().strip()
        if not same_unit:
            return 0.5, False, f"Unit should be {expected_unit}."
        tol = max(q.tolerance * abs(key_val), 1e-6)
        correct = abs(student_val - key_val) <= tol
        return (1.0 if correct else 0.0), correct, None

    try:
        if not student_q.is_compatible_with(key_q):
            return 0.5, False, f"Unit mismatch. Expected a unit compatible with {expected_unit}."
        converted = float(student_q.to(key_q.units).magnitude)
    except Exception:
        return 0.5, False, f"Unit mismatch. Expected a unit compatible with {expected_unit}."

    tol = max(q.tolerance * abs(float(key_q.magnitude)), 1e-6)
    correct = abs(converted - float(key_q.magnitude)) <= tol
    if correct:
        return 1.0, True, None
    if abs(student_val - key_val) <= max(q.tolerance * abs(key_val), 1e-6):
        return 0.0, False, f"Check the unit conversion; the value does not match {expected_unit}."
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
        # Guard: empty / "I don't know" style responses -- no LLM call
        if _DONT_KNOW_RE.search(answer):
            logger.debug("grade_answer: short answer looks like 'don't know', skipping LLM")
            return 0.0, False, None

        rubric = q.rubric or []
        if not rubric:
            # No rubric defined -- treat the reference answer itself as one rubric point
            rubric = [q.answer]

        if not llm_available("fast"):
            present = [1 if rubric_point_present(answer, pt) else 0 for pt in rubric]
            score = sum(present) / len(rubric) if rubric else 0.0
            missing = [pt for pt, ok in zip(rubric, present) if not ok]
            misconception = ("Missing key idea(s): " + "; ".join(missing[:2])) if missing else None
            return score, score >= 0.6, misconception

        rubric_text = "\n".join(f"  {i + 1}. {pt}" for i, pt in enumerate(rubric))
        n = len(rubric)
        zero_one = ",".join(["0|1"] * n)
        prompt = (
            f"Question: {q.question}\n"
            f"Reference answer: {q.answer}\n"
            f"Rubric key points (score each 1=present, 0=absent):\n{rubric_text}\n\n"
            f"Student answer: {answer}\n\n"
            "For EACH rubric point decide if the student covers it (1) or not (0).\n"
            "Identify the main misconception if any, or null.\n"
            f'Return JSON exactly: {{"present":[{zero_one}],"misconception":"...or null"}}'
        )

        try:
            result: _GradeOut = chat_json(
                prompt,
                _GradeOut,
                role="fast",
                temperature=0.0,
            )
        except Exception as exc:
            logger.warning("grade_answer LLM call failed: %s", exc)
            return 0.0, False, None

        # Clamp each element to 0/1; pad or trim to match rubric length
        present = [max(0, min(1, int(v))) for v in result.present]
        if len(present) < n:
            present += [0] * (n - len(present))
        present = present[:n]

        score = sum(present) / n if n else 0.0
        correct = score >= settings.REFUSE_SCORE_THRESHOLD  # reuse threshold; 0.35 is fine
        # Override: require at least 60% of rubric points for "correct"
        correct = score >= 0.6
        return score, correct, result.misconception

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
