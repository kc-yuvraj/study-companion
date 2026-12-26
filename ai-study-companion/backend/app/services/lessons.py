"""Load pre-authored demo micro-lessons and attach source citations."""
from __future__ import annotations

import json
import re
from typing import Optional

from app.config import settings
from app.retrieval.answer import _open_url
from app.schemas import Citation

_LESSON_PATH_ATTR = "_lesson_cache"


def load_lessons() -> dict:
    """Read lessons.json from runtime data (fall back to seed if not copied yet)."""
    path = settings.data_path / "lessons.json"
    if not path.exists():
        path = settings.seed_dir / "lessons.json"
    if not path.exists():
        return {}
    try:
        key = str(path.resolve())
        cached = getattr(load_lessons, _LESSON_PATH_ATTR, None)
        mtime = path.stat().st_mtime
        if cached and cached[0] == key and cached[1] == mtime:
            return cached[2]
        data = json.loads(path.read_text(encoding="utf-8"))
        setattr(load_lessons, _LESSON_PATH_ATTR, (key, mtime, data))
        return data
    except Exception:
        return {}


def get_lesson(concept_id: str) -> Optional[dict]:
    return load_lessons().get(concept_id)


def citations_for_concept(index, concept_id: str, n_max: int = 2) -> list[Citation]:
    """Build citations from chunks tagged with this concept, in document order."""
    chunks = [c for c in index.chunks if concept_id in c.concept_ids]
    chunks.sort(key=lambda c: (c.source, str(c.location)))
    out: list[Citation] = []
    for n, chunk in enumerate(chunks[:n_max], start=1):
        out.append(Citation(
            n=n,
            chunk_id=chunk.id,
            source=chunk.source,
            source_title=chunk.source_title,
            type=chunk.type,
            location=chunk.location,
            snippet=chunk.text[:220],
            open_url=_open_url(chunk),
            image_url=f"/media/{chunk.image_path}" if chunk.image_path else None,
        ))
    return out


def first_sentences(text: str, max_sentences: int = 2, max_chars: int = 300) -> str:
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    out = " ".join(sents[:max_sentences]).strip()
    return out[:max_chars]
