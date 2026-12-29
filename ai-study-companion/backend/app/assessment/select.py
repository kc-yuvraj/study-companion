"""
app/assessment/select.py
Adaptive question selection, repetition control, live generation fallback, and quiz builder.
"""
from __future__ import annotations

import logging
import random
import secrets
from typing import Optional

from app import db
from app.config import settings
from app.retrieval.index import get_index
from app.schemas import (
    QuestionFull,
    QuestionPublic,
    QuizCreate,
    QuizOut,
)

logger = logging.getLogger(__name__)


def _to_public(q: QuestionFull) -> QuestionPublic:
    return QuestionPublic(
        id=q.id,
        subject_id=q.subject_id,
        type=q.type,
        question=q.question,
        options=q.options,
        topic=q.topic,
        concept_ids=q.concept_ids,
        difficulty=q.difficulty,
        source_chunk_ids=q.source_chunk_ids,
        unit=q.unit,
    )


def _live_generate_verified(concept_id: str, req: QuizCreate, index) -> list[QuestionFull]:
    """Generate and verify a couple of source-grounded questions on demand (live mode only)."""
    from app.llm import llm_available
    if not concept_id or not llm_available("gen"):
        return []
    try:
        from app.assessment.generate import generate_questions
        from app.assessment.verify import verify_question
        candidates = generate_questions(
            concept_id=concept_id, n=2, difficulties=[1, 2], types=req.types,
        )
    except Exception as exc:
        logger.warning("On-demand question generation failed for %s: %s", concept_id, exc)
        return []
    out: list[QuestionFull] = []
    for candidate in candidates:
        source_chunks = [index.get_chunk(cid) for cid in candidate.source_chunk_ids]
        source_chunks = [c for c in source_chunks if c is not None]
        if not source_chunks:
            # Grounding verification needs the cited source text; never accept ungrounded items.
            source_chunks = [c for c in index.chunks if concept_id in c.concept_ids][:3]
        if not source_chunks:
            continue
        try:
            verified = verify_question(candidate, source_chunks)
        except Exception as exc:
            logger.warning("On-demand question verification failed for %s: %s", candidate.id, exc)
            continue
        if not verified.verified:
            continue
        try:
            if hasattr(db, "load_bank_into_db_single"):
                db.load_bank_into_db_single(verified)
        except Exception:
            logger.debug("Could not persist on-demand question %s", verified.id, exc_info=True)
        out.append(verified)
    return out


def _resolve_candidate_concepts(scope: Any, concepts: dict[str, Any], graph: dict[str, Any]) -> list[str]:
    """Resolve concepts matching the requested scope."""
    if scope.concepts:
        return [c for c in scope.concepts if c in concepts]

    if scope.topics:
        matched = []
        for cid, cdata in concepts.items():
            if cdata.get("topic") in scope.topics:
                matched.append(cid)
        if matched:
            return matched

    return list(concepts.keys())


def build_quiz(req: QuizCreate) -> QuizOut:
    """Build a personalized or standard quiz based on scope, mode, and student mastery."""
    from app.llm import llm_available

    index = get_index()
    concepts = index.get_concepts(req.subject_id) if req.subject_id else index.concepts
    graph = index.get_graph(req.subject_id) if req.subject_id else index.graph

    candidate_cids = _resolve_candidate_concepts(req.scope, concepts, graph)
    if not candidate_cids:
        # Fallback only inside the selected subject when one was requested.
        candidate_cids = list(concepts.keys())

    from app.learner import profile as learner_profile

    mastery_map = learner_profile.get_concept_masteries(req.student_id, candidate_cids)
    seen_clusters = db.get_seen_clusters(req.student_id)
    picked_clusters: set[str] = set()

    picked_questions: list[QuestionFull] = []
    live_gen_count = 0

    # ------------------------------------------------------------------ #
    # Mode 1: Diagnostic Quiz (cold start)
    # ------------------------------------------------------------------ #
    if req.mode == "diagnostic":
        topics = graph.get("topics", [])
        diag_live_attempts = 0
        for t in topics:
            if len(picked_questions) >= req.n_questions:
                break
            tid = t["id"]
            topic_cids = [cid for cid in candidate_cids if concepts.get(cid, {}).get("topic") == tid]
            if not topic_cids:
                continue
            # Pick concept with most chunks in this topic
            best_cid = max(topic_cids, key=lambda c: len(concepts[c].get("chunk_ids", [])))

            def _find_candidates(cid: str) -> list[QuestionFull]:
                # Prefer difficulty 2, then accept any available difficulty for the topic.
                found = db.query_questions(
                    concepts=[cid],
                    types=req.types,
                    difficulty=2,
                    exclude_clusters=seen_clusters | picked_clusters,
                    limit=3,
                    subject_id=req.subject_id,
                )
                if not found:
                    found = db.query_questions(
                        concepts=[cid],
                        types=req.types,
                        exclude_clusters=seen_clusters | picked_clusters,
                        limit=3,
                        subject_id=req.subject_id,
                    )
                return found

            q_candidates = _find_candidates(best_cid)
            if not q_candidates and diag_live_attempts < 2 and len(picked_questions) < req.n_questions:
                from app.llm import llm_available
                if llm_available("gen"):
                    diag_live_attempts += 1
                    q_candidates = _live_generate_verified(best_cid, req, index)
            if q_candidates:
                chosen = q_candidates[0]
                if chosen.id not in [p.id for p in picked_questions]:
                    picked_questions.append(chosen)
                    if chosen.cluster_id:
                        picked_clusters.add(chosen.cluster_id)

            # For large topics (> 6 concepts), pick a second question
            if len(topic_cids) > 6 and len(picked_questions) < req.n_questions:
                second_cid = sorted(topic_cids, key=lambda c: len(concepts[c].get("chunk_ids", [])), reverse=True)[1]
                q2_candidates = _find_candidates(second_cid)
                if not q2_candidates and diag_live_attempts < 2:
                    from app.llm import llm_available
                    if llm_available("gen"):
                        diag_live_attempts += 1
                        q2_candidates = _live_generate_verified(second_cid, req, index)
                if q2_candidates:
                    chosen2 = q2_candidates[0]
                    if chosen2.id not in [p.id for p in picked_questions]:
                        picked_questions.append(chosen2)
                        if chosen2.cluster_id:
                            picked_clusters.add(chosen2.cluster_id)

    # ------------------------------------------------------------------ #
    # Mode 2 & 3: Weakness & Adaptive Practice / Exam
    # ------------------------------------------------------------------ #
    else:
        # Determine sampling weights
        weights = []
        for cid in candidate_cids:
            eff_m = mastery_map.get(cid, settings.BKT_P_INIT)
            if req.mode == "weakness":
                w = max(0.01, 1.0 - eff_m)
            elif req.mode == "exam":
                w = 1.0  # uniform
            else:
                # practice
                w = max(0.05, (1.0 - eff_m) + 0.15)
            weights.append(w)

        total_w = sum(weights) or 1.0
        normalized_w = [w / total_w for w in weights]

        attempts = 0
        max_attempts = req.n_questions * 4

        while len(picked_questions) < req.n_questions and attempts < max_attempts:
            attempts += 1
            chosen_cid = random.choices(candidate_cids, weights=normalized_w, k=1)[0]
            eff_m = mastery_map.get(chosen_cid, settings.BKT_P_INIT)

            # Determine target difficulty
            if req.difficulty in ("easy", "medium", "hard"):
                target_diff = {"easy": 1, "medium": 2, "hard": 3}[req.difficulty]
            else:
                # adaptive
                if eff_m < 0.4:
                    base_diff = 1
                elif eff_m < 0.7:
                    base_diff = 2
                else:
                    base_diff = 3

                # 30% chance to step +-1
                if random.random() < 0.30:
                    delta = random.choice([-1, 1])
                    base_diff = max(1, min(3, base_diff + delta))
                target_diff = base_diff

            # Query questions
            q_list = db.query_questions(
                concepts=[chosen_cid],
                types=req.types,
                difficulty=target_diff,
                exclude_clusters=seen_clusters | picked_clusters,
                limit=5,
                subject_id=req.subject_id,
            )

            # Try adjacent difficulties if none found
            if not q_list:
                for adj_diff in [d for d in [1, 2, 3] if d != target_diff]:
                    q_list = db.query_questions(
                        concepts=[chosen_cid],
                        types=req.types,
                        difficulty=adj_diff,
                        exclude_clusters=seen_clusters | picked_clusters,
                        limit=3,
                        subject_id=req.subject_id,
                    )
                    if q_list:
                        break

            # Fallback: Live generation (max 3 per quiz) only when a model is configured
            if not q_list and live_gen_count < 3 and llm_available("gen"):
                try:
                    from app.assessment.generate import generate_questions
                    from app.assessment.verify import verify_question

                    gen_list = generate_questions(
                        concept_id=chosen_cid,
                        n=2,
                        difficulties=[target_diff, target_diff],
                        types=req.types,
                    )
                    for candidate_q in gen_list:
                        # Retrieve evidence chunks for verification
                        chunks_for_verify = [index.get_chunk(cid) for cid in candidate_q.source_chunk_ids]
                        chunks_clean = [c for c in chunks_for_verify if c is not None]
                        verified_q = verify_question(candidate_q, chunks_clean)
                        if verified_q.verified:
                            # Insert into DB
                            db.load_bank_into_db_single(verified_q) if hasattr(
                                db, "load_bank_into_db_single"
                            ) else None
                            q_list.append(verified_q)
                    live_gen_count += 1
                except Exception as exc:
                    logger.warning("Live question generation fallback failed: %s", exc)

            if q_list:
                selected_q = random.choice(q_list)
                if selected_q.id not in [p.id for p in picked_questions]:
                    picked_questions.append(selected_q)
                    if selected_q.cluster_id:
                        picked_clusters.add(selected_q.cluster_id)

    # Last-resort fill: if the unseen pool is exhausted, reuse previously seen questions
    # (distinct question/cluster) so the student still gets the requested quiz length.
    if len(picked_questions) < req.n_questions and candidate_cids:
        picked_ids = {q.id for q in picked_questions}
        picked_clusters_now = {q.cluster_id for q in picked_questions if q.cluster_id}
        missing = req.n_questions - len(picked_questions)
        fallback_pool = db.query_questions(
            concepts=candidate_cids,
            types=req.types,
            exclude_clusters=picked_clusters_now or None,
            limit=max(10, missing * 4),
            subject_id=req.subject_id,
        )
        random.shuffle(fallback_pool)
        seen_reused = 0
        for q in fallback_pool:
            if len(picked_questions) >= req.n_questions:
                break
            if q.id in picked_ids:
                continue
            if q.cluster_id and q.cluster_id in picked_clusters_now:
                continue
            picked_questions.append(q)
            picked_ids.add(q.id)
            if q.cluster_id:
                picked_clusters_now.add(q.cluster_id)
            if q.cluster_id in seen_clusters:
                seen_reused += 1
        if seen_reused:
            logger.info(
                "Quiz for student %s: reused %d previously seen question(s) after exhausting unseen bank",
                req.student_id, seen_reused,
            )
        if len(picked_questions) < req.n_questions:
            logger.warning(
                "Quiz for student %s: only %d/%d questions available for subject=%s scope=%s",
                req.student_id, len(picked_questions), req.n_questions,
                req.subject_id, req.scope.model_dump(),
            )

    # Ordering: easy -> hard for practice; shuffle for exam
    if req.mode == "exam":
        random.shuffle(picked_questions)
    else:
        picked_questions.sort(key=lambda q: q.difficulty)

    quiz_id = "qz_" + secrets.token_hex(4)
    db.create_quiz(
        quiz_id=quiz_id,
        student_id=req.student_id,
        mode=req.mode,
        scope={**req.scope.model_dump(), "subject_id": req.subject_id},
        question_ids=[q.id for q in picked_questions],
    )

    return QuizOut(
        quiz_id=quiz_id,
        mode=req.mode,
        questions=[_to_public(q) for q in picked_questions],
    )


def pick_one(student_id: str, concept_id: str) -> Optional[QuestionFull]:
    """Pick one unseen question for the follow-up check question feature."""
    seen_clusters = db.get_seen_clusters(student_id)
    candidates = db.query_questions(
        concepts=[concept_id],
        exclude_clusters=seen_clusters,
        limit=5,
        subject_id=(get_index().concepts.get(concept_id, {}) or {}).get("subject_id"),
    )
    return random.choice(candidates) if candidates else None


if __name__ == "__main__":
    print("select.py syntax & imports: PASS")
