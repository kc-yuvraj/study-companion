"""Student study flow endpoints: dashboard, subjects, planner, backlog, streak, Teach Me, Teach It Back."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Body, HTTPException, Query

from app import db
from app.config import settings
from app.learner import profile as learner_profile
from app.retrieval.index import get_index
from app.services import teach_back as teach_back_service
from app.services import teach_me as teach_me_service
from app.services.catalog import (
    catalog_map,
    student_subject_names,
    subject_display,
    subject_display_for_student,
    subject_summaries,
)
from app.services.lessons import citations_for_concept, get_lesson
from app.services.planner import build_study_plan
from app.services.progress import compute_streak
from app.subjects import normalize_subject_id
from app.study_schemas import (
    ActivityCreate,
    BacklogCreate,
    BacklogItemOut,
    StudentUpdateIn,
    SubjectSettingIn,
    SubjectStatusIn,
    TeachBackFollowUpOut,
    TeachBackFollowUpRequest,
    TeachBackOut,
    TeachBackRequest,
    TeachMePlanCreate,
    TeachMePlanOut,
    StudyPlanOut,
)

router = APIRouter()


def _require_student(student_id: str) -> dict:
    student = db.get_student(student_id)
    if not student:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found.")
    return student


def _enrich_backlog(student_id: str) -> list[BacklogItemOut]:
    index = get_index()
    cat = catalog_map()
    names = student_subject_names(student_id)
    out: list[BacklogItemOut] = []
    for item in db.get_backlog(student_id):
        sid = item.get("subject_id")
        cid = item.get("concept_id")
        meta = cat.get(sid) or subject_display(sid)
        concept = index.concepts.get(cid, {}) if cid else {}
        out.append(BacklogItemOut(
            id=int(item["id"]),
            student_id=item["student_id"],
            subject_id=sid,
            subject_name=names.get(sid or "") or meta.get("name", sid or ""),
            color=meta.get("color", "#315c4c"),
            concept_id=cid,
            concept_name=concept.get("name", ""),
            activity_type=item["activity_type"],
            title=item.get("title") or item["activity_type"].replace("_", " ").title(),
            reason=item.get("reason"),
            priority=float(item.get("priority", 1.0)),
            status=item.get("status", "open"),
            created_at=item.get("created_at"),
        ))
    return out


# ------------------------------------------------------------------ #
# Subjects and settings
# ------------------------------------------------------------------ #

@router.get("/subjects")
async def get_subjects(student_id: str = Query(default="s_demo")) -> list[dict]:
    _require_student(student_id)
    return subject_summaries(student_id)


@router.post("/students/{student_id}/subjects")
async def add_or_update_subject(student_id: str, body: SubjectSettingIn) -> list[dict]:
    """Enroll in a catalog/existing subject, or create a custom subject from a name."""
    _require_student(student_id)
    index = get_index()
    cat = catalog_map()

    # Resolve by explicit subject_id, or by a matching catalog name, or create a slug.
    name = (body.name or "").strip()
    subject_id = normalize_subject_id(body.subject_id) if body.subject_id else None
    if not subject_id and name:
        matches = [sid for sid, meta in cat.items() if meta.get("name", "").strip().lower() == name.lower()]
        if matches:
            subject_id = matches[0]
        else:
            # Existing index subjects not in the local catalog can also match by title.
            for s in index.get_subjects():
                sid = s["subject_id"]
                if sid.lower() == name.lower() or sid.replace("_", " ").lower() == name.lower():
                    subject_id = sid
                    break
        if not subject_id:
            subject_id = normalize_subject_id(name)
    if not subject_id:
        raise HTTPException(status_code=400, detail="Provide a subject name or subject_id.")

    meta = cat.get(subject_id, {})
    exam = body.exam_date
    current = db.get_student_subject(student_id, subject_id)
    if exam is None:
        if current and current.get("exam_date"):
            exam = date.fromisoformat(current["exam_date"])
        else:
            exam = date.today() + timedelta(days=int(meta.get("exam_offset_days", 7)))
    db.upsert_student_subject(
        student_id, subject_id, exam_date=exam.isoformat(),
        priority=body.priority, daily_minutes=body.daily_minutes,
        display_name=name if name and current is None else None,
    )
    return subject_summaries(student_id)


@router.patch("/students/{student_id}/subjects/{subject_id}")
async def set_subject_status(student_id: str, subject_id: str, body: SubjectStatusIn) -> list[dict]:
    """Update enrollment status and/or display name without changing the internal subject_id."""
    _require_student(student_id)
    subject_id = normalize_subject_id(subject_id) or subject_id
    current = db.get_student_subject(student_id, subject_id)
    if current is None:
        raise HTTPException(status_code=404, detail=f"Subject {subject_id} is not enrolled.")
    if body.status is None and body.name is None:
        raise HTTPException(status_code=400, detail="Provide a status or a subject name.")
    if body.status is not None:
        db.set_student_subject_status(student_id, subject_id, body.status)
    if body.name is not None:
        db.set_student_subject_display_name(student_id, subject_id, body.name)
    return subject_summaries(student_id)


@router.delete("/students/{student_id}/subjects/{subject_id}")
async def remove_subject(
    student_id: str,
    subject_id: str,
    delete_resources: bool = Query(default=False),
    body: dict | None = Body(default=None),
) -> list[dict]:
    _require_student(student_id)
    subject_id = normalize_subject_id(subject_id) or subject_id
    delete_notes = bool(delete_resources or (body or {}).get("delete_resources"))
    concept_ids: set[str] = set()
    if delete_notes:
        try:
            concept_ids = set(get_index().get_concepts(subject_id).keys())
        except Exception:
            concept_ids = set()
        from app.api.ingest import delete_subject_resources
        delete_subject_resources(subject_id)
        # Removing the subject's resources permanently also clears this student's
        # mastery and history for the deleted subject/concepts.
        db.delete_subject_progress(student_id, subject_id, concept_ids)
    db.delete_student_subject(student_id, subject_id)
    return subject_summaries(student_id)


@router.patch("/students/{student_id}")
async def update_student(student_id: str, body: StudentUpdateIn) -> dict:
    _require_student(student_id)
    update = body.model_dump(exclude_unset=True)
    if "exam_date" in update and update["exam_date"] is not None:
        update["exam_date"] = update["exam_date"].isoformat()
    result = db.update_student(student_id, **update)
    return result or {}


# ------------------------------------------------------------------ #
# Dashboard
# ------------------------------------------------------------------ #

@router.get("/dashboard/{student_id}")
async def get_dashboard(student_id: str) -> dict:
    student = _require_student(student_id)
    index = get_index()
    cat = catalog_map()
    summaries = subject_summaries(student_id)
    active = [s for s in summaries if s["enrolled"] and s.get("status", "active") == "active"]
    active.sort(key=lambda s: (-s["priority"], s["days_to_exam"] if s["days_to_exam"] is not None else 99))

    subject_names = student_subject_names(student_id)
    all_concepts: dict[str, dict] = {}
    for s in active:
        all_concepts.update(index.get_concepts(s["subject_id"]))
    cids = list(all_concepts.keys())
    masteries = learner_profile.get_concept_masteries(student_id, cids) if cids else {}
    mastery_rows = db.get_mastery(student_id)

    def attempts_for(cid: str) -> int:
        return int((mastery_rows.get(cid) or {}).get("n_attempts") or 0)

    attempted_masteries = [m for cid, m in masteries.items() if attempts_for(cid) > 0]
    overall = round(sum(attempted_masteries) / len(attempted_masteries), 3) if attempted_masteries else 0.0

    weak: list[dict] = []
    for cid, cdata in all_concepts.items():
        n_attempts = attempts_for(cid)
        # Untouched BKT-prior concepts are "up next", never "weak topics".
        if n_attempts <= 0:
            continue
        sid = cdata.get("subject_id")
        meta = cat.get(sid) or subject_display(sid)
        m = masteries.get(cid, 0.3)
        prereq_ids = learner_profile.weak_prerequisites(
            student_id, cid, index.get_concepts(sid), index.get_graph(sid), threshold=0.45
        ) if sid else []
        # Never label an untouched prerequisite as "Revisit X first".
        weak_prereqs = [pid for pid in prereq_ids if attempts_for(pid) > 0]
        weak.append({
            "concept_id": cid,
            "name": cdata.get("name", cid),
            "subject_id": sid,
            "subject_name": subject_names.get(sid or "") or meta.get("name", sid),
            "color": meta.get("color", "#315c4c"),
            "mastery": round(m, 3),
            "n_attempts": n_attempts,
            "weak_prerequisites": [
                {
                    "concept_id": pid,
                    "name": index.concepts.get(pid, {}).get("name", pid),
                    "mastery": masteries.get(pid, 0.3),
                    "n_attempts": attempts_for(pid),
                }
                for pid in weak_prereqs
            ],
        })

    # Keep at most two weak concepts per subject, prioritising sooner/higher-priority subjects.
    priority_order = {s["subject_id"]: i for i, s in enumerate(active)}
    weak.sort(key=lambda w: (priority_order.get(w["subject_id"], 99), w["mastery"], w["name"]))
    picked: list[dict] = []
    per_subject: dict[str, int] = {}
    for w in weak:
        sid = w["subject_id"]
        if per_subject.get(sid, 0) < 2 and len(picked) < 4:
            picked.append(w)
            per_subject[sid] = per_subject.get(sid, 0) + 1
    for w in weak:
        if len(picked) >= 4:
            break
        if w not in picked:
            picked.append(w)
    weak = picked[:4]

    # Find a "stuck" pair: a weak concept with a weak prerequisite.
    stuck = None
    for w in weak:
        if w["weak_prerequisites"]:
            stuck = {"concept": w, "prerequisite": w["weak_prerequisites"][0]}
            break

    next_action = None
    if not active:
        next_action = {
            "type": "manage_subjects", "concept_id": None, "concept_name": None, "subject_id": None,
            "title": "Set up your subjects",
            "description": "Add or reactivate a subject to start studying.",
            "cta": "Manage subjects",
        }
    elif stuck:
        pre = stuck["prerequisite"]
        target = stuck["concept"]
        next_action = {
            "type": "teach_me",
            "concept_id": pre["concept_id"],
            "concept_name": pre["name"],
            "subject_id": target["subject_id"],
            "title": f"Review {pre['name']} first",
            "description": f"{pre['name']} is a prerequisite for {target['name']}.",
            "cta": "Start session",
        }
    elif weak:
        w = weak[0]
        next_action = {
            "type": "teach_me",
            "concept_id": w["concept_id"],
            "concept_name": w["name"],
            "subject_id": w["subject_id"],
            "title": f"Study {w['name']}",
            "description": f"Start with {w['name']} from {w['subject_name']}.",
            "cta": "Start session",
        }
    elif all_concepts:
        next_action = {
            "type": "quiz", "concept_id": None, "concept_name": None, "subject_id": active[0]["subject_id"],
            "title": "Quick quiz",
            "description": "Check what you remember from your active subjects.",
            "cta": "Start quiz",
        }
    else:
        next_action = {
            "type": "manage_subjects", "concept_id": None, "concept_name": None,
            "subject_id": active[0]["subject_id"],
            "title": "Add resources",
            "description": f"Upload notes for {active[0]['name']} to start studying it.",
            "cta": "Add resources",
        }

    next_exam = None
    exams = [s for s in active if s["days_to_exam"] is not None and s["days_to_exam"] >= 0]
    if exams:
        e = min(exams, key=lambda s: s["days_to_exam"])
        next_exam = {"subject_id": e["subject_id"], "name": e["name"],
                     "exam_date": e["exam_date"], "days_to_exam": e["days_to_exam"]}

    return {
        "student": {
            "student_id": student["id"],
            "name": student["name"],
            "daily_minutes": int(student.get("daily_minutes") or 60),
        },
        "overall_mastery": overall,
        "streak": compute_streak(student_id),
        "backlog_count": db.count_backlog(student_id),
        "subjects": active,
        "weak_concepts": weak,
        "stuck": stuck,
        "next_action": next_action,
        "next_exam": next_exam,
        "online_mode": {
            "live_llm": bool(settings.llm_ready),
            "vision": bool(settings.vision_ready),
            "sarvam_voice": bool(settings.sarvam_ready),
            "mode": "live" if settings.llm_ready else "demo",
        },
    }


# ------------------------------------------------------------------ #
# Backlog and active-study streak
# ------------------------------------------------------------------ #

@router.get("/backlog/{student_id}", response_model=list[BacklogItemOut])
async def get_backlog(student_id: str) -> list[BacklogItemOut]:
    _require_student(student_id)
    return _enrich_backlog(student_id)


@router.post("/backlog", response_model=BacklogItemOut)
async def create_backlog(body: BacklogCreate) -> BacklogItemOut:
    _require_student(body.student_id)
    item_id = db.create_backlog_item(
        body.student_id, activity_type=body.activity_type, title=body.title,
        subject_id=body.subject_id, concept_id=body.concept_id, reason=body.reason,
        priority=body.priority,
    )
    item = next((x for x in _enrich_backlog(body.student_id) if x.id == item_id), None)
    if item is None:
        raise HTTPException(status_code=500, detail="Could not create backlog item.")
    return item


@router.post("/backlog/{student_id}/{item_id}/resolve", response_model=BacklogItemOut)
async def resolve_backlog(student_id: str, item_id: int) -> BacklogItemOut:
    _require_student(student_id)
    item = db.get_backlog_item(item_id)
    if not item or item["student_id"] != student_id:
        raise HTTPException(status_code=404, detail="Backlog item not found.")
    if item["status"] == "open":
        db.resolve_backlog_item(item_id)
        db.add_activity(student_id, "review", subject_id=item.get("subject_id"),
                        concept_id=item.get("concept_id"), minutes=6, ref_id=f"backlog_{item_id}")
    # Return the resolved item even though it is no longer in the open list.
    item = db.get_backlog_item(item_id)
    sid = item.get("subject_id")
    meta = catalog_map().get(sid) or subject_display(sid)
    cdata = get_index().concepts.get(item.get("concept_id") or "", {})
    return BacklogItemOut(
        id=int(item["id"]), student_id=item["student_id"], subject_id=sid,
        subject_name=student_subject_names(student_id).get(sid or "") or meta.get("name", ""),
        color=meta.get("color", "#315c4c"),
        concept_id=item.get("concept_id"), concept_name=cdata.get("name", ""),
        activity_type=item["activity_type"], title=item.get("title") or "",
        reason=item.get("reason"), priority=float(item.get("priority", 1.0)),
        status=item.get("status", "done"), created_at=item.get("created_at"),
    )


@router.get("/streak/{student_id}")
async def get_streak(student_id: str) -> dict:
    _require_student(student_id)
    return compute_streak(student_id)


@router.post("/activity")
async def add_activity(body: ActivityCreate) -> dict:
    _require_student(body.student_id)
    db.add_activity(body.student_id, body.activity_type, subject_id=body.subject_id,
                    concept_id=body.concept_id, minutes=body.minutes, ref_id=body.ref_id)
    return compute_streak(body.student_id)


# ------------------------------------------------------------------ #
# Multi-subject plan
# ------------------------------------------------------------------ #

@router.get("/plan/{student_id}", response_model=StudyPlanOut)
async def get_study_plan(student_id: str) -> StudyPlanOut:
    _require_student(student_id)
    return build_study_plan(student_id)


# ------------------------------------------------------------------ #
# Teach Me
# ------------------------------------------------------------------ #

@router.post("/teach-me/plan", response_model=TeachMePlanOut)
async def create_teach_plan(body: TeachMePlanCreate) -> TeachMePlanOut:
    _require_student(body.student_id)
    try:
        return teach_me_service.build_teach_plan(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/teach-me/{plan_id}", response_model=TeachMePlanOut)
async def get_teach_plan(plan_id: str, student_id: str) -> TeachMePlanOut:
    _require_student(student_id)
    try:
        return teach_me_service.serialize_plan(plan_id, student_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/teach-me/{plan_id}/step/{step_id}/complete", response_model=TeachMePlanOut)
async def complete_teach_step(plan_id: str, step_id: int, student_id: str) -> TeachMePlanOut:
    _require_student(student_id)
    try:
        return teach_me_service.complete_step(plan_id, step_id, student_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/teach-me/{plan_id}/step/{step_id}/skip", response_model=TeachMePlanOut)
async def skip_teach_step(plan_id: str, step_id: int, student_id: str) -> TeachMePlanOut:
    _require_student(student_id)
    try:
        return teach_me_service.skip_step(plan_id, step_id, student_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lesson/{student_id}/{concept_id}")
async def get_lesson_payload(
    student_id: str,
    concept_id: str,
    detailed: bool = Query(default=False),
) -> dict:
    _require_student(student_id)
    index = get_index()
    cdata = index.concepts.get(concept_id)
    if not cdata:
        raise HTTPException(status_code=404, detail="Concept not found.")
    sid = cdata.get("subject_id")
    base_lesson = teach_back_service.lesson_or_default(concept_id, cdata["name"])
    lesson = None
    if detailed:
        from starlette.concurrency import run_in_threadpool
        from app.services.detailed_lessons import generate_detailed_lesson
        try:
            # Uncached lessons call the LLM; run off the event loop so other
            # requests are not blocked while a lesson is being generated.
            lesson = await run_in_threadpool(
                generate_detailed_lesson,
                concept_id, cdata["name"], sid, index, base_lesson,
            )
        except Exception:
            lesson = None
    if not lesson:
        lesson = base_lesson
    cites = citations_for_concept(index, concept_id, n_max=2)
    source_excerpt = ""
    if cites:
        chunk = index.get_chunk(cites[0].chunk_id)
        source_excerpt = chunk.text[:700] if chunk else cites[0].snippet
    mastery = learner_profile.get_concept_masteries(student_id, [concept_id]).get(concept_id, 0.3)
    return {
        "concept_id": concept_id,
        "name": cdata["name"],
        "topic": cdata.get("topic"),
        "subject_id": sid,
        "subject": subject_display_for_student(sid, student_id),
        "mastery": mastery,
        "lesson": lesson,
        "citations": [c.model_dump() for c in cites],
        "source_excerpt": source_excerpt,
    }


# ------------------------------------------------------------------ #
# Teach It Back
# ------------------------------------------------------------------ #

@router.post("/teach-back/evaluate", response_model=TeachBackOut)
async def evaluate_teach_back(body: TeachBackRequest) -> TeachBackOut:
    _require_student(body.student_id)
    try:
        return teach_back_service.evaluate_teach_back(body)
    except teach_back_service.TeachBackQualityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except teach_back_service.TeachBackServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/teach-back/{session_id}/follow-up", response_model=TeachBackFollowUpOut)
async def evaluate_teach_back_follow_up(session_id: str, body: TeachBackFollowUpRequest) -> TeachBackFollowUpOut:
    try:
        return teach_back_service.evaluate_followup(session_id, body)
    except teach_back_service.TeachBackQualityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except teach_back_service.TeachBackServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
