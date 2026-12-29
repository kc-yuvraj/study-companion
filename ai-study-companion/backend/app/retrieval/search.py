"""
app/retrieval/search.py
Hybrid retrieval (dense vector + BM25 keyword search) with reciprocal rank fusion (RRF) and CrossEncoder reranking.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Optional

import numpy as np
from qdrant_client.models import (
    FieldCondition,
    Filter,
    MatchAny,
    MatchValue,
)
from sentence_transformers import CrossEncoder

from app.config import settings
from app.llm import chat, embed_texts, llm_available
from app.retrieval.index import COLLECTION_NAME, get_index
from app.schemas import Chunk
from app.services.text_norm import normalize_for_match
from app.subjects import normalize_subject_id

logger = logging.getLogger(__name__)

_reranker_instance: Optional[CrossEncoder] = None
_reranker_lock = threading.Lock()


def _get_reranker() -> CrossEncoder:
    global _reranker_instance
    if _reranker_instance is None:
        with _reranker_lock:
            if _reranker_instance is None:
                device = settings.resolve_device()
                logger.info("Loading reranker %s on %s...", settings.RERANK_MODEL, device)
                _reranker_instance = CrossEncoder(settings.RERANK_MODEL, device=device)
    return _reranker_instance


@dataclass
class Hit:
    chunk: Chunk
    score: float
    # Raw CrossEncoder logit when reranking ran; None for RRF-only scores.
    rerank_score: Optional[float] = None


def rewrite_query(question: str, history: list[dict]) -> str:
    """Rewrite a follow-up user question as a standalone query using conversation history."""
    if not history or not llm_available("fast"):
        return question.strip()

    history_text = ""
    for turn in history[-4:]:
        role = turn.get("role", "user")
        content = turn.get("content", "")
        history_text += f"{role.capitalize()}: {content}\n"

    prompt = (
        "Given this chat history:\n"
        f"{history_text}\n"
        f"Latest question: {question}\n\n"
        "Rewrite the latest question as a standalone question understandable without the chat history. "
        "Keep technical terms. Output only the rewritten question, nothing else."
    )
    try:
        rewritten = chat([{"role": "user", "content": prompt}], role="fast", temperature=0.1).strip()
        return rewritten if rewritten else question
    except Exception as exc:
        logger.warning("Query rewrite failed: %s", exc)
        return question


def _apply_filters_to_chunk(
    chunk: Chunk,
    topic: Optional[str] = None,
    concept_ids: Optional[list[str]] = None,
    source_types: Optional[list[str]] = None,
    subject_id: Optional[str] = None,
) -> bool:
    """Check if chunk matches metadata filters."""
    sid = normalize_subject_id(subject_id)
    if sid and chunk.subject_id != sid:
        return False
    if topic and chunk.topic != topic:
        return False
    if concept_ids and not any(cid in chunk.concept_ids for cid in concept_ids):
        return False
    if source_types and chunk.type not in source_types:
        return False
    return True


def retrieve(
    query: str,
    topic: Optional[str] = None,
    concept_ids: Optional[list[str]] = None,
    source_types: Optional[list[str]] = None,
    top_n: Optional[int] = None,
    mode: str = "hybrid_rerank",
    subject_id: Optional[str] = None,
) -> list[Hit]:
    """Retrieve top chunks for a query using dense, BM25, hybrid (RRF), or hybrid + CrossEncoder rerank."""
    idx = get_index()
    if not idx.chunks:
        return []

    sid = normalize_subject_id(subject_id)
    top_n = top_n if top_n is not None else settings.RERANK_TOP_N

    # 1. Dense retrieval (Qdrant)
    dense_hits: list[Chunk] = []
    if mode in ("dense", "hybrid", "hybrid_rerank"):
        q_vec = embed_texts([query])[0]
        qdrant_filters = []
        if sid:
            qdrant_filters.append(FieldCondition(key="subject_id", match=MatchValue(value=sid)))
        if topic:
            qdrant_filters.append(FieldCondition(key="topic", match=MatchValue(value=topic)))
        if concept_ids:
            qdrant_filters.append(FieldCondition(key="concept_ids", match=MatchAny(any=concept_ids)))
        if source_types:
            qdrant_filters.append(FieldCondition(key="type", match=MatchAny(any=source_types)))

        query_filter = Filter(must=qdrant_filters) if qdrant_filters else None

        try:
            q_resp = idx.client.query_points(
                collection_name=COLLECTION_NAME,
                query=q_vec.tolist(),
                query_filter=query_filter,
                limit=settings.TOP_K_DENSE,
            )
            results = q_resp.points
            for res in results:
                if res.payload:
                    dense_hits.append(Chunk.model_validate(res.payload))
        except Exception as exc:
            logger.warning("Dense search failed: %s", exc)

    # 2. BM25 keyword retrieval
    bm25_hits: list[Chunk] = []
    if mode in ("bm25", "hybrid", "hybrid_rerank") and idx.bm25:
        tokenized_q = re.findall(r"\w+", normalize_for_match(query))
        if tokenized_q:
            scores = idx.bm25.get_scores(tokenized_q)
            ranked_indices = np.argsort(scores)[::-1]
            for pos in ranked_indices:
                if len(bm25_hits) >= settings.TOP_K_BM25:
                    break
                cid = idx.chunk_ids[pos]
                chunk = idx.get_chunk(cid)
                if chunk and _apply_filters_to_chunk(chunk, topic, concept_ids, source_types, sid):
                    bm25_hits.append(chunk)

    # Fast return for pure dense or pure bm25
    if mode == "dense":
        return [Hit(chunk=c, score=1.0 / (i + 1)) for i, c in enumerate(dense_hits[:top_n])]
    if mode == "bm25":
        return [Hit(chunk=c, score=1.0 / (i + 1)) for i, c in enumerate(bm25_hits[:top_n])]

    # 3. Hybrid RRF (Reciprocal Rank Fusion)
    rrf_scores: dict[str, float] = defaultdict(float)
    chunk_map: dict[str, Chunk] = {}

    for rank, c in enumerate(dense_hits):
        rrf_scores[c.id] += 1.0 / (settings.RRF_K + rank + 1)
        chunk_map[c.id] = c

    for rank, c in enumerate(bm25_hits):
        rrf_scores[c.id] += 1.0 / (settings.RRF_K + rank + 1)
        chunk_map[c.id] = c

    candidates_ranked = sorted(rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True)
    candidates = [chunk_map[cid] for cid in candidates_ranked[: settings.RERANK_CANDIDATES]]

    if mode == "hybrid" or not candidates:
        return [Hit(chunk=c, score=rrf_scores[c.id]) for c in candidates[:top_n]]

    # 4. CrossEncoder reranker
    pairs = [(query, c.text) for c in candidates]
    if not settings.USE_RERANKER:
        scored_candidates = [Hit(chunk=c, score=rrf_scores[c.id]) for c in candidates]
    else:
        try:
            reranker = _get_reranker()
            raw_scores = reranker.predict(pairs)
            scored_candidates = [
                Hit(chunk=c, score=float(raw_scores[i]), rerank_score=float(raw_scores[i]))
                for i, c in enumerate(candidates)
            ]
            scored_candidates.sort(key=lambda h: h.score, reverse=True)
        except Exception as exc:
            logger.warning("CrossEncoder rerank failed: %s. Using RRF ranking.", exc)
            scored_candidates = [Hit(chunk=c, score=rrf_scores[c.id]) for c in candidates]

    # 5. Diversity rule: max 2 chunks per page/slide, ensure figures in top 5 are preserved
    final_hits: list[Hit] = []
    page_counts: Counter[str] = Counter()
    has_figure = False

    for h in scored_candidates:
        loc_key = f"{h.chunk.source}_{json.dumps(h.chunk.location, sort_keys=True)}"
        if page_counts[loc_key] >= 2 and h.chunk.type != "figure":
            continue

        final_hits.append(h)
        page_counts[loc_key] += 1
        if h.chunk.type == "figure":
            has_figure = True
        if len(final_hits) >= top_n:
            break

    # If no figure was included in top_n, but one exists in top 10 candidates, insert it
    if not has_figure and len(final_hits) == top_n:
        for extra_h in scored_candidates[top_n : top_n + 5]:
            if extra_h.chunk.type == "figure":
                final_hits[-1] = extra_h
                break

    return final_hits


if __name__ == "__main__":
    print("search.py syntax & imports: PASS")
