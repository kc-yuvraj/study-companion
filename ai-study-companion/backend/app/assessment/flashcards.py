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
from app.llm import chat_json
from app.retrieval.answer import _open_url
from app.retrieval.index import get_index
from app.retrieval.search import retrieve
from app.schemas import Citation, Flashcard

logger = logging.getLogger(__name__)

_flashcard_cache: dict[str, list[Flashcard]] = {}


class _FlashOut(BaseModel):
    front: str
    back: str


def make_flashcards(student_id: str, n: int = 10) -> list[Flashcard]:
    """Generate source-grounded revision flashcards for weakest concepts."""
    cache_key = f"{student_id}_{n}"
    if cache_key in _flashcard_cache:
        return _flashcard_cache[cache_key]

    index = get_index()
    concepts = index.concepts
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

        # Retrieve top chunk
        hits = retrieve(cname, concept_ids=[cid], top_n=1)
        if not hits:
            continue

        chunk = hits[0].chunk
        prompt = (
            f'Create a high-yield study flashcard for the concept "{cname}" based strictly on this source:\n'
            f"{chunk.text}\n\n"
            'Return JSON: {"front": "Concise conceptual question or prompt", "back": "Direct, clear answer"}'
        )

        try:
            res: _FlashOut = chat_json(prompt, _FlashOut, role="gen", temperature=0.2)
            cite = Citation(
                n=1,
                chunk_id=chunk.id,
                source=chunk.source,
                source_title=chunk.source_title,
                type=chunk.type,
                location=chunk.location,
                snippet=chunk.text[:220],
                open_url=_open_url(chunk),
                image_url=f"/media/{chunk.image_path}" if chunk.image_path else None,
            )
            flashcards.append(
                Flashcard(
                    front=res.front,
                    back=res.back,
                    concept_id=cid,
                    citation=cite,
                )
            )
        except Exception as exc:
            logger.warning("Flashcard generation failed for %s: %s", cid, exc)

    _flashcard_cache[cache_key] = flashcards
    return flashcards


if __name__ == "__main__":
    print("flashcards.py syntax & imports: PASS")
