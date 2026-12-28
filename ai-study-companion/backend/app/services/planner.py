"""Multi-subject, exam-aware, interleaved study plan generator."""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import networkx as nx

from app import db
from app.retrieval.index import get_index
from app.services.catalog import catalog_map, days_to_exam, student_subject_names, subject_display
from app.services.lessons import citations_for_concept
from app.study_schemas import PlanDay, PlanItem, PlanSubjectSummary, StudyPlanOut

logger = logging.getLogger(__name__)


def _topo_weak_first(concepts: dict[str, dict], graph: dict, masteries: dict[str, float]) -> list[str]:
    """Order concepts so prerequisites come first, choosing weak ready concepts sooner."""
    cids = list(concepts.keys())
    G = nx.DiGraph()
    G.add_nodes_from(cids)
    for u, v in graph.get("edges", []):
        if u in concepts and v in concepts:
            G.add_edge(u, v)
    # Break cycles defensively (seed data is a DAG). Keep original concept ids:
    # drop edges inside each strongly connected component while retaining the
    # inter-component prerequisite edges, which always form a DAG.
    try:
        sccs = list(nx.strongly_connected_components(G))
        comp_of = {node: idx for idx, comp in enumerate(sccs) for node in comp}
        D = nx.DiGraph()
        D.add_nodes_from(cids)
        for u, v in G.edges():
            if comp_of.get(u) != comp_of.get(v):
                D.add_edge(u, v)
        G = D
    except Exception:
        logger.exception("Could not condense concept graph; continuing with raw edges")
    remaining = set(cids)
    ordered: list[str] = []
    while remaining:
        # A prerequisite that is already reasonably strong (>=0.65) should not
        # block a weaker dependent concept from being studied today.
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
        ordered.append(chosen)
        remaining.remove(chosen)
    return ordered


def build_study_plan(student_id: str, start: date | None = None) -> StudyPlanOut:
    from app.learner import profile as learner_profile

    today = start or date.today()
    index = get_index()
    cat = catalog_map()
    display_names = student_subject_names(student_id)
    settings = [
        s for s in db.get_student_subjects(student_id)
        if (s.get("status") or "active") == "active"
    ]
    if not settings:
        return StudyPlanOut(student_id=student_id, generated_for=today, horizon_days=0, notes=["Add or reactivate a subject to generate a plan."])

    states: dict[str, dict[str, Any]] = {}
    max_dte = 0
    for setting in settings:
        sid = setting["subject_id"]
        concepts = index.get_concepts(sid)
        graph = index.get_graph(sid)
        if not concepts:
            continue
        masteries = learner_profile.get_concept_masteries(student_id, list(concepts))
        order = _topo_weak_first(concepts, graph, masteries)
        dte = days_to_exam(setting.get("exam_date"))
        if dte is not None and dte >= 0:
            max_dte = max(max_dte, dte)
        avg = round(sum(masteries.values()) / len(masteries), 3) if masteries else 0.0
        base_meta = dict(cat.get(sid, subject_display(sid)))
        if display_names.get(sid):
            base_meta["name"] = display_names[sid]
            base_meta["short_name"] = display_names[sid]
        states[sid] = {
            "setting": setting,
            "concepts": concepts,
            "masteries": masteries,
            "queue": order,
            "cursor": 0,
            "days_to_exam": dte,
            "priority": float(setting.get("priority", 1.0)),
            "daily_minutes": max(15, int(setting.get("daily_minutes", 45))),
            "avg": avg,
            "n_mastered": sum(1 for m in masteries.values() if m >= 0.7),
            "meta": base_meta,
        }

    if not states:
        return StudyPlanOut(student_id=student_id, generated_for=today, horizon_days=0, notes=["No concepts found for your subjects."])

    horizon = min(7, max(1, max_dte)) if max_dte > 0 else 7
    days_out: list[PlanDay] = []
    subject_notes: list[str] = []

    def next_concept(sid: str) -> str:
        st = states[sid]
        cid = st["queue"][st["cursor"] % len(st["queue"])]
        st["cursor"] += 1
        return cid

    for day_offset in range(horizon):
        day_date = today + timedelta(days=day_offset)
        active = [
            sid for sid, st in states.items()
            if st["days_to_exam"] is None or st["days_to_exam"] >= day_offset
        ]
        if not active:
            break

        def urgency(sid: str) -> float:
            st = states[sid]
            dte = st["days_to_exam"]
            # More urgent = earlier exam, higher priority, lower mastery.
            exam_factor = 1.0 / (1.0 + max(0, (dte - day_offset) if dte is not None else 30))
            return st["priority"] * (0.6 + exam_factor) * (1.15 - 0.5 * st["avg"])

        active.sort(key=urgency, reverse=True)
        if len(active) <= 2:
            chosen = active
        else:
            chosen = [active[0], active[1 + (day_offset % (len(active) - 1))]]

        items: list[PlanItem] = []
        for sid in chosen:
            st = states[sid]
            cid = next_concept(sid)
            cname = st["concepts"][cid]["name"]
            m = st["masteries"].get(cid, 0.3)
            meta = st["meta"]
            cites = citations_for_concept(index, cid, n_max=1)
            cite = cites[0] if cites else None

            common = dict(
                concept_id=cid, concept_name=cname, subject_id=sid,
                subject_name=meta.get("name", sid), color=meta.get("color", "#315c4c"),
            )
            if m < 0.4:
                items.append(PlanItem(activity="learn", minutes=10,
                                      reason="Weak concept: rebuild the idea from the source", citation=cite, **common))
                items.append(PlanItem(activity="quiz", minutes=10,
                                      reason="Check what stuck after learning", **common))
            elif m < 0.7:
                items.append(PlanItem(activity="review", minutes=10,
                                      reason="Shaky concept: review the source then retrieve", citation=cite, **common))
                items.append(PlanItem(activity="quiz", minutes=10,
                                      reason="Short retrieval check to strengthen recall", **common))
            else:
                items.append(PlanItem(activity="review", minutes=10,
                                      reason="Spaced review keeps a strong concept fresh", citation=cite, **common))
                items.append(PlanItem(activity="quiz", minutes=10,
                                      reason="Quick confidence check", **common))

        # Respect total time for the day by trimming from the end if needed.
        budget = sum(states[sid]["daily_minutes"] for sid in chosen)
        total = 0
        kept: list[PlanItem] = []
        for it in items:
            if kept and total + it.minutes > budget:
                break
            kept.append(it)
            total += it.minutes

        days_out.append(PlanDay(
            date=day_date, weekday=day_date.strftime("%A"), is_today=(day_offset == 0),
            total_minutes=sum(i.minutes for i in kept), items=kept,
        ))

    summaries = []
    for sid, st in states.items():
        meta = st["meta"]
        summaries.append(PlanSubjectSummary(
            subject_id=sid,
            name=meta.get("name", sid),
            color=meta.get("color", "#315c4c"),
            exam_date=st["setting"].get("exam_date"),
            days_to_exam=st["days_to_exam"],
            mastery=st["avg"],
            n_concepts=len(st["concepts"]),
            n_mastered=st["n_mastered"],
        ))

    if len(states) > 1:
        subject_notes.append("Subjects are interleaved across the week so you revisit each regularly.")
    for sid, st in states.items():
        dte = st["days_to_exam"]
        if dte is not None and dte <= 2:
            subject_notes.append(f"Exam soon: {st['meta'].get('name', sid)} gets priority.")

    return StudyPlanOut(
        student_id=student_id,
        generated_for=today,
        horizon_days=horizon,
        subjects=summaries,
        days=days_out,
        notes=subject_notes,
    )
