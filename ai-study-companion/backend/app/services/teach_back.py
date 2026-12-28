"""Teach It Back: source-grounded verification of a student's own explanation."""
from __future__ import annotations

import logging
import math
import secrets
from typing import Optional

from pydantic import BaseModel, Field

from app import db
from app.assessment.grade import (
    _GradePoint,
    _enforce_quote_backed_points,
    _is_dont_know,
    _looks_like_gibberish,
)
from app.llm import chat_json, llm_available
from app.retrieval.index import get_index
from app.services.lessons import citations_for_concept, get_lesson
from app.services.progress import apply_evidence
from app.services.text_match import keyword_hit, norm_text
from app.study_schemas import (
    TeachBackFollowUpOut,
    TeachBackFollowUpRequest,
    TeachBackOut,
    TeachBackRequest,
)

logger = logging.getLogger(__name__)


class TeachBackQualityError(RuntimeError):
    """The submitted explanation or follow-up is not a genuine attempt."""


class TeachBackServiceError(RuntimeError):
    """Live LLM evaluation failed; the caller should retry instead of silently degrading."""


class _TeachBackLLM(BaseModel):
    points: list[_GradePoint] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    follow_up: str = ""


class _FollowLLM(BaseModel):
    correct: bool = False
    feedback: str = ""
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


def lesson_or_default(concept_id: str, concept_name: str) -> dict:
    lesson = get_lesson(concept_id)
    if lesson:
        return lesson
    return {
        "title": concept_name,
        "summary": "",
        "teach_back_prompt": f"Explain {concept_name} in your own words, as if teaching a classmate.",
        "key_points": [{
            "label": f"Explains the main idea of {concept_name} accurately",
            "keywords": [w for w in concept_name.lower().split() if len(w) > 3],
        }],
        "follow_up": f"Give one example where {concept_name} matters, and explain why.",
        "follow_up_keywords": [w for w in concept_name.lower().split() if len(w) > 3],
    }


def _heuristic_eval(explanation: str, lesson: dict) -> tuple[list[str], list[str], float]:
    key_points = lesson.get("key_points") or []
    strengths: list[str] = []
    gaps: list[str] = []
    for kp in key_points:
        label = kp.get("label", "")
        keywords = kp.get("keywords") or []
        matched = any(keyword_hit(explanation, kw) for kw in keywords) if keywords else False
        (strengths if matched else gaps).append(label)
    coverage = (len(strengths) / len(key_points)) if key_points else 0.0
    if not strengths:
        strengths = ["You gave a first explanation — that's the right starting point; now fill the gaps below."]
    return strengths, gaps, round(coverage, 2)


def evaluate_teach_back(req: TeachBackRequest) -> TeachBackOut:
    from app.learner import profile as learner_profile

    student = db.get_student(req.student_id)
    if not student:
        raise ValueError("Student not found")
    index = get_index()
    cdata = index.concepts.get(req.concept_id)
    if not cdata:
        raise ValueError("Concept not found")
    concept_name = cdata["name"]
    subject_id = cdata.get("subject_id")
    lesson = lesson_or_default(req.concept_id, concept_name)
    key_points = lesson.get("key_points") or []
    cites = citations_for_concept(index, req.concept_id, n_max=2)
    source_excerpt = ""
    if cites:
        chunk = index.get_chunk(cites[0].chunk_id)
        source_excerpt = chunk.text[:700] if chunk else cites[0].snippet
    before = learner_profile.get_concept_masteries(req.student_id, [req.concept_id]).get(req.concept_id, 0.3)

    explanation = req.explanation.strip()
    if _is_dont_know(explanation) or _looks_like_gibberish(explanation) or len(explanation) < 12:
        raise TeachBackQualityError("Please write a clear explanation in your own words.")
    mode = "offline"
    follow_up = (lesson.get("follow_up") or f"Can you explain one consequence of {concept_name}?").strip()

    if llm_available("gen"):
        labels = [str(kp.get("label", "")) for kp in key_points]
        kp_text = "\n".join(f"{i}. {label}" for i, label in enumerate(labels, start=1))
        source_text = "\n\n".join(
            (index.get_chunk(c.chunk_id).text if index.get_chunk(c.chunk_id) else c.snippet)[:1600]
            for c in cites
        ) or source_excerpt
        prompt = (
            f"Concept: {concept_name}\n"
            f"Source material:\n{source_text}\n\n"
            f"Target rubric points (not shown to student), in order:\n{kp_text}\n\n"
            f"Student's closed-book explanation:\n{explanation}\n\n"
            "Evaluate the explanation against the source and rubric points. Be encouraging but precise. "
            "For EVERY rubric point in the same order, decide present=1 only if the student's "
            "explanation actually expresses that idea, and give a verbatim quote copied from the "
            "student's explanation that proves it. If there is no exact supporting quote, set present=0 "
            "and quote=\"\". Never paraphrase the student in quote. "
            "List specific strengths and gaps/misconceptions when present. "
            "Return one single follow-up question (not a list) that targets the most important gap, "
            "or asks the student to apply the idea if the explanation is complete. "
            "Make it a conceptual question answerable in 1-2 sentences or by voice; do not ask "
            "for a full symbolic derivation or a multi-step calculation. "
            "Wrap every math expression in LaTeX delimiters with dollar signs, for example "
            "$1/((A_0 - x)(B_0 - x))$ or $T_H$, never raw ASCII math.\n"
            'Return JSON: {"points":[{"present":0|1,"quote":"verbatim quote or empty"}, ...], '
            '"strengths": ["..."], "gaps": ["..."], "follow_up": "one question"}'
        )
        try:
            res: _TeachBackLLM = chat_json(
                prompt, _TeachBackLLM, role="gen",
                system=(
                    "You are a strict but supportive tutor evaluating a student's teach-back. "
                    "Never award a rubric point without a verbatim quote from the student's answer. "
                    "Nonsense or repeated words must score zero."
                ),
                temperature=0.2,
            )
        except Exception as exc:
            logger.exception("Teach It Back LLM evaluation failed: %s", exc)
            raise TeachBackServiceError(
                "Teach It Back evaluation is temporarily unavailable. Please try again."
            ) from exc

        strengths = [s.strip() for s in res.strengths if s.strip()]
        gaps = [g.strip() for g in res.gaps if g.strip()]
        present = _enforce_quote_backed_points(res.points, labels, explanation)
        coverage = (sum(present) / len(present)) if present else 0.0
        if not strengths:
            strengths = ["You made a clear attempt in your own words."]
        if res.follow_up and res.follow_up.strip():
            follow_up = res.follow_up.strip()
            if not follow_up.endswith("?"):
                follow_up += "?"
        mode = "live_llm"
    else:
        strengths, gaps, coverage = _heuristic_eval(explanation, lesson)

    session_id = "tb_" + secrets.token_hex(5)
    db.create_teachback_session(
        session_id, req.student_id, req.concept_id, subject_id, explanation,
        strengths, gaps, coverage, follow_up,
        lesson.get("follow_up_keywords") or [],
    )
    # Only a genuine, relevant attempt counts as active study and extends the streak.
    if coverage > 0:
        db.add_activity(
            req.student_id, "teach_back", subject_id=subject_id, concept_id=req.concept_id,
            minutes=6, ref_id=session_id,
        )
    return TeachBackOut(
        session_id=session_id,
        concept_id=req.concept_id,
        concept_name=concept_name,
        subject_id=subject_id,
        strengths=strengths,
        gaps=gaps,
        rubric_coverage=round(coverage, 2),
        follow_up=follow_up,
        mastery_before=round(before, 3),
        citations=cites,
        source_excerpt=source_excerpt,
        evaluation_mode=mode,
    )


def _heuristic_followup(answer: str, keywords: list[str]) -> bool:
    if len(norm_text(answer)) < 6:
        return False
    if not keywords:
        return len(norm_text(answer)) >= 20
    hits = sum(1 for kw in keywords if keyword_hit(answer, kw))
    need = max(1, math.ceil(len(keywords) * 0.34))
    return hits >= need


def evaluate_followup(session_id: str, req: TeachBackFollowUpRequest) -> TeachBackFollowUpOut:
    session = db.get_teachback_session(session_id)
    if not session:
        raise ValueError("Teach Back session not found")
    concept_id = session["concept_id"]
    subject_id = session.get("subject_id")
    index = get_index()
    cdata = index.concepts.get(concept_id, {})
    concept_name = cdata.get("name", concept_id)
    lesson = lesson_or_default(concept_id, concept_name)
    answer = req.answer.strip()
    if _is_dont_know(answer) or _looks_like_gibberish(answer):
        raise TeachBackQualityError("Please write a clear answer in your own words.")
    strengths = list(session.get("strengths") or [])
    gaps = list(session.get("gaps") or [])
    coverage = float(session.get("rubric_coverage") or 0.0)

    if llm_available("gen"):
        source_excerpt = ""
        chunks = [c for c in index.chunks if concept_id in c.concept_ids]
        if chunks:
            source_excerpt = chunks[0].text[:1400]
        prompt = (
            f"Concept: {concept_name}\nSource:\n{source_excerpt}\n\n"
            f"Follow-up question: {session.get('follow_up')}\n"
            f"Student answer: {answer}\n\n"
            "Decide whether the student's answer is correct and helpful. Give one short feedback sentence, "
            "and up to 2 additional strengths/gaps only if new information is shown. "
            "Wrap any math in LaTeX delimiters with dollar signs, for example $T_H$ or $k_B$.\n"
            'Return JSON: {"correct": bool, "feedback": "...", "strengths": [...], "gaps": [...]}'
        )
        try:
            res: _FollowLLM = chat_json(prompt, _FollowLLM, role="gen", temperature=0.1)
        except Exception as exc:
            logger.exception("Teach It Back follow-up LLM evaluation failed: %s", exc)
            raise TeachBackServiceError(
                "Follow-up evaluation is temporarily unavailable. Please try again."
            ) from exc
        correct = bool(res.correct)
        feedback = res.feedback.strip() or ("Exactly right." if correct else "Not quite yet — revisit the idea.")
        for s in res.strengths:
            if s.strip() and s.strip() not in strengths:
                strengths.append(s.strip())
        for g in res.gaps:
            if g.strip() and g.strip() not in gaps:
                gaps.append(g.strip())
    else:
        correct = _heuristic_followup(answer, session.get("follow_up_keywords") or [])
        feedback = "Your answer covers the key idea." if correct else "Not quite — check the original source and try again."

    if correct:
        if "Applied the idea in the follow-up" not in strengths:
            strengths.append("Applied the idea in the follow-up")
    else:
        if "Follow-up still needs work" not in gaps:
            gaps.append("Follow-up still needs work")

    evidence_correct = bool(correct and coverage >= 0.6)
    change = apply_evidence(session["student_id"], concept_id, evidence_correct, qtype="short")
    db.update_teachback_followup(session_id, correct, feedback, strengths, gaps, coverage)

    # A successful Teach It Back clears matching open backlog entries for this concept.
    cleared = 0
    if evidence_correct:
        for item in db.get_backlog(session["student_id"]):
            if item.get("concept_id") == concept_id and item.get("activity_type") == "teach_back":
                db.resolve_backlog_item(int(item["id"]))
                cleared += 1

    return TeachBackFollowUpOut(
        session_id=session_id,
        follow_up_correct=correct,
        feedback=feedback,
        strengths=strengths,
        gaps=gaps,
        rubric_coverage=round(coverage, 2),
        mastery_before=change["before"],
        mastery_after=change["after"],
        cleared_backlog=cleared,
    )
