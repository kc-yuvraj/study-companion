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
_flashcard_concept_cache: dict[str, Flashcard] = {}
_flashcard_previous: dict[str, list[str]] = {}


class _FlashOut(BaseModel):
    front: str
    back: str


def make_flashcards(
    student_id: str,
    n: int = 10,
    subject_id: str | None = None,
    refresh: bool = False,
) -> list[Flashcard]:
    """Generate source-grounded revision flashcards, rotating through weak/unreviewed concepts."""
    cache_key = f"{student_id}_{n}_{subject_id or 'all'}"
    scope_key = f"{student_id}_{subject_id or 'all'}"
    if not refresh and cache_key in _flashcard_cache:
        return _flashcard_cache[cache_key]

    index = get_index()
    concepts = index.get_concepts(subject_id) if subject_id else index.concepts
    if not concepts:
        return []

    from app.learner import profile as learner_profile

    all_cids = list(concepts.keys())
    masteries = learner_profile.get_concept_masteries(student_id, all_cids)
    mastery_rows = db.get_mastery(student_id)

    def attempts_for(cid: str) -> int:
        return int((mastery_rows.get(cid) or {}).get("n_attempts") or 0)

    # Weakest first, preferring unreviewed concepts at equal mastery.
    ranked = sorted(
        all_cids,
        key=lambda cid: (
            masteries.get(cid, settings.BKT_P_INIT),
            1 if attempts_for(cid) > 0 else 0,
            cid,
        ),
    )
    if refresh:
        previous = set(_flashcard_previous.get(scope_key, []))
        fresh = [cid for cid in ranked if cid not in previous]
        reused = [cid for cid in ranked if cid in previous]
        if len(fresh) >= n:
            selected_cids = fresh[:n]
        else:
            selected_cids = (fresh + reused)[:n]
    else:
        selected_cids = ranked[:n]

    flashcards: list[Flashcard] = []

    for cid in selected_cids:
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

        concept_cache_key = f"{cid}:{chunk.id}"
        cached_card = _flashcard_concept_cache.get(concept_cache_key)
        if cached_card is not None:
            flashcards.append(cached_card.model_copy(update={"citation": cite}))
            continue

        card: Flashcard | None = None
        if llm_available("gen") and lesson.get("summary"):
            prompt = (
                f'Create a high-yield study flashcard for the concept "{cname}" based strictly on this source:\n'
                f"{chunk.text}\n\n"
                'Return JSON: {"front": "Concise conceptual question or prompt", "back": "Direct, clear answer"}'
            )
            try:
                res: _FlashOut = chat_json(prompt, _FlashOut, role="gen", temperature=0.2)
                card = Flashcard(front=res.front, back=res.back, concept_id=cid, citation=cite)
            except Exception as exc:
                logger.warning("Flashcard generation failed for %s: %s", cid, exc)

        if card is None:
            # Offline/demo fallback: use the authored lesson summary and top source snippet.
            front = f"Explain: {cname}. What is the key idea?"
            back = lesson.get("summary") or first_sentences(chunk.text, max_sentences=2)
            card = Flashcard(front=front, back=back, concept_id=cid, citation=cite)

        _flashcard_concept_cache[concept_cache_key] = card
        flashcards.append(card)

    if flashcards:
        _flashcard_previous[scope_key] = [card.concept_id for card in flashcards]
    _flashcard_cache[cache_key] = flashcards
    return flashcards


if __name__ == "__main__":
    print("flashcards.py syntax & imports: PASS")
