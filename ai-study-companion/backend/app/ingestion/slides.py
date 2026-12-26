"""
app/ingestion/slides.py
Slide deck ingestion for PPTX and PDF slides.
Converts PPTX to PDF via LibreOffice, extracts speaker notes, falls back to python-pptx text extraction.
"""
from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

from app.ingestion.common import new_chunk, title_from_filename
from app.ingestion.pdf import ingest_pdf
from app.schemas import Chunk

logger = logging.getLogger(__name__)


def _extract_pptx_notes(pptx_path: Path) -> dict[int, str]:
    """Extract speaker notes per slide (1-indexed) using python-pptx."""
    notes_per_slide: dict[int, str] = {}
    try:
        from pptx import Presentation

        prs = Presentation(str(pptx_path))
        for idx, slide in enumerate(prs.slides, start=1):
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                text = slide.notes_slide.notes_text_frame.text.strip()
                if text:
                    notes_per_slide[idx] = text
    except Exception as exc:
        logger.warning("Could not extract speaker notes from %s: %s", pptx_path, exc)
    return notes_per_slide


def _extract_pptx_text_fallback(pptx_path: Path, subject_id: str = "general") -> list[Chunk]:
    """Fallback text-only extractor when LibreOffice conversion is unavailable."""
    chunks: list[Chunk] = []
    try:
        from pptx import Presentation

        prs = Presentation(str(pptx_path))
        source_title = title_from_filename(pptx_path.name)
        for idx, slide in enumerate(prs.slides, start=1):
            texts = []
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text.strip():
                    texts.append(shape.text.strip())
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                note_text = slide.notes_slide.notes_text_frame.text.strip()
                if note_text:
                    texts.append(f"Speaker notes: {note_text}")
            combined = "\n\n".join(texts).strip()
            if combined:
                chunk = new_chunk(
                    text=combined,
                    type="slide",
                    source=pptx_path.name,
                    source_title=source_title,
                    location={"slide": idx},
                    subject_id=subject_id,
                )
                chunks.append(chunk)
    except Exception as exc:
        logger.error("Fallback PPTX extraction failed for %s: %s", pptx_path, exc)
    return chunks


def ingest_slides(path: str, subject_id: str = "general") -> list[Chunk]:
    """Ingest a slide deck (.pdf or .pptx) into Chunk objects."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Slide file not found: {path}")

    ext = file_path.suffix.lower()

    if ext == ".pdf":
        return ingest_pdf(str(file_path), kind="slide", subject_id=subject_id)

    if ext == ".pptx":
        # Extract speaker notes first
        notes = _extract_pptx_notes(file_path)

        # Attempt LibreOffice conversion to PDF
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_pdf_dir = Path(tmp_dir)
            cmd = ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(tmp_pdf_dir), str(file_path)]
            try:
                subprocess.run(cmd, check=True, timeout=120, capture_output=True)
                converted_pdf = tmp_pdf_dir / f"{file_path.stem}.pdf"
                if converted_pdf.exists():
                    chunks = ingest_pdf(str(converted_pdf), kind="slide", subject_id=subject_id)
                    # Update source name and append speaker notes
                    for c in chunks:
                        c.source = file_path.name
                        slide_num = c.location.get("slide", 0)
                        if slide_num in notes and c.type == "slide":
                            c.text = f"{c.text}\n\nSpeaker notes: {notes[slide_num]}"
                    return chunks
            except Exception as exc:
                logger.warning(
                    "LibreOffice conversion failed (%s). Falling back to python-pptx text extraction.", exc
                )

        # Fallback to python-pptx text extraction
        return _extract_pptx_text_fallback(file_path, subject_id=subject_id)

    raise ValueError(f"Unsupported slide extension: {ext}")


if __name__ == "__main__":
    print("slides.py imports & syntax: PASS")
