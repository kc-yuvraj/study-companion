"""
scripts/build_kb.py
Phase A offline pipeline: Ingest multimodal files, build concept graph, and index embeddings/BM25.
Designed to run on Kaggle/Colab GPU with resumable stages.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

# Add backend to PYTHONPATH
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.config import settings
from app.ingestion.common import load_chunks, save_chunks
from app.ingestion.concepts import build_concepts
from app.ingestion.pdf import ingest_pdf
from app.ingestion.slides import ingest_slides
from app.ingestion.video import ingest_video
from app.retrieval.index import build_index
from app.schemas import Chunk

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("build_kb")


def run_stage_ingest(input_dir: Path, slides_filter: set[str]) -> list[Chunk]:
    """Ingest all media files in input_dir."""
    marker = settings.data_path / ".ingest.done"
    if marker.exists() and settings.CHUNKS_PATH.exists():
        logger.info("Stage 'ingest' already completed. Loading existing chunks...")
        return load_chunks(settings.CHUNKS_PATH)

    files = sorted([f for f in input_dir.iterdir() if f.is_file()])
    logger.info("Found %d files to ingest in %s", len(files), input_dir)

    all_chunks: list[Chunk] = []

    for f in files:
        ext = f.suffix.lower()
        logger.info("Processing [%s]: %s", ext, f.name)
        try:
            if ext in (".mp4", ".mkv", ".webm"):
                chunks = ingest_video(str(f))
            elif ext == ".pptx":
                chunks = ingest_slides(str(f))
            elif ext == ".pdf":
                if f.name in slides_filter or f.name.lower().startswith("slides_"):
                    chunks = ingest_slides(str(f))
                else:
                    chunks = ingest_pdf(str(f), kind="pdf")
            else:
                logger.warning("Skipping unrecognized extension %s: %s", ext, f.name)
                continue

            all_chunks.extend(chunks)
            # Save incrementally
            save_chunks(chunks, settings.CHUNKS_PATH)
        except Exception as exc:
            logger.exception("Failed ingesting %s: %s", f.name, exc)

    marker.write_text("done", encoding="utf-8")
    logger.info("Stage 'ingest' completed. Total chunks: %d", len(all_chunks))
    return all_chunks


def run_stage_concepts(chunks: list[Chunk]) -> tuple[list[Chunk], dict, dict]:
    """Extract concepts and build prerequisite DAG."""
    marker = settings.data_path / ".concepts.done"
    if marker.exists() and settings.CONCEPTS_PATH.exists() and settings.GRAPH_PATH.exists():
        logger.info("Stage 'concepts' already completed. Loading cached concepts and graph...")
        concepts = json.loads(settings.CONCEPTS_PATH.read_text(encoding="utf-8"))
        graph = json.loads(settings.GRAPH_PATH.read_text(encoding="utf-8"))
        updated_chunks = load_chunks(settings.CHUNKS_PATH)
        return updated_chunks, concepts, graph

    updated_chunks, concepts, graph = build_concepts(chunks)

    # Save results
    settings.CONCEPTS_PATH.write_text(json.dumps(concepts, indent=2), encoding="utf-8")
    settings.GRAPH_PATH.write_text(json.dumps(graph, indent=2), encoding="utf-8")

    # Overwrite chunks with tagged concept_ids and topic
    with settings.CHUNKS_PATH.open("w", encoding="utf-8") as f:
        for c in updated_chunks:
            f.write(c.model_dump_json() + "\n")

    marker.write_text("done", encoding="utf-8")
    logger.info("Stage 'concepts' completed.")
    return updated_chunks, concepts, graph


def run_stage_index(chunks: list[Chunk]) -> None:
    """Build Qdrant and BM25 indices."""
    marker = settings.data_path / ".index.done"
    if marker.exists() and settings.BM25_PATH.exists():
        logger.info("Stage 'index' already completed.")
        return

    build_index(chunks)
    marker.write_text("done", encoding="utf-8")
    logger.info("Stage 'index' completed.")


def main():
    parser = argparse.ArgumentParser(description="Build Knowledge Base for AI Study Companion")
    parser.add_argument("--input", default="data/uploads", help="Directory containing source files")
    parser.add_argument("--stages", default="ingest,concepts,index", help="Comma-separated stages to run")
    parser.add_argument("--slides", default="", help="Comma-separated filenames of PDFs that are slide decks")
    args = parser.parse_args()

    input_path = Path(args.input)
    stages = [s.strip() for s in args.stages.split(",")]
    slides_filter = {s.strip() for s in args.slides.split(",") if s.strip()}

    chunks: list[Chunk] = []

    if "ingest" in stages:
        chunks = run_stage_ingest(input_path, slides_filter)
    elif settings.CHUNKS_PATH.exists():
        chunks = load_chunks(settings.CHUNKS_PATH)

    if "concepts" in stages:
        if not chunks:
            chunks = load_chunks(settings.CHUNKS_PATH)
        chunks, concepts, graph = run_stage_concepts(chunks)

    if "index" in stages:
        if not chunks:
            chunks = load_chunks(settings.CHUNKS_PATH)
        run_stage_index(chunks)

    print("\n==========================================")
    print("✅ Knowledge Base Build Successfully Finished")
    print(f"Chunks Count   : {len(chunks)}")
    print(f"Output Directory: {settings.data_path.resolve()}")
    print("You can now zip the data/ folder or run scripts/build_bank.py")
    print("==========================================\n")


if __name__ == "__main__":
    main()
