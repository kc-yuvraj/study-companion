"""Bootstrap the built-in demo course and student.

The canonical seed lives in backend/seed/demo (tracked in Git). Runtime copies live in
backend/data (gitignored). This module makes a fresh clone runnable without manual steps.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app import db
from app.config import settings
from app.retrieval.index import build_index, get_index, reset_index
from app.schemas import Chunk
from app.ingestion.common import load_chunks

logger = logging.getLogger(__name__)

DEMO_STUDENT_ID = "s_demo"
DEMO_STUDENT_NAME = "Ananya"

# Seed mastery state shows a believable "exam coming, some gaps" student while
# still letting the demo show improvement in a few minutes.
DEMO_MASTERY = {
    "thermo__energy": 0.80,
    "thermo__entropy": 0.38,
    "thermo__boltzmann": 0.31,
    "thermo__carnot": 0.44,
    "thermo__free_energy": 0.34,
    "calc__limits": 0.84,
    "calc__derivative": 0.70,
    "calc__chain": 0.33,
    "calc__optimization": 0.29,
}


def _seed_hash(seed_dir: Path) -> str:
    h = hashlib.sha256()
    for name in ("chunks.jsonl", "concepts.json", "graph.json", "bank.jsonl",
                 "lessons.json", "subjects.json"):
        p = seed_dir / name
        if p.exists():
            h.update(name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def _copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _refresh_runtime_lessons(seed_dir: Path, data_dir: Path) -> None:
    """Apply corrected demo lessons without discarding user-created lessons."""
    seed_lessons_path = seed_dir / "lessons.json"
    if not seed_lessons_path.exists():
        return
    runtime_path = data_dir / "lessons.json"
    try:
        seed_lessons = json.loads(seed_lessons_path.read_text(encoding="utf-8"))
        runtime_lessons = (
            json.loads(runtime_path.read_text(encoding="utf-8")) if runtime_path.exists() else {}
        )
        if not runtime_lessons:
            _copy_file(seed_lessons_path, runtime_path)
            return
        if set(runtime_lessons.keys()) == set(seed_lessons.keys()):
            # The runtime lessons are still the demo lesson set: refresh them as a unit.
            _copy_file(seed_lessons_path, runtime_path)
            return
        # The runtime file contains extra/custom lessons: only add missing demo lessons.
        added = False
        for key, value in seed_lessons.items():
            if key not in runtime_lessons:
                runtime_lessons[key] = value
                added = True
        if added:
            tmp = runtime_path.with_name(runtime_path.name + ".tmp")
            tmp.write_text(json.dumps(runtime_lessons, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, runtime_path)
    except Exception:
        logger.warning("Could not refresh demo lessons; keeping runtime lessons", exc_info=True)


def sync_seed_files() -> bool:
    """Bootstrap seed JSON/PDF/page images into runtime data. Returns True if index must rebuild.

    Existing runtime course data (chunks/concepts/graph) is never overwritten: it may contain
    the user's uploaded resources. On a fresh data directory the full seed is copied; on an
    existing directory only corrected demo lessons and missing assets are filled in.
    """
    seed_dir = settings.seed_dir
    if not seed_dir.exists():
        logger.warning("Demo seed directory missing: %s", seed_dir)
        return False

    data_dir = settings.data_path
    data_dir.mkdir(parents=True, exist_ok=True)
    version = _seed_hash(seed_dir)
    marker = data_dir / ".seed_version"
    old_version = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
    changed = version != old_version
    fresh = not (data_dir / "chunks.jsonl").exists()
    if not changed and not fresh:
        return False

    index_changed = False
    if fresh:
        for name in ("chunks.jsonl", "concepts.json", "graph.json", "lessons.json", "subjects.json"):
            src = seed_dir / name
            if src.exists():
                _copy_file(src, data_dir / name)
        index_changed = True
    else:
        _refresh_runtime_lessons(seed_dir, data_dir)

    bank_src = seed_dir / "bank.jsonl"
    if bank_src.exists():
        _copy_file(bank_src, data_dir / "bank.jsonl")

    # Uploaded PDFs and rendered source pages: copy only missing files (never overwrite user data).
    uploads_src = seed_dir / "uploads"
    if uploads_src.exists():
        (data_dir / "uploads").mkdir(parents=True, exist_ok=True)
        for src in uploads_src.glob("*"):
            dst = data_dir / "uploads" / src.name
            if not dst.exists():
                _copy_file(src, dst)

    pages_src = seed_dir / "media" / "pages"
    if pages_src.exists():
        (data_dir / "media" / "pages").mkdir(parents=True, exist_ok=True)
        for src in pages_src.glob("*"):
            dst = data_dir / "media" / "pages" / src.name
            if not dst.exists():
                _copy_file(src, dst)

    marker.write_text(version, encoding="utf-8")
    return index_changed


def _seed_index_if_needed(force: bool) -> None:
    chunks_path = settings.CHUNKS_PATH
    if not chunks_path.exists():
        return
    bm25_exists = settings.BM25_PATH.exists()
    qdrant_exists = settings.QDRANT_DIR.exists() and any(settings.QDRANT_DIR.iterdir())
    if not force and bm25_exists and qdrant_exists:
        return
    chunks = load_chunks(chunks_path)
    if not chunks:
        return
    logger.info("Building demo index for %d chunks...", len(chunks))
    reset_index()
    build_index(chunks)


def _seed_student_settings() -> None:
    """Keep demo exam dates relative to today; seed student/progress on first run."""
    subjects_path = settings.data_path / "subjects.json"
    subjects = json.loads(subjects_path.read_text(encoding="utf-8")) if subjects_path.exists() else []
    student = db.get_student(DEMO_STUDENT_ID)
    now_iso = datetime.now(timezone.utc).isoformat()
    today = date.today()

    if student is None:
        earliest_exam = min((today + timedelta(days=int(s.get("exam_offset_days", 7))) for s in subjects), default=None)
        db.create_student(
            DEMO_STUDENT_ID,
            DEMO_STUDENT_NAME,
            earliest_exam.isoformat() if earliest_exam else None,
            90,
            {
                "thermo__laws": "some",
                "thermo__cycles": "beginner",
                "thermo__potential": "beginner",
                "calc__limits": "confident",
                "calc__derivatives": "some",
                "calc__applications": "beginner",
            },
        )

    for s in subjects:
        sid = s["subject_id"]
        exam = today + timedelta(days=int(s.get("exam_offset_days", 7)))
        db.upsert_student_subject(
            DEMO_STUDENT_ID, sid,
            exam_date=exam.isoformat(),
            priority=float(s.get("priority", 1.0)),
            daily_minutes=int(s.get("daily_minutes", 45)),
        )

    # Only initialise demo progress once, so refresh/demo interactions persist.
    if student is None:
        for cid, p in DEMO_MASTERY.items():
            n_att = 3
            n_correct = max(1, round(p * n_att))
            db.upsert_mastery(
                DEMO_STUDENT_ID, cid, p, n_attempts=n_att, n_correct=n_correct,
                streak=1 if p >= 0.6 else 0, last_seen=now_iso,
            )

        # Two previous active days -> streak starts at 2 and becomes 3 after today's action.
        for offset, atype, subj, concept, mins in [
            (2, "quiz", "thermodynamics", "thermo__entropy", 12),
            (1, "review", "calculus", "calc__limits", 8),
        ]:
            db.add_activity(
                DEMO_STUDENT_ID, atype, subject_id=subj, concept_id=concept,
                minutes=mins, ref_id=f"seed_{offset}",
                occurred_on=(today - timedelta(days=offset)).isoformat(),
            )

        # No demo backlog items are seeded; backlog is populated only by real skips.

    # Remove the old demo-only seeded backlog row if it is still sitting in a runtime DB.
    try:
        conn = db._get_conn()
        conn.execute(
            "DELETE FROM backlog_items WHERE student_id=? AND title=? AND reason=? AND status='open'",
            (DEMO_STUDENT_ID, "Teach It Back: Chain Rule", "Skipped during yesterday's Calculus session"),
        )
        conn.commit()
    except Exception:
        logger.debug("No legacy seeded backlog item to clean", exc_info=True)


def ensure_demo_ready() -> None:
    """Idempotent startup bootstrap: seed files, index, bank, demo profile."""
    try:
        changed = sync_seed_files()
        _seed_index_if_needed(force=changed)
        db.init_db()
        if settings.BANK_PATH.exists():
            db.load_bank_into_db(settings.BANK_PATH)
        _seed_student_settings()
        logger.info("Demo course ready (%s)", DEMO_STUDENT_ID)
    except Exception:
        logger.exception("Demo bootstrap failed; app will start with whatever data is available")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ensure_demo_ready()
    idx = get_index()
    print("chunks", len(idx.chunks), "concepts", len(idx.concepts), "subjects", idx.get_subjects())
