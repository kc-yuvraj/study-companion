"""
app/api/ingest.py
POST /ingest  — multipart upload + background ingestion job.
GET  /ingest/{job_id} — poll job status.
GET  /library  — list uploaded source files.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import shutil
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile

from app.config import settings
from app.schemas import JobOut, Chunk
from app.ingestion.common import load_chunks, title_from_filename, write_chunks
from app.subjects import normalize_subject_id

router = APIRouter()
logger = logging.getLogger(__name__)

# In-memory job store (sufficient for single-server deployment)
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
# Serialize read-merge-write of chunks/concepts/graph and index rebuilds across upload jobs.
_ingest_lock = threading.Lock()

SUPPORTED_EXTS = {".pdf", ".pptx", ".mp4", ".mkv", ".webm", ".png", ".jpg", ".jpeg"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg"}


def _set_job(job_id: str, **kwargs: Any) -> None:
    with _jobs_lock:
        if job_id not in _jobs:
            _jobs[job_id] = {}
        _jobs[job_id].update(kwargs)


def _ingest_image(image_path: Path, filename: str, subject_id: str) -> list[Chunk]:
    """Caption an uploaded image with the vision model and return one figure chunk."""
    from app.ingestion.figures import caption_image

    media_folder = settings.MEDIA_DIR / "uploads"
    media_folder.mkdir(parents=True, exist_ok=True)
    stored_name = f"{secrets.token_hex(4)}_{filename}"
    media_copy = media_folder / stored_name
    shutil.copy2(image_path, media_copy)

    chunk = caption_image(
        image_path=str(media_copy),
        source=filename,
        source_title=Path(filename).stem.replace("_", " ").title(),
        location={"image": 1},
        hint=f"Uploaded course image: {filename}",
        subject_id=subject_id,
    )
    if chunk is None:
        try:
            media_copy.unlink(missing_ok=True)
        except Exception:
            pass
        raise ValueError(
            "No readable text or educational content could be extracted from this image. "
            "Check that the image is clear and that a vision model is configured."
        )
    chunk.image_path = f"uploads/{stored_name}"
    return [chunk]


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _fallback_subject_concepts(
    subject_chunks: list[Chunk], subject_id: str
) -> tuple[dict[str, dict], dict]:
    """Deterministic concept/graph fallback when no live extraction model is available.

    One concept per uploaded source keeps the subject usable in Today, Teach Me,
    Teach Back, Concept Map and Practice instead of leaving it blank.
    """
    from app.ingestion.concepts import slug

    topic_id = f"{subject_id}__general"
    concepts: dict[str, dict] = {}
    by_source: dict[str, list[Chunk]] = {}
    for chunk in subject_chunks:
        by_source.setdefault(chunk.source, []).append(chunk)

    for source, source_chunks in by_source.items():
        first = source_chunks[0]
        title = (first.source_title or Path(source).stem.replace("_", " ").title()).strip()
        local = slug(title)
        cid = f"{subject_id}__{local}"
        if cid in concepts:
            cid = f"{subject_id}__{local}_{hashlib.sha1(source.encode('utf-8')).hexdigest()[:4]}"
        concept_ids = [cid]
        for chunk in source_chunks:
            chunk.concept_ids = concept_ids
            chunk.topic = topic_id
        concepts[cid] = {
            "name": title or local.replace("_", " ").title(),
            "has_formula": False,
            "topic": topic_id,
            "chunk_ids": [chunk.id for chunk in source_chunks],
            "subject_id": subject_id,
        }

    topics = [{"id": topic_id, "name": "General", "order": 1, "subject_id": subject_id}]
    return concepts, {"topics": topics, "edges": []}


def _attach_untagged_chunks(subject_chunks: list[Chunk], subject_concepts: dict[str, dict]) -> bool:
    """Best-effort tagging for newly uploaded chunks when the subject already has concepts."""
    changed = False
    for chunk in subject_chunks:
        if chunk.concept_ids:
            continue
        text = (chunk.text or "").lower()
        best_cid = next(iter(subject_concepts))
        best_score = -1
        for cid, cdata in subject_concepts.items():
            words = [w for w in str(cdata.get("name", "")).lower().split() if len(w) > 3]
            score = sum(1 for w in words if w.strip(".,;:!?()") in text)
            if score > best_score:
                best_score = score
                best_cid = cid
        cdata = subject_concepts[best_cid]
        chunk.concept_ids = [best_cid]
        chunk.topic = cdata.get("topic")
        chunk_ids = cdata.setdefault("chunk_ids", [])
        if chunk.id not in chunk_ids:
            chunk_ids.append(chunk.id)
        changed = True
    return changed


def _update_subject_knowledge(subject_id: str, all_chunks: list[Chunk]) -> tuple[list[str], bool]:
    """Ensure uploaded subject has concepts and graph entries. Caller holds _ingest_lock."""
    concepts_path = settings.CONCEPTS_PATH
    graph_path = settings.GRAPH_PATH
    all_concepts: dict[str, dict] = {}
    if concepts_path.exists():
        try:
            all_concepts = json.loads(concepts_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Could not read concepts.json; rebuilding subject concepts", exc_info=True)
    graph: dict[str, Any] = {"topics": [], "edges": [], "subject_ids": []}
    if graph_path.exists():
        try:
            graph = json.loads(graph_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Could not read graph.json; rebuilding subject graph", exc_info=True)

    subject_chunks = [c for c in all_chunks if c.subject_id == subject_id]
    if not subject_chunks:
        return [], False

    old_subject_ids = {
        cid for cid, cdata in all_concepts.items()
        if cdata.get("subject_id") == subject_id
    }
    subject_concepts = {
        cid: cdata for cid, cdata in all_concepts.items()
        if cid in old_subject_ids
    }
    if subject_concepts:
        if _attach_untagged_chunks(subject_chunks, subject_concepts):
            _atomic_write_json(concepts_path, all_concepts)
        return list(subject_concepts.keys()), False

    new_concepts: dict[str, dict] = {}
    new_graph: dict[str, Any] = {"topics": [], "edges": []}
    from app.llm import llm_available
    if llm_available("gen"):
        try:
            from app.ingestion.concepts import build_subject_concepts
            _, new_concepts, new_graph = build_subject_concepts(subject_chunks, subject_id)
        except Exception:
            logger.exception("Concept extraction failed for subject %s; using fallback", subject_id)
    if not new_concepts:
        new_concepts, new_graph = _fallback_subject_concepts(subject_chunks, subject_id)

    all_concepts.update(new_concepts)
    topics = [
        t for t in graph.get("topics", [])
        if t.get("subject_id") != subject_id and t.get("id") not in old_subject_ids
    ]
    edges = [
        e for e in graph.get("edges", [])
        if not (isinstance(e, (list, tuple)) and len(e) == 2 and (e[0] in old_subject_ids or e[1] in old_subject_ids))
    ]
    topics.extend(new_graph.get("topics", []))
    edges.extend(new_graph.get("edges", []))
    subject_ids = [s for s in graph.get("subject_ids", []) if s != subject_id]
    subject_ids.append(subject_id)
    merged_graph = {"topics": topics, "edges": edges, "subject_ids": subject_ids}
    _atomic_write_json(concepts_path, all_concepts)
    _atomic_write_json(graph_path, merged_graph)
    return list(new_concepts.keys()), True


def _generate_practice_questions(subject_id: str, concept_ids: list[str]) -> int:
    """Best-effort live question generation + verification for a newly uploaded subject."""
    from app.llm import llm_available
    if not concept_ids or not llm_available("gen"):
        return 0
    from app import db
    from app.assessment.generate import generate_questions
    from app.assessment.verify import verify_question
    from app.retrieval.index import get_index

    index = get_index()
    inserted = 0
    # Bound upload time: seed up to three concepts with two verified questions each.
    for cid in list(concept_ids)[:3]:
        try:
            candidates = generate_questions(
                concept_id=cid, n=2, difficulties=[1, 2], types=["mcq", "short"],
            )
        except Exception:
            logger.warning("Question generation failed for %s; continuing upload", cid, exc_info=True)
            continue
        for candidate in candidates:
            source_chunks = [index.get_chunk(x) for x in candidate.source_chunk_ids]
            source_chunks = [c for c in source_chunks if c is not None]
            if not source_chunks:
                source_chunks = [c for c in index.chunks if cid in c.concept_ids][:3]
            try:
                verified = verify_question(candidate, source_chunks)
            except Exception:
                logger.warning("Question verification failed for %s; continuing", cid, exc_info=True)
                continue
            if verified.verified:
                db.load_bank_into_db_single(verified)
                inserted += 1
    return inserted


def _run_ingestion_job(job_id: str, file_path: Path, filename: str, subject_id: str) -> None:
    """Background task: ingest one file under a subject and rebuild the index."""
    source_rel = f"{subject_id}/{filename}"
    try:
        _set_job(job_id, status="running", progress=0.05, message="Reading file...")
        ext = file_path.suffix.lower()

        chunks: list[Chunk] = []
        if ext in (".mp4", ".mkv", ".webm"):
            from app.ingestion.video import ingest_video
            chunks = ingest_video(str(file_path), subject_id=subject_id)
        elif ext == ".pptx":
            from app.ingestion.slides import ingest_slides
            chunks = ingest_slides(str(file_path), subject_id=subject_id)
        elif ext == ".pdf":
            if filename.lower().startswith("slides_"):
                from app.ingestion.slides import ingest_slides
                chunks = ingest_slides(str(file_path), subject_id=subject_id)
            else:
                from app.ingestion.pdf import ingest_pdf
                chunks = ingest_pdf(str(file_path), subject_id=subject_id)
        elif ext in IMAGE_EXTS:
            _set_job(job_id, progress=0.25, message="Reading image...")
            chunks = _ingest_image(file_path, filename, subject_id)
        else:
            _set_job(job_id, status="error", message=f"Unsupported file type: {ext}")
            return

        if not chunks:
            raise ValueError("No readable content was extracted from this file.")
        for chunk in chunks:
            # Source is the stable per-subject path served under /files; the stored upload
            # basename is unique during ingestion so media/page caches never collide.
            chunk.source = source_rel
            chunk.source_title = title_from_filename(filename)
        _set_job(job_id, progress=0.55, message=f"Extracted {len(chunks)} chunks.")

        from app.retrieval.index import build_index, reset_index
        created_concepts = False
        concept_ids: list[str] = []
        with _ingest_lock:
            final_path = settings.UPLOAD_DIR / subject_id / filename
            final_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(file_path, final_path)
            except Exception:
                shutil.move(str(file_path), str(final_path))

            # Merge with existing chunks and atomically replace the file so chunks
            # removed during re-upload do not resurface after restart.
            existing = load_chunks(settings.CHUNKS_PATH) if settings.CHUNKS_PATH.exists() else []
            kept = [
                c for c in existing
                if not (c.subject_id == subject_id and c.source in (source_rel, filename))
            ]
            all_chunks = kept + chunks
            _set_job(job_id, progress=0.67, message="Updating concepts and library...")
            concept_ids, created_concepts = _update_subject_knowledge(subject_id, all_chunks)
            write_chunks(all_chunks, settings.CHUNKS_PATH)

            _set_job(job_id, progress=0.78, message="Updating search index...")
            build_index(all_chunks)
            reset_index()

        question_count = 0
        if concept_ids:
            from app import db
            try:
                has_questions = bool(db.query_questions(subject_id=subject_id, limit=1))
            except Exception:
                has_questions = False
            if created_concepts or not has_questions:
                _set_job(job_id, progress=0.9, message="Generating practice questions...")
                question_count = _generate_practice_questions(subject_id, concept_ids)

        extra = f" Added {question_count} practice question{'' if question_count == 1 else 's'}." if question_count else ""
        _set_job(job_id, status="done", progress=1.0,
                 message=f"Indexed {len(chunks)} chunks from {filename}.{extra}")
        logger.info("Ingestion job %s completed: %d chunks (subject=%s)", job_id, len(chunks), subject_id)
    except Exception as exc:
        logger.exception("Ingestion job %s failed", job_id)
        try:
            if file_path.exists():
                file_path.unlink()
        except Exception:
            pass
        _set_job(job_id, status="error", message=str(exc))


@router.post("/ingest", response_model=JobOut)
async def ingest_file(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    subject_id: str | None = Form(default=None),
) -> JobOut:
    """Upload a course file (PDF, PPTX, MP4, PNG, JPG/JPEG) into a subject."""
    if not file.filename:
        raise HTTPException(status_code=422, detail="No filename provided.")
    filename = Path(file.filename).name
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type. Use: {', '.join(sorted(SUPPORTED_EXTS))}",
        )
    sid = normalize_subject_id(subject_id) or "general"
    incoming_dir = settings.UPLOAD_DIR / "_incoming"
    incoming_dir.mkdir(parents=True, exist_ok=True)

    job_id = "job_" + secrets.token_hex(6)
    # Unique ingestion staging path prevents two subjects uploading "notes.pdf"
    # from overwriting each other or sharing rendered page/frame files.
    dest = incoming_dir / f"{job_id}_{filename}"
    try:
        with dest.open("wb") as out:
            shutil.copyfileobj(file.file, out)
    finally:
        await file.close()

    _set_job(job_id, status="queued", progress=0.0,
             message="Uploaded. Waiting to index...", filename=filename)
    background_tasks.add_task(_run_ingestion_job, job_id, dest, filename, sid)
    return JobOut(job_id=job_id, status="queued", progress=0.0,
                  message="File uploaded. Indexing started.")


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
    """Return uploaded source files with chunk counts and their subject."""
    if not settings.CHUNKS_PATH.exists():
        return []
    all_chunks = load_chunks(settings.CHUNKS_PATH)
    sources: dict[tuple[str, str], dict] = {}
    for c in all_chunks:
        key = (c.subject_id, c.source)
        if key not in sources:
            sources[key] = {
                "source": Path(c.source).name,
                "subject_id": c.subject_id,
                "title": c.source_title,
                "type": c.type if c.type != "figure" else "figure",
                "n_chunks": 0,
            }
        sources[key]["n_chunks"] += 1
    return list(sources.values())
