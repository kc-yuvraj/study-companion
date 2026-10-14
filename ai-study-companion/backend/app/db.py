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
        """)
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
                       (id,cluster_id,topic,concept_ids,type,difficulty,body)
                       VALUES(?,?,?,?,?,?,?)""",
                    (q.id, q.cluster_id, q.topic,
                     json.dumps(q.concept_ids), q.type, q.difficulty,
                     q.model_dump_json()),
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
) -> list[QuestionFull]:
    """Query the question bank with filters."""
    rows = _get_conn().execute("SELECT body FROM questions").fetchall()
    questions: list[QuestionFull] = []
    for r in rows:
        try:
            q = QuestionFull.model_validate_json(r[0])
        except Exception:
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
