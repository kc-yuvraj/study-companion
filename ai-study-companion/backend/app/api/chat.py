"""
app/api/chat.py
POST /chat endpoint — answered with citations, refusal, and optional check question.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from app.schemas import ChatRequest, ChatResponse
from app.retrieval.answer import answer_question

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(req: ChatRequest) -> ChatResponse:
    """Answer a student question using hybrid retrieval + LLM with citations."""
    if not req.student_id or not req.question.strip():
        raise HTTPException(status_code=422, detail="student_id and question are required.")
    try:
        return answer_question(req)
    except Exception as exc:
        logger.exception("Chat error for student %s", req.student_id)
        raise HTTPException(status_code=500, detail="Internal error during answer generation.") from exc
