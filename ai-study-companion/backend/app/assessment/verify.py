"""
app/assessment/verify.py
Cross-model 4-check verification for question bank quality and ground truth validation.
"""
from __future__ import annotations

import logging
import math
import subprocess
import sys
from typing import Optional

from pydantic import BaseModel

from app.assessment.grade import grade_answer
from app.config import settings
from app.llm import chat, chat_json
from app.schemas import Chunk, QuestionFull

logger = logging.getLogger(__name__)


class _BlindSolveMCQ(BaseModel):
    answer: str  # option id, e.g. "A"


class _BlindSolveNumerical(BaseModel):
    answer: str  # numeric value


class _BlindSolveShort(BaseModel):
    answer: str  # short explanation text


class _GroundingCheck(BaseModel):
    supported: bool
    reason: str = ""


def _check1_blind_solve(q: QuestionFull, chunks: list[Chunk]) -> tuple[bool, str]:
    """Check 1: Verifier model solves question blindly (without seeing the answer key)."""
    sources_text = "\n\n".join([f"[{i+1}] {c.text}" for i, c in enumerate(chunks)])

    if q.type == "mcq":
        options_text = "\n".join([f"{opt['id']}: {opt['text']}" for opt in (q.options or [])])
        prompt = (
            f"Sources:\n{sources_text}\n\n"
            f"Question:\n{q.question}\n\n"
            f"Options:\n{options_text}\n\n"
            "Based strictly on the sources, select the single correct option id.\n"
            'Return JSON: {"answer": "A"|"B"|"C"|"D"}'
        )
        try:
            res: _BlindSolveMCQ = chat_json(prompt, _BlindSolveMCQ, role="verify", temperature=0.1)
            is_correct = res.answer.strip().upper() == q.answer.strip().upper()
            return is_correct, f"Verifier answered: {res.answer}, key: {q.answer}"
        except Exception as exc:
            return False, f"Blind solve failed: {exc}"

    elif q.type == "numerical":
        prompt = (
            f"Sources:\n{sources_text}\n\n"
            f"Question:\n{q.question}\n\n"
            "Calculate the numerical answer based strictly on the sources.\n"
            'Return JSON: {"answer": "<numeric value>"}'
        )
        try:
            res: _BlindSolveNumerical = chat_json(prompt, _BlindSolveNumerical, role="verify", temperature=0.1)
            score, is_correct, _ = grade_answer(q, res.answer)
            return is_correct, f"Verifier answered: {res.answer}, key: {q.answer}"
        except Exception as exc:
            return False, f"Blind solve failed: {exc}"

    else:
        # q.type == "short"
        prompt = (
            f"Sources:\n{sources_text}\n\n"
            f"Question:\n{q.question}\n\n"
            "Answer this question in 1-2 concise sentences based strictly on the sources.\n"
            'Return JSON: {"answer": "..."}'
        )
        try:
            res: _BlindSolveShort = chat_json(prompt, _BlindSolveShort, role="verify", temperature=0.1)
            score, is_correct, _ = grade_answer(q, res.answer)
            return is_correct, f"Verifier score: {score:.2f}, key: {q.answer}"
        except Exception as exc:
            return False, f"Blind solve failed: {exc}"


def _check2_code_check(q: QuestionFull) -> tuple[bool, str]:
    """Check 2: Run solution_code for numerical questions in an isolated subprocess."""
    if q.type != "numerical":
        return True, "N/A (not numerical)"

    if not q.solution_code:
        return False, "Missing solution_code for numerical question"

    exec_script = f"""
import math
{q.solution_code}
val = solve()
print(f"{{float(val):.8g}}")
"""
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-c", exec_script],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return False, f"Code error: {proc.stderr.strip()[:100]}"

        val_str = proc.stdout.strip()
        calculated = float(val_str)
        key_val = float(q.answer)
        tol = max(abs(key_val) * q.tolerance, 1e-6)
        if abs(calculated - key_val) <= tol:
            return True, f"Calculated: {calculated}, key: {key_val}"
        return False, f"Value mismatch: code produced {calculated}, key is {key_val}"
    except Exception as exc:
        return False, f"Subprocess exception: {exc}"


def _check3_grounding(q: QuestionFull, chunks: list[Chunk]) -> tuple[bool, str]:
    """Check 3: Cross-model check verifying that the key and explanation are supported by sources."""
    sources_text = "\n\n".join([f"[{i+1}] {c.text}" for i, c in enumerate(chunks)])
    prompt = (
        f"Sources:\n{sources_text}\n\n"
        f"Question: {q.question}\n"
        f"Correct Answer: {q.answer}\n"
        f"Explanation: {q.explanation}\n\n"
        "Is this answer key and explanation fully supported by the sources, with zero outside hallucination?\n"
        'Return JSON: {"supported": bool, "reason": "short explanation"}'
    )
    try:
        res: _GroundingCheck = chat_json(prompt, _GroundingCheck, role="verify", temperature=0.1)
        return res.supported, res.reason
    except Exception as exc:
        return False, f"Grounding check failed: {exc}"


def _check4_quality_rules(q: QuestionFull) -> tuple[bool, str]:
    """Check 4: Rule-based heuristic sanity checks."""
    # 1. Length check
    if not (15 <= len(q.question) <= 500):
        return False, f"Question length {len(q.question)} out of bounds (15-500)"

    # 2. MCQ rules
    if q.type == "mcq":
        opts = q.options or []
        if len(opts) != 4:
            return False, f"MCQ has {len(opts)} options, expected 4"
        opt_texts = [o["text"].strip().lower() for o in opts]
        if len(set(opt_texts)) != 4:
            return False, "MCQ has duplicate options"

        for ot in opt_texts:
            if "all of the above" in ot or "none of the above" in ot:
                return False, "MCQ contains forbidden 'all/none of the above'"

    # 3. Leak check: answer text directly appearing in question
    if q.type == "mcq":
        # Check if the text of the correct option is trivially revealed in the question
        correct_opt = next((o["text"] for o in (q.options or []) if o["id"] == q.answer), "")
        if len(correct_opt) > 10 and correct_opt.lower() in q.question.lower():
            return False, "Answer text leaks in the question string"

    return True, "Quality rules passed"


def verify_question(q: QuestionFull, chunks: list[Chunk]) -> QuestionFull:
    """Execute all 4 verification checks on a candidate question."""
    notes: dict[str, Any] = {}

    c4_pass, c4_msg = _check4_quality_rules(q)
    notes["check4_quality"] = {"passed": c4_pass, "details": c4_msg}

    c2_pass, c2_msg = _check2_code_check(q)
    notes["check2_code"] = {"passed": c2_pass, "details": c2_msg}

    if not (c4_pass and c2_pass):
        q.verified = False
        q.verify_notes = notes
        return q

    c1_pass, c1_msg = _check1_blind_solve(q, chunks)
    notes["check1_solve"] = {"passed": c1_pass, "details": c1_msg}

    c3_pass, c3_msg = _check3_grounding(q, chunks)
    notes["check3_grounding"] = {"passed": c3_pass, "details": c3_msg}

    q.verified = c1_pass and c2_pass and c3_pass and c4_pass
    q.verify_notes = notes
    return q


if __name__ == "__main__":
    print("verify.py syntax & imports: PASS")
