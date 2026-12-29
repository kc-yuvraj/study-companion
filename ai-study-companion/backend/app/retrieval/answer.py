"""
app/retrieval/answer.py
Grounded question answering with two-gate refusal, citation verification, and learner context adaptation.
"""
from __future__ import annotations

import json
import logging
import math
import re
from typing import Any, Optional

from pydantic import BaseModel

from app import db
from app.config import settings
from app.llm import chat, chat_json, llm_available
from app.retrieval.index import get_index
from app.retrieval.search import Hit, retrieve, rewrite_query
from app.schemas import (
    ChatRequest,
    ChatResponse,
    Citation,
    ConceptRef,
    QuestionPublic,
)
from app.services.text_match import lexical_coverage

logger = logging.getLogger(__name__)


class _AnswerOut(BaseModel):
    covered: bool
    answer: str
    used_sources: list[int] = []


class _VerifyUnsupported(BaseModel):
    unsupported: list[int] = []


def _location_text(chunk: Any) -> str:
    """Format location for prompt readability."""
    loc = chunk.location
    if "page" in loc:
        return f"page {loc['page']}"
    if "slide" in loc:
        return f"slide {loc['slide']}"
    if "start" in loc and "end" in loc:
        return f"{loc['start']}s-{loc['end']}s"
    if "start" in loc:
        return f"at {loc['start']}s"
    return "course excerpt"


def _open_url(chunk: Any) -> str:
    """Build open_url from chunk type and location.
    pdf   -> /files/{source}#page={n}
    slide -> /files/{source}#page={n}
    video -> /files/{source}#t={start}
    figure-> underlying source URL
    """
    loc = chunk.location
    src = chunk.source
    if chunk.type == "pdf" and "page" in loc:
        return f"/files/{src}#page={loc['page']}"
    if chunk.type == "slide" and "slide" in loc:
        return f"/files/{src}#page={loc['slide']}"
    if chunk.type == "video" and "start" in loc:
        return f"/files/{src}#t={loc['start']}"
    if chunk.type == "figure":
        if "page" in loc:
            return f"/files/{src}#page={loc['page']}"
        if "slide" in loc:
            return f"/files/{src}#page={loc['slide']}"
        if "start" in loc:
            return f"/files/{src}#t={loc['start']}"
    return f"/files/{src}"


def _extractive_answer(question: str, hits: list[Hit]) -> str:
    """Offline/demo answer: pick the most question-relevant sentences from top sources."""
    import re as _re

    stop = {
        "what", "why", "how", "does", "do", "is", "are", "the", "a", "an", "of", "to",
        "in", "on", "for", "and", "or", "with", "about", "explain", "mean", "means",
        "can", "you", "tell", "me", "this", "that", "it", "be", "when", "which",
    }
    q_tokens = {t for t in _re.findall(r"[a-z0-9]+", question.lower()) if len(t) > 2 and t not in stop}
    selected: list[str] = []
    for idx, hit in enumerate(hits[:2], start=1):
        sents = [s.strip() for s in _re.split(r"(?<=[.!?])\s+", hit.chunk.text.replace("\n", " ")) if len(s.strip()) > 25]
        scored = []
        for s in sents:
            toks = set(_re.findall(r"[a-z0-9]+", s.lower()))
            scored.append((len(toks & q_tokens), s))
        scored.sort(key=lambda x: x[0], reverse=True)
        take = [s for score, s in scored[:1] if score > 0] or [s for _, s in scored[:1]]
        if take:
            selected.append(f"{take[0]} [{idx}]")
    if not selected:
        return "This is not covered in your uploaded material."
    prefix = "From your course material: "
    return prefix + " ".join(selected)


def _sigmoid(value: float) -> float:
    try:
        return 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, float(value)))))
    except Exception:
        return 0.0


def _relevance_gate(
    question: str, hits: list[Hit], alt_question: Optional[str] = None,
) -> tuple[bool, dict[str, Any]]:
    """Decide whether retrieved hits are relevant enough to answer from.

    A raw CrossEncoder logit threshold alone is brittle: long reading passages often get a
    modest or negative logit even when the answer sentence is clearly present. We combine
    the reranker with lexical coverage of the question's content terms (with mojibake
    repair, stemming, and common synonyms/formula canonicalization).
    """
    if not hits:
        return False, {"gate_reason": "no_hits", "lexical_coverage": 0.0, "lexical_matches": 0}
    top = hits[0]
    coverage = 0.0
    matches = 0
    questions = [q for q in (question, alt_question) if q]
    for hit in hits[:3]:
        for q in questions:
            cov, matched = lexical_coverage(q, hit.chunk.text)
            if (matched, cov) > (matches, coverage):
                coverage, matches = cov, matched
    raw = top.rerank_score if top.rerank_score is not None else None
    prob = _sigmoid(raw) if raw is not None else None
    info = {
        "top_score": top.score,
        "rerank_score": raw,
        "rerank_prob": round(prob, 4) if prob is not None else None,
        "lexical_coverage": round(coverage, 3),
        "lexical_matches": matches,
    }
    # Strong reranker confidence is enough on its own.
    if raw is not None and raw >= settings.REFUSE_SCORE_THRESHOLD:
        info["gate_reason"] = "reranker_logit"
        return True, info
    # Otherwise require both a non-negligible reranker probability (or no reranker score,
    # e.g. RRF-only fallback) and concrete lexical evidence from the question in the chunk.
    strong_lexical = (
        matches >= settings.REFUSE_MIN_LEXICAL_MATCHES
        and coverage >= settings.REFUSE_MIN_LEXICAL_COVERAGE
    )
    if strong_lexical:
        if raw is None or (prob is not None and prob >= settings.REFUSE_PROB_THRESHOLD):
            info["gate_reason"] = "lexical_plus_reranker"
            return True, info
    if raw is None and top.score >= settings.REFUSE_SCORE_THRESHOLD:
        info["gate_reason"] = "rrf_score"
        return True, info
    info["gate_reason"] = "refused_low_relevance"
    return False, info


def answer_question(req: ChatRequest) -> ChatResponse:
    """Execute complete grounded answering pipeline."""
    # 1. Query rewrite
    history_dicts = [t.model_dump() for t in req.history]
    query = rewrite_query(req.question, history_dicts)

    # 2. Retrieve top chunks (subject-scoped when a subject is selected)
    hits = retrieve(query, topic=req.topic_scope, mode="hybrid_rerank", subject_id=req.subject_id)

    # 3. Gate 1: Relevance refusal gate (reranker score + lexical evidence)
    relevant, gate_info = _relevance_gate(req.question, hits, alt_question=query)
    top_score = hits[0].score if hits else -99.0
    if not relevant:
        outside_note = None
        if req.allow_outside and llm_available("gen"):
            prompt = (
                f"Question: {req.question}\n"
                "Give a concise, direct, helpful educational answer in at most 120 words."
            )
            try:
                raw_outside = chat([{"role": "user", "content": prompt}], role="gen", temperature=0.3)
                outside_note = f"Not from your course material: {raw_outside.strip()}"
            except Exception as exc:
                logger.warning("Outside LLM answer failed: %s", exc)

        return ChatResponse(
            answer="This is not covered in your uploaded material.",
            citations=[],
            covered=False,
            outside_note=outside_note,
            debug={**gate_info, "retrieved": [h.chunk.id for h in hits]},
        )

    # 4. Learner context adaptation
    index = get_index()
    scoped_concepts = index.get_concepts(req.subject_id) if req.subject_id else index.concepts
    scoped_graph = index.get_graph(req.subject_id) if req.subject_id else index.graph
    candidate_cids = []
    for h in hits:
        for cid in h.chunk.concept_ids:
            if cid not in candidate_cids:
                candidate_cids.append(cid)

    main_cid = candidate_cids[0] if candidate_cids else None
    from app.learner import profile as learner_profile

    mastery_map = learner_profile.get_concept_masteries(req.student_id, candidate_cids)
    main_mastery = mastery_map.get(main_cid, settings.BKT_P_INIT) if main_cid else settings.BKT_P_INIT

    if main_mastery < 0.4:
        level_text = "beginner: use analogies, avoid jargon, explain step-by-step"
    elif main_mastery < 0.7:
        level_text = "intermediate: brief, clear, and direct"
    else:
        level_text = "advanced: concise, rigorous, add one deeper technical insight"

    weak_prereqs_names = []
    if main_cid:
        weak_prereq_ids = learner_profile.weak_prerequisites(
            req.student_id, main_cid, scoped_concepts, scoped_graph, threshold=0.4
        )
        for pid in weak_prereq_ids[:2]:
            if pid in scoped_concepts:
                weak_prereqs_names.append(scoped_concepts[pid]["name"])

    weak_prereq_str = ", ".join(weak_prereqs_names) if weak_prereqs_names else "none"

    # 5. Build prompt with numbered sources
    sources_text = ""
    for idx_num, h in enumerate(hits, start=1):
        loc_str = _location_text(h.chunk)
        sources_text += f"[{idx_num}] ({h.chunk.type}, {h.chunk.source_title}, {loc_str}) {h.chunk.text}\n\n"

    system_prompt = (
        "You are a course tutor. Answer ONLY using the numbered SOURCES below.\n"
        '- Put the source number in square brackets after each claim, e.g. "Entropy never decreases in an isolated system [2]."\n'
        '- If the SOURCES do not contain the answer, set "covered": false and say so. Do not use outside knowledge.\n'
        f"- Explain in simple language. Student level: {level_text}\n"
        f"- If a prerequisite is weak ({weak_prereq_str}), start with a one-sentence reminder of it (cited if possible).\n"
        "- Maximum 180 words. Use LaTeX only if the sources do.\n"
        'Return JSON: {"covered": bool, "answer": "...", "used_sources": [int]}'
    )

    user_prompt = f"Question: {req.question}\n\nSOURCES:\n{sources_text}"

    answer_mode = "live_llm"
    if llm_available("gen"):
        try:
            ans_obj: _AnswerOut = chat_json(
                user_prompt, _AnswerOut, role="gen", system=system_prompt, temperature=0.3
            )
            if not ans_obj.covered:
                answer_mode = "refused"
        except Exception as exc:
            logger.warning("Answer LLM generation failed: %s", exc)
            # If a provider is configured but temporarily failing, keep the app usable
            # with a clearly-marked extractive fallback rather than returning nothing.
            answer_mode = "extractive_fallback"
            ans_obj = _AnswerOut(covered=True, answer=_extractive_answer(req.question, hits), used_sources=[1])
    else:
        answer_mode = "extractive_demo"
        ans_obj = _AnswerOut(covered=True, answer=_extractive_answer(req.question, hits), used_sources=[1])

    if not ans_obj.covered:
        outside_note = None
        if req.allow_outside and llm_available("gen"):
            try:
                prompt = (
                    f"Question: {req.question}\n"
                    "Give a concise, direct, helpful educational answer in at most 120 words."
                )
                raw_outside = chat([{"role": "user", "content": prompt}], role="gen", temperature=0.3)
                outside_note = f"Not from your course material: {raw_outside.strip()}"
            except Exception as exc:
                logger.warning("Outside LLM answer failed: %s", exc)

        return ChatResponse(
            answer="This is not covered in your uploaded material.",
            citations=[],
            covered=False,
            outside_note=outside_note,
            debug={"top_score": top_score},
        )

    # 6. Validate citation numbers in the generated text
    answer_text = ans_obj.answer
    valid_source_nums = set(range(1, len(hits) + 1))
    used_in_text = [int(m) for m in re.findall(r"\[(\d+)\]", answer_text)]
    invalid_nums = [n for n in used_in_text if n not in valid_source_nums]

    # Clean sentences citing non-existent sources
    sentences = re.split(r"(?<=[.!?])\s+", answer_text)
    clean_sentences = []
    for s in sentences:
        s_cites = [int(m) for m in re.findall(r"\[(\d+)\]", s)]
        if all(c in valid_source_nums for c in s_cites):
            clean_sentences.append(s)

    answer_text = " ".join(clean_sentences).strip()

    # If all citations were removed or invalid, flag not covered
    active_cites = set(int(m) for m in re.findall(r"\[(\d+)\]", answer_text))
    if not active_cites:
        return ChatResponse(
            answer="This is not covered in your uploaded material.",
            citations=[],
            covered=False,
            debug={"top_score": top_score, "citation_failure": True},
        )

    # 7. Gate 2: Cross-model citation verification (skipped for offline extractive answers)
    if (
        settings.VERIFY_CITATIONS
        and clean_sentences
        and answer_mode == "live_llm"
        and llm_available("verify")
    ):
        verify_prompt = (
            "You are a careful, fair citation checker for a study tutor.\n"
            "The SOURCES are excerpts from the student's course notes. The ANSWER is a tutor's explanation.\n"
            "A sentence is SUPPORTED if its meaning follows from the sources, even if it is a paraphrase, "
            "uses synonyms, or combines ideas from the sources. Do not reject a sentence just because it "
            "is not word-for-word in a source. Only mark a sentence UNSUPPORTED if it makes a factual "
            "claim that is absent from AND cannot be reasonably inferred from the sources, or contradicts them.\n\n"
            f"SOURCES:\n{sources_text}\n"
            f"ANSWER SENTENCES:\n{answer_text}\n\n"
            "List only the 1-indexed sentence numbers that are truly unsupported. If all sentences are supported, return [].\n"
            'Return JSON: {"unsupported": [int, ...]}'
        )
        try:
            v_res: _VerifyUnsupported = chat_json(
                verify_prompt, _VerifyUnsupported, role="verify", temperature=0.1
            )
            if v_res.unsupported:
                supported_sentences = [
                    s for i, s in enumerate(clean_sentences, start=1) if i not in v_res.unsupported
                ]
                if len(supported_sentences) < len(clean_sentences) * 0.5:
                    return ChatResponse(
                        answer="This is not covered in your uploaded material.",
                        citations=[],
                        covered=False,
                        debug={"gate2_failed": True},
                    )
                answer_text = " ".join(supported_sentences).strip()
        except Exception as exc:
            logger.warning("Gate 2 verification failed: %s", exc)

    # 8. Build Citations for the frontend
    citations: list[Citation] = []
    for n in sorted(active_cites):
        chunk = hits[n - 1].chunk
        image_url = f"/media/{chunk.image_path}" if chunk.image_path else None
        citations.append(
            Citation(
                n=n,
                chunk_id=chunk.id,
                source=chunk.source,
                source_title=chunk.source_title,
                type=chunk.type,
                location=chunk.location,
                snippet=chunk.text[:220],
                open_url=_open_url(chunk),
                image_url=image_url,
            )
        )

    # 9. Learner update
    learner_profile.chat_signal(req.student_id, candidate_cids)
    db.log_event(req.student_id, "chat", {"question": req.question, "cids": candidate_cids})

    # Concept references for UI
    concept_refs = []
    for cid in candidate_cids[:3]:
        if cid in scoped_concepts:
            cdata = scoped_concepts[cid]
            concept_refs.append(
                ConceptRef(
                    concept_id=cid,
                    name=cdata["name"],
                    topic=cdata.get("topic") or "",
                    subject_id=cdata.get("subject_id"),
                    mastery=mastery_map.get(cid),
                )
            )

    # 10. Follow-up check question if mastery < 0.7
    check_q: Optional[QuestionPublic] = None
    check_quiz_id: Optional[str] = None
    if main_cid and main_mastery < 0.7:
        from app.assessment import select as assessment_select

        q_full = assessment_select.pick_one(req.student_id, main_cid)
        if q_full:
            import secrets

            check_quiz_id = "qz_chk_" + secrets.token_hex(4)
            db.create_quiz(
                check_quiz_id, req.student_id, "practice",
                {"concepts": [main_cid], "subject_id": req.subject_id}, [q_full.id]
            )
            check_q = QuestionPublic(
                id=q_full.id,
                subject_id=q_full.subject_id,
                type=q_full.type,
                question=q_full.question,
                options=q_full.options,
                topic=q_full.topic,
                concept_ids=q_full.concept_ids,
                difficulty=q_full.difficulty,
                source_chunk_ids=q_full.source_chunk_ids,
                unit=q_full.unit,
            )

    return ChatResponse(
        answer=answer_text,
        citations=citations,
        covered=True,
        concepts=concept_refs,
        check_question=check_q,
        check_quiz_id=check_quiz_id,
        debug={
            "top_score": top_score,
            "retrieved": [h.chunk.id for h in hits],
            "check_quiz_id": check_quiz_id,
            "answer_mode": answer_mode,
        },
    )


if __name__ == "__main__":
    print("answer.py syntax & imports: PASS")
