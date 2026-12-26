"""Streaks and mastery evidence helpers shared by quizzes, Teach It Back and Teach Me."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app import db
from app.learner.bkt import bkt_update


def compute_streak(student_id: str, today: date | None = None) -> dict:
    """Current active-study streak (grace: today may still be completed)."""
    today = today or date.today()
    raw_dates = db.get_activity_days(student_id, limit=180)
    days = sorted({d for d in raw_dates if d})
    day_set = set(days)

    # If nothing today, yesterday can keep the streak alive until day end.
    if today.isoformat() in day_set:
        cursor = today
    elif (today - timedelta(days=1)).isoformat() in day_set:
        cursor = today - timedelta(days=1)
    else:
        cursor = None

    current = 0
    if cursor is not None:
        while cursor.isoformat() in day_set:
            current += 1
            cursor -= timedelta(days=1)

    # Longest run for the calendar/weekly strip.
    longest = 0
    run = 0
    prev = None
    for ds in days:
        try:
            d = date.fromisoformat(ds)
        except ValueError:
            continue
        if prev is not None and (d - prev).days == 1:
            run += 1
        else:
            run = 1
        longest = max(longest, run)
        prev = d

    week_start = today - timedelta(days=today.weekday())
    active_this_week = sorted(
        ds for ds in days if week_start.isoformat() <= ds <= today.isoformat()
    )
    return {
        "current": current,
        "longest": longest,
        "today_active": today.isoformat() in day_set,
        "active_today_count": db.count_activity_today(student_id),
        "active_days_this_week": active_this_week,
        "week_start": week_start.isoformat(),
        "days": days[-40:],
    }


def apply_evidence(student_id: str, concept_id: str, correct: bool,
                   qtype: str = "short") -> dict:
    """Apply one BKT evidence update and return before/after values."""
    from app.config import settings

    row = db.get_or_init_mastery(student_id, concept_id)
    before = float(row["p_known"])
    after = bkt_update(before, correct, qtype)
    n_attempts = int(row["n_attempts"]) + 1
    n_correct = int(row["n_correct"]) + (1 if correct else 0)
    streak = int(row["streak"]) + 1 if correct else 0
    db.upsert_mastery(
        student_id, concept_id, after, n_attempts=n_attempts, n_correct=n_correct,
        streak=streak, last_seen=datetime.now(timezone.utc).isoformat(),
    )
    return {"before": round(before, 3), "after": round(after, 3), "correct": correct}
