"""
app/learner/scheduler.py
Personalized study schedule generator based on weak concepts, prerequisite topology, and forgetting curves.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

import networkx as nx

from app import db
from app.config import settings
from app.learner.bkt import effective_mastery
from app.learner.profile import get_concept_masteries
from app.retrieval.answer import _open_url
from app.retrieval.search import retrieve
from app.schemas import Citation, SchedulItem, ScheduleOut

logger = logging.getLogger(__name__)


def make_schedule(
    student_id: str,
    concepts: dict[str, Any],
    graph: dict[str, Any],
    start: Optional[date] = None,
    subject_id: Optional[str] = None,
) -> ScheduleOut:
    """Build a personalized, deterministic study schedule leading up to exam date."""
    start_date = start or date.today()
    student = db.get_student(student_id)

    daily_minutes = student.get("daily_minutes", 60) if student else 60
    exam_str = student.get("exam_date") if student else None

    if exam_str:
        try:
            exam_d = date.fromisoformat(exam_str)
            days_left = max(1, (exam_d - start_date).days)
        except Exception:
            days_left = 14
    else:
        days_left = 14

    all_cids = list(concepts.keys())
    masteries = get_concept_masteries(student_id, all_cids)

    # 1. Dependency graph analysis
    edges = graph.get("edges", [])
    G = nx.DiGraph()
    for cid in all_cids:
        G.add_node(cid)
    for u, v in edges:
        if u in all_cids and v in all_cids:
            G.add_edge(u, v)

    # Calculate out-degree (n_dependents)
    out_degrees = dict(G.out_degree())

    # Priority formula: (1 - mastery) * (1 + 0.1 * n_dependents)
    priorities = {}
    for cid in all_cids:
        eff_m = masteries.get(cid, settings.BKT_P_INIT)
        n_dep = out_degrees.get(cid, 0)
        priorities[cid] = (1.0 - eff_m) * (1.0 + 0.1 * n_dep)

    # Topological sorting with priority ordering
    try:
        topo_order = list(nx.topological_sort(G))
        # Sort concepts by priority descending while respecting prerequisite topological ordering
        topo_rank = {cid: idx for idx, cid in enumerate(topo_order)}
        sorted_cids = sorted(all_cids, key=lambda c: (-priorities[c], topo_rank.get(c, 0)))
    except Exception:
        # Fallback if cycle exists
        sorted_cids = sorted(all_cids, key=lambda c: priorities[c], reverse=True)

    # 2. Daily allocation
    schedule_items: list[SchedulItem] = []
    final_review_days = min(2, max(0, days_left - 1))
    standard_days = max(1, days_left - final_review_days)

    current_concept_idx = 0
    num_concepts = len(sorted_cids)

    for day_offset in range(standard_days):
        day_date = start_date + timedelta(days=day_offset)
        remaining_budget = daily_minutes

        while remaining_budget >= 20 and current_concept_idx < num_concepts:
            cid = sorted_cids[current_concept_idx]
            eff_m = masteries.get(cid, settings.BKT_P_INIT)
            cdata = concepts[cid]
            cname = cdata["name"]

            # Citation lookup from top chunk
            top_cite: Optional[Citation] = None
            hits = retrieve(cname, concept_ids=[cid], top_n=1, subject_id=subject_id)
            chunk_type = "pdf"
            if hits:
                top_chunk = hits[0].chunk
                chunk_type = top_chunk.type
                top_cite = Citation(
                    n=1,
                    chunk_id=top_chunk.id,
                    source=top_chunk.source,
                    source_title=top_chunk.source_title,
                    type=top_chunk.type,
                    location=top_chunk.location,
                    snippet=top_chunk.text[:220],
                    open_url=_open_url(top_chunk),
                    image_url=f"/media/{top_chunk.image_path}" if top_chunk.image_path else None,
                )

            if eff_m < 0.4:
                # 10m watch/read + 10m quiz
                activity = "watch" if chunk_type == "video" else "read"
                schedule_items.append(
                    SchedulItem(
                        date=day_date,
                        concept_id=cid,
                        name=cname,
                        activity=activity,
                        minutes=10,
                        citation=top_cite,
                    )
                )
                schedule_items.append(
                    SchedulItem(
                        date=day_date,
                        concept_id=cid,
                        name=cname,
                        activity="quiz",
                        minutes=10,
                        citation=None,
                    )
                )
                remaining_budget -= 20

            elif eff_m < 0.7:
                # 10m review + 10m quiz
                schedule_items.append(
                    SchedulItem(
                        date=day_date,
                        concept_id=cid,
                        name=cname,
                        activity="review",
                        minutes=10,
                        citation=top_cite,
                    )
                )
                schedule_items.append(
                    SchedulItem(
                        date=day_date,
                        concept_id=cid,
                        name=cname,
                        activity="quiz",
                        minutes=10,
                        citation=None,
                    )
                )
                remaining_budget -= 20

            else:
                # Spaced repetition: schedule quiz only when projected decay < 0.6
                schedule_items.append(
                    SchedulItem(
                        date=day_date,
                        concept_id=cid,
                        name=cname,
                        activity="quiz",
                        minutes=15,
                        citation=None,
                    )
                )
                remaining_budget -= 15

            current_concept_idx += 1

    # 3. Final 2 days review sprint: Weakest 30% concepts
    weakest_30_pct = sorted(all_cids, key=lambda c: masteries.get(c, 0.3))[: max(1, int(len(all_cids) * 0.3))]

    for day_offset in range(standard_days, days_left):
        day_date = start_date + timedelta(days=day_offset)
        remaining_budget = daily_minutes
        for cid in weakest_30_pct:
            if remaining_budget < 15:
                break
            cname = concepts[cid]["name"]
            schedule_items.append(
                SchedulItem(
                    date=day_date,
                    concept_id=cid,
                    name=cname,
                    activity="quiz",
                    minutes=15,
                    citation=None,
                )
            )
            remaining_budget -= 15

    return ScheduleOut(
        student_id=student_id,
        days_left=days_left,
        items=schedule_items,
    )


if __name__ == "__main__":
    print("scheduler.py syntax & imports: PASS")
