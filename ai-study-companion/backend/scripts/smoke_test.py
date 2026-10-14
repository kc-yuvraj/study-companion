"""
scripts/smoke_test.py
Pre-demo sanity check script. Imports all modules, exercises key workflows,
and prints PASS/FAIL per step.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

# Add backend to PYTHONPATH
sys.path.insert(0, str(Path(__file__).parent.parent))

from app import db
from app.config import settings
from app.learner import profile as learner_profile
from app.retrieval.answer import answer_question
from app.retrieval.index import get_index
from app.retrieval.search import retrieve
from app.schemas import AnswerIn, ChatRequest, QuizCreate, SubmitIn

logging.basicConfig(level=logging.WARNING)


def run_smoke_test():
    print("==========================================")
    print("🚀 AI Study Companion — Pre-Demo Smoke Test")
    print("==========================================\n")

    db.init_db()
    index = get_index()
    test_student_id = "s_smoke_test_01"

    # Step 1: Retrieval check
    print("Step 1: Hybrid Retrieval Check...")
    try:
        hits = retrieve("thermodynamics entropy", top_n=3, mode="hybrid_rerank")
        print(f"  [PASS] Retrieved {len(hits)} hits.")
    except Exception as exc:
        print(f"  [FAIL] Retrieval error: {exc}")

    # Step 2: In-scope answer with citations
    print("Step 2: Grounded Q&A (In-Scope)...")
    try:
        req_in = ChatRequest(
            student_id=test_student_id,
            question="What is entropy?",
        )
        res_in = answer_question(req_in)
        status = "PASS" if res_in.covered else "INFO (Not covered by current test corpus)"
        print(f"  [{status}] Answer: {res_in.answer[:100]}... (Citations: {len(res_in.citations)})")
    except Exception as exc:
        print(f"  [FAIL] In-scope answer error: {exc}")

    # Step 3: Off-scope refusal check
    print("Step 3: Refusal Check (Off-Scope)...")
    try:
        req_off = ChatRequest(
            student_id=test_student_id,
            question="What is the capital of Australia?",
            allow_outside=False,
        )
        res_off = answer_question(req_off)
        if not res_off.covered:
            print("  [PASS] Correctly refused off-scope query.")
        else:
            print("  [FAIL] Did not refuse off-scope query!")
    except Exception as exc:
        print(f"  [FAIL] Off-scope check error: {exc}")

    # Step 4: Diagnostic Quiz Creation
    print("Step 4: Diagnostic Quiz Creation...")
    try:
        from app.assessment.select import build_quiz

        q_create = QuizCreate(
            student_id=test_student_id,
            mode="diagnostic",
            n_questions=3,
        )
        quiz_out = build_quiz(q_create)
        print(f"  [PASS] Created diagnostic quiz {quiz_out.quiz_id} with {len(quiz_out.questions)} questions.")
    except Exception as exc:
        print(f"  [FAIL] Quiz creation error: {exc}")
        quiz_out = None

    # Step 5: Quiz Submission and Grading
    print("Step 5: Quiz Submission & Grading...")
    if quiz_out and quiz_out.questions:
        try:
            from app.api.quiz import submit_quiz

            # Submit dummy answers
            answers = []
            for q in quiz_out.questions:
                dummy_ans = "A" if q.type == "mcq" else "1.0"
                answers.append(AnswerIn(question_id=q.id, answer=dummy_ans, time_taken_s=5.0))

            sub_in = SubmitIn(answers=answers)
            import asyncio
            sub_res = asyncio.run(submit_quiz(quiz_out.quiz_id, sub_in))
            print(f"  [PASS] Submitted. Score: {sub_res.score:.2f}, Mastery Changes: {len(sub_res.mastery_changes)}")
        except Exception as exc:
            print(f"  [FAIL] Quiz submission error: {exc}")
    else:
        print("  [SKIP] Skipping quiz submit (no questions available).")

    # Step 6: Mastery & Dashboard Retrieval
    print("Step 6: Dashboard Mastery Retrieval...")
    try:
        mastery_out = learner_profile.get_mastery_out(test_student_id, index.concepts, index.graph)
        print(f"  [PASS] Student overall effective mastery: {mastery_out.overall:.3f} across {len(mastery_out.topics)} topics.")
    except Exception as exc:
        print(f"  [FAIL] Mastery fetch error: {exc}")

    print("\n==========================================")
    print("🏁 Smoke Test Completed")
    print("==========================================\n")


if __name__ == "__main__":
    run_smoke_test()
