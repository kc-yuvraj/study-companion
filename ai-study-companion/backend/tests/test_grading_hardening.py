"""Regression tests for grading hardening, units, comma parsing and BKT cap."""
from __future__ import annotations

import pytest

from app.assessment import grade as grade_mod
from app.assessment.grade import (
    GradingServiceError,
    _DONT_KNOW_RE,
    _GradeOut,
    _GradePoint,
    _enforce_quote_backed_points,
    _grade_numerical,
    _is_dont_know,
    _looks_like_gibberish,
    _parse_float,
    _quote_is_valid,
    grade_answer,
)
from app import db
from app.learner import profile as learner_profile
from app.learner.bkt import bkt_update
from app.schemas import QuestionFull

GIBBERISH_SCREENSHOT = (
    "First of all First of all First of all the First of all the Fun Function Function must "
    "Function must be Function must be Function must be Function must be Function must be Function "
    "must be contin Function must be contin Function must be continu Function must be continuous "
    "Function must be continuous Function must be continuous Function must be continuous Eco Eco "
    "is Eco is happen Eco is happening Eco is happening Eco is happening I Eco is happening ego "
    "Eco is happening ego Eco is happening ego Eco is happening ego is Eco is happening ego is "
    "happen Eco is happening ego is happening Eco is happening ego is happening Eco is happening"
)


def _short_q() -> QuestionFull:
    return QuestionFull(
        id="q_short_conditions",
        type="short",
        question="What three conditions must hold for a function f to be continuous at x = a?",
        answer="f(a) is defined, the limit exists, and the limit equals f(a).",
        rubric=[
            "f(a) is defined",
            "The limit as x approaches a exists",
            "The limit equals f(a)",
        ],
        explanation="Continuity at a point requires all three conditions.",
        topic="calc__limits",
        concept_ids=["calc__limits"],
        difficulty=1,
        source_chunk_ids=[],
    )


@pytest.mark.parametrize("answer", [
    "Natural selection explains adaptation.",
    "The signal passes through the low-pass filter.",
    "Conservation of energy holds in an isolated system.",
    "Na+ ions move across the membrane.",
    "A pass through the membrane is selective.",
])
def test_dont_know_regex_does_not_match_valid_words(answer):
    assert _DONT_KNOW_RE.search(answer) is None
    assert _is_dont_know(answer) is False


@pytest.mark.parametrize("answer", ["", "   ", "I don't know", "idk", "skip", "pass", "n/a", "not sure"])
def test_dont_know_regex_matches_only_whole_skip_replies(answer):
    assert _is_dont_know(answer) is True


def test_gibberish_gate_rejects_screenshot_copy():
    q = _short_q()
    assert _looks_like_gibberish(GIBBERISH_SCREENSHOT) is True
    for raw in ("bcdf ghjk lmnq", "aaaaaaaaaaaa", "???!!!"):
        assert _looks_like_gibberish(raw) is True
        score, correct, misc = grade_answer(q, raw)
        assert score == 0.0 and correct is False
        assert misc == "Please write a clear explanation in your own words."


def test_gibberish_gate_allows_real_answers():
    good = ("A function is continuous at x = a if f(a) is defined, the limit of f(x) as x "
            "approaches a exists, and that limit equals f(a).")
    assert _looks_like_gibberish(good) is False
    long_teach_back = (
        "Entropy measures how energy is dispersed among arrangements. The second law says "
        "the total entropy of an isolated system cannot decrease. A refrigerator is an open "
        "system: it uses electrical work and releases extra heat to the surroundings, so the "
        "total entropy of the system plus surroundings increases."
    )
    assert _looks_like_gibberish(long_teach_back) is False


def test_quote_verification_rejects_unsupported_or_reference_only_quotes():
    answer = "A function is continuous at a if f(a) is defined and the limit equals f(a)."
    points = [
        _GradePoint(present=1, quote="f(a) is defined"),                       # valid
        _GradePoint(present=1, quote="The limit as x approaches a exists"),    # not in answer
        _GradePoint(present=1, quote="the limit equals f(a)"),                 # valid
    ]
    assert _enforce_quote_backed_points(points, _short_q().rubric or [], answer) == [1, 0, 1]
    assert _quote_is_valid("f(a) is defined", answer) is True
    assert _quote_is_valid("not in this answer", answer) is False
    assert _quote_is_valid("the", answer) is False


def test_short_answer_live_path_uses_gen_and_requires_quotes(monkeypatch):
    q = _short_q()
    answer = "A function is continuous at a if f(a) is defined and the limit equals f(a)."
    calls = {}

    def fake_chat_json(prompt, model_cls, role="gen", **kwargs):
        calls["role"] = role
        return _GradeOut(
            points=[
                _GradePoint(present=1, quote="f(a) is defined"),
                _GradePoint(present=1, quote="the limit exists"),         # absent from answer
                _GradePoint(present=1, quote="the limit equals f(a)"),
            ],
            misconception=None,
        )

    monkeypatch.setattr(grade_mod, "llm_available", lambda role="gen": True)
    monkeypatch.setattr(grade_mod, "chat_json", fake_chat_json)
    score, correct, _ = grade_answer(q, answer)
    assert calls["role"] == "gen"
    assert score == pytest.approx(2 / 3)
    assert correct is True


def test_short_answer_live_path_gibberish_never_calls_llm(monkeypatch):
    called = {"n": 0}

    def fake_chat_json(*args, **kwargs):
        called["n"] += 1
        return _GradeOut(points=[], misconception=None)

    monkeypatch.setattr(grade_mod, "llm_available", lambda role="gen": True)
    monkeypatch.setattr(grade_mod, "chat_json", fake_chat_json)
    score, correct, _ = grade_answer(_short_q(), GIBBERISH_SCREENSHOT)
    assert score == 0.0 and correct is False and called["n"] == 0


def test_short_answer_llm_failure_raises_not_silent_zero(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(grade_mod, "llm_available", lambda role="gen": True)
    monkeypatch.setattr(grade_mod, "chat_json", boom)
    with pytest.raises(GradingServiceError):
        grade_answer(_short_q(), "f(a) is defined and the limit equals f(a).")


def test_numerical_wrong_number_is_zero_regardless_of_unit():
    q = QuestionFull(
        id="q_num_units", type="numerical", question="Delta U?", answer="400", unit="J",
        tolerance=0.02, explanation="", topic="thermo__laws",
        concept_ids=["thermo__energy"], difficulty=1, source_chunk_ids=[],
    )
    assert _grade_numerical(q, "999999")[0:2] == (0.0, False)
    assert _grade_numerical(q, "999999 J")[0:2] == (0.0, False)
    assert _grade_numerical(q, "999999 m")[0:2] == (0.0, False)
    assert _grade_numerical(q, "400")[0:2] == (0.5, False)
    assert _grade_numerical(q, "400 m")[0:2] == (0.5, False)
    assert _grade_numerical(q, "0.4")[0:2] == (0.0, False)
    assert _grade_numerical(q, "0.4 kJ")[0:2] == (1.0, True)
    assert _grade_numerical(q, "400 J")[0:2] == (1.0, True)


def test_comma_thousands_parsing():
    assert _parse_float("1,000") == 1000.0
    assert _parse_float("1,000 J") == 1000.0
    assert _parse_float("1,024.5") == 1024.5


def test_bkt_single_update_delta_is_capped():
    before = 0.29
    after = bkt_update(before, correct=True, qtype="short")
    assert after > before
    assert 0 < after - before <= 0.1500001
    # Multiple correct interactions can still climb over time.
    assert bkt_update(after, correct=True, qtype="short") > after


def test_single_word_whole_answer_quote_is_valid():
    assert _quote_is_valid("Entropy", "Entropy") is True
    assert _quote_is_valid("entropy", "Entropy.") is True
    assert _quote_is_valid("the", "The idea is entropy.") is False


def test_misconception_kept_on_partial_credit(monkeypatch):
    q = _short_q()
    misconception = "Thinks continuity only requires the limit to exist."

    def fake_chat_json(prompt, model_cls, role="gen", **kwargs):
        return _GradeOut(
            points=[
                _GradePoint(present=1, quote="f(a) is defined"),
                _GradePoint(present=0, quote=""),
                _GradePoint(present=1, quote="the limit equals f(a)"),
            ],
            misconception=misconception,
        )

    monkeypatch.setattr(grade_mod, "llm_available", lambda role="gen": True)
    monkeypatch.setattr(grade_mod, "chat_json", fake_chat_json)
    score, correct, misc = grade_answer(q, "f(a) is defined and the limit equals f(a).")
    assert score == pytest.approx(2 / 3)
    assert correct is True
    assert misc == misconception


def test_bkt_quiz_batch_delta_is_capped_per_concept():
    sid = "s_bkt_batch_cap_test"
    if db.get_student(sid) is None:
        db.create_student(sid, "BKT Batch Test", None, 60, {})
    concepts = {
        "thermo__entropy": {
            "name": "Entropy", "topic": "thermo__laws", "subject_id": "thermodynamics",
        }
    }
    learner_profile.ensure_student_rows(sid, concepts)
    start = float(db.get_mastery(sid)["thermo__entropy"]["p_known"])
    results = [
        {
            "question_id": f"q_batch_cap_{i}", "concept_ids": ["thermo__entropy"],
            "correct": True, "score": 1.0, "type": "short",
        }
        for i in range(4)
    ]
    changes = learner_profile.apply_quiz_results(sid, "qz_batch_cap", results, concepts)
    final = float(db.get_mastery(sid)["thermo__entropy"]["p_known"])
    assert 0 < final - start <= 0.1500001
    assert len(changes) == 1
    assert abs(changes[0].after - changes[0].before) <= 0.1500001
