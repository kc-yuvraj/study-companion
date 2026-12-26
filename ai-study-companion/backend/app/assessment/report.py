"""
app/assessment/report.py
Post-assessment analysis report: topic accuracy, weak concepts with misconceptions and citations, LLM summary.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Optional

from pydantic import BaseModel

from app import db
from app.config import settings
from app.llm import chat_json, llm_available
from app.retrieval.answer import _open_url
from app.retrieval.index import get_index
from app.retrieval.search import retrieve
from app.schemas import (
    Citation,
    Report,
    TopicScore,
    WeakConcept,
)

logger = logging.getLogger(__name__)

# In-memory report cache per quiz
_report_cache: dict[str, Report] = {}


class _SummaryOut(BaseModel):
    summary: str
    next_steps: list[str] = []


def build_report(quiz_id: str) -> Report:
    """Generate detailed post-quiz performance report."""
    if quiz_id in _report_cache:
        return _report_cache[quiz_id]

    quiz = db.get_quiz(quiz_id)
    if not quiz:
        raise ValueError(f"Quiz {quiz_id} not found")

    student_id = quiz["student_id"]
    attempts = db.get_attempts(quiz_id)
    index = get_index()
    subject_id = (quiz.get("scope") or {}).get("subject_id")
    scoped_concepts = index.get_concepts(subject_id) if subject_id else index.concepts
    scoped_graph = index.get_graph(subject_id) if subject_id else index.graph

    from app.learner import profile as learner_profile

    # 1. Topic and difficulty statistics
    topic_attempts: dict[str, list[float]] = defaultdict(list)
    diff_attempts: dict[str, list[float]] = defaultdict(list)
    concept_results: dict[str, list[bool]] = defaultdict(list)
    concept_misconceptions: dict[str, list[str]] = defaultdict(list)

    total_score_sum = 0.0

    for att in attempts:
        qid = att["question_id"]
        q = db.get_question(qid)
        if not q:
            continue

        score = float(att["score"])
        is_correct = bool(att["correct"])
        total_score_sum += score

        topic_attempts[q.topic].append(score)
        diff_attempts[str(q.difficulty)].append(score)

        for cid in q.concept_ids:
            concept_results[cid].append(is_correct)
            if not is_correct:
                # Collect MCQ option misconception if applicable
                if q.type == "mcq" and att["answer"] in q.option_misconceptions:
                    misc = q.option_misconceptions[att["answer"]]
                    if misc and misc not in concept_misconceptions[cid]:
                        concept_misconceptions[cid].append(misc)

    n_att = len(attempts)
    overall_score = (total_score_sum / n_att) if n_att > 0 else 0.0

    # Format by_topic
    by_topic: list[TopicScore] = []
    topic_names = {t["id"]: t["name"] for t in scoped_graph.get("topics", [])}
    for tid, scores in topic_attempts.items():
        by_topic.append(
            TopicScore(
                topic=tid,
                name=topic_names.get(tid, tid.title()),
                n_questions=len(scores),
                accuracy=sum(scores) / len(scores),
            )
        )

    # Format by_difficulty
    by_difficulty: dict[str, float] = {}
    for d_str, scores in diff_attempts.items():
        by_difficulty[d_str] = round(sum(scores) / len(scores), 2)

    # 2. Identify weak concepts
    all_evaluated_cids = list(concept_results.keys())
    mastery_map = learner_profile.get_concept_masteries(student_id, all_evaluated_cids)

    weak_concept_ids = set()
    for cid, results in concept_results.items():
        # Any wrong answer or low post-quiz mastery
        if any(not r for r in results) or mastery_map.get(cid, 0.5) < 0.5:
            weak_concept_ids.add(cid)

    weak_concept_ids_sorted = sorted(
        weak_concept_ids, key=lambda c: mastery_map.get(c, 0.3)
    )

    weak_concepts: list[WeakConcept] = []
    for cid in weak_concept_ids_sorted[:5]:
        cdata = scoped_concepts.get(cid, {})
        cname = cdata.get("name", cid)
        ctopic = cdata.get("topic", "")

        # Find review citations: top 2 chunks retrieved for concept name
        review_hits = retrieve(cname, concept_ids=[cid], top_n=2, subject_id=subject_id)
        review_cites: list[Citation] = []
        for idx_num, h in enumerate(review_hits, start=1):
            chunk = h.chunk
            review_cites.append(
                Citation(
                    n=idx_num,
                    chunk_id=chunk.id,
                    source=chunk.source,
                    source_title=chunk.source_title,
                    type=chunk.type,
                    location=chunk.location,
                    snippet=chunk.text[:220],
                    open_url=_open_url(chunk),
                    image_url=f"/media/{chunk.image_path}" if chunk.image_path else None,
                )
            )

        weak_prereqs = learner_profile.weak_prerequisites(
            student_id, cid, scoped_concepts, scoped_graph, threshold=0.4
        )

        weak_concepts.append(
            WeakConcept(
                concept_id=cid,
                name=cname,
                topic=ctopic,
                mastery=round(mastery_map.get(cid, 0.3), 2),
                misconceptions=concept_misconceptions.get(cid, []),
                review_citations=review_cites,
                weak_prerequisites=weak_prereqs,
            )
        )

    # 3. LLM summary grounded solely in numerical performance data
    num_data = {
        "score_pct": int(overall_score * 100),
        "total_questions": n_att,
        "by_topic": [{"topic": t.name, "accuracy": round(t.accuracy, 2)} for t in by_topic],
        "by_difficulty": by_difficulty,
        "weak_concepts": [wc.name for wc in weak_concepts],
    }

    prompt = (
        f"Student Quiz Metrics:\n{json.dumps(num_data, indent=2)}\n\n"
        "Write a 3-5 sentence empathetic performance summary and 3 concrete next steps "
        "grounded strictly in these metrics. Do not invent any outside claims.\n"
        'Return JSON: {"summary": "...", "next_steps": ["step 1", "step 2", "step 3"]}'
    )

    if llm_available("fast"):
        try:
            sum_out: _SummaryOut = chat_json(prompt, _SummaryOut, role="fast", temperature=0.2)
            summary_text = sum_out.summary
            next_steps = sum_out.next_steps
        except Exception as exc:
            logger.warning("Summary generation failed: %s", exc)
            summary_text = f"Assessment completed with an overall score of {int(overall_score*100)}% across {n_att} questions."
            next_steps = ["Review identified weak concepts", "Attempt targeted practice quiz"]
    else:
        if weak_concepts:
            weak_names = ", ".join(wc.name for wc in weak_concepts[:2])
            summary_text = (
                f"You scored {int(overall_score * 100)}% across {n_att} questions. "
                f"The clearest gaps are {weak_names}. These are a good place to start your next session."
            )
            next_steps = [
                f"Review {weak_concepts[0].name} using the linked source pages",
                "Do a short Teach It Back session for your weakest concept",
                "Retake a practice quiz on the concepts you missed",
            ]
        else:
            summary_text = f"Assessment completed with an overall score of {int(overall_score * 100)}% across {n_att} questions."
            next_steps = ["Keep spacing your review with short retrieval quizzes"]

    report = Report(
        quiz_id=quiz_id,
        score=round(overall_score, 2),
        by_topic=by_topic,
        weak_concepts=weak_concepts,
        by_difficulty=by_difficulty,
        summary=summary_text,
        next_steps=next_steps,
    )

    _report_cache[quiz_id] = report
    return report


if __name__ == "__main__":
    print("report.py syntax & imports: PASS")
