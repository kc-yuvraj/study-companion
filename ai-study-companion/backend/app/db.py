"""
app/db.py
SQLite data layer. All functions return plain dicts or Pydantic models.
Tables: students, mastery, quizzes, quiz_questions, attempts, seen, questions, events.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.config import settings
from app.schemas import QuestionFull, StudentOut
from app.subjects import normalize_subject_id

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_conn: Optional[sqlite3.Connection] = None


# ------------------------------------------------------------------ #
# Connection
# ------------------------------------------------------------------ #

def _get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(str(settings.DB_PATH), check_same_thread=False)
        _conn.row_factory = sqlite3.Row
    return _conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------ #
# Schema init
# ------------------------------------------------------------------ #

def init_db() -> None:
    """Create all tables if they do not exist."""
    conn = _get_conn()
    with _lock:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS students (
                id          TEXT PRIMARY KEY,
                name        TEXT NOT NULL,
                exam_date   TEXT,
                daily_minutes INT DEFAULT 60,
                created_at  TEXT,
                self_levels TEXT DEFAULT '{}',
                diagnostic_done INT DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS mastery (
                student_id  TEXT NOT NULL,
                concept_id  TEXT NOT NULL,
                p_known     REAL DEFAULT 0.30,
                n_attempts  INT  DEFAULT 0,
                n_correct   INT  DEFAULT 0,
                streak      INT  DEFAULT 0,
                last_seen   TEXT,
                PRIMARY KEY(student_id, concept_id)
            );

            CREATE TABLE IF NOT EXISTS quizzes (
                id          TEXT PRIMARY KEY,
                student_id  TEXT,
                mode        TEXT,
                scope       TEXT DEFAULT '{}',
                created_at  TEXT,
                submitted   INT  DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS quiz_questions (
                quiz_id     TEXT,
                question_id TEXT,
                position    INT,
                PRIMARY KEY(quiz_id, question_id)
            );

            CREATE TABLE IF NOT EXISTS attempts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id  TEXT,
                quiz_id     TEXT,
                question_id TEXT,
                concept_ids TEXT DEFAULT '[]',
                answer      TEXT,
                correct     INT,
                score       REAL,
                time_taken_s REAL,
                ts          TEXT
            );

            CREATE TABLE IF NOT EXISTS seen (
                student_id  TEXT,
                question_id TEXT,
                cluster_id  TEXT,
                ts          TEXT,
                PRIMARY KEY(student_id, question_id)
            );

            CREATE TABLE IF NOT EXISTS questions (
                id          TEXT PRIMARY KEY,
                subject_id  TEXT DEFAULT 'general',
                cluster_id  TEXT DEFAULT '',
                topic       TEXT,
                concept_ids TEXT DEFAULT '[]',
                type        TEXT,
                difficulty  INT,
                body        TEXT
            );

            CREATE TABLE IF NOT EXISTS events (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id  TEXT,
                kind        TEXT,
                payload     TEXT,
                ts          TEXT
            );

            CREATE TABLE IF NOT EXISTS student_subjects (
                student_id  TEXT NOT NULL,
                subject_id  TEXT NOT NULL,
                exam_date   TEXT,
                priority    REAL DEFAULT 1.0,
                daily_minutes INT DEFAULT 45,
                status      TEXT DEFAULT 'active',
                display_name TEXT,
                created_at  TEXT,
                PRIMARY KEY(student_id, subject_id)
            );

            CREATE TABLE IF NOT EXISTS study_activity (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id  TEXT NOT NULL,
                activity_type TEXT NOT NULL,
                subject_id  TEXT,
                concept_id  TEXT,
                minutes     REAL DEFAULT 5,
                ref_id      TEXT,
                occurred_on TEXT NOT NULL,
                ts          TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS backlog_items (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id  TEXT NOT NULL,
                subject_id  TEXT,
                concept_id  TEXT,
                activity_type TEXT NOT NULL,
                title       TEXT,
                reason      TEXT,
                priority    REAL DEFAULT 1.0,
                status      TEXT DEFAULT 'open',
                created_at  TEXT,
                resolved_at TEXT,
                plan_id     TEXT,
                step_id     TEXT
            );

            CREATE TABLE IF NOT EXISTS teach_plans (
                id          TEXT PRIMARY KEY,
                student_id  TEXT NOT NULL,
                subject_ids TEXT DEFAULT '[]',
                concept_scope TEXT DEFAULT '[]',
                created_at  TEXT,
                updated_at  TEXT
            );

            CREATE TABLE IF NOT EXISTS teach_plan_steps (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_id     TEXT NOT NULL,
                position    INT NOT NULL,
                step_type   TEXT NOT NULL,
                concept_id  TEXT NOT NULL,
                subject_id  TEXT,
                title       TEXT,
                status      TEXT DEFAULT 'pending',
                estimated_minutes INT DEFAULT 8,
                completed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS teachback_sessions (
                id          TEXT PRIMARY KEY,
                student_id  TEXT NOT NULL,
                concept_id  TEXT NOT NULL,
                subject_id  TEXT,
                explanation TEXT,
                strengths   TEXT DEFAULT '[]',
                gaps        TEXT DEFAULT '[]',
                rubric_coverage REAL DEFAULT 0,
                follow_up   TEXT,
                follow_up_keywords TEXT DEFAULT '[]',
                follow_up_answered INT DEFAULT 0,
                follow_up_correct INT,
                follow_up_feedback TEXT,
                created_at  TEXT NOT NULL
            );
        """)
        # Lightweight migration for databases created before subject scoping existed.
        q_cols = {row[1] for row in conn.execute("PRAGMA table_info(questions)").fetchall()}
        if "subject_id" not in q_cols:
            conn.execute("ALTER TABLE questions ADD COLUMN subject_id TEXT DEFAULT 'general'")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_questions_subject ON questions(subject_id)"
        )
        # Lightweight migration for subject enrollment status.
        subj_cols = {row[1] for row in conn.execute("PRAGMA table_info(student_subjects)").fetchall()}
        if "status" not in subj_cols:
            conn.execute("ALTER TABLE student_subjects ADD COLUMN status TEXT DEFAULT 'active'")
        if "display_name" not in subj_cols:
            conn.execute("ALTER TABLE student_subjects ADD COLUMN display_name TEXT")
        conn.commit()
    logger.info("DB initialized at %s", settings.DB_PATH)


# ------------------------------------------------------------------ #
# Students
# ------------------------------------------------------------------ #

def create_student(student_id: str, name: str, exam_date: Optional[str],
                   daily_minutes: int, self_levels: dict) -> StudentOut:
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT OR IGNORE INTO students
               (id, name, exam_date, daily_minutes, created_at, self_levels, diagnostic_done)
               VALUES (?,?,?,?,?,?,0)""",
            (student_id, name, exam_date, daily_minutes,
             _now(), json.dumps(self_levels)),
        )
        conn.commit()
    return StudentOut(student_id=student_id, name=name, needs_diagnostic=True)


def get_student(student_id: str) -> Optional[dict]:
    row = _get_conn().execute(
        "SELECT * FROM students WHERE id=?", (student_id,)
    ).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["self_levels"] = json.loads(d.get("self_levels") or "{}")
    return d


# ------------------------------------------------------------------ #
# Mastery
# ------------------------------------------------------------------ #

def get_mastery(student_id: str) -> dict[str, dict]:
    """Return {concept_id: row_dict} for all concepts of this student."""
    rows = _get_conn().execute(
        "SELECT * FROM mastery WHERE student_id=?", (student_id,)
    ).fetchall()
    return {r["concept_id"]: dict(r) for r in rows}


def upsert_mastery(student_id: str, concept_id: str, p_known: float,
                   n_attempts: int, n_correct: int, streak: int, last_seen: str) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT INTO mastery(student_id,concept_id,p_known,n_attempts,n_correct,streak,last_seen)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(student_id,concept_id) DO UPDATE SET
                 p_known=excluded.p_known,
                 n_attempts=excluded.n_attempts,
                 n_correct=excluded.n_correct,
                 streak=excluded.streak,
                 last_seen=excluded.last_seen""",
            (student_id, concept_id, p_known, n_attempts, n_correct, streak, last_seen),
        )
        conn.commit()


def get_or_init_mastery(student_id: str, concept_id: str,
                        p_init: float = None) -> dict:
    p_init = p_init if p_init is not None else settings.BKT_P_INIT
    row = _get_conn().execute(
        "SELECT * FROM mastery WHERE student_id=? AND concept_id=?",
        (student_id, concept_id),
    ).fetchone()
    if row:
        return dict(row)
    # Initialize lazily
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT OR IGNORE INTO mastery
               (student_id,concept_id,p_known,n_attempts,n_correct,streak,last_seen)
               VALUES(?,?,?,0,0,0,NULL)""",
            (student_id, concept_id, p_init),
        )
        conn.commit()
    return {
        "student_id": student_id, "concept_id": concept_id,
        "p_known": p_init, "n_attempts": 0, "n_correct": 0,
        "streak": 0, "last_seen": None,
    }


# ------------------------------------------------------------------ #
# Attempts
# ------------------------------------------------------------------ #

def record_attempt(student_id: str, quiz_id: str, question_id: str,
                   concept_ids: list[str], answer: str, correct: bool,
                   score: float, time_taken_s: Optional[float]) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT INTO attempts
               (student_id,quiz_id,question_id,concept_ids,answer,correct,score,time_taken_s,ts)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (student_id, quiz_id, question_id, json.dumps(concept_ids),
             answer, int(correct), score, time_taken_s, _now()),
        )
        conn.commit()


def get_attempts(quiz_id: str) -> list[dict]:
    rows = _get_conn().execute(
        "SELECT * FROM attempts WHERE quiz_id=?", (quiz_id,)
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["concept_ids"] = json.loads(d.get("concept_ids") or "[]")
        result.append(d)
    return result


# ------------------------------------------------------------------ #
# Seen / deduplication
# ------------------------------------------------------------------ #

def mark_seen(student_id: str, question_id: str, cluster_id: str) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT OR REPLACE INTO seen(student_id,question_id,cluster_id,ts)
               VALUES(?,?,?,?)""",
            (student_id, question_id, cluster_id, _now()),
        )
        conn.commit()


def get_seen_clusters(student_id: str) -> set[str]:
    rows = _get_conn().execute(
        "SELECT DISTINCT cluster_id FROM seen WHERE student_id=?", (student_id,)
    ).fetchall()
    return {r[0] for r in rows if r[0]}


# ------------------------------------------------------------------ #
# Question bank
# ------------------------------------------------------------------ #

def load_bank_into_db(path: str | Path) -> int:
    """Load bank.jsonl into the questions table. Idempotent (INSERT OR IGNORE)."""
    p = Path(path)
    if not p.exists():
        logger.warning("Bank file not found: %s", p)
        return 0
    conn = _get_conn()
    count = 0
    with _lock:
        with p.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                q = QuestionFull.model_validate_json(line)
                conn.execute(
                    """INSERT OR IGNORE INTO questions
                       (id,cluster_id,topic,concept_ids,type,difficulty,subject_id,body)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (q.id, q.cluster_id, q.topic,
                     json.dumps(q.concept_ids), q.type, q.difficulty,
                     q.subject_id, q.model_dump_json()),
                )
                count += 1
        conn.commit()
    logger.info("Loaded %d questions into DB", count)
    return count


def query_questions(
    concepts: list[str] | None = None,
    types: list[str] | None = None,
    difficulty: int | None = None,
    exclude_clusters: set[str] | None = None,
    limit: int = 50,
    subject_id: str | None = None,
) -> list[QuestionFull]:
    """Query the question bank with filters, optionally scoped to one subject."""
    sid = normalize_subject_id(subject_id)
    conn = _get_conn()
    if sid:
        rows = conn.execute(
            "SELECT body FROM questions WHERE subject_id=?", (sid,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT body FROM questions").fetchall()
    questions: list[QuestionFull] = []
    for r in rows:
        try:
            q = QuestionFull.model_validate_json(r[0])
        except Exception:
            continue
        if sid and q.subject_id != sid:
            continue
        if concepts and not any(c in q.concept_ids for c in concepts):
            continue
        if types and q.type not in types:
            continue
        if difficulty is not None and q.difficulty != difficulty:
            continue
        if exclude_clusters and q.cluster_id in exclude_clusters:
            continue
        if not q.verified:
            continue
        questions.append(q)
        if len(questions) >= limit:
            break
    return questions


def get_question(question_id: str) -> Optional[QuestionFull]:
    row = _get_conn().execute(
        "SELECT body FROM questions WHERE id=?", (question_id,)
    ).fetchone()
    if row is None:
        return None
    return QuestionFull.model_validate_json(row[0])


# ------------------------------------------------------------------ #
# Quizzes
# ------------------------------------------------------------------ #

def create_quiz(quiz_id: str, student_id: str, mode: str, scope: dict,
                question_ids: list[str]) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            "INSERT OR IGNORE INTO quizzes(id,student_id,mode,scope,created_at) VALUES(?,?,?,?,?)",
            (quiz_id, student_id, mode, json.dumps(scope), _now()),
        )
        for pos, qid in enumerate(question_ids):
            conn.execute(
                "INSERT OR IGNORE INTO quiz_questions(quiz_id,question_id,position) VALUES(?,?,?)",
                (quiz_id, qid, pos),
            )
        conn.commit()


def get_quiz(quiz_id: str) -> Optional[dict]:
    row = _get_conn().execute(
        "SELECT * FROM quizzes WHERE id=?", (quiz_id,)
    ).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["scope"] = json.loads(d.get("scope") or "{}")
    # Attach question ids in order
    q_rows = _get_conn().execute(
        "SELECT question_id FROM quiz_questions WHERE quiz_id=? ORDER BY position",
        (quiz_id,),
    ).fetchall()
    d["question_ids"] = [r[0] for r in q_rows]
    return d


def mark_quiz_submitted(quiz_id: str) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute("UPDATE quizzes SET submitted=1 WHERE id=?", (quiz_id,))
        conn.commit()


def get_student_quizzes(student_id: str) -> list[dict]:
    rows = _get_conn().execute(
        "SELECT * FROM quizzes WHERE student_id=? ORDER BY created_at DESC",
        (student_id,),
    ).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ #
# Events
# ------------------------------------------------------------------ #

def log_event(student_id: str, kind: str, payload: dict) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            "INSERT INTO events(student_id,kind,payload,ts) VALUES(?,?,?,?)",
            (student_id, kind, json.dumps(payload), _now()),
        )
        conn.commit()


# ------------------------------------------------------------------ #
# Mark diagnostic done
# ------------------------------------------------------------------ #

def mark_diagnostic_done(student_id: str) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            "UPDATE students SET diagnostic_done=1 WHERE id=?", (student_id,)
        )
        conn.commit()


def update_student(student_id: str, *, name: str | None = None,
                   exam_date: str | None = None, daily_minutes: int | None = None,
                   self_levels: dict | None = None) -> Optional[dict]:
    """Update basic student settings. Partial update; returns refreshed student."""
    current = get_student(student_id)
    if current is None:
        return None
    conn = _get_conn()
    with _lock:
        conn.execute(
            """UPDATE students SET name=?, exam_date=?, daily_minutes=?, self_levels=?
               WHERE id=?""",
            (
                name if name is not None else current["name"],
                exam_date if exam_date is not None else current.get("exam_date"),
                daily_minutes if daily_minutes is not None else current.get("daily_minutes", 60),
                json.dumps(self_levels if self_levels is not None else current.get("self_levels", {})),
                student_id,
            ),
        )
        conn.commit()
    return get_student(student_id)


def load_bank_into_db_single(q: QuestionFull) -> None:
    """Insert one verified question into the bank (idempotent)."""
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT OR IGNORE INTO questions
               (id,cluster_id,topic,concept_ids,type,difficulty,subject_id,body)
               VALUES(?,?,?,?,?,?,?,?)""",
            (q.id, q.cluster_id, q.topic, json.dumps(q.concept_ids), q.type,
             q.difficulty, q.subject_id, q.model_dump_json()),
        )
        conn.commit()


def delete_questions_for_subject(
    subject_id: str,
    *,
    concept_ids: set[str] | None = None,
    chunk_ids: set[str] | None = None,
) -> int:
    """Delete questions for a subject, optionally only those tied to removed concepts/chunks."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT id, body FROM questions WHERE subject_id=?", (subject_id,)
    ).fetchall()
    ids_to_delete: list[str] = []
    delete_all = concept_ids is None and chunk_ids is None
    for row in rows:
        if delete_all:
            ids_to_delete.append(row["id"])
            continue
        try:
            body = json.loads(row["body"])
        except Exception:
            continue
        q_concepts = set(body.get("concept_ids") or [])
        q_sources = set(body.get("source_chunk_ids") or [])
        if ((concept_ids and q_concepts & concept_ids)
                or (chunk_ids and q_sources & chunk_ids)):
            ids_to_delete.append(row["id"])
    if ids_to_delete:
        with _lock:
            conn.executemany("DELETE FROM questions WHERE id=?", [(qid,) for qid in ids_to_delete])
            conn.commit()
    return len(ids_to_delete)


# ------------------------------------------------------------------ #
# Student subjects / personal timetable
# ------------------------------------------------------------------ #

def upsert_student_subject(student_id: str, subject_id: str, *,
                           exam_date: str | None = None, priority: float = 1.0,
                           daily_minutes: int = 45, display_name: str | None = None) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT INTO student_subjects
               (student_id,subject_id,exam_date,priority,daily_minutes,display_name,created_at)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(student_id,subject_id) DO UPDATE SET
                 exam_date=excluded.exam_date,
                 priority=excluded.priority,
                 daily_minutes=excluded.daily_minutes,
                 display_name=COALESCE(excluded.display_name, student_subjects.display_name)""",
            (student_id, subject_id, exam_date, float(priority), int(daily_minutes),
             display_name, _now()),
        )
        conn.commit()


def get_student_subjects(student_id: str) -> list[dict]:
    rows = _get_conn().execute(
        "SELECT * FROM student_subjects WHERE student_id=? ORDER BY priority DESC, subject_id",
        (student_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_student_subject(student_id: str, subject_id: str) -> Optional[dict]:
    row = _get_conn().execute(
        "SELECT * FROM student_subjects WHERE student_id=? AND subject_id=?",
        (student_id, subject_id),
    ).fetchone()
    return dict(row) if row else None


def set_student_subject_display_name(student_id: str, subject_id: str, name: str) -> Optional[dict]:
    """Persist a display-name override without changing the internal subject_id slug."""
    conn = _get_conn()
    with _lock:
        conn.execute(
            "UPDATE student_subjects SET display_name=? WHERE student_id=? AND subject_id=?",
            (name, student_id, subject_id),
        )
        conn.commit()
    return get_student_subject(student_id, subject_id)


def set_student_subject_status(student_id: str, subject_id: str, status: str) -> Optional[dict]:
    """Set a subject enrollment to 'active' or 'completed' without deleting progress."""
    if status not in ("active", "completed"):
        raise ValueError("status must be 'active' or 'completed'")
    conn = _get_conn()
    with _lock:
        conn.execute(
            "UPDATE student_subjects SET status=? WHERE student_id=? AND subject_id=?",
            (status, student_id, subject_id),
        )
        conn.commit()
    return get_student_subject(student_id, subject_id)


def delete_student_subject(student_id: str, subject_id: str) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            "DELETE FROM student_subjects WHERE student_id=? AND subject_id=?",
            (student_id, subject_id),
        )
        conn.commit()


def delete_subject_progress(
    student_id: str,
    subject_id: str,
    concept_ids: set[str] | list[str] | None = None,
) -> dict[str, int]:
    """Remove a student's mastery/history rows tied to a permanently deleted subject.

    Caller must only invoke this when resources are also deleted; delete_resources=False
    intentionally leaves progress history intact for a plain unenroll.
    """
    cids = sorted({str(c) for c in (concept_ids or []) if c})
    prefix = f"{subject_id}__%"
    counts: dict[str, int] = {}
    conn = _get_conn()
    with _lock:
        in_clause = ""
        in_params: list[str] = []
        if cids:
            in_clause = f" OR concept_id IN ({','.join('?' for _ in cids)})"
            in_params = list(cids)

        cur = conn.execute(
            f"DELETE FROM mastery WHERE student_id=? AND (concept_id LIKE ?{in_clause})",
            [student_id, prefix, *in_params],
        )
        counts["mastery"] = cur.rowcount if cur.rowcount is not None else 0

        # Identify Teach Me plans that reference this subject/concept.
        plan_ids: set[str] = set()
        for row in conn.execute(
            "SELECT id, subject_ids, concept_scope FROM teach_plans WHERE student_id=?",
            (student_id,),
        ).fetchall():
            try:
                subj = json.loads(row["subject_ids"] or "[]")
            except Exception:
                subj = []
            try:
                scope = json.loads(row["concept_scope"] or "[]")
            except Exception:
                scope = []
            if subject_id in subj or (cids and any(c in cids for c in scope)) or any(
                str(c).startswith(f"{subject_id}__") for c in scope
            ):
                plan_ids.add(row["id"])
        step_where = f"(s.subject_id=? OR s.concept_id LIKE ?{in_clause.replace('concept_id', 's.concept_id')})"
        for row in conn.execute(
            "SELECT DISTINCT s.plan_id FROM teach_plan_steps s "
            "JOIN teach_plans p ON p.id=s.plan_id "
            f"WHERE p.student_id=? AND {step_where}",
            [student_id, subject_id, prefix, *in_params],
        ).fetchall():
            plan_ids.add(row["plan_id"])

        counts["teach_plan_steps"] = 0
        counts["teach_plans"] = 0
        if plan_ids:
            pmarks = ",".join("?" for _ in plan_ids)
            pvals = list(plan_ids)
            cur = conn.execute(
                f"DELETE FROM teach_plan_steps WHERE plan_id IN ({pmarks})", pvals,
            )
            counts["teach_plan_steps"] += cur.rowcount if cur.rowcount is not None else 0
            cur = conn.execute(
                f"DELETE FROM teach_plans WHERE id IN ({pmarks})", pvals,
            )
            counts["teach_plans"] = cur.rowcount if cur.rowcount is not None else 0
        # Remove any remaining stray steps of this student's plans that reference the subject.
        cur = conn.execute(
            "DELETE FROM teach_plan_steps WHERE plan_id IN "
            "(SELECT id FROM teach_plans WHERE student_id=?) AND "
            f"(subject_id=? OR concept_id LIKE ?{in_clause})",
            [student_id, subject_id, prefix, *in_params],
        )
        counts["teach_plan_steps"] += cur.rowcount if cur.rowcount is not None else 0

        plan_clause = ""
        plan_params: list[str] = []
        if plan_ids:
            plan_clause = f" OR plan_id IN ({','.join('?' for _ in plan_ids)})"
            plan_params = list(plan_ids)
        cur = conn.execute(
            f"DELETE FROM backlog_items WHERE student_id=? AND (subject_id=?{in_clause}{plan_clause})",
            [student_id, subject_id, *in_params, *plan_params],
        )
        counts["backlog_items"] = cur.rowcount if cur.rowcount is not None else 0

        cur = conn.execute(
            f"DELETE FROM study_activity WHERE student_id=? AND (subject_id=?{in_clause})",
            [student_id, subject_id, *in_params],
        )
        counts["study_activity"] = cur.rowcount if cur.rowcount is not None else 0

        cur = conn.execute(
            f"DELETE FROM teachback_sessions WHERE student_id=? AND (subject_id=?{in_clause})",
            [student_id, subject_id, *in_params],
        )
        counts["teachback_sessions"] = cur.rowcount if cur.rowcount is not None else 0
        conn.commit()
    return counts


# ------------------------------------------------------------------ #
# Active study activity + streak
# ------------------------------------------------------------------ #

def add_activity(student_id: str, activity_type: str, *, subject_id: str | None = None,
                 concept_id: str | None = None, minutes: float = 5,
                 ref_id: str | None = None, occurred_on: str | None = None) -> int:
    """Record a meaningful study action. Returns total activities today for this type/id."""
    from datetime import date
    day = occurred_on or date.today().isoformat()
    conn = _get_conn()
    with _lock:
        cur = conn.execute(
            """INSERT INTO study_activity
               (student_id,activity_type,subject_id,concept_id,minutes,ref_id,occurred_on,ts)
               VALUES(?,?,?,?,?,?,?,?)""",
            (student_id, activity_type, subject_id, concept_id, float(minutes),
             ref_id, day, _now()),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_activity_days(student_id: str, limit: int = 60) -> list[str]:
    rows = _get_conn().execute(
        "SELECT DISTINCT occurred_on FROM study_activity WHERE student_id=? ORDER BY occurred_on DESC LIMIT ?",
        (student_id, limit),
    ).fetchall()
    return [r[0] for r in rows]


def get_recent_activity(student_id: str, limit: int = 20) -> list[dict]:
    rows = _get_conn().execute(
        "SELECT * FROM study_activity WHERE student_id=? ORDER BY id DESC LIMIT ?",
        (student_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def count_activity_today(student_id: str, activity_type: str | None = None) -> int:
    from datetime import date
    day = date.today().isoformat()
    if activity_type:
        row = _get_conn().execute(
            "SELECT count(*) FROM study_activity WHERE student_id=? AND occurred_on=? AND activity_type=?",
            (student_id, day, activity_type),
        ).fetchone()
    else:
        row = _get_conn().execute(
            "SELECT count(*) FROM study_activity WHERE student_id=? AND occurred_on=?",
            (student_id, day),
        ).fetchone()
    return int(row[0]) if row else 0


# ------------------------------------------------------------------ #
# Backlog (skipped but remembered)
# ------------------------------------------------------------------ #

def create_backlog_item(student_id: str, *, activity_type: str, title: str,
                        subject_id: str | None = None, concept_id: str | None = None,
                        reason: str | None = None, priority: float = 1.0,
                        plan_id: str | None = None, step_id: str | None = None) -> int:
    conn = _get_conn()
    with _lock:
        cur = conn.execute(
            """INSERT INTO backlog_items
               (student_id,subject_id,concept_id,activity_type,title,reason,priority,status,created_at,plan_id,step_id)
               VALUES(?,?,?,?,?,?,?,'open',?,?,?)""",
            (student_id, subject_id, concept_id, activity_type, title, reason,
             float(priority), _now(), plan_id, step_id),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_backlog(student_id: str, *, include_done: bool = False) -> list[dict]:
    base = "SELECT * FROM backlog_items WHERE student_id=?"
    params: list = [student_id]
    if not include_done:
        base += " AND status='open'"
    base += " ORDER BY priority DESC, id DESC"
    return [dict(r) for r in _get_conn().execute(base, params).fetchall()]


def get_backlog_item(item_id: int) -> Optional[dict]:
    row = _get_conn().execute("SELECT * FROM backlog_items WHERE id=?", (item_id,)).fetchone()
    return dict(row) if row else None


def resolve_backlog_item(item_id: int) -> Optional[dict]:
    conn = _get_conn()
    with _lock:
        conn.execute(
            "UPDATE backlog_items SET status='done', resolved_at=? WHERE id=? AND status='open'",
            (_now(), item_id),
        )
        conn.commit()
    return get_backlog_item(item_id)


def count_backlog(student_id: str) -> int:
    row = _get_conn().execute(
        "SELECT count(*) FROM backlog_items WHERE student_id=? AND status='open'",
        (student_id,),
    ).fetchone()
    return int(row[0]) if row else 0


# ------------------------------------------------------------------ #
# Teach Me plans
# ------------------------------------------------------------------ #

def create_teach_plan(plan_id: str, student_id: str, subject_ids: list[str],
                      concept_scope: list[str], steps: list[dict]) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT INTO teach_plans(id,student_id,subject_ids,concept_scope,created_at,updated_at)
               VALUES(?,?,?,?,?,?)""",
            (plan_id, student_id, json.dumps(subject_ids), json.dumps(concept_scope), _now(), _now()),
        )
        for pos, s in enumerate(steps):
            conn.execute(
                """INSERT INTO teach_plan_steps
                   (plan_id,position,step_type,concept_id,subject_id,title,status,estimated_minutes)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (plan_id, pos, s["step_type"], s["concept_id"], s.get("subject_id"),
                 s.get("title"), "pending", int(s.get("estimated_minutes", 8))),
            )
        conn.commit()


def get_teach_plan(plan_id: str, student_id: str | None = None) -> Optional[dict]:
    if student_id:
        row = _get_conn().execute(
            "SELECT * FROM teach_plans WHERE id=? AND student_id=?", (plan_id, student_id)
        ).fetchone()
    else:
        row = _get_conn().execute("SELECT * FROM teach_plans WHERE id=?", (plan_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["subject_ids"] = json.loads(d.get("subject_ids") or "[]")
    d["concept_scope"] = json.loads(d.get("concept_scope") or "[]")
    steps = [dict(r) for r in _get_conn().execute(
        "SELECT * FROM teach_plan_steps WHERE plan_id=? ORDER BY position", (plan_id,)
    ).fetchall()]
    d["steps"] = steps
    return d


def update_teach_step(step_id: int, status: str) -> Optional[dict]:
    conn = _get_conn()
    with _lock:
        conn.execute(
            "UPDATE teach_plan_steps SET status=?, completed_at=? WHERE id=?",
            (status, _now() if status in ("completed", "skipped") else None, step_id),
        )
        conn.execute(
            "UPDATE teach_plans SET updated_at=? WHERE id=(SELECT plan_id FROM teach_plan_steps WHERE id=?)",
            (_now(), step_id),
        )
        conn.commit()
    row = _get_conn().execute("SELECT * FROM teach_plan_steps WHERE id=?", (step_id,)).fetchone()
    return dict(row) if row else None


# ------------------------------------------------------------------ #
# Teach It Back sessions
# ------------------------------------------------------------------ #

def create_teachback_session(session_id: str, student_id: str, concept_id: str,
                             subject_id: str | None, explanation: str,
                             strengths: list[str], gaps: list[str],
                             rubric_coverage: float, follow_up: str,
                             follow_up_keywords: list[str]) -> None:
    conn = _get_conn()
    with _lock:
        conn.execute(
            """INSERT INTO teachback_sessions
               (id,student_id,concept_id,subject_id,explanation,strengths,gaps,rubric_coverage,
                follow_up,follow_up_keywords,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (session_id, student_id, concept_id, subject_id, explanation,
             json.dumps(strengths), json.dumps(gaps), float(rubric_coverage),
             follow_up, json.dumps(follow_up_keywords), _now()),
        )
        conn.commit()


def get_teachback_session(session_id: str) -> Optional[dict]:
    row = _get_conn().execute("SELECT * FROM teachback_sessions WHERE id=?", (session_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["strengths"] = json.loads(d.get("strengths") or "[]")
    d["gaps"] = json.loads(d.get("gaps") or "[]")
    d["follow_up_keywords"] = json.loads(d.get("follow_up_keywords") or "[]")
    return d


def update_teachback_followup(session_id: str, correct: bool, feedback: str,
                              strengths: list[str], gaps: list[str],
                              rubric_coverage: float) -> Optional[dict]:
    conn = _get_conn()
    with _lock:
        conn.execute(
            """UPDATE teachback_sessions
               SET follow_up_answered=1, follow_up_correct=?, follow_up_feedback=?,
                   strengths=?, gaps=?, rubric_coverage=?
               WHERE id=?""",
            (1 if correct else 0, feedback, json.dumps(strengths), json.dumps(gaps),
             float(rubric_coverage), session_id),
        )
        conn.commit()
    return get_teachback_session(session_id)


if __name__ == "__main__":
    import os
    import tempfile
    logging.basicConfig(level=logging.INFO)

    # Use a temp DB for the smoke test
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["DATA_DIR"] = tmp
        # Re-import with new DATA_DIR
        from importlib import reload
        import app.config as _cfg
        reload(_cfg)
        import app.db as _db
        reload(_db)
        _db.init_db()

        # Create student
        s = _db.create_student("s_test01", "Alice", None, 60, {"thermodynamics": "some"})
        print("Student:", s)

        got = _db.get_student("s_test01")
        print("Get student:", got)

        # Mastery
        _db.upsert_mastery("s_test01", "entropy", 0.55, 3, 2, 1, _now())
        m = _db.get_mastery("s_test01")
        print("Mastery:", m)

        # Event
        _db.log_event("s_test01", "chat", {"question": "What is entropy?"})

        print("\nPASS")
