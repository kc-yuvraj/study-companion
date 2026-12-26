"""
app/main.py
FastAPI entry point for the AI Study Companion backend.
Mounts static files, configures CORS, initializes DB and indices, and includes all API routers.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import db
from app.api.chat import router as chat_router
from app.api.ingest import router as ingest_router
from app.api.learner import router as learner_router
from app.api.media import router as media_router
from app.api.quiz import router as quiz_router
from app.api.study import router as study_router
from app.api.vision import router as vision_router
from app.config import settings
from app.retrieval.index import get_index

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan context manager: run startup initializations."""
    from app.demo_seed import ensure_demo_ready

    logger.info("Bootstrapping demo course and student...")
    ensure_demo_ready()

    logger.info("Initializing SQLite database...")
    db.init_db()

    logger.info("Loading knowledge base indices...")
    try:
        index = get_index()
        # Seed question bank if DB questions table is empty
        conn = db._get_conn()
        q_count = conn.execute("SELECT count(*) FROM questions").fetchone()[0]
        if q_count == 0 and settings.BANK_PATH.exists():
            logger.info("Loading bank questions from %s...", settings.BANK_PATH)
            db.load_bank_into_db(settings.BANK_PATH)

        # Warm up reranker
        if index.chunks:
            from app.retrieval.search import retrieve

            retrieve("test warmup", top_n=1, mode="hybrid_rerank")
            logger.info("Reranker warmed up successfully.")
    except Exception as exc:
        logger.warning("Startup index loading encountered an issue: %s", exc)

    logger.info("AI Study Companion API is ready.")
    yield


app = FastAPI(
    title="AI Study Companion API",
    version="1.0.0",
    description="Multimodal source-grounded tutoring, adaptive assessments, and Bayesian learner model",
    lifespan=lifespan,
)

# CORS configuration for local development and frontend teammates
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include all API routers
app.include_router(chat_router)
app.include_router(quiz_router)
app.include_router(learner_router)
app.include_router(media_router)
app.include_router(ingest_router)
app.include_router(study_router)
app.include_router(vision_router)

# Mount static file directories for PDF pages, video frames, and original uploads
app.mount("/media", StaticFiles(directory=str(settings.MEDIA_DIR)), name="media")
app.mount("/files", StaticFiles(directory=str(settings.UPLOAD_DIR)), name="files")


@app.get("/health")
async def health_check() -> dict:
    """System health check and knowledge base status."""
    chunks_count = 0
    concepts_count = 0
    questions_count = 0
    try:
        index = get_index()
        chunks_count = len(index.chunks)
        concepts_count = len(index.concepts)
    except Exception:
        pass

    try:
        conn = db._get_conn()
        row = conn.execute("SELECT count(*) FROM questions").fetchone()
        questions_count = row[0] if row else 0
    except Exception:
        pass

    return {
        "status": "ok",
        "chunks": chunks_count,
        "concepts": concepts_count,
        "questions": questions_count,
        "live_llm": bool(settings.llm_ready),
        "vision": bool(settings.vision_ready),
        "mode": "live" if settings.llm_ready else "demo",
    }


# Production single-server mode: serve the built React app (if present) from FastAPI.
# API and /media, /files routes above take precedence because the mount is added last.
if settings.frontend_dist.exists() and (settings.frontend_dist / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(settings.frontend_dist), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
