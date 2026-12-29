"""
app/assessment/flashcards.py
Revision flashcard generation for student's weakest concepts using retrieved source chunks.
"""
from __future__ import annotations

import logging
import re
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
from app.services.text_match import semantic_terms
from app.services.text_norm import clean_extracted_text

logger = logging.getLogger(__name__)

_METADATA_LINE_RE = re.compile(
    r"^\s*(chapter|unit|lesson|part|page|grade|book|name|date|class|subject)\b[\s:.\-]*",
    re.IGNORECASE,
)


def _extractive_flashcard(concept_name: str, chunk_text: str, source_title: str = "") -> tuple[str, str]:
    """Build a content-based offline flashcard instead of a generic 'key idea' card."""
    cleaned = clean_extracted_text(chunk_text or "")
    title_norm = re.sub(r"\s+", " ", (source_title or "").strip().lower())
    title_terms = semantic_terms(source_title or "")
    lines = [line.strip() for line in cleaned.split("\n") if line.strip()]

    def _is_metadata_line(line: str) -> bool:
        raw = line.strip()
        low = raw.lower()
        if _METADATA_LINE_RE.match(low):
            return True
        if title_norm and (low == title_norm or low.startswith(title_norm)):
            return True
        # Standalone title/heading lines (e.g. "Photosynthesis: Capturing Light Energy")
        # are page furniture, not the answer sentence.
        words = raw.split()
        alpha = re.findall(r"[A-Za-z][A-Za-z'-]*", raw)
        if (
            len(words) <= 14
            and alpha
            and not re.search(r"[.!?]$", raw)
            and "=" not in raw
            and not re.search(r"\d", raw)
        ):
            cap_ratio = sum(1 for w in alpha if w[:1].isupper()) / len(alpha)
            if cap_ratio >= 0.5 or ":" in raw:
                return True
        line_terms = semantic_terms(line)
        if title_terms and line_terms and len(line_terms & title_terms) / len(line_terms) >= 0.7:
            return True
        return False

    body_lines = [
        line for line in lines
        if not _is_metadata_line(line) and len(line.split()) >= 5
    ]
    body = " ".join(body_lines) if body_lines else re.sub(r"\s+", " ", cleaned)
    sentences = [
        re.sub(r"\s+", " ", sent).strip()
        for sent in re.split(r"(?<=[.!?])\s+", body)
        if len(sent.strip()) >= 25
    ]
    name_terms = semantic_terms(concept_name)
    if not sentences:
        back = re.sub(r"\s+", " ", cleaned).strip()[:360] or f"Review {concept_name} in your notes."
        return f"What does your material say about {concept_name}?", back
    scored: list[tuple[float, str]] = []
    for sent in sentences:
        s_terms = semantic_terms(sent)
        overlap = len(name_terms & s_terms) if name_terms else 0
        title_overlap = (len(s_terms & title_terms) / len(s_terms)) if (title_terms and s_terms) else 0.0
        # Sentences that only echo the document title/metadata should not become the answer.
        metadata_penalty = 2.0 if (title_overlap >= 0.7 and overlap == 0) else 0.0
        length_bonus = 0.5 if 10 <= len(sent.split()) <= 45 else 0.0
        scored.append((overlap * 2.0 + length_bonus - metadata_penalty, sent))
    scored.sort(key=lambda item: (-item[0], item[1]))
    chosen = [scored[0][1]]
    if len(scored) > 1:
        candidate = f"{chosen[0]} {scored[1][1]}"
        if scored[1][0] >= scored[0][0] - 0.75 and len(candidate.split()) <= 55:
            chosen.append(scored[1][1])
    back = " ".join(chosen).strip()[:440]
    front = (
        f"What does your material say about {concept_name}?"
        if concept_name else "What is the main point of this source?"
    )
    return front, back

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
        if len(reused) > 1:
            # Rotate even when the requested deck covers every concept, so Reload visibly changes.
            reused = reused[1:] + reused[:1]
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
        if llm_available("gen") and (chunk.text or "").strip():
            prompt = (
                f'Create one high-yield study flashcard for the concept "{cname}" using ONLY the source excerpt below.\n'
                "The question must ask something specific that the excerpt answers (never 'What is the key idea?'). "
                "The answer must be a direct 1-2 sentence explanation grounded in the excerpt, not metadata or just the concept name.\n\n"
                f"SOURCE:\n{chunk.text[:1500]}\n\n"
                'Return JSON: {"front": "specific question", "back": "direct answer from the source"}'
            )
            try:
                res: _FlashOut = chat_json(prompt, _FlashOut, role="gen", temperature=0.2)
                if res.front.strip() and res.back.strip():
                    card = Flashcard(front=res.front.strip(), back=res.back.strip(), concept_id=cid, citation=cite)
            except Exception as exc:
                logger.warning("Flashcard generation failed for %s: %s", cid, exc)

        if card is None:
            # Offline/demo fallback: extract the most relevant sentence(s) from the source chunk.
            if lesson.get("summary"):
                front = str(
                    lesson.get("teach_back_prompt")
                    or lesson.get("takeaway")
                    or f"Explain {cname} in your own words."
                ).strip()
                back = lesson["summary"]
            else:
                front, back = _extractive_flashcard(cname, chunk.text, chunk.source_title or "")
            card = Flashcard(front=front, back=back, concept_id=cid, citation=cite)

        _flashcard_concept_cache[concept_cache_key] = card
        flashcards.append(card)

    if flashcards:
        _flashcard_previous[scope_key] = [card.concept_id for card in flashcards]
    _flashcard_cache[cache_key] = flashcards
    return flashcards


if __name__ == "__main__":
    print("flashcards.py syntax & imports: PASS")
