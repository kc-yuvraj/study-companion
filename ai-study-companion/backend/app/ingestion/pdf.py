"""
app/ingestion/pdf.py
PDF ingestion for textbooks and slide decks.
Extracts text blocks, renders page images, captions diagrams, strips repeated headers/footers.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from pathlib import Path
from typing import Literal

import fitz  # PyMuPDF

from app.config import settings
from app.ingestion.common import new_chunk, render_pdf_pages, title_from_filename
from app.ingestion.figures import caption_image
from app.schemas import Chunk

logger = logging.getLogger(__name__)


def _split_text_into_chunks(text: str, max_words: int, overlap_words: int) -> list[str]:
    """Splits single-page text into chunks with word overlap. Never crosses pages."""
    words = text.split()
    if not words:
        return []
    if len(words) <= max_words:
        return [" ".join(words)]

    chunks = []
    start = 0
    step = max(1, max_words - overlap_words)
    while start < len(words):
        chunk_words = words[start : start + max_words]
        if chunk_words:
            chunks.append(" ".join(chunk_words))
        if start + max_words >= len(words):
            break
        start += step
    return chunks


def ingest_pdf(
    path: str,
    kind: Literal["pdf", "slide"] = "pdf",
    subject_id: str = "general",
) -> list[Chunk]:
    """Ingest a PDF file into a list of Chunk objects."""
    pdf_path = Path(path)
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    source_name = pdf_path.name
    source_title = title_from_filename(source_name)

    # 1. Render pages to PNG
    rendered_pages = render_pdf_pages(pdf_path, settings.PAGES_DIR, dpi=110)

    doc = fitz.open(str(pdf_path))
    num_pages = len(doc)

    # 2. Extract raw lines per page to find repeating headers/footers (> 50% of pages)
    line_counts: Counter[str] = Counter()
    page_text_blocks: list[list[str]] = []

    for page_num in range(num_pages):
        page = doc[page_num]
        # Text blocks: block[4] is text, block[6] == 0 for text block
        blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
        # Sort blocks by vertical then horizontal position
        blocks.sort(key=lambda b: (b[1], b[0]))
        block_texts = [b[4].strip() for b in blocks]
        page_text_blocks.append(block_texts)

        # Count unique lines on this page
        seen_lines_on_page = set()
        for bt in block_texts:
            for line in bt.splitlines():
                norm_line = line.strip().lower()
                if len(norm_line) > 3 and not norm_line.isnumeric():
                    seen_lines_on_page.add(norm_line)
        for nl in seen_lines_on_page:
            line_counts[nl] += 1

    header_footer_lines = {
        line for line, count in line_counts.items() if count > max(2, num_pages * 0.5)
    }

    chunks: list[Chunk] = []

    for page_num in range(num_pages):
        page = doc[page_num]
        page_idx = page_num + 1
        page_img = rendered_pages[page_num] if page_num < len(rendered_pages) else None
        page_img_rel = page_img.name if page_img else None

        # Filter out header/footer lines from blocks
        cleaned_blocks = []
        for bt in page_text_blocks[page_num]:
            lines = [l for l in bt.splitlines() if l.strip().lower() not in header_footer_lines]
            if lines:
                cleaned_blocks.append("\n".join(lines))
        page_text = "\n\n".join(cleaned_blocks).strip()
        word_count = len(page_text.split())

        # Determine location dict
        loc = {"page": page_idx} if kind == "pdf" else {"slide": page_idx}

        # 3. Text chunking
        if kind == "slide":
            if page_text:
                c = new_chunk(
                    text=page_text,
                    type="slide",
                    source=source_name,
                    source_title=source_title,
                    location=loc,
                    image_path=page_img_rel,
                    subject_id=subject_id,
                )
                chunks.append(c)
        else:
            # kind == "pdf"
            if page_text:
                text_splits = _split_text_into_chunks(
                    page_text, settings.CHUNK_MAX_WORDS, settings.CHUNK_OVERLAP_WORDS
                )
                for split_text in text_splits:
                    c = new_chunk(
                        text=split_text,
                        type="pdf",
                        source=source_name,
                        source_title=source_title,
                        location=loc,
                        image_path=page_img_rel,
                        subject_id=subject_id,
                    )
                    chunks.append(c)

        # 4. Detect visual pages for figure chunk creation
        # Embedded images >= 1 or drawings > 20 or scanned text (< 40 words)
        embedded_imgs = len(page.get_images(full=True))
        drawings = len(page.get_drawings())
        is_visual = (embedded_imgs >= 1) or (drawings > 20) or (word_count < 40)

        if is_visual and page_img and page_img.exists():
            hint = f"Page {page_idx} of {source_title}."
            if word_count < 20:
                hint += " This page appears scanned or diagram-heavy. Please transcribe all text fully."
            try:
                fig_chunk = caption_image(
                    image_path=str(page_img),
                    source=source_name,
                    source_title=source_title,
                    location=loc,
                    hint=hint,
                    subject_id=subject_id,
                )
                if fig_chunk is not None:
                    chunks.append(fig_chunk)
            except Exception as exc:
                logger.warning("Failed captioning page %d: %s", page_idx, exc)

    doc.close()
    logger.info("Ingested %s: %d chunks created", source_name, len(chunks))
    return chunks


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as tmp_dir:
        test_pdf = Path(tmp_dir) / "test_doc.pdf"
        doc = fitz.open()
        for i in range(3):
            page = doc.new_page()
            page.insert_text(
                (50, 72),
                f"Course Header\nThis is page {i+1} covering topic {i+1} of thermodynamics.\n"
                f"Entropy is a measure of molecular disorder in an isolated system.\n"
                f"Course Footer",
            )
        doc.save(str(test_pdf))
        doc.close()

        result_chunks = ingest_pdf(str(test_pdf), kind="pdf")
        print(f"Created {len(result_chunks)} chunks from synthetic PDF:")
        for c in result_chunks[:3]:
            print(f"  [{c.type}] {c.location}: {c.text[:60]}...")
        print("pdf.py smoke test: PASS")
