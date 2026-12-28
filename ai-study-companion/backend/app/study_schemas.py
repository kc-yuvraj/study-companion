"""Schemas for the student-facing study flow: planner, Teach Me, Teach It Back, backlog."""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas import Citation


class PlanItem(BaseModel):
    activity: Literal["learn", "quiz", "teach_back", "review"]
    concept_id: str
    concept_name: str
    subject_id: str = ""
    subject_name: str = ""
    color: str = "#315c4c"
    minutes: int
    reason: str = ""
    citation: Optional[Citation] = None


class PlanDay(BaseModel):
    date: date
    weekday: str
    is_today: bool
    total_minutes: int
    items: list[PlanItem] = []


class PlanSubjectSummary(BaseModel):
    subject_id: str
    name: str
    color: str
    exam_date: Optional[str] = None
    days_to_exam: Optional[int] = None
    mastery: float
    n_concepts: int
    n_mastered: int


class StudyPlanOut(BaseModel):
    student_id: str
    generated_for: date
    horizon_days: int
    subjects: list[PlanSubjectSummary] = []
    days: list[PlanDay] = []
    notes: list[str] = []


class BacklogItemOut(BaseModel):
    id: int
    student_id: str
    subject_id: Optional[str] = None
    subject_name: str = ""
    color: str = "#315c4c"
    concept_id: Optional[str] = None
    concept_name: str = ""
    activity_type: str
    title: str
    reason: Optional[str] = None
    priority: float = 1.0
    status: str = "open"
    created_at: Optional[str] = None


class BacklogCreate(BaseModel):
    student_id: str
    subject_id: Optional[str] = None
    concept_id: Optional[str] = None
    activity_type: str
    title: str
    reason: Optional[str] = None
    priority: float = 1.0


class ActivityCreate(BaseModel):
    student_id: str
    activity_type: str
    subject_id: Optional[str] = None
    concept_id: Optional[str] = None
    minutes: float = 5
    ref_id: Optional[str] = None


class SubjectSettingIn(BaseModel):
    subject_id: Optional[str] = None
    name: Optional[str] = None            # display name; used to create or match a subject
    exam_date: Optional[date] = None
    priority: float = 1.0
    daily_minutes: int = 45


class SubjectStatusIn(BaseModel):
    status: Optional[Literal["active", "completed"]] = None
    name: Optional[str] = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def _clean_display_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Subject name cannot be empty.")
        return cleaned


class StudentUpdateIn(BaseModel):
    name: Optional[str] = None
    exam_date: Optional[date] = None
    daily_minutes: Optional[int] = None
    self_levels: Optional[dict[str, str]] = None


class TeachMePlanCreate(BaseModel):
    student_id: str
    subject_ids: list[str] = []
    concept_ids: list[str] = []
    include_prerequisites: bool = True


class TeachMeStepOut(BaseModel):
    id: int
    position: int
    step_type: Literal["lesson", "quiz", "teach_back", "review"]
    concept_id: str
    concept_name: str
    subject_id: str
    subject_name: str
    color: str
    title: str
    status: Literal["pending", "completed", "skipped"]
    estimated_minutes: int
    is_prerequisite_booster: bool = False


class TeachMePlanOut(BaseModel):
    plan_id: str
    student_id: str
    subject_ids: list[str] = []
    steps: list[TeachMeStepOut] = []
    completed: int = 0
    skipped: int = 0
    total: int = 0
    current_step: Optional[TeachMeStepOut] = None
    remaining_concept_ids: list[str] = []
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class TeachBackRequest(BaseModel):
    student_id: str
    concept_id: str
    explanation: str = Field(min_length=1)
    input_mode: str = "text"


class TeachBackOut(BaseModel):
    session_id: str
    concept_id: str
    concept_name: str
    subject_id: Optional[str] = None
    strengths: list[str] = []
    gaps: list[str] = []
    rubric_coverage: float = 0.0
    follow_up: str
    mastery_before: float = 0.3
    citations: list[Citation] = []
    source_excerpt: str = ""
    evaluation_mode: str = "offline"


class TeachBackFollowUpRequest(BaseModel):
    answer: str = Field(min_length=1)


class TeachBackFollowUpOut(BaseModel):
    session_id: str
    follow_up_correct: bool
    feedback: str
    strengths: list[str] = []
    gaps: list[str] = []
    rubric_coverage: float = 0.0
    mastery_before: float = 0.0
    mastery_after: float = 0.0
    cleared_backlog: int = 0


class VisionChatOut(BaseModel):
    answer: str
    image_url: str
    mode: str = "vision_llm"


class VisionStepOut(BaseModel):
    index: int
    text: str
    status: Literal["correct", "incorrect", "unclear"]
    feedback: str = ""


class VisionStepsOut(BaseModel):
    transcription: str
    steps: list[VisionStepOut] = []
    final_value: str = ""
    unit: str = ""
    verdict: Literal["correct", "partially_correct", "incorrect", "unclear"]
    overall_feedback: str
    mode: str = "vision_llm"
