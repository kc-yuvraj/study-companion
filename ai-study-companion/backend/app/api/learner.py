"""
app/api/learner.py
Learner endpoints: students, mastery, schedule, flashcards, graph, topics.
"""
from __future__ import annotations

import logging
import os
import secrets

from fastapi import APIRouter, HTTPException, Query

from app.schemas import (
    StudentCreate, StudentOut, MasteryOut, ScheduleOut,
    GraphOut, GraphNode, Flashcard,
)
from app import db
from app.learner import profile as learner_profile
from app.learner.scheduler import make_schedule
from app.assessment.flashcards import make_flashcards
from app.retrieval.index import get_index

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/students", response_model=StudentOut)
async def create_student(body: StudentCreate) -> StudentOut:
    """Register a new student. Returns student_id and whether a diagnostic quiz is needed."""
    student_id = "s_" + secrets.token_hex(8)
    exam_str = body.exam_date.isoformat() if body.exam_date else None
    student_out = db.create_student(
        student_id, body.name, exam_str, body.daily_minutes, body.self_levels
    )
    # Ensure mastery rows exist for all concepts
    index = get_index()
    learner_profile.ensure_student_rows(student_id, index.concepts)
    return StudentOut(student_id=student_id, name=body.name, needs_diagnostic=True)


@router.get("/students/{student_id}", response_model=StudentOut)
async def get_student(student_id: str) -> StudentOut:
    """Get student info."""
    s = db.get_student(student_id)
    if s is None:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found.")
    return StudentOut(
        student_id=s["id"],
        name=s["name"],
        needs_diagnostic=not bool(s.get("diagnostic_done")),
    )


@router.get("/learner/{student_id}/mastery", response_model=MasteryOut)
async def get_mastery(student_id: str, subject_id: str | None = Query(default=None)) -> MasteryOut:
    """Return per-topic / per-concept mastery for the dashboard."""
    if db.get_student(student_id) is None:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found.")
    index = get_index()
    concepts = index.get_concepts(subject_id) if subject_id else index.concepts
    graph = index.get_graph(subject_id) if subject_id else index.graph
    return learner_profile.get_mastery_out(student_id, concepts, graph)


@router.get("/learner/{student_id}/schedule", response_model=ScheduleOut)
async def get_schedule(student_id: str, subject_id: str | None = Query(default=None)) -> ScheduleOut:
    """Return a personalized study schedule based on weak topics and forgetting curve."""
    if db.get_student(student_id) is None:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found.")
    index = get_index()
    concepts = index.get_concepts(subject_id) if subject_id else index.concepts
    graph = index.get_graph(subject_id) if subject_id else index.graph
    return make_schedule(student_id, concepts, graph, subject_id=subject_id)


@router.get("/learner/{student_id}/flashcards", response_model=list[Flashcard])
async def get_flashcards(
    student_id: str,
    n: int = Query(default=10, ge=1),
    subject_id: str | None = Query(default=None),
    refresh: bool = Query(default=False),
) -> list[Flashcard]:
    """Return flashcards for the student's weakest concepts (refresh deals a fresh set)."""
    if db.get_student(student_id) is None:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found.")
    return make_flashcards(student_id, n=n, subject_id=subject_id, refresh=refresh)


@router.get("/graph", response_model=GraphOut)
async def get_graph(
    student_id: str | None = Query(default=None),
    subject_id: str | None = Query(default=None),
) -> GraphOut:
    """Return the concept dependency graph. If student_id given, adds mastery colors."""
    index = get_index()
    graph = index.get_graph(subject_id) if subject_id else index.graph
    concepts = index.get_concepts(subject_id) if subject_id else index.concepts

    masteries: dict[str, float] = {}
    if student_id:
        all_ids = list(concepts.keys())
        masteries = learner_profile.get_concept_masteries(student_id, all_ids)

    nodes = [
        GraphNode(
            id=cid,
            name=cdata["name"],
            topic=cdata["topic"],
            mastery=masteries.get(cid),
        )
        for cid, cdata in concepts.items()
    ]
    edges = [(e[0], e[1]) for e in graph.get("edges", [])]
    topics = graph.get("topics", [])

    return GraphOut(subject_id=subject_id, nodes=nodes, edges=edges, topics=topics)


@router.get("/topics")
async def get_topics(subject_id: str | None = Query(default=None)) -> list[dict]:
    """Return course topics for scope pickers."""
    index = get_index()
    graph = index.get_graph(subject_id) if subject_id else index.graph
    concepts = index.get_concepts(subject_id) if subject_id else index.concepts
    topics = graph.get("topics", [])
    result = []
    for t in topics:
        tid = t["id"]
        n_concepts = sum(
            1 for c in concepts.values() if c.get("topic") == tid
        )
        result.append({
            "id": tid,
            "name": t["name"],
            "n_concepts": n_concepts,
            "subject_id": t.get("subject_id"),
        })
    return result
