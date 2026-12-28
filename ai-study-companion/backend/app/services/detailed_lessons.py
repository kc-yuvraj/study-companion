"""Detailed LLM-backed Teach Me lessons with a persistent per-concept disk cache."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.config import settings
from app.llm import chat_json, llm_available

logger = logging.getLogger(__name__)

_cache_lock = threading.Lock()


class _DetailedExample(BaseModel):
    prompt: str = ""
    steps: list[str] = Field(default_factory=list)
    answer: str = ""


class _DetailedLessonLLM(BaseModel):
    title: str = ""
    summary: str = ""
    core_intuition: str = ""
    steps: list[str] = Field(default_factory=list)
    examples: list[_DetailedExample] = Field(default_factory=list)
    common_mistakes: list[str] = Field(default_factory=list)
    edge_cases: list[str] = Field(default_factory=list)
    takeaway: str = ""


def _cache_path():
    return settings.data_path / "lesson_cache.json"


def _read_cache() -> dict[str, dict[str, Any]]:
    path = _cache_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        logger.warning("Could not read detailed lesson cache", exc_info=True)
        return {}


def _write_cache(cache: dict[str, dict[str, Any]]) -> None:
    path = _cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _cache_key(subject_id: str | None, concept_id: str) -> str:
    return f"{subject_id or 'general'}::{concept_id}"


def _source_text(index, concept_id: str, max_chunks: int = 5, max_chars: int = 1800) -> str:
    chunks = [c for c in getattr(index, "chunks", []) if concept_id in c.concept_ids]
    chunks.sort(key=lambda c: (c.source, str(c.location)))
    if not chunks:
        return ""
    parts: list[str] = []
    for i, chunk in enumerate(chunks[:max_chunks], start=1):
        location = ", ".join(f"{k}: {v}" for k, v in (chunk.location or {}).items())
        header = f"[Source {i}: {chunk.source_title} ({location})]"
        parts.append(f"{header}\n{chunk.text[:max_chars]}")
    return "\n\n".join(parts)


_LIST_MARKER_RE = re.compile(r"^\s*(?:(?:\d+|[A-Za-z])[.)]|[-*•–—])\s+")


def _clean_lines(values: list[str], limit: int = 8) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        text = str(raw or "").strip()
        # LLMs often pre-number steps or pre-bullet lists; strip those markers once
        # so the UI (ordered lists / numbered body text) does not render "1. 1. ...".
        while text:
            stripped = _LIST_MARKER_RE.sub("", text, count=1).strip()
            if stripped == text:
                break
            text = stripped
        if text:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def _build_lesson_payload(concept_name: str, base_lesson: dict[str, Any], res: _DetailedLessonLLM) -> dict[str, Any]:
    core = (res.core_intuition or "").strip()
    summary = (res.summary or "").strip() or core.split("\n")[0][:420]
    steps = _clean_lines(res.steps, limit=10)
    steps_body = "\n".join(f"{i}. {step}" for i, step in enumerate(steps, start=1))
    mistakes = _clean_lines(res.common_mistakes)
    edge_cases = _clean_lines(res.edge_cases)

    sections: list[dict[str, str]] = []
    if core:
        sections.append({"heading": "Core intuition", "body": core})
    if steps_body:
        sections.append({"heading": "Step-by-step explanation", "body": steps_body})
    mistake_parts: list[str] = []
    if mistakes:
        mistake_parts.append("Common mistakes:\n" + "\n".join(f"- {item}" for item in mistakes))
    if edge_cases:
        mistake_parts.append("Edge cases:\n" + "\n".join(f"- {item}" for item in edge_cases))
    if mistake_parts:
        sections.append({"heading": "Common mistakes & edge cases", "body": "\n\n".join(mistake_parts)})

    examples: list[dict[str, Any]] = []
    for ex in (res.examples or [])[:2]:
        prompt = (ex.prompt or "").strip()
        ex_steps = _clean_lines(ex.steps, limit=10)
        answer = (ex.answer or "").strip()
        if prompt or ex_steps or answer:
            examples.append({
                "prompt": prompt or f"Work through an example of {concept_name}.",
                "steps": ex_steps,
                "answer": answer,
            })
    if not examples and base_lesson.get("example"):
        examples.append(base_lesson["example"])

    takeaway = (res.takeaway or "").strip() or summary
    return {
        **base_lesson,
        "title": (res.title or "").strip() or base_lesson.get("title") or concept_name,
        "summary": summary,
        "sections": sections,
        "example": examples[0] if examples else base_lesson.get("example"),
        "examples": examples,
        "takeaway": takeaway,
        "common_mistake": mistakes[0] if mistakes else base_lesson.get("common_mistake"),
        "detailed": True,
    }


def generate_detailed_lesson(
    concept_id: str,
    concept_name: str,
    subject_id: str | None,
    index,
    base_lesson: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Return a cached or newly generated detailed lesson; None lets caller use the static fallback."""
    key = _cache_key(subject_id, concept_id)
    with _cache_lock:
        cache = _read_cache()
        cached = cache.get(key)
        if isinstance(cached, dict) and isinstance(cached.get("lesson"), dict):
            return cached["lesson"]

    if not llm_available("gen"):
        return None

    source_text = _source_text(index, concept_id)
    base = dict(base_lesson or {})
    subject_label = subject_id.replace("_", " ") if subject_id else "the course"
    prompt = (
        f"Subject: {subject_label}\n"
        f"Concept: {concept_name}\n\n"
        f"Source material:\n{source_text[:9000] or '(No source excerpts available; rely on standard textbook understanding.)'}\n\n"
        "Write a detailed, student-friendly Teach Me lesson that walks through this concept like a real teacher. "
        "Ground every factual claim in the source material when it is present. Use LaTeX delimiters ($...$) for math.\n"
        "The lesson must include all five parts:\n"
        "1. Core intuition: a plain-language analogy and why this concept matters.\n"
        "2. Step-by-step explanation: an ordered derivation, explanation, or mechanism (5-8 steps) with no skipped logic.\n"
        "3. Worked examples: 1-2 examples with intermediate steps shown and a clear final answer.\n"
        "4. Common mistakes and edge cases: specific errors students make and boundary conditions to watch.\n"
        "5. Brief summary: a concise takeaway box.\n"
        'Return JSON: {"title":"...","summary":"2-3 sentence overview",'
        '"core_intuition":"...","steps":["step 1",...],'
        '"examples":[{"prompt":"...","steps":["..."],"answer":"..."}],'
        '"common_mistakes":["..."],"edge_cases":["..."],"takeaway":"..."}'
    )
    try:
        res: _DetailedLessonLLM = chat_json(
            prompt,
            _DetailedLessonLLM,
            role="gen",
            system=(
                "You are an expert tutor writing a thorough but clear lesson for a university student. "
                "Be accurate, concrete, and pedagogical. Never invent facts that contradict the source."
            ),
            temperature=0.3,
        )
        if not (res.core_intuition.strip() or res.steps or res.summary.strip() or res.examples):
            logger.warning("Detailed lesson generator returned an empty lesson for %s", concept_id)
            return None
        lesson = _build_lesson_payload(concept_name, base, res)
    except Exception as exc:
        logger.warning("Detailed lesson generation failed for %s: %s", concept_id, exc)
        return None

    with _cache_lock:
        cache = _read_cache()
        cache[key] = {
            "lesson": lesson,
            "concept_id": concept_id,
            "subject_id": subject_id,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            _write_cache(cache)
        except Exception:
            logger.warning("Could not persist detailed lesson cache", exc_info=True)
    return lesson
