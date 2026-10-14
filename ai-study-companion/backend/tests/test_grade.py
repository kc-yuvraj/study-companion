"""
tests/test_grade.py
Unit tests for question grading logic (MCQ, numerical, and short guardrails).
"""
from __future__ import annotations

from app.assessment.grade import grade_answer
from app.schemas import QuestionFull


def test_mcq_grading():
    q = QuestionFull(
        id="q_mcq_1",
        type="mcq",
        question="What is the unit of entropy?",
        options=[
            {"id": "A", "text": "J/K"},
            {"id": "B", "text": "Joules"},
            {"id": "C", "text": "Watts"},
            {"id": "D", "text": "Kelvin"},
        ],
        answer="A",
        explanation="Entropy is measured in Joules per Kelvin.",
        option_misconceptions={"B": "Confuses entropy with energy."},
        topic="thermodynamics",
        concept_ids=["entropy"],
        difficulty=1,
        source_chunk_ids=[],
    )

    # Correct answer
    score, correct, misc = grade_answer(q, "A")
    assert score == 1.0
    assert correct is True
    assert misc is None

    # Incorrect answer with tagged misconception
    score, correct, misc = grade_answer(q, "B")
    assert score == 0.0
    assert correct is False
    assert misc == "Confuses entropy with energy."


def test_numerical_grading():
    q = QuestionFull(
        id="q_num_1",
        type="numerical",
        question="Calculate efficiency for TH=600K, TC=300K.",
        answer="0.50",
        tolerance=0.02,
        explanation="Efficiency = 1 - 300/600 = 0.50",
        topic="thermodynamics",
        concept_ids=["carnot"],
        difficulty=2,
        source_chunk_ids=[],
    )

    # Exact match
    score, correct, _ = grade_answer(q, "0.50")
    assert correct is True
    assert score == 1.0

    # Within tolerance
    score, correct, _ = grade_answer(q, "0.505")
    assert correct is True

    # With units attached in student answer
    score, correct, _ = grade_answer(q, "0.50 %")
    assert correct is True

    # Out of tolerance
    score, correct, _ = grade_answer(q, "0.45")
    assert correct is False


def test_short_empty_guardrail():
    q = QuestionFull(
        id="q_short_1",
        type="short",
        question="Explain why entropy increases in isolated systems.",
        answer="Spontaneous processes move toward the macrostate with the highest number of microstates.",
        rubric=["spontaneous processes", "highest microstates"],
        explanation="Statistical definition of entropy.",
        topic="thermodynamics",
        concept_ids=["entropy"],
        difficulty=2,
        source_chunk_ids=[],
    )

    # Empty answer skips LLM and scores 0
    score, correct, misc = grade_answer(q, "")
    assert score == 0.0
    assert correct is False

    score, correct, misc = grade_answer(q, "I don't know")
    assert score == 0.0
    assert correct is False


if __name__ == "__main__":
    test_mcq_grading()
    test_numerical_grading()
    test_short_empty_guardrail()
    print("test_grade.py: ALL TESTS PASSED")
