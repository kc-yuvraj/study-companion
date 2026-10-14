"""
app/api/media.py
GET /source/{chunk_id} — returns chunk metadata + open/image URLs + neighbours.
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.retrieval.index import get_index
from app.retrieval.answer import _open_url

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/source/{chunk_id}")
async def get_source(chunk_id: str) -> dict:
    """
    Return chunk metadata, open_url, image_url, and prev/next neighbour chunk ids.
    open_url rules:
      pdf   -> /files/{source}#page={n}
      slide -> /files/{source}#page={n}   (plus image_url pointing to the slide PNG)
      video -> /files/{source}#t={start}
      figure-> the underlying source URL derived from the chunk's location
    """
    index = get_index()
    chunk = index.get_chunk(chunk_id)
    if chunk is None:
        raise HTTPException(status_code=404, detail=f"Chunk {chunk_id} not found.")

    open_url = _open_url(chunk)
    image_url: str | None = None
    if chunk.image_path:
        image_url = f"/media/{chunk.image_path}"

    # Find neighbours in the chunk list (same source, adjacent by position)
    all_chunks = index.chunks
    same_source = [c for c in all_chunks if c.source == chunk.source]
    pos = next((i for i, c in enumerate(same_source) if c.id == chunk_id), None)

    prev_id: str | None = same_source[pos - 1].id if pos and pos > 0 else None
    next_id: str | None = same_source[pos + 1].id if pos is not None and pos < len(same_source) - 1 else None

    return {
        "chunk": chunk.model_dump(),
        "open_url": open_url,
        "image_url": image_url,
        "neighbors": [prev_id, next_id],
    }
