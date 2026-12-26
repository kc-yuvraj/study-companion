"""
app/api/quiz.py
Quiz endpoints: create, submit, report.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from app.schemas import QuizCreate, QuizOut, SubmitIn, SubmitOut, Report
from app import db
from app.assessment.select import build_quiz
from app.assessment.report import build_report
from app.assessment.grade import grade_answer
from app.learner import profile as learner_profile
from app.retrieval.index import get_index

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/quiz", response_model=QuizOut)
async def create_quiz(req: QuizCreate) -> QuizOut:
    """Create a quiz (select questions from the bank)."""
    student = db.get_student(req.student_id)
    if student is None:
        raise HTTPException(status_code=404, detail=f"Student {req.student_id} not found.")
    try:
        return build_quiz(req)
    except Exception as exc:
        logger.exception("Quiz creation error")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/quiz/{quiz_id}/submit", response_model=SubmitOut)
async def submit_quiz(quiz_id: str, body: SubmitIn) -> SubmitOut:
    """Submit answers, grade them, update mastery, return feedback."""
    quiz = db.get_quiz(quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail=f"Quiz {quiz_id} not found.")
    if quiz.get("submitted"):
        raise HTTPException(status_code=409, detail="Quiz already submitted.")

    index = get_index()
    student_id = quiz["student_id"]
    answer_map = {a.question_id: a for a in body.answers}

    from app.schemas import FeedbackItem, MasteryChange, SubmitOut, Citation

    feedback_items: list[FeedbackItem] = []
    results_for_bkt: list[dict] = []
    n_correct = 0
    total_score = 0.0

    for qid in quiz["question_ids"]:
        q = db.get_question(qid)
        if q is None:
            continue
        ans_in = answer_map.get(qid)
        student_answer = ans_in.answer if ans_in else ""
        time_taken = ans_in.time_taken_s if ans_in else None

        score, correct, misconception = grade_answer(q, student_answer)
        if correct:
            n_correct += 1
        total_score += score

        # Build citations from source_chunk_ids
        citations: list[Citation] = []
        for n_idx, cid in enumerate(q.source_chunk_ids[:3], start=1):
            chunk = index.get_chunk(cid)
            if chunk is None:
                continue
            from app.retrieval.answer import _open_url
            snippet = chunk.text[:220]
            citations.append(Citation(
                n=n_idx, chunk_id=cid, source=chunk.source,
                source_title=chunk.source_title, type=chunk.type,
                location=chunk.location, snippet=snippet,
                open_url=_open_url(chunk),
                image_url=f"/media/{chunk.image_path}" if chunk.image_path else None,
            ))

        feedback_items.append(FeedbackItem(
            question_id=qid,
            correct=correct,
            score=score,
            your_answer=student_answer,
            correct_answer=q.answer,
            explanation=q.explanation,
            misconception=misconception,
            citations=citations,
        ))

        db.record_attempt(
            student_id, quiz_id, qid, q.concept_ids,
            student_answer, correct, score, time_taken,
        )
        results_for_bkt.append({
            "question_id": qid, "concept_ids": q.concept_ids,
            "correct": correct, "score": score,
            "answer": student_answer, "time_taken_s": time_taken,
            "type": q.type,
        })

    # Update mastery
    mastery_changes = learner_profile.apply_quiz_results(
        student_id, quiz_id, results_for_bkt, index.concepts
    )

    db.mark_quiz_submitted(quiz_id)
    subject_id = (quiz.get("scope") or {}).get("subject_id")
    minutes = 4.0
    if any(a.time_taken_s for a in body.answers):
        minutes = max(1.0, sum(float(a.time_taken_s or 0) for a in body.answers) / 60.0)
    db.add_activity(student_id, "quiz", subject_id=subject_id, minutes=round(minutes, 1), ref_id=quiz_id)

    n_total = len(quiz["question_ids"])
    overall_score = total_score / n_total if n_total else 0.0

    return SubmitOut(
        quiz_id=quiz_id,
        score=overall_score,
        n_correct=n_correct,
        n_total=n_total,
        feedback=feedback_items,
        mastery_changes=mastery_changes,
    )


@router.get("/quiz/{quiz_id}/report", response_model=Report)
async def quiz_report(quiz_id: str) -> Report:
    """Build and return the post-quiz report."""
    quiz = db.get_quiz(quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail=f"Quiz {quiz_id} not found.")
    try:
        return build_report(quiz_id)
    except Exception as exc:
        logger.exception("Report error for quiz %s", quiz_id)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
