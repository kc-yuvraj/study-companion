"""Subject catalog metadata and student-subject summaries."""
from __future__ import annotations

import json
from datetime import date

from app import db
from app.config import settings
from app.services.progress import compute_streak


def load_catalog() -> list[dict]:
    path = settings.data_path / "subjects.json"
    if not path.exists():
        path = settings.seed_dir / "subjects.json"
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []


def catalog_map() -> dict[str, dict]:
    return {s["subject_id"]: s for s in load_catalog()}


def subject_display(subject_id: str | None) -> dict:
    if not subject_id:
        return {"subject_id": None, "name": "All subjects", "short_name": "All", "color": "#315c4c"}
    meta = catalog_map().get(subject_id)
    return meta or {"subject_id": subject_id, "name": subject_id.replace("_", " ").title(),
                    "short_name": subject_id.replace("_", " ").title(), "color": "#315c4c"}


def days_to_exam(exam_date: str | None, today: date | None = None) -> int | None:
    if not exam_date:
        return None
    try:
        return (date.fromisoformat(exam_date) - (today or date.today())).days
    except ValueError:
        return None


def subject_summaries(student_id: str) -> list[dict]:
    """Return enrolled subjects plus available catalog metadata and mastery averages."""
    from app.learner import profile as learner_profile
    from app.retrieval.index import get_index

    index = get_index()
    cat = catalog_map()
    enrolled = {s["subject_id"]: s for s in db.get_student_subjects(student_id)}
    chunk_counts: dict[str, int] = {}
    for chunk in index.chunks:
        chunk_counts[chunk.subject_id] = chunk_counts.get(chunk.subject_id, 0) + 1

    # Catalog/index subjects plus any custom subjects the student enrolled in.
    subject_ids = [s["subject_id"] for s in index.get_subjects()]
    for sid in enrolled:
        if sid not in subject_ids:
            subject_ids.append(sid)

    all_subjects = []
    for sid in subject_ids:
        meta = cat.get(sid, {"subject_id": sid, "name": sid.replace("_", " ").title(),
                             "short_name": sid.replace("_", " ").title(), "color": "#2563eb"})
        setting = enrolled.get(sid, {})
        is_enrolled = sid in enrolled
        status = (setting.get("status") or "active") if is_enrolled else None
        concepts = index.get_concepts(sid)
        cids = list(concepts.keys())
        masteries = learner_profile.get_concept_masteries(student_id, cids) if cids else {}
        avg = round(sum(masteries.values()) / len(masteries), 3) if masteries else 0.0
        exam_date = setting.get("exam_date") or meta.get("exam_date")
        dte = days_to_exam(exam_date)
        all_subjects.append({
            "subject_id": sid,
            "name": meta.get("name", sid),
            "short_name": meta.get("short_name", meta.get("name", sid)),
            "color": meta.get("color", "#2563eb"),
            "enrolled": is_enrolled,
            "status": status,
            "active": bool(is_enrolled and status == "active"),
            "exam_date": exam_date,
            "days_to_exam": dte,
            "priority": float(setting.get("priority", meta.get("priority", 1.0))),
            "daily_minutes": int(setting.get("daily_minutes", meta.get("daily_minutes", 45))),
            "mastery": avg,
            "n_concepts": len(cids),
            "n_chunks": chunk_counts.get(sid, 0),
            "n_mastered": sum(1 for m in masteries.values() if m >= 0.7),
        })
    all_subjects.sort(key=lambda x: (not x["enrolled"], x["subject_id"]))
    return all_subjects


def current_run(student_id: str) -> dict:
    return compute_streak(student_id)
