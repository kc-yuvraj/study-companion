"""Image input (PNG/JPG/JPEG) and stepwise numerical-solution review via a vision-language model."""
from __future__ import annotations

import logging
import secrets
from pathlib import Path
from typing import Literal, Optional

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app import db
from app.config import settings
from app.llm import LLMUnavailableError
from app.llm import vision as call_vision
from app.llm import vision_json
from app.study_schemas import VisionChatOut, VisionStepOut, VisionStepsOut

router = APIRouter()
logger = logging.getLogger(__name__)
ALLOWED_EXT = {".png", ".jpg", ".jpeg"}
MAX_BYTES = 8 * 1024 * 1024


async def _save_image(file: UploadFile) -> Path:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(status_code=400, detail="Only PNG, JPG, and JPEG images are supported.")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty image upload.")
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Image is too large. Maximum size is 8 MB.")
    folder = settings.MEDIA_DIR / "vision"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{secrets.token_hex(8)}{ext}"
    dest.write_bytes(data)
    return dest


def _vision_required() -> None:
    if not settings.vision_ready:
        raise HTTPException(
            status_code=503,
            detail="Image analysis needs a vision model. Add VISION_API_KEY and VISION_MODEL to backend/.env.",
        )


@router.post("/vision/chat", response_model=VisionChatOut)
async def vision_chat(
    file: UploadFile = File(...),
    student_id: str = Form(...),
    question: str = Form(default="Explain what this image shows and how it relates to the topic."),
    subject_id: Optional[str] = Form(default=None),
) -> VisionChatOut:
    if db.get_student(student_id) is None:
        raise HTTPException(status_code=404, detail="Student not found.")
    _vision_required()
    path = await _save_image(file)
    prompt = (
        "You are a patient course tutor. The student uploaded an image of notes, a diagram, "
        "or a problem. Read any visible text/diagrams and answer the student's request. "
        "If the image is unclear, say so instead of guessing.\n\n"
        f"Student request: {question.strip() or 'Explain this image.'}\n"
        "Keep the answer under 180 words and use clear structure."
    )
    try:
        answer = call_vision(prompt, str(path))
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Vision chat failed")
        raise HTTPException(status_code=502, detail="The vision model could not process this image. Try again.") from exc
    return VisionChatOut(answer=answer.strip(), image_url=f"/media/vision/{path.name}")


class _StepLLM(BaseModel):
    index: int
    text: str = ""
    status: Literal["correct", "incorrect", "unclear"] = "unclear"
    feedback: str = ""


class _StepsLLM(BaseModel):
    transcription: str = ""
    steps: list[_StepLLM] = Field(default_factory=list)
    final_value: str = ""
    unit: str = ""
    verdict: Literal["correct", "partially_correct", "incorrect", "unclear"] = "unclear"
    overall_feedback: str = ""


@router.post("/quiz/{quiz_id}/questions/{question_id}/steps", response_model=VisionStepsOut)
async def review_numerical_steps(
    quiz_id: str,
    question_id: str,
    file: UploadFile = File(...),
    student_id: Optional[str] = Form(default=None),
) -> VisionStepsOut:
    """Analyze a photo of handwritten/typed numerical working against the question key."""
    quiz = db.get_quiz(quiz_id)
    if not quiz:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    if question_id not in quiz["question_ids"]:
        raise HTTPException(status_code=400, detail="Question does not belong to this quiz.")
    q = db.get_question(question_id)
    if not q:
        raise HTTPException(status_code=404, detail="Question not found.")
    if q.type != "numerical":
        raise HTTPException(status_code=400, detail="Stepwise image review is only for numerical questions.")
    _vision_required()
    path = await _save_image(file)

    prompt = (
        "You are checking a student's handwritten or photographed numerical solution. "
        "Do not solve from the image alone: compare every visible step with the answer key and method below. "
        "First transcribe the working faithfully, even if it is messy. Then list the steps in order and mark each "
        "step correct/incorrect/unclear with one short feedback sentence. If the image is unreadable or empty, "
        "set verdict='unclear' and explain what is needed. Return one overall feedback sentence.\n\n"
        f"Question: {q.question}\n"
        f"Answer key: {q.answer}\n"
        f"Expected unit: {q.unit or 'none'}\n"
        f"Tolerance (relative): {q.tolerance}\n"
        f"Explanation: {q.explanation}\n"
        f"Rubric: {q.rubric or []}\n\n"
        'Return JSON: {"transcription": "...", "steps": [{"index": 1, "text": "...", '
        '"status": "correct|incorrect|unclear", "feedback": "..."}], "final_value": "...", '
        '"unit": "...", "verdict": "correct|partially_correct|incorrect|unclear", "overall_feedback": "..."}'
    )
    try:
        raw = vision_json(prompt, _StepsLLM, str(path))
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Vision step review failed")
        raise HTTPException(status_code=502, detail="The vision model could not read this solution. Try a clearer photo.") from exc

    steps = [
        VisionStepOut(
            index=int(s.index), text=s.text.strip(),
            status=s.status, feedback=s.feedback.strip(),
        )
        for s in raw.steps
    ]
    return VisionStepsOut(
        transcription=raw.transcription.strip(),
        steps=steps,
        final_value=raw.final_value.strip(),
        unit=raw.unit.strip(),
        verdict=raw.verdict,
        overall_feedback=raw.overall_feedback.strip(),
    )


@router.post("/voice/transcribe")
async def transcribe_voice(
    file: UploadFile = File(...),
    language_code: str = Form(default="en-IN"),
) -> dict:
    """Optional server-side STT via Sarvam. The UI uses browser Web Speech first."""
    if not settings.sarvam_ready:
        raise HTTPException(
            status_code=503,
            detail="Sarvam voice is not configured. The browser microphone button is the free fallback.",
        )
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=400, detail="Empty audio upload.")
    if len(audio) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio is too large. Keep voice clips under 12 MB.")
    headers = {"api-subscription-key": settings.SARVAM_API_KEY}
    files = {"file": (file.filename or "speech.wav", audio, file.content_type or "audio/wav")}
    data = {"model": settings.SARVAM_STT_MODEL, "language_code": language_code}
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post("https://api.sarvam.ai/speech-to-text",
                                     headers=headers, files=files, data=data)
        if resp.status_code >= 400:
            logger.warning("Sarvam STT error status=%s", resp.status_code)
            raise HTTPException(status_code=502, detail="The Sarvam speech service could not transcribe this clip.")
        payload = resp.json()
        transcript = (payload.get("transcript") or payload.get("text") or "").strip()
        return {"transcript": transcript, "language_code": payload.get("language_code", language_code)}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Sarvam STT request failed: %s", exc)
        raise HTTPException(status_code=502, detail="The Sarvam speech service is unavailable right now.") from exc
