"""Teach Me: turn a subject or topic selection into an interleaved lesson/quiz/teach-back path."""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

import networkx as nx

from app import db
from app.retrieval.index import get_index
from app.services.catalog import catalog_map, days_to_exam, student_subject_names, subject_display
from app.study_schemas import TeachMePlanCreate, TeachMePlanOut, TeachMeStepOut

STEP_MINUTES = {"lesson": 8, "quiz": 6, "teach_back": 8, "review": 4}
ACTIVITY_FOR_STEP = {"lesson": "lesson", "quiz": "quiz", "teach_back": "teach_back", "review": "review"}


def _order_subject_concepts(cids: list[str], concepts: dict, graph: dict, masteries: dict[str, float]) -> list[str]:
    """Prerequisites first; among ready concepts pick the weakest."""
    G = nx.DiGraph()
    G.add_nodes_from(cids)
    for u, v in graph.get("edges", []):
        if u in cids and v in cids:
            G.add_edge(u, v)
    remaining = set(cids)
    out: list[str] = []
    while remaining:
        # Already-strong prerequisites (>=0.65) should not hold back weaker concepts.
        ready = [
            c for c in remaining
            if not any(
                p in remaining and masteries.get(p, 0.3) < 0.65
                for p in G.predecessors(c)
            )
        ]
        pool = ready or list(remaining)
        pool.sort(key=lambda c: (masteries.get(c, 0.3), c))
        chosen = pool[0]
        out.append(chosen)
        remaining.remove(chosen)
    return out


def build_teach_plan(req: TeachMePlanCreate) -> TeachMePlanOut:
    from app.learner import profile as learner_profile

    index = get_index()
    student = db.get_student(req.student_id)
    if not student:
        raise ValueError("Student not found")

    all_settings = db.get_student_subjects(req.student_id)
    enrolled = [s["subject_id"] for s in all_settings if (s.get("status") or "active") == "active"]
    selected_concepts = [c for c in req.concept_ids if c in index.concepts]
    all_catalog_ids = [s["subject_id"] for s in index.get_subjects()]
    # If the student has any enrollment rows, only active subjects may be studied.
    allowed_subject_ids = set(enrolled) if all_settings else set(all_catalog_ids)
    if req.subject_ids:
        subject_ids = [s for s in req.subject_ids if s in allowed_subject_ids and index.has_subject(s)]
    elif selected_concepts:
        subject_ids = sorted({
            index.concepts[c].get("subject_id", "general") for c in selected_concepts
            if index.concepts[c].get("subject_id", "general") in allowed_subject_ids
        })
    elif enrolled:
        subject_ids = enrolled
    elif not all_settings:
        subject_ids = all_catalog_ids
    else:
        subject_ids = []
    if not subject_ids:
        raise ValueError("No active subjects with content available. Add or reactivate a subject first.")

    if selected_concepts:
        selected_concepts = [c for c in selected_concepts if index.concepts[c].get("subject_id") in subject_ids]
    else:
        for sid in subject_ids:
            selected_concepts.extend(list(index.get_concepts(sid).keys()))

    chosen = set(selected_concepts)
    booster_ids: set[str] = set()
    if req.include_prerequisites:
        for cid in list(selected_concepts):
            sid = index.concepts.get(cid, {}).get("subject_id")
            if not sid:
                continue
            cscope = index.get_concepts(sid)
            gscope = index.get_graph(sid)
            weak = learner_profile.weak_prerequisites(req.student_id, cid, cscope, gscope, threshold=0.45)
            for w in weak:
                if w not in chosen and w in index.concepts:
                    chosen.add(w)
                    booster_ids.add(w)

    # Per-subject ordered lists, then round-robin to interleave subjects.
    per_subject: dict[str, list[str]] = {}
    for sid in subject_ids:
        ids = [c for c in chosen if index.concepts[c].get("subject_id") == sid]
        if not ids:
            continue
        concepts = index.get_concepts(sid)
        masteries = learner_profile.get_concept_masteries(req.student_id, ids)
        per_subject[sid] = _order_subject_concepts(ids, concepts, index.get_graph(sid), masteries)

    ordered: list[tuple[str, str, bool]] = []
    # Put higher-priority / sooner-exam subjects first in the rotation.
    cat = catalog_map()
    subject_meta = {s["subject_id"]: s for s in db.get_student_subjects(req.student_id)}
    def subj_rank(sid: str) -> float:
        meta = cat.get(sid, {})
        setting = subject_meta.get(sid, {})
        priority = float(setting.get("priority", meta.get("priority", 1.0)))
        exam_date = setting.get("exam_date") or meta.get("exam_date")
        dte = days_to_exam(exam_date)
        # Mirror planner urgency: sooner exams get a larger factor; no exam date is neutral.
        exam_factor = 1.0 / (1.0 + max(0, dte if dte is not None else 30))
        return priority * (0.6 + exam_factor)
    subject_order = sorted(per_subject.keys(), key=subj_rank, reverse=True)
    cursors = {sid: 0 for sid in subject_order}
    while any(cursors[sid] < len(per_subject[sid]) for sid in subject_order):
        for sid in subject_order:
            i = cursors[sid]
            if i < len(per_subject[sid]):
                cid = per_subject[sid][i]
                cursors[sid] += 1
                ordered.append((sid, cid, cid in booster_ids))

    # Keep a session focused: at most 2 concepts -> lesson+quiz+teach-back each,
    # plus one review break after the second concept (max 7 steps).
    session_ordered = ordered[:2]
    steps: list[dict] = []
    concept_count = 0
    for sid, cid, booster in session_ordered:
        cname = index.concepts[cid]["name"]
        prefix = "Prerequisite boost: " if booster else ""
        steps.append({"step_type": "lesson", "concept_id": cid, "subject_id": sid,
                      "title": f"{prefix}Learn: {cname}", "estimated_minutes": STEP_MINUTES["lesson"]})
        steps.append({"step_type": "quiz", "concept_id": cid, "subject_id": sid,
                      "title": f"{prefix}Quick check: {cname}", "estimated_minutes": STEP_MINUTES["quiz"]})
        steps.append({"step_type": "teach_back", "concept_id": cid, "subject_id": sid,
                      "title": f"{prefix}Teach it back: {cname}", "estimated_minutes": STEP_MINUTES["teach_back"]})
        concept_count += 1
        if concept_count % 2 == 0 and len(steps) < 7:
            steps.append({"step_type": "review", "concept_id": cid, "subject_id": sid,
                          "title": f"Review break: {cname}", "estimated_minutes": STEP_MINUTES["review"]})

    plan_id = "tp_" + secrets.token_hex(5)
    db.create_teach_plan(plan_id, req.student_id, subject_ids,
                         [cid for _, cid, _ in ordered], steps)
    return serialize_plan(plan_id, req.student_id)


def serialize_plan(plan_id: str, student_id: str) -> TeachMePlanOut:
    plan = db.get_teach_plan(plan_id, student_id)
    if not plan:
        raise ValueError("Teach Me plan not found")
    index = get_index()
    cat = catalog_map()
    display_names = student_subject_names(student_id)
    steps_out: list[TeachMeStepOut] = []
    for st in plan["steps"]:
        cdata = index.concepts.get(st["concept_id"], {})
        sid = st.get("subject_id") or cdata.get("subject_id") or "general"
        meta = cat.get(sid) or subject_display(sid)
        steps_out.append(TeachMeStepOut(
            id=int(st["id"]),
            position=int(st["position"]),
            step_type=st["step_type"],
            concept_id=st["concept_id"],
            concept_name=cdata.get("name", st["concept_id"]),
            subject_id=sid,
            subject_name=display_names.get(sid) or meta.get("name", sid),
            color=meta.get("color", "#315c4c"),
            title=st["title"] or st["step_type"].replace("_", " ").title(),
            status=st["status"],
            estimated_minutes=int(st.get("estimated_minutes") or STEP_MINUTES.get(st["step_type"], 6)),
            is_prerequisite_booster=bool((st.get("title") or "").startswith("Prerequisite boost:")),
        ))
    completed = sum(1 for s in steps_out if s.status == "completed")
    skipped = sum(1 for s in steps_out if s.status == "skipped")
    current = next((s for s in steps_out if s.status == "pending"), None)
    covered = {s.concept_id for s in steps_out}
    remaining = [cid for cid in dict.fromkeys(plan.get("concept_scope", [])) if cid not in covered]
    return TeachMePlanOut(
        plan_id=plan["id"],
        student_id=plan["student_id"],
        subject_ids=plan["subject_ids"],
        steps=steps_out,
        completed=completed,
        skipped=skipped,
        total=len(steps_out),
        current_step=current,
        remaining_concept_ids=remaining,
        created_at=plan.get("created_at"),
        updated_at=plan.get("updated_at"),
    )


def _get_step(plan_id: str, step_id: int, student_id: str) -> tuple[dict, dict]:
    plan = db.get_teach_plan(plan_id, student_id)
    if not plan:
        raise ValueError("Teach Me plan not found")
    step = next((s for s in plan["steps"] if int(s["id"]) == int(step_id)), None)
    if not step:
        raise ValueError("Teach Me step not found")
    return plan, step


def complete_step(plan_id: str, step_id: int, student_id: str) -> TeachMePlanOut:
    plan, step = _get_step(plan_id, step_id, student_id)
    if step["status"] == "pending":
        db.update_teach_step(int(step_id), "completed")
        db.add_activity(
            student_id, ACTIVITY_FOR_STEP.get(step["step_type"], "lesson"),
            subject_id=step.get("subject_id"), concept_id=step.get("concept_id"),
            minutes=int(step.get("estimated_minutes") or 6), ref_id=f"plan_step_{step_id}",
        )
    return serialize_plan(plan_id, student_id)


def skip_step(plan_id: str, step_id: int, student_id: str) -> TeachMePlanOut:
    plan, step = _get_step(plan_id, step_id, student_id)
    if step["status"] == "pending":
        db.update_teach_step(int(step_id), "skipped")
        db.create_backlog_item(
            student_id,
            activity_type=step["step_type"],
            title=step["title"],
            subject_id=step.get("subject_id"),
            concept_id=step.get("concept_id"),
            reason="Skipped during a Teach Me session",
            priority=1.5,
            plan_id=plan_id,
            step_id=str(step_id),
        )
    return serialize_plan(plan_id, student_id)
