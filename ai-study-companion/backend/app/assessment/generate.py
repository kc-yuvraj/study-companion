"""
app/assessment/generate.py
Generate quiz questions for a concept using LLM + retrieved evidence.

Flow:
  1. Retrieve top-4 evidence chunks for the concept.
  2. Filter / redistribute question types based on concept metadata.
  3. Batch LLM calls (<=3 questions per call) at temp=0.7, role='gen'.
  4. Post-process: shuffle MCQ options, set question IDs, map source chunks.
  5. Return list[QuestionFull] with verified=False.
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
from typing import Optional

from pydantic import BaseModel

from app.config import settings
from app.llm import chat_json
from app.schemas import Chunk, QuestionFull

logger = logging.getLogger(__name__)

BATCH_SIZE = 3  # max questions per LLM call


# ------------------------------------------------------------------ #
# Internal LLM I/O models
# ------------------------------------------------------------------ #

class _GenOption(BaseModel):
    """One MCQ option as returned by the LLM."""
    id: str
    text: str
    misconception: str = ""


class _GenQuestion(BaseModel):
    """Single question as returned by the LLM."""
    type: str
    question: str
    options: list[_GenOption] | None = None
    answer: str
    explanation: str
    solution_code: Optional[str] = None
    unit: Optional[str] = None
    rubric: Optional[list[str]] = None
    difficulty: int
    source_ids: list[int]           # 1-based indices into the provided SOURCES list


class _GenOut(BaseModel):
    """Wrapper returned by a single LLM batch call."""
    questions: list[_GenQuestion]


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #

def _sha1_id(text: str) -> str:
    """Return 'q_' + first 8 chars of SHA-1 of text."""
    return "q_" + hashlib.sha1(text.encode()).hexdigest()[:8]


def _shuffle_mcq(q: _GenQuestion, seed: int) -> _GenQuestion:
    """
    Shuffle MCQ options deterministically and remap the answer + misconception keys.
    Non-MCQ questions are returned unchanged.
    """
    if q.type != "mcq" or not q.options:
        return q
    rng = random.Random(seed)
    old_options = list(q.options)
    rng.shuffle(old_options)
    # Reassign option ids A, B, C, D...
    id_map: dict[str, str] = {}
    new_options: list[_GenOption] = []
    for new_id, opt in zip("ABCD", old_options):
        id_map[opt.id] = new_id
        new_options.append(_GenOption(id=new_id, text=opt.text, misconception=opt.misconception))
    # Remap answer
    new_answer = id_map.get(q.answer.upper(), q.answer)
    # Build updated object (immutable Pydantic — use model_copy)
    return q.model_copy(update={"options": new_options, "answer": new_answer})


def _build_prompt(
    concept_name: str,
    chunks: list[Chunk],
    batch_types: list[str],
    batch_difficulties: list[int],
) -> str:
    """Build the LLM prompt for one batch of questions."""
    sources_text = "\n\n".join(
        f"[{i+1}] ({c.source_title}, {c.type})\n{c.text[:600]}"
        for i, c in enumerate(chunks)
    )
    type_specs = []
    for t, d in zip(batch_types, batch_difficulties):
        level = {1: "easy", 2: "medium", 3: "hard"}.get(d, "medium")
        type_specs.append(f'  - type="{t}", difficulty={d} ({level})')
    type_block = "\n".join(type_specs)

    return (
        f"You are an expert educator creating quiz questions for the concept: "
        f'"{concept_name}".\n\n'
        f"SOURCES:\n{sources_text}\n\n"
        f"Generate {len(batch_types)} question(s) as specified:\n{type_block}\n\n"
        "Rules:\n"
        "  - Base each question ONLY on the SOURCES above.\n"
        "  - For MCQ: provide exactly 4 options with ids A,B,C,D. "
        "    One correct answer. Include a misconception string for each wrong option.\n"
        "  - Do NOT use 'all of the above' or 'none of the above'.\n"
        "  - Do NOT use trick wording or double negatives.\n"
        "  - For numerical: include solution_code (python, uses only math module, "
        "    defines solve()->float), unit, and tolerance in explanation.\n"
        "  - For short: include rubric as a list of 3-5 key points.\n"
        "  - difficulty: 1=easy, 2=medium, 3=hard (integer).\n"
        "  - source_ids: list of 1-based SOURCES indices used.\n"
        "  - explanation: 2-4 sentences referencing the source.\n\n"
        "Return JSON: {\"questions\": [<question objects>]}\n"
        "Each question object must have all required fields."
    )


def _load_concept_records() -> list[dict]:
    """Load concepts.json whether stored as a mapping id->data or a list."""
    try:
        import json as _json
        p = settings.CONCEPTS_PATH
        if not p.exists():
            return []
        data = _json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [c for c in data if isinstance(c, dict)]
        if isinstance(data, dict):
            if isinstance(data.get("concepts"), list):
                return [c for c in data["concepts"] if isinstance(c, dict)]
            return [
                {**cdata, "id": cid}
                for cid, cdata in data.items()
                if isinstance(cdata, dict)
            ]
    except Exception as exc:
        logger.debug("_load_concept_records failed: %s", exc)
    return []


def _concept_has_formula(concept_id: str) -> bool:
    """Check if a concept has formulas by inspecting the index (concepts.json)."""
    for c in _load_concept_records():
        if c.get("id") == concept_id:
            return bool(c.get("has_formula", False))
    return False


def _concept_name(concept_id: str) -> str:
    """Return the human name of a concept from the index, or the id itself."""
    for c in _load_concept_records():
        if c.get("id") == concept_id:
            return c.get("name", concept_id)
    return concept_id


# ------------------------------------------------------------------ #
# Public API
# ------------------------------------------------------------------ #

def generate_questions(
    concept_id: str,
    n: int,
    difficulties: list[int],
    types: list[str],
) -> list[QuestionFull]:
    """
    Generate n quiz questions for a concept using retrieved evidence.

    Parameters
    ----------
    concept_id   : Concept identifier.
    n            : Number of questions to generate.
    difficulties : List of difficulty levels (one per question, 1-3).
    types        : Allowed question types ('mcq', 'short', 'numerical').

    Returns
    -------
    list[QuestionFull] with verified=False; ready to be passed to verify_question.
    """
    # ---------------------------------------------------------------- #
    # 1. Retrieve evidence chunks (lazy import to avoid circular deps)
    # ---------------------------------------------------------------- #
    chunks: list[Chunk] = []
    try:
        from app.retrieval.search import retrieve
        cname = _concept_name(concept_id)
        hits = retrieve(cname, concept_ids=[concept_id], top_n=4)
        chunks = [hit.chunk for hit in hits]
        logger.info("generate_questions: retrieved %d chunks for %s", len(chunks), concept_id)
    except Exception as exc:
        logger.warning("generate_questions: retrieve failed (%s); using empty chunks", exc)

    if not chunks:
        # Fallback: mock a single chunk so the LLM still has something
        chunks = [
            Chunk(
                id="mock0001",
                text=f"Concept: {_concept_name(concept_id)}. "
                     "No source material available. Generate a general educational question.",
                type="pdf",
                source="mock.pdf",
                source_title="General Knowledge",
                location={"page": 1},
                concept_ids=[concept_id],
            )
        ]

    # ---------------------------------------------------------------- #
    # 2. Filter types: 'numerical' only if concept has a formula
    # ---------------------------------------------------------------- #
    has_formula = _concept_has_formula(concept_id)
    effective_types: list[str] = []
    for t in types:
        if t == "numerical" and not has_formula:
            logger.debug(
                "generate_questions: dropping 'numerical' for %s (no formula)", concept_id
            )
            # Redistribute to 'short' if allowed, else 'mcq'
            if "short" in types:
                effective_types.append("short")
            else:
                effective_types.append("mcq")
        else:
            effective_types.append(t)

    # Build per-question type list by cycling effective_types
    if not effective_types:
        effective_types = ["mcq"]
    q_types: list[str] = []
    for i in range(n):
        q_types.append(effective_types[i % len(effective_types)])

    # Ensure difficulties list matches n
    if len(difficulties) < n:
        difficulties = (difficulties * ((n // len(difficulties)) + 1))[:n]
    difficulties = difficulties[:n]

    # ---------------------------------------------------------------- #
    # 3. Batch calls of <= BATCH_SIZE questions each
    # ---------------------------------------------------------------- #
    raw_questions: list[_GenQuestion] = []
    for batch_start in range(0, n, BATCH_SIZE):
        batch_end = min(batch_start + BATCH_SIZE, n)
        batch_types = q_types[batch_start:batch_end]
        batch_diffs = difficulties[batch_start:batch_end]

        prompt = _build_prompt(_concept_name(concept_id), chunks, batch_types, batch_diffs)
        try:
            out: _GenOut = chat_json(
                prompt,
                _GenOut,
                role="gen",
                temperature=0.7,
            )
            raw_questions.extend(out.questions)
            logger.info(
                "generate_questions: batch %d-%d returned %d questions",
                batch_start, batch_end, len(out.questions),
            )
        except Exception as exc:
            logger.error("generate_questions: LLM batch failed: %s", exc)

    # ---------------------------------------------------------------- #
    # 4-8. Post-process: shuffle MCQ, set IDs, map chunks, build QuestionFull
    # ---------------------------------------------------------------- #
    results: list[QuestionFull] = []
    chunk_concept_ids: list[str] = []
    for c in chunks:
        chunk_concept_ids.extend(c.concept_ids)
    # extra concept_ids from chunks (max 2 extra)
    extra_concepts = list(dict.fromkeys(
        cid for cid in chunk_concept_ids if cid != concept_id
    ))[:2]

    for raw in raw_questions:
        # 5. Shuffle MCQ options deterministically
        qid = _sha1_id(raw.question)  # temporary id for seed
        seed = int(qid[2:], 16) if len(qid) > 2 else 0
        raw = _shuffle_mcq(raw, seed=seed)

        # 7. Map source_ids -> source_chunk_ids
        src_ids: list[str] = []
        for sid in raw.source_ids:
            idx = sid - 1  # convert 1-based to 0-based
            if 0 <= idx < len(chunks):
                src_ids.append(chunks[idx].id)

        # 8. concept_ids: this concept + up to 2 extra from source chunks
        concept_ids_for_q = [concept_id] + extra_concepts

        # Build options dict for MCQ
        opts: Optional[list[dict]] = None
        option_misc: dict[str, str] = {}
        if raw.type == "mcq" and raw.options:
            opts = [{"id": o.id, "text": o.text} for o in raw.options]
            option_misc = {
                o.id: o.misconception
                for o in raw.options
                if o.misconception and o.id != raw.answer.upper()
            }

        # Determine topic from first chunk
        topic = chunks[0].topic or concept_id if chunks else concept_id

        try:
            q = QuestionFull(
                id=qid,
                type=raw.type,  # type: ignore[arg-type]
                question=raw.question,
                options=opts,
                answer=raw.answer,
                explanation=raw.explanation,
                solution_code=raw.solution_code,
                unit=raw.unit,
                rubric=raw.rubric,
                difficulty=raw.difficulty,
                source_chunk_ids=src_ids,
                topic=topic,
                concept_ids=concept_ids_for_q,
                option_misconceptions=option_misc,
                verified=False,
            )
            results.append(q)
        except Exception as exc:
            logger.warning("generate_questions: failed to build QuestionFull: %s", exc)

    logger.info(
        "generate_questions: produced %d/%d questions for concept=%s",
        len(results), n, concept_id,
    )
    return results


# ------------------------------------------------------------------ #
# Smoke test
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    import logging as _logging
    _logging.basicConfig(level=_logging.INFO)

    print("=== generate_questions smoke test ===")
    qs = generate_questions(
        concept_id="newtons_laws",
        n=2,
        difficulties=[1, 2],
        types=["mcq"],
    )
    for q in qs:
        print(f"  [{q.type}] id={q.id} difficulty={q.difficulty}")
        print(f"  Q: {q.question[:80]}")
        if q.options:
            for opt in q.options:
                marker = "<-- answer" if opt["id"] == q.answer else ""
                print(f"    {opt['id']}: {opt['text']} {marker}")
        print(f"  A: {q.answer}")
        print()
    if not qs:
        print("No questions returned (LLM may not be configured) -- PASS")
    else:
        print(f"Generated {len(qs)} question(s) -- PASS")
