"""
tests/test_scheduler.py
Unit tests for the personalized study scheduler.
"""
from __future__ import annotations

from datetime import date, timedelta

from app import db
from app.learner.scheduler import make_schedule


def test_scheduler_deterministic_generation():
    db.init_db()
    student_id = "s_test_sched_01"
    db.create_student(
        student_id=student_id,
        name="Bob",
        exam_date=(date.today() + timedelta(days=7)).isoformat(),
        daily_minutes=40,
        self_levels={"thermo": "beginner"},
    )

    concepts = {
        "heat": {"name": "Heat", "topic": "thermo", "has_formula": False},
        "temperature": {"name": "Temperature", "topic": "thermo", "has_formula": False},
        "entropy": {"name": "Entropy", "topic": "thermo", "has_formula": True},
    }
    graph = {
        "topics": [{"id": "thermo", "name": "Thermodynamics", "order": 1}],
        "edges": [["temperature", "heat"], ["heat", "entropy"]],
    }

    sched = make_schedule(student_id, concepts, graph, start=date.today())
    assert sched.student_id == student_id
    assert sched.days_left == 7
    assert len(sched.items) > 0

    # Ensure items respect daily budget (~40 min per day)
    day_minutes: dict[date, int] = {}
    for item in sched.items:
        day_minutes[item.date] = day_minutes.get(item.date, 0) + item.minutes

    for d, total_m in day_minutes.items():
        assert total_m <= 40, f"Day {d} exceeded daily budget: {total_m} > 40"


if __name__ == "__main__":
    test_scheduler_deterministic_generation()
    print("test_scheduler.py: PASSED")
