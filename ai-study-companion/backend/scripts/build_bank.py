"""
scripts/build_bank.py
Pre-builds and verifies the assessment question bank offline.
Clusters questions for repetition control and outputs bank.jsonl with full pass rate statistics.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

# Add backend to PYTHONPATH
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.assessment.generate import generate_questions
from app.assessment.verify import verify_question
from app.config import settings
from app.llm import embed_texts
from app.retrieval.index import get_index
from app.schemas import QuestionFull

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("build_bank")


def _cluster_questions(questions: list[QuestionFull], threshold: float = 0.85) -> list[QuestionFull]:
    """Group near-duplicate questions into clusters for repetition control."""
    if not questions:
        return []

    # Cluster per concept
    by_concept: dict[str, list[QuestionFull]] = defaultdict(list)
    for q in questions:
        main_cid = q.concept_ids[0] if q.concept_ids else "global"
        by_concept[main_cid].append(q)

    clustered_list: list[QuestionFull] = []

    for cid, q_list in by_concept.items():
        if len(q_list) == 1:
            q_list[0].cluster_id = f"cl_{q_list[0].id}"
            clustered_list.append(q_list[0])
            continue

        q_texts = [q.question for q in q_list]
        vectors = embed_texts(q_texts)
        sim_matrix = np.dot(vectors, vectors.T)

        cluster_assigned: list[Optional[str]] = [None] * len(q_list)

        for i in range(len(q_list)):
            if cluster_assigned[i] is None:
                new_cluster_id = f"cl_{q_list[i].id}"
                cluster_assigned[i] = new_cluster_id
                for j in range(i + 1, len(q_list)):
                    if cluster_assigned[j] is None and sim_matrix[i, j] >= threshold:
                        cluster_assigned[j] = new_cluster_id

        # Repetition control: for questions in the same cluster with the SAME difficulty, keep only one
        cluster_groups: dict[str, list[QuestionFull]] = defaultdict(list)
        for idx, q in enumerate(q_list):
            q.cluster_id = cluster_assigned[idx] or f"cl_{q.id}"
            cluster_groups[q.cluster_id].append(q)

        for cl_id, group in cluster_groups.items():
            diff_seen = set()
            for q in group:
                if q.difficulty not in diff_seen:
                    clustered_list.append(q)
                    diff_seen.add(q.difficulty)

    return clustered_list


def main():
    logger.info("Starting Question Bank Build...")
    index = get_index()
    concepts = index.concepts
    if not concepts:
        logger.error("No concepts found in %s! Run build_kb.py first.", settings.CONCEPTS_PATH)
        return

    verified_questions: list[QuestionFull] = []
    done_marker_dir = settings.data_path / ".bank_progress"
    done_marker_dir.mkdir(parents=True, exist_ok=True)

    total_generated = 0
    total_verified = 0
    check_failures: Counter[str] = Counter()

    for cid, cdata in concepts.items():
        cname = cdata["name"]
        has_formula = cdata.get("has_formula", False)
        concept_marker = done_marker_dir / f"{cid}.json"

        # Resume support per concept
        if concept_marker.exists():
            try:
                cached_data = json.loads(concept_marker.read_text(encoding="utf-8"))
                for q_json in cached_data:
                    verified_questions.append(QuestionFull.model_validate(q_json))
                logger.info("Loaded cached questions for concept %s (%d)", cname, len(cached_data))
                continue
            except Exception:
                pass

        logger.info("Generating questions for concept [%s] (%s)...", cid, cname)

        # Target: 8 questions (2 easy, 4 medium, 2 hard)
        # Types: 50% mcq, 25% short, 25% numerical if formula else 35% short
        difficulties = [1, 1, 2, 2, 2, 2, 3, 3]
        if has_formula:
            types = ["mcq", "mcq", "mcq", "mcq", "short", "short", "numerical", "numerical"]
        else:
            types = ["mcq", "mcq", "mcq", "mcq", "mcq", "short", "short", "short"]

        try:
            candidates = generate_questions(
                concept_id=cid,
                n=len(difficulties),
                difficulties=difficulties,
                types=types,
            )
            total_generated += len(candidates)

            concept_verified: list[QuestionFull] = []
            for q in candidates:
                # Evidence chunks for verification
                evidence = [index.get_chunk(scid) for scid in q.source_chunk_ids]
                evidence_clean = [c for c in evidence if c is not None]
                vq = verify_question(q, evidence_clean)

                if vq.verified:
                    concept_verified.append(vq)
                    total_verified += 1
                else:
                    for check_name, info in vq.verify_notes.items():
                        if not info.get("passed", False):
                            check_failures[check_name] += 1

            # Save progress for this concept
            concept_marker.write_text(
                json.dumps([q.model_dump() for q in concept_verified], indent=2), encoding="utf-8"
            )
            verified_questions.extend(concept_verified)
        except Exception as exc:
            logger.warning("Generation failed for concept %s: %s", cid, exc)

    # Cluster questions for repetition control
    logger.info("Clustering %d verified questions...", len(verified_questions))
    final_questions = _cluster_questions(verified_questions, threshold=settings.QUESTION_DEDUP_SIM)

    # Save to bank.jsonl
    with settings.BANK_PATH.open("w", encoding="utf-8") as f:
        for q in final_questions:
            f.write(q.model_dump_json() + "\n")

    # Statistics reporting
    pass_rate = (total_verified / total_generated * 100) if total_generated > 0 else 0.0
    print("\n==========================================")
    print("🎯 Question Bank Build Completed")
    print(f"Total Candidates Generated : {total_generated}")
    print(f"Total Verified Questions   : {total_verified} ({pass_rate:.1f}% pass rate)")
    print(f"Final Clustered Bank Size  : {len(final_questions)}")
    print("\nVerification Check Failures:")
    for check_name, fail_count in check_failures.items():
        print(f"  - {check_name}: {fail_count} failures")

    # Flag concepts with low coverage (< 4 questions)
    concept_counts = Counter([q.concept_ids[0] for q in final_questions if q.concept_ids])
    low_cov = [cid for cid in concepts if concept_counts[cid] < 4]
    if low_cov:
        print(f"\n⚠️ Concepts with < 4 questions ({len(low_cov)}): {', '.join(low_cov[:5])}...")
    print(f"Output saved to: {settings.BANK_PATH.resolve()}")
    print("==========================================\n")


if __name__ == "__main__":
    main()
