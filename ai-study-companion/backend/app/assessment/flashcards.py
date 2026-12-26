"""
app/assessment/flashcards.py
Revision flashcard generation for student's weakest concepts using retrieved source chunks.
"""
from __future__ import annotations

import logging
from typing import Optional

from pydantic import BaseModel

from app import db
from app.config import settings
from app.llm import chat_json, llm_available
from app.retrieval.answer import _open_url
from app.retrieval.index import get_index
from app.retrieval.search import retrieve
from app.schemas import Citation, Flashcard
from app.services.lessons import citations_for_concept, first_sentences, get_lesson

logger = logging.getLogger(__name__)

_flashcard_cache: dict[str, list[Flashcard]] = {}


class _FlashOut(BaseModel):
    front: str
    back: str


def make_flashcards(student_id: str, n: int = 10, subject_id: str | None = None) -> list[Flashcard]:
    """Generate source-grounded revision flashcards for weakest concepts."""
    cache_key = f"{student_id}_{n}_{subject_id or 'all'}"
    if cache_key in _flashcard_cache:
        return _flashcard_cache[cache_key]

    index = get_index()
    concepts = index.get_concepts(subject_id) if subject_id else index.concepts
    if not concepts:
        return []

    from app.learner import profile as learner_profile

    all_cids = list(concepts.keys())
    masteries = learner_profile.get_concept_masteries(student_id, all_cids)

    # Sort concepts by effective mastery ascending
    weakest_cids = sorted(all_cids, key=lambda cid: masteries.get(cid, settings.BKT_P_INIT))[:n]

    flashcards: list[Flashcard] = []

    for cid in weakest_cids:
        cdata = concepts[cid]
        cname = cdata["name"]
        lesson = get_lesson(cid) or {}

        # Retrieve top chunk
        hits = retrieve(cname, concept_ids=[cid], top_n=1, subject_id=subject_id)
        cites = citations_for_concept(index, cid, n_max=1)
        if not hits or not cites:
            continue
        chunk = hits[0].chunk
        cite = cites[0]

        if llm_available("gen") and lesson.get("summary"):
            prompt = (
                f'Create a high-yield study flashcard for the concept "{cname}" based strictly on this source:\n'
                f"{chunk.text}\n\n"
                'Return JSON: {"front": "Concise conceptual question or prompt", "back": "Direct, clear answer"}'
            )
            try:
                res: _FlashOut = chat_json(prompt, _FlashOut, role="gen", temperature=0.2)
                flashcards.append(Flashcard(front=res.front, back=res.back, concept_id=cid, citation=cite))
                continue
            except Exception as exc:
                logger.warning("Flashcard generation failed for %s: %s", cid, exc)

        # Offline/demo fallback: use the authored lesson summary and top source snippet.
        front = f"Explain: {cname}. What is the key idea?"
        back = lesson.get("summary") or first_sentences(chunk.text, max_sentences=2)
        flashcards.append(Flashcard(front=front, back=back, concept_id=cid, citation=cite))

    _flashcard_cache[cache_key] = flashcards
    return flashcards


if __name__ == "__main__":
    print("flashcards.py syntax & imports: PASS")
