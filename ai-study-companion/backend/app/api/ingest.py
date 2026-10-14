"""
app/api/ingest.py
POST /ingest  — multipart upload + background ingestion job.
GET  /ingest/{job_id} — poll job status.
GET  /library  — list uploaded source files.
"""
from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile

from app.config import settings
from app.schemas import JobOut
from app.ingestion.common import load_chunks

router = APIRouter()
logger = logging.getLogger(__name__)

# In-memory job store (sufficient for demo)
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()


def _set_job(job_id: str, **kwargs: Any) -> None:
    with _jobs_lock:
        if job_id not in _jobs:
            _jobs[job_id] = {}
        _jobs[job_id].update(kwargs)


def _run_ingestion_job(job_id: str, file_path: Path, filename: str) -> None:
    """Background task: ingest a single file and rebuild the index."""
    try:
        _set_job(job_id, status="running", progress=0.05, message="Starting ingestion…")
        ext = file_path.suffix.lower()

        chunks: list = []
        if ext in (".mp4", ".mkv", ".webm"):
            from app.ingestion.video import ingest_video
            chunks = ingest_video(str(file_path))
        elif ext == ".pptx":
            from app.ingestion.slides import ingest_slides
            chunks = ingest_slides(str(file_path))
        elif ext == ".pdf":
            # Detect slide-style PDFs by a naming prefix
            if filename.lower().startswith("slides_"):
                from app.ingestion.slides import ingest_slides
                chunks = ingest_slides(str(file_path))
            else:
                from app.ingestion.pdf import ingest_pdf
                chunks = ingest_pdf(str(file_path))
        else:
            _set_job(job_id, status="error", message=f"Unsupported file type: {ext}")
            return

        _set_job(job_id, progress=0.5, message=f"Ingested {len(chunks)} chunks.")

        # Save chunks
        from app.ingestion.common import save_chunks
        save_chunks(chunks, settings.CHUNKS_PATH)

        _set_job(job_id, progress=0.7, message="Building/updating index…")

        # Re-build index (demo-scale, so fast)
        from app.ingestion.common import load_chunks as _load
        all_chunks = _load(settings.CHUNKS_PATH)
        from app.retrieval.index import build_index, get_index
        import app.retrieval.index as _idx_mod
        build_index(all_chunks)
        _idx_mod._index_instance = None  # reset singleton so it reloads

        _set_job(job_id, status="done", progress=1.0,
                 message=f"Done. {len(chunks)} new chunks indexed.")
        logger.info("Ingestion job %s completed: %d chunks", job_id, len(chunks))
    except Exception as exc:
        logger.exception("Ingestion job %s failed", job_id)
        _set_job(job_id, status="error", message=str(exc))


@router.post("/ingest", response_model=JobOut)
async def ingest_file(file: UploadFile, background_tasks: BackgroundTasks) -> JobOut:
    """Upload a course file (PDF, PPTX, MP4) and start background ingestion."""
    if file.filename is None:
        raise HTTPException(status_code=422, detail="No filename provided.")

    job_id = "job_" + secrets.token_hex(6)
    dest = settings.UPLOAD_DIR / file.filename
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    _set_job(job_id, status="queued", progress=0.0, message="Queued for ingestion.",
             filename=file.filename)

    background_tasks.add_task(_run_ingestion_job, job_id, dest, file.filename)
    return JobOut(job_id=job_id, status="queued", progress=0.0,
                  message="File uploaded. Processing started.")


@router.get("/ingest/{job_id}", response_model=JobOut)
async def get_job(job_id: str) -> JobOut:
    """Poll a background ingestion job."""
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    return JobOut(
        job_id=job_id,
        status=job.get("status", "queued"),
        progress=job.get("progress", 0.0),
        message=job.get("message", ""),
    )


@router.get("/library")
async def library() -> list[dict]:
    """Return list of uploaded source files with chunk counts."""
    if not settings.CHUNKS_PATH.exists():
        return []
    all_chunks = load_chunks(settings.CHUNKS_PATH)
    sources: dict[str, dict] = {}
    for c in all_chunks:
        if c.source not in sources:
            sources[c.source] = {
                "source": c.source,
                "title": c.source_title,
                "type": c.type if c.type != "figure" else "figure",
                "n_chunks": 0,
            }
        sources[c.source]["n_chunks"] += 1
    return list(sources.values())
