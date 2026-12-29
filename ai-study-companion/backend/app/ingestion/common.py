"""
app/ingestion/common.py
Shared helpers for all ingestion modules.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Literal, Optional

import fitz  # PyMuPDF

from app.schemas import Chunk
from app.subjects import normalize_subject_id

logger = logging.getLogger(__name__)


def new_chunk(
    text: str,
    type: Literal["pdf", "slide", "video", "figure"],
    source: str,
    source_title: str,
    location: dict,
    image_path: Optional[str] = None,
    lang: str = "en",
    subject_id: str = "general",
) -> Chunk:
    """Create a Chunk with a deterministic 8-char hex id.
    id = first 8 chars of sha1(subject_id + source + json(location) + text[:50])
    """
    subject_id = normalize_subject_id(subject_id)
    raw = subject_id + source + json.dumps(location, sort_keys=True) + text[:50]
    chunk_id = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    return Chunk(
        id=chunk_id,
        subject_id=subject_id,
        text=text,
        type=type,
        source=source,
        source_title=source_title,
        location=location,
        image_path=image_path,
        lang=lang,
    )


def save_chunks(chunks: list[Chunk], path: Path | str) -> None:
    """Append chunks to a JSONL file, deduplicating by id."""
    target_path = Path(path)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    existing_ids: set[str] = set()
    if target_path.exists():
        with target_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        data = json.loads(line)
                        if "id" in data:
                            existing_ids.add(data["id"])
                    except Exception:
                        continue

    new_count = 0
    with target_path.open("a", encoding="utf-8") as f:
        for c in chunks:
            if c.id not in existing_ids:
                f.write(c.model_dump_json() + "\n")
                existing_ids.add(c.id)
                new_count += 1
    logger.info("Saved %d new chunks to %s (total: %d)", new_count, target_path, len(existing_ids))


def write_chunks(chunks: list[Chunk], path: Path | str) -> None:
    """Atomically replace a chunks JSONL file with exactly the provided list."""
    target_path = Path(path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(target_path.name + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(c.model_dump_json() + "\n")
    os.replace(tmp_path, target_path)
    logger.info("Wrote %d chunks to %s", len(chunks), target_path)


def load_chunks(path: Path | str) -> list[Chunk]:
    """Load all chunks from a JSONL file."""
    target_path = Path(path)
    if not target_path.exists():
        return []
    chunks: list[Chunk] = []
    with target_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                chunks.append(Chunk.model_validate_json(line))
    return chunks


def render_pdf_pages(pdf_path: Path | str, out_dir: Path | str, dpi: int = 110) -> list[Path]:
    """Render each PDF page to a PNG file using PyMuPDF (~110 dpi).
    Skips rendering if image already exists.
    Returns list of Path objects for rendered pages.
    """
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(str(pdf_path))
    rendered_paths: list[Path] = []
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)

    stem = pdf_path.stem
    for page_num in range(len(doc)):
        out_file = out_dir / f"{stem}_p{page_num + 1}.png"
        if not out_file.exists():
            page = doc[page_num]
            pix = page.get_pixmap(matrix=mat, alpha=False)
            pix.save(str(out_file))
        rendered_paths.append(out_file)
    doc.close()
    return rendered_paths


def title_from_filename(name: str) -> str:
    """Convert filename like 'The_French_Revolution.pdf' to a readable title."""
    stem = Path(name).stem
    cleaned = re.sub(r"[_\-]+", " ", stem).strip()
    if not cleaned:
        return stem
    small = {"a", "an", "and", "as", "at", "but", "by", "for", "from", "in", "of", "on", "or", "the", "to", "vs", "with"}
    words = cleaned.split()
    out: list[str] = []
    for i, word in enumerate(words):
        if word.isupper() and 2 <= len(word) <= 5:
            out.append(word)
        elif i > 0 and word.lower() in small:
            out.append(word.lower())
        else:
            out.append(word[:1].upper() + word[1:])
    return " ".join(out)


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir) / "test_chunks.jsonl"
        c1 = new_chunk("Sample text for testing chunk creation.", "pdf", "book.pdf", "Book Chapter 1", {"page": 1})
        c2 = new_chunk("Another chunk sample text.", "slide", "slides.pdf", "Slide Deck", {"slide": 2})

        save_chunks([c1, c2], tmp_path)
        # Attempt duplicate save
        save_chunks([c1], tmp_path)

        loaded = load_chunks(tmp_path)
        assert len(loaded) == 2, f"Expected 2 chunks, got {len(loaded)}"
        assert loaded[0].id == c1.id
        print(f"Title from filename: {title_from_filename('lec3_entropy.mp4')}")
        print("common.py smoke test: PASS")
