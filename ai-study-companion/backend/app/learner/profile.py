"""
app/learner/profile.py
Learner profile management: mastery tracking, quiz result updates, chat evidence, and prerequisite analysis.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

import networkx as nx

from app import db
from app.config import settings
from app.learner.bkt import bkt_update, effective_mastery
from app.schemas import (
    ConceptMastery,
    MasteryChange,
    MasteryOut,
    TopicMastery,
)

logger = logging.getLogger(__name__)

LEVEL_P = {
    "beginner": 0.15,
    "some": 0.35,
    "confident": 0.55,
}


def _p_init_for(student: Optional[dict], topic_id: Optional[str]) -> float:
    """Determine initial prior knowledge probability based on self-reported levels."""
    if not student:
        return settings.BKT_P_INIT
    self_levels = student.get("self_levels", {})
    if topic_id and topic_id in self_levels:
        level_str = self_levels[topic_id]
        return LEVEL_P.get(level_str, settings.BKT_P_INIT)
    return settings.BKT_P_INIT


def ensure_student_rows(student_id: str, concepts: dict[str, Any]) -> None:
    """Ensure mastery rows exist for all known course concepts for a student."""
    student = db.get_student(student_id)
    existing = db.get_mastery(student_id)

    for cid, cdata in concepts.items():
        if cid not in existing:
            p_init = _p_init_for(student, cdata.get("topic"))
            db.get_or_init_mastery(student_id, cid, p_init=p_init)


def apply_quiz_results(
    student_id: str,
    quiz_id: str,
    results: list[dict[str, Any]],
    concepts: dict[str, Any],
) -> list[MasteryChange]:
    """Update learner BKT state from assessment attempts."""
    ensure_student_rows(student_id, concepts)
    mastery_rows = db.get_mastery(student_id)
    now_iso = datetime.now(timezone.utc).isoformat()

    changes: dict[str, MasteryChange] = {}
    # Cap the *net* movement per concept for this whole quiz submission, not
    # just each question update. Otherwise several questions on one concept
    # stack their +0.15 caps into a single-quiz jump.
    quiz_start_p: dict[str, float] = {}
    max_delta = max(0.0, float(settings.BKT_MAX_DELTA))

    for res in results:
        qid = res["question_id"]
        cids = res.get("concept_ids", [])
        is_correct = bool(res.get("correct", False))
        qtype = res.get("type", "mcq")

        for cid in cids:
            if cid not in mastery_rows:
                row = db.get_or_init_mastery(student_id, cid)
            else:
                row = mastery_rows[cid]

            p_before = float(row["p_known"])
            quiz_start_p.setdefault(cid, p_before)
            p_after = bkt_update(p_before, is_correct, qtype)
            if max_delta > 0:
                start = quiz_start_p[cid]
                p_after = max(max(0.02, start - max_delta), min(min(0.98, start + max_delta), p_after))

            n_attempts = int(row["n_attempts"]) + 1
            n_correct = int(row["n_correct"]) + (1 if is_correct else 0)
            streak = (int(row["streak"]) + 1) if is_correct else 0

            db.upsert_mastery(
                student_id=student_id,
                concept_id=cid,
                p_known=p_after,
                n_attempts=n_attempts,
                n_correct=n_correct,
                streak=streak,
                last_seen=now_iso,
            )

            # Update in-memory row
            mastery_rows[cid] = {
                "p_known": p_after,
                "n_attempts": n_attempts,
                "n_correct": n_correct,
                "streak": streak,
                "last_seen": now_iso,
            }

            cname = concepts.get(cid, {}).get("name", cid)
            changes[cid] = MasteryChange(
                concept_id=cid,
                name=cname,
                before=round(quiz_start_p[cid], 3),
                after=round(p_after, 3),
            )

        # Mark question as seen for repetition control
        q_obj = db.get_question(qid)
        cluster_id = q_obj.cluster_id if q_obj else ""
        db.mark_seen(student_id, qid, cluster_id)

    # Check if this was a diagnostic quiz to complete cold start onboarding
    quiz_data = db.get_quiz(quiz_id)
    if quiz_data and quiz_data.get("mode") == "diagnostic":
        db.mark_diagnostic_done(student_id)

    return list(changes.values())


def chat_signal(student_id: str, concept_ids: list[str]) -> None:
    """Heuristic: asking questions is weak evidence that the concept is not fully mastered."""
    if not concept_ids:
        return

    now_iso = datetime.now(timezone.utc).isoformat()
    mastery_rows = db.get_mastery(student_id)

    for cid in concept_ids:
        if cid in mastery_rows:
            row = mastery_rows[cid]
            p_current = float(row["p_known"])
            p_new = max(0.05, p_current - 0.02)
            db.upsert_mastery(
                student_id=student_id,
                concept_id=cid,
                p_known=p_new,
                n_attempts=int(row["n_attempts"]),
                n_correct=int(row["n_correct"]),
                streak=int(row["streak"]),
                last_seen=now_iso,
            )


def get_concept_masteries(
    student_id: str,
    concept_ids: list[str],
    concept_topics: dict[str, str | None] | None = None,
) -> dict[str, float]:
    """Compute effective mastery (with forgetting decay) for given concepts."""
    mastery_rows = db.get_mastery(student_id)
    student = db.get_student(student_id)

    topics = concept_topics
    if topics is None and concept_ids:
        try:
            from app.retrieval.index import get_index
            all_concepts = get_index().concepts
            topics = {
                cid: (all_concepts.get(cid) or {}).get("topic")
                for cid in concept_ids
            }
        except Exception:
            topics = {}

    out: dict[str, float] = {}
    for cid in concept_ids:
        if cid in mastery_rows:
            r = mastery_rows[cid]
            eff = effective_mastery(
                float(r["p_known"]),
                r.get("last_seen"),
                int(r.get("n_correct", 0)),
            )
            out[cid] = round(eff, 3)
        else:
            # Respect self-reported confidence for the concept's topic when untouched.
            topic_id = (topics or {}).get(cid)
            p_init = _p_init_for(student, topic_id)
            out[cid] = round(p_init, 3)
    return out


def get_mastery_out(
    student_id: str,
    concepts: dict[str, Any],
    graph: dict[str, Any],
) -> MasteryOut:
    """Compute full hierarchical mastery output for the student dashboard."""
    ensure_student_rows(student_id, concepts)
    mastery_rows = db.get_mastery(student_id)
    student = db.get_student(student_id)

    topics_list = graph.get("topics", [])
    topic_outputs: list[TopicMastery] = []
    all_effective_scores: list[float] = []

    for t in topics_list:
        tid = t["id"]
        tname = t["name"]

        concept_objs: list[ConceptMastery] = []
        topic_concept_ids = [cid for cid, c in concepts.items() if c.get("topic") == tid]

        for cid in topic_concept_ids:
            cname = concepts[cid]["name"]
            if cid in mastery_rows:
                r = mastery_rows[cid]
                raw_p = float(r["p_known"])
                eff_p = effective_mastery(raw_p, r.get("last_seen"), int(r.get("n_correct", 0)))
                n_att = int(r["n_attempts"])
                l_seen = r.get("last_seen")
            else:
                raw_p = _p_init_for(student, tid)
                eff_p = raw_p
                n_att = 0
                l_seen = None

            concept_objs.append(
                ConceptMastery(
                    concept_id=cid,
                    name=cname,
                    mastery=round(raw_p, 3),
                    effective=round(eff_p, 3),
                    n_attempts=n_att,
                    last_seen=l_seen,
                )
            )
            all_effective_scores.append(eff_p)

        mean_topic = (
            sum(c.effective for c in concept_objs) / len(concept_objs) if concept_objs else 0.3
        )

        topic_outputs.append(
            TopicMastery(
                topic=tid,
                name=tname,
                mastery=round(mean_topic, 3),
                concepts=concept_objs,
            )
        )

    overall = (
        sum(all_effective_scores) / len(all_effective_scores) if all_effective_scores else 0.3
    )

    return MasteryOut(
        student_id=student_id,
        topics=topic_outputs,
        overall=round(overall, 3),
    )


def weak_prerequisites(
    student_id: str,
    concept_id: str,
    concepts: dict[str, Any],
    graph: dict[str, Any],
    threshold: float = 0.4,
) -> list[str]:
    """Find prerequisite concept IDs that the student has not mastered yet (effective mastery < threshold)."""
    edges = graph.get("edges", [])
    G = nx.DiGraph()
    for u, v in edges:
        G.add_edge(u, v)

    if concept_id not in G:
        return []

    ancestors = list(nx.ancestors(G, concept_id))
    if not ancestors:
        return []

    masteries = get_concept_masteries(student_id, ancestors)
    return [cid for cid in ancestors if masteries.get(cid, 0.3) < threshold]


if __name__ == "__main__":
    print("profile.py syntax & imports: PASS")
