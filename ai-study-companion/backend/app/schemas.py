"""
app/schemas.py
Core Pydantic v2 models — the API contract shared between backend and frontend.
Write this file first. The frontend teammate reads it.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.subjects import normalize_subject_id


# ---------- Knowledge base ----------

class Chunk(BaseModel):
    """A single text chunk with full origin metadata."""
    id: str                                   # 8-char hex (sha1-based, deterministic)
    subject_id: str = "general"               # subject/course this chunk belongs to
    text: str                                 # shown to the LLM and the user
    type: Literal["pdf", "slide", "video", "figure"]
    source: str                               # file name, e.g. "lec3.mp4"
    source_title: str                         # human title, e.g. "Lecture 3: Entropy"
    location: dict                            # {"page":42} | {"slide":7} | {"start":125,"end":170}
    image_path: Optional[str] = None          # relative path under data/media
    topic: Optional[str] = None               # topic id (slug)
    concept_ids: list[str] = []               # max 3
    lang: str = "en"

    @field_validator("subject_id", mode="before")
    @classmethod
    def _normalize_subject_id(cls, value):
        return normalize_subject_id(value)

    @field_validator("text", "source_title", mode="before")
    @classmethod
    def _clean_text(cls, value):
        if isinstance(value, str):
            from app.services.text_norm import clean_extracted_text
            return clean_extracted_text(value)
        return value


class Citation(BaseModel):
    """A source citation attached to an answer or feedback item."""
    n: int                                    # the [n] marker used in the answer text
    chunk_id: str
    source: str
    source_title: str
    type: str
    location: dict
    snippet: str                              # ≤ 220 chars from chunk.text
    open_url: str                             # e.g. "/files/lec3.mp4#t=125" or "/files/book.pdf#page=42"
    image_url: Optional[str] = None           # e.g. "/media/pages/lec2_p7.png"


class ConceptRef(BaseModel):
    """Lightweight concept reference for use in chat responses."""
    concept_id: str
    name: str
    topic: str
    subject_id: Optional[str] = None
    mastery: Optional[float] = None           # effective mastery 0..1 (if student known)


# ---------- Chat ----------

class Turn(BaseModel):
    """One turn in the conversation history."""
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    """Request body for POST /chat."""
    student_id: str
    question: str
    subject_id: Optional[str] = None          # None = search across all subjects
    history: list[Turn] = []
    topic_scope: Optional[str] = None         # restrict retrieval to a topic id
    allow_outside: bool = False               # if True and not covered, add a flagged outside answer

    @field_validator("subject_id", mode="before")
    @classmethod
    def _normalize_subject_id(cls, value):
        return normalize_subject_id(value)


class QuestionPublic(BaseModel):
    """Question shape exposed to the frontend — never contains the answer."""
    id: str
    subject_id: str = "general"
    type: Literal["mcq", "short", "numerical"]
    question: str
    options: Optional[list[dict]] = None      # [{"id":"A","text":"..."}] for mcq
    topic: str
    concept_ids: list[str]
    difficulty: int                           # 1 easy, 2 medium, 3 hard
    source_chunk_ids: list[str]
    unit: Optional[str] = None                # numerical only

    @field_validator("subject_id", mode="before")
    @classmethod
    def _normalize_subject_id(cls, value):
        return normalize_subject_id(value)


class ChatResponse(BaseModel):
    """Response body for POST /chat."""
    answer: str                               # contains [n] markers matching citations
    citations: list[Citation]
    covered: bool                             # False → material does not cover it
    outside_note: Optional[str] = None        # only if allow_outside and not covered; clearly flagged
    concepts: list[ConceptRef] = []
    check_question: Optional[QuestionPublic] = None   # follow-up check question
    check_quiz_id: Optional[str] = None               # quiz id needed to submit the check question
    debug: Optional[dict] = None              # {"top_score":..,"retrieved":[chunk ids]}


# ---------- Question bank (internal) ----------

class QuestionFull(QuestionPublic):
    """Full question including answer key — never sent to the frontend directly."""
    answer: str                               # mcq: option id; short: reference answer; numerical: number as string
    explanation: str
    option_misconceptions: dict[str, str] = {}   # {"B": "confuses X with Y"} for wrong options
    solution_code: Optional[str] = None       # numerical only; defines solve() -> float
    tolerance: float = 0.01                   # relative tolerance for numerical
    rubric: Optional[list[str]] = None        # short: key points the answer must contain
    verified: bool = False
    verify_notes: dict = {}
    cluster_id: str = ""                      # near-duplicate cluster for repetition control


# ---------- Students ----------

class StudentCreate(BaseModel):
    """Request body for POST /students."""
    name: str
    exam_date: Optional[date] = None
    daily_minutes: int = 60
    self_levels: dict[str, Literal["beginner", "some", "confident"]] = {}   # topic_id → level


class StudentOut(BaseModel):
    """Response for student creation/retrieval."""
    student_id: str
    name: str
    needs_diagnostic: bool


# ---------- Quiz ----------

class QuizScope(BaseModel):
    """Scope constraints for quiz creation."""
    topics: list[str] = []                    # empty = all
    concepts: list[str] = []
    chunk_sources: list[str] = []             # optional: limit to certain files


class QuizCreate(BaseModel):
    """Request body for POST /quiz."""
    student_id: str
    subject_id: Optional[str] = None          # scope quiz to one subject/course
    scope: QuizScope = Field(default_factory=QuizScope)
    n_questions: int = 10
    types: list[Literal["mcq", "short", "numerical"]] = ["mcq", "short", "numerical"]
    mode: Literal["practice", "exam", "diagnostic", "weakness"] = "practice"
    difficulty: Literal["adaptive", "easy", "medium", "hard"] = "adaptive"

    @field_validator("subject_id", mode="before")
    @classmethod
    def _normalize_subject_id(cls, value):
        return normalize_subject_id(value)


class QuizOut(BaseModel):
    """Response for POST /quiz — strips answers."""
    quiz_id: str
    mode: str
    questions: list[QuestionPublic]


# QuizOutQuestion is an alias for QuestionPublic used in ChatResponse.check_question
QuizOutQuestion = QuestionPublic


class AnswerIn(BaseModel):
    """One student answer in a quiz submission."""
    question_id: str
    answer: str
    time_taken_s: Optional[float] = None


class SubmitIn(BaseModel):
    """Request body for POST /quiz/{quiz_id}/submit."""
    answers: list[AnswerIn]


class FeedbackItem(BaseModel):
    """Per-question feedback returned after quiz submission."""
    question_id: str
    correct: bool
    score: float                              # 0..1 (partial credit for short answers)
    your_answer: str
    correct_answer: str
    explanation: str
    misconception: Optional[str] = None
    citations: list[Citation]                 # source of the answer, opens exact place


class MasteryChange(BaseModel):
    """Before/after mastery delta for one concept after a quiz."""
    concept_id: str
    name: str
    before: float
    after: float


class SubmitOut(BaseModel):
    """Response for POST /quiz/{quiz_id}/submit."""
    quiz_id: str
    score: float
    n_correct: int
    n_total: int
    feedback: list[FeedbackItem]
    mastery_changes: list[MasteryChange]


# ---------- Report / dashboard ----------

class WeakConcept(BaseModel):
    """One weak concept in a post-quiz report."""
    concept_id: str
    name: str
    topic: str
    mastery: float
    misconceptions: list[str]
    review_citations: list[Citation]          # best source places to re-read/re-watch
    weak_prerequisites: list[str]             # concept ids


class TopicScore(BaseModel):
    """Per-topic accuracy in a quiz."""
    topic: str
    name: str
    n_questions: int
    accuracy: float


class Report(BaseModel):
    """Full post-quiz report returned by GET /quiz/{quiz_id}/report."""
    quiz_id: str
    score: float
    by_topic: list[TopicScore]
    weak_concepts: list[WeakConcept]
    by_difficulty: dict[str, float]           # {"1":0.9,"2":0.6,"3":0.3}
    summary: str                              # 3–5 sentence LLM summary, grounded in the numbers
    next_steps: list[str]


class ConceptMastery(BaseModel):
    """Mastery for one concept (raw BKT + effective after forgetting decay)."""
    concept_id: str
    name: str
    mastery: float                            # raw BKT p(known)
    effective: float                          # after forgetting decay
    n_attempts: int
    last_seen: Optional[str] = None


class TopicMastery(BaseModel):
    """Aggregated mastery for one topic."""
    topic: str
    name: str
    mastery: float                            # mean of effective concept mastery
    concepts: list[ConceptMastery]


class MasteryOut(BaseModel):
    """Response for GET /learner/{id}/mastery."""
    student_id: str
    topics: list[TopicMastery]
    overall: float


class GraphNode(BaseModel):
    """One node in the concept dependency graph."""
    id: str
    name: str
    topic: str
    mastery: Optional[float] = None


class GraphOut(BaseModel):
    """Response for GET /graph."""
    subject_id: Optional[str] = None
    nodes: list[GraphNode]
    edges: list[tuple[str, str]]              # (prerequisite, concept)
    topics: list[dict]                        # [{"id":..,"name":..}]


class SchedulItem(BaseModel):
    """One item in a study schedule (typo intentional — frontend contract)."""
    date: date
    concept_id: str
    name: str
    activity: Literal["read", "watch", "quiz", "review"]
    minutes: int
    citation: Optional[Citation] = None


class ScheduleOut(BaseModel):
    """Response for GET /learner/{id}/schedule."""
    student_id: str
    days_left: Optional[int]
    items: list[SchedulItem]


class Flashcard(BaseModel):
    """One flashcard for weak-topic revision."""
    front: str
    back: str
    concept_id: str
    citation: Citation


# ---------- Ingestion jobs ----------

class JobOut(BaseModel):
    """Response for POST /ingest and GET /ingest/{job_id}."""
    job_id: str
    status: Literal["queued", "running", "done", "error"]
    progress: float = 0.0
    message: str = ""


# Rebuild models that reference forward declarations
ChatResponse.model_rebuild()
QuizOut.model_rebuild()
SubmitOut.model_rebuild()
Report.model_rebuild()
MasteryOut.model_rebuild()
ScheduleOut.model_rebuild()


if __name__ == "__main__":
    import json

    # Quick smoke test: instantiate key models
    chunk = Chunk(
        id="abc12345",
        text="Entropy never decreases in an isolated system.",
        type="pdf",
        source="book.pdf",
        source_title="Thermodynamics Chapter 3",
        location={"page": 42},
    )
    print("Chunk:", chunk.model_dump_json(indent=2))

    cite = Citation(
        n=1,
        chunk_id="abc12345",
        source="book.pdf",
        source_title="Thermodynamics Chapter 3",
        type="pdf",
        location={"page": 42},
        snippet="Entropy never decreases in an isolated system.",
        open_url="/files/book.pdf#page=42",
    )

    resp = ChatResponse(
        answer="Entropy never decreases [1].",
        citations=[cite],
        covered=True,
    )
    print("\nChatResponse:", resp.model_dump_json(indent=2))
    print("\nPASS")
