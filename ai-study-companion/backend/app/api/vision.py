"""Image input (PNG/JPG/JPEG) and stepwise numerical-solution review via a vision-language model."""
from __future__ import annotations

import logging
import re
import secrets
from pathlib import Path
from typing import Literal, Optional

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import db
from app.config import settings
from app.llm import LLMUnavailableError, llm_available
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
    if not settings.vision_ready and not llm_available("vision"):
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
        answer = await run_in_threadpool(call_vision, prompt, str(path))
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Vision chat failed")
        raise HTTPException(
            status_code=502,
            detail="The vision model could not analyze this image right now. Retry in a moment, or upload a clearer PNG/JPG.",
        ) from exc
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
        raw = await run_in_threadpool(vision_json, prompt, _StepsLLM, str(path))
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Vision step review failed")
        raise HTTPException(
            status_code=502,
            detail="The vision model could not read this solution right now. Retry with a well-lit, in-focus photo of the full working.",
        ) from exc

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


# ------------------------------------------------------------------ #
# Teacher voice output — Edge TTS neural voices (free, no API key).
# The browser speechSynthesis fallback lives in frontend/src/utils/speech.ts.
# ------------------------------------------------------------------ #

SPEAK_VOICES: dict[str, str] = {
    "en-IN-NeerjaExpressiveNeural": "India English · Female (Neerja, expressive)",
    "en-IN-NeerjaNeural": "India English · Female (Neerja)",
    "en-IN-PrabhatNeural": "India English · Male (Prabhat)",
    "en-IN-MadhurNeural": "India English · Male (Madhur)",
    "en-US-AriaNeural": "US English · Female (Aria)",
    "en-US-JennyNeural": "US English · Female (Jenny)",
    "en-US-GuyNeural": "US English · Male (Guy)",
    "en-US-ChristopherNeural": "US English · Male (Christopher)",
}
DEFAULT_SPEAK_VOICE = "en-IN-NeerjaExpressiveNeural"
MAX_SPEAK_CHARS = 4000
SPEAK_CHUNK_CHARS = 1100

_LATEX_SPEECH_WORDS: list[tuple[str, str]] = [
    (r"\leftrightarrow", "corresponds to"),
    (r"\longrightarrow", "to"),
    (r"\rightarrow", "to"),
    (r"\Rightarrow", "to"),
    (r"\Longrightarrow", "to"),
    (r"\implies", "to"),
    (r"\mapsto", "maps to"),
    (r"\to", "to"),
    (r"\leftarrow", "to"),
    (r"\propto", "proportional to"),
    (r"\approx", "approximately"),
    (r"\neq", "not equal to"),
    (r"\ne", "not equal to"),
    (r"\leq", "less than or equal to"),
    (r"\le", "less than or equal to"),
    (r"\geq", "greater than or equal to"),
    (r"\ge", "greater than or equal to"),
    (r"\ll", "much less than"),
    (r"\gg", "much greater than"),
    (r"\times", "times"),
    (r"\cdot", "times"),
    (r"\div", "divided by"),
    (r"\pm", "plus or minus"),
    (r"\mp", "minus or plus"),
    (r"\infty", "infinity"),
    (r"\partial", "partial"),
    (r"\nabla", "del"),
    (r"\sum", "sum of"),
    (r"\prod", "product of"),
    (r"\int", "integral of"),
    (r"\circ", "degrees"),
    (r"\degree", "degrees"),
    (r"\dots", "and so on"),
    (r"\ldots", "and so on"),
    (r"\cdots", "and so on"),
    (r"\ln", "natural log"),
    (r"\log", "log"),
    (r"\sin", "sine"),
    (r"\cos", "cosine"),
    (r"\tan", "tangent"),
    (r"\exp", "exponential"),
    (r"\lim", "limit"),
    (r"\max", "maximum"),
    (r"\min", "minimum"),
    (r"\Delta", "delta"),
    (r"\delta", "delta"),
    (r"\alpha", "alpha"),
    (r"\beta", "beta"),
    (r"\gamma", "gamma"),
    (r"\Gamma", "gamma"),
    (r"\epsilon", "epsilon"),
    (r"\varepsilon", "epsilon"),
    (r"\zeta", "zeta"),
    (r"\eta", "eta"),
    (r"\theta", "theta"),
    (r"\Theta", "theta"),
    (r"\kappa", "kappa"),
    (r"\lambda", "lambda"),
    (r"\Lambda", "lambda"),
    (r"\mu", "mu"),
    (r"\nu", "nu"),
    (r"\xi", "xi"),
    (r"\pi", "pi"),
    (r"\Pi", "pi"),
    (r"\rho", "rho"),
    (r"\sigma", "sigma"),
    (r"\Sigma", "sigma"),
    (r"\tau", "tau"),
    (r"\phi", "phi"),
    (r"\varphi", "phi"),
    (r"\chi", "chi"),
    (r"\psi", "psi"),
    (r"\omega", "omega"),
    (r"\Omega", "omega"),
]
_LATEX_SPEECH_WORDS.sort(key=lambda item: len(item[0]), reverse=True)

_UNICODE_SPEECH: dict[int, str] = {
    ord("Δ"): " delta ", ord("∆"): " delta ", ord("Ω"): " omega ", ord("η"): " eta ",
    ord("α"): " alpha ", ord("β"): " beta ", ord("γ"): " gamma ", ord("θ"): " theta ",
    ord("λ"): " lambda ", ord("ρ"): " rho ", ord("σ"): " sigma ", ord("τ"): " tau ",
    ord("φ"): " phi ", ord("ω"): " omega ", ord("ν"): " nu ", ord("κ"): " kappa ",
    ord("π"): " pi ", ord("μ"): " mu ", ord("µ"): " mu ",
    ord("≈"): " approximately ", ord("→"): " to ", ord("⇒"): " to ", ord("⟹"): " to ",
    ord("←"): " from ", ord("↔"): " corresponds to ", ord("≤"): " less than or equal to ",
    ord("≥"): " greater than or equal to ", ord("≠"): " not equal to ",
    ord("×"): " times ", ord("·"): " times ", ord("⋅"): " times ", ord("∙"): " times ",
    ord("÷"): " divided by ", ord("±"): " plus or minus ", ord("∞"): " infinity ",
    ord("∑"): " sum of ", ord("∫"): " integral of ", ord("√"): " square root of ",
    ord("∂"): " partial ", ord("∇"): " del ", ord("∝"): " proportional to ",
    ord("°"): " degrees ", ord("²"): " squared ", ord("³"): " cubed ",
    ord("−"): " minus ", ord("•"): " ", ord("–"): " - ", ord("—"): " - ",
}


def _replace_latex_for_speech(text: str) -> str:
    """Convert common LaTeX into words a teacher would actually say."""
    for _ in range(3):
        updated = re.sub(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r" \1 over \2 ", text)
        updated = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r" square root of \1 ", updated)
        updated = re.sub(r"\\[dt]?frac\s*(\d)\s*(\d)", r" \1 over \2 ", updated)
        if updated == text:
            break
        text = updated
    # Keep the contents of text/math style wrappers (e.g. \text{total}).
    for _ in range(2):
        updated = re.sub(
            r"\\(?:text|textrm|textbf|mathrm|mathbf|mathit|mathsf|operatorname|boldsymbol)\s*\{([^{}]*)\}",
            r" \1 ",
            text,
        )
        if updated == text:
            break
        text = updated
    text = re.sub(r"\^\s*\{?\s*\\circ\s*\}?", " degrees ", text)
    text = text.replace("\\\\", " \n ")
    text = re.sub(r"\\(?:left|right|big|Big|bigg|Bigg)\b", " ", text)
    text = re.sub(r"\\(?:quad|qquad|,|;|:|!| )", " ", text)
    text = text.replace("\\%", " percent ").replace("\\&", " and ")
    for command, phrase in _LATEX_SPEECH_WORDS:
        text = re.sub(re.escape(command) + r"(?![A-Za-z])", f" {phrase} ", text)
    # Drop any remaining unknown command names and stray backslashes.
    text = re.sub(r"\\[A-Za-z]+\*?", " ", text)
    text = text.replace("\\", " ")
    # Exponents and subscripts. Keep a trailing space so neighboring words stay separated.
    text = re.sub(r"\^\s*\{?\s*2\s*\}?\s*", " squared ", text)
    text = re.sub(r"\^\s*\{?\s*3\s*\}?\s*", " cubed ", text)
    text = re.sub(r"\^\s*\{?\s*([^{}\s]+)\s*\}?\s*", r" to the power of \1 ", text)
    text = re.sub(r"_\s*\{?\s*([^{}\s]+)\s*\}?\s*", r" sub \1 ", text)
    # Drop math delimiters and grouping braces.
    text = re.sub(r"\$+", " ", text)
    text = re.sub(r"[{}]", " ", text)
    return text


def normalize_speech_text(text: str) -> str:
    """Turn Markdown/LaTeX-rich tutor content into natural plain text for TTS."""
    value = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("\t", " ")
    # Drop fenced code blocks; keep inline code content without the backticks.
    value = re.sub(r"```.*?```", " ", value, flags=re.DOTALL)
    value = _replace_latex_for_speech(value)
    value = value.translate(str.maketrans(_UNICODE_SPEECH))
    # Links, images, citation markers, and bare URLs.
    value = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[\d+\]", " ", value)
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"www\.\S+", " ", value)
    # Markdown emphasis.
    value = re.sub(r"\*\*(.+?)\*\*", r"\1", value, flags=re.DOTALL)
    value = re.sub(r"__(.+?)__", r"\1", value, flags=re.DOTALL)
    value = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"\1", value)
    value = re.sub(r"(?<![\w_])_([^_\n]+)_(?![\w_])", r"\1", value)
    value = value.replace("**", " ").replace("`", " ")

    cleaned_lines: list[str] = []
    for raw_line in value.split("\n"):
        line = raw_line
        if re.fullmatch(r"\s*([-*_])(?:\s*\1){2,}\s*", line):
            continue
        if "|" in line:
            if re.fullmatch(r"\s*\|?[\s:|-]+\|[\s:|-]*", line):
                continue
            line = line.strip().strip("|").replace("|", ", ")
        line = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^\s*\[[ xX]\]\s*", "", line)
        line = re.sub(r"^\s*[-*+]\s+", "", line)
        line = re.sub(r"^\s*(\d+)[.)]\s+", r"Step \1: ", line)
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line:
            cleaned_lines.append(line)
    result = "\n".join(cleaned_lines)
    result = re.sub(r"\n{2,}", "\n", result)
    result = re.sub(r"[ \t]+", " ", result)
    result = re.sub(r"[ \t]+([,.;:!?])", r"\1", result)
    result = re.sub(r"([(\[])[ \t]+", r"\1", result)
    return result.strip()


def _clip_speech_text(text: str, limit: int = MAX_SPEAK_CHARS) -> str:
    if len(text) <= limit:
        return text
    clipped = text[:limit]
    cut = max(clipped.rfind(". "), clipped.rfind("! "), clipped.rfind("? "), clipped.rfind("\n"))
    if cut >= limit // 2:
        return clipped[: cut + 1].strip()
    cut = clipped.rfind(" ")
    return (clipped[:cut] if cut > 0 else clipped).strip()


def _chunk_speech_text(text: str, limit: int = SPEAK_CHUNK_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        window = remaining[:limit]
        cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "), window.rfind("\n"))
        if cut < limit // 3:
            cut = max(window.rfind(", "), window.rfind("; "), window.rfind(" "))
        if cut < limit // 3:
            cut = limit - 1
        piece = remaining[: cut + 1].strip()
        if piece:
            chunks.append(piece)
        remaining = remaining[cut + 1 :].lstrip()
    return chunks


_RATE_PERCENT_RE = re.compile(r"^\s*([+-]?\d{1,3}(?:\.\d+)?)\s*%\s*$")
_RATE_MULTIPLIER_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[xX×]?\s*$")


def _normalize_speak_rate(rate: Optional[str]) -> str:
    """Accept '+15%', '-10%', '1.15x' or '0.9' and return the Edge TTS percentage format."""
    raw = (rate or "").strip()
    pct: Optional[float] = None
    match = _RATE_PERCENT_RE.match(raw)
    if match:
        pct = float(match.group(1))
    else:
        match = _RATE_MULTIPLIER_RE.match(raw)
        if match:
            factor = float(match.group(1))
            if factor > 0:
                pct = (factor - 1.0) * 100.0
    if pct is None:
        return "+0%"
    pct = max(-50.0, min(100.0, pct))
    rounded = int(round(pct))
    return f"{'+' if rounded >= 0 else ''}{rounded}%"


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=60000)
    voice: str = Field(default=DEFAULT_SPEAK_VOICE, max_length=120)
    rate: str = Field(default="+0%", max_length=20)


@router.post("/voice/speak")
async def speak_voice(payload: SpeakRequest) -> Response:
    """Synthesize natural teacher speech with Edge TTS (free neural voices, no API key)."""
    speech_text = _clip_speech_text(normalize_speech_text(payload.text))
    if not speech_text:
        raise HTTPException(status_code=400, detail="There is no readable text to speak.")
    voice = payload.voice.strip() or DEFAULT_SPEAK_VOICE
    if voice not in SPEAK_VOICES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported voice '{voice}'. Choose one of: {', '.join(SPEAK_VOICES)}.",
        )
    rate = _normalize_speak_rate(payload.rate)
    try:
        import edge_tts
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Server neural speech is not installed (edge-tts). The browser voice will be used instead.",
        ) from exc
    audio_parts: list[bytes] = []
    try:
        for chunk in _chunk_speech_text(speech_text):
            communicate = edge_tts.Communicate(chunk, voice=voice, rate=rate)
            part = bytearray()
            async for item in communicate.stream():
                if item.get("type") == "audio" and item.get("data"):
                    part.extend(item["data"])
            if part:
                audio_parts.append(bytes(part))
    except Exception as exc:
        logger.warning("Edge TTS synthesis failed: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="The neural voice service could not be reached. The browser voice will be used instead.",
        ) from exc
    audio = b"".join(audio_parts)
    if not audio:
        raise HTTPException(
            status_code=502,
            detail="The neural voice service returned no audio. The browser voice will be used instead.",
        )
    return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
