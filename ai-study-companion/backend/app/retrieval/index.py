"""
app/retrieval/index.py
Index construction and storage for Qdrant vector DB and BM25Okapi keyword search.
"""
from __future__ import annotations

import json
import logging
import pickle
import re
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)
from rank_bm25 import BM25Okapi

from app.config import settings
from app.ingestion.common import load_chunks
from app.llm import embed_texts
from app.schemas import Chunk
from app.services.text_norm import normalize_for_match
from app.subjects import normalize_subject_id

logger = logging.getLogger(__name__)

COLLECTION_NAME = "course"


def _tokenize(text: str) -> list[str]:
    """Tokenize cleaned text for BM25 search."""
    return re.findall(r"\w+", normalize_for_match(text))


def build_index(chunks: list[Chunk]) -> None:
    """Build Qdrant vector index and BM25 keyword index from chunks."""
    if not chunks:
        logger.warning("No chunks provided to build_index.")
        return

    logger.info("Building vector index for %d chunks...", len(chunks))

    # 1. Contextual header embedding
    embed_inputs = []
    for c in chunks:
        header = f"{c.topic or ''} | {', '.join(c.concept_ids)}"
        full_text = f"{header}\n{c.text}"
        embed_inputs.append(full_text)

    vectors = embed_texts(embed_inputs, batch_size=32)

    # 2. Qdrant local storage. The local Qdrant client locks its storage folder,
    # so release any cached in-process client before rebuilding (e.g. after an upload).
    with _index_lock:
        _dispose_index_locked()
        client = QdrantClient(path=str(settings.QDRANT_DIR))
        try:
            collections = [c.name for c in client.get_collections().collections]
            if COLLECTION_NAME in collections:
                client.delete_collection(COLLECTION_NAME)

            client.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=VectorParams(size=int(vectors.shape[1]), distance=Distance.COSINE),
            )

            points = [
                PointStruct(id=idx, vector=vectors[idx].tolist(), payload=chunk.model_dump())
                for idx, chunk in enumerate(chunks)
            ]
            client.upsert(collection_name=COLLECTION_NAME, points=points)

            # Create payload indexes for filtering
            client.create_payload_index(
                collection_name=COLLECTION_NAME,
                field_name="topic",
                field_schema=PayloadSchemaType.KEYWORD,
            )
            client.create_payload_index(
                collection_name=COLLECTION_NAME,
                field_name="concept_ids",
                field_schema=PayloadSchemaType.KEYWORD,
            )
            client.create_payload_index(
                collection_name=COLLECTION_NAME,
                field_name="subject_id",
                field_schema=PayloadSchemaType.KEYWORD,
            )
        finally:
            try:
                client.close()
            except Exception:
                pass

        logger.info("Qdrant index stored at %s (%d points)", settings.QDRANT_DIR, len(points))

        # 3. BM25 keyword index
        tokenized_corpus = [_tokenize(c.text) for c in chunks]
        bm25 = BM25Okapi(tokenized_corpus)
        bm25_data = {
            "bm25": bm25,
            "ids": [c.id for c in chunks],
        }
        settings.BM25_PATH.parent.mkdir(parents=True, exist_ok=True)
        with settings.BM25_PATH.open("wb") as f:
            pickle.dump(bm25_data, f)

        logger.info("BM25 index saved to %s", settings.BM25_PATH)


@dataclass
class Index:
    """Loaded index singleton supporting dense and sparse retrieval."""
    client: QdrantClient
    bm25: Optional[BM25Okapi]
    chunk_ids: list[str]
    chunks: list[Chunk]
    by_id: dict[str, Chunk]
    concepts: dict[str, Any]
    graph: dict[str, Any]

    @classmethod
    def load(cls) -> Index:
        """Load Qdrant client, BM25, chunks, concepts, and graph."""
        client = QdrantClient(path=str(settings.QDRANT_DIR))

        bm25: Optional[BM25Okapi] = None
        chunk_ids: list[str] = []
        if settings.BM25_PATH.exists():
            try:
                with settings.BM25_PATH.open("rb") as f:
                    bm25_data = pickle.load(f)
                    bm25 = bm25_data.get("bm25")
                    chunk_ids = bm25_data.get("ids", [])
            except Exception as exc:
                logger.warning("Could not load BM25 index: %s", exc)

        chunks: list[Chunk] = []
        if settings.CHUNKS_PATH.exists():
            chunks = load_chunks(settings.CHUNKS_PATH)
        by_id = {c.id: c for c in chunks}

        concepts: dict[str, Any] = {}
        if settings.CONCEPTS_PATH.exists():
            try:
                concepts = json.loads(settings.CONCEPTS_PATH.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning("Could not load concepts.json: %s", exc)

        graph: dict[str, Any] = {}
        if settings.GRAPH_PATH.exists():
            try:
                graph = json.loads(settings.GRAPH_PATH.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning("Could not load graph.json: %s", exc)

        return cls(
            client=client,
            bm25=bm25,
            chunk_ids=chunk_ids,
            chunks=chunks,
            by_id=by_id,
            concepts=concepts,
            graph=graph,
        )

    def get_chunk(self, chunk_id: str) -> Optional[Chunk]:
        return self.by_id.get(chunk_id)

    def get_subjects(self) -> list[dict]:
        """Return available subjects with chunk/concept counts."""
        chunk_counts: dict[str, int] = {}
        for c in self.chunks:
            chunk_counts[c.subject_id] = chunk_counts.get(c.subject_id, 0) + 1
        subjects = sorted(set(chunk_counts) | set(self.graph.get("subject_ids", [])))
        out = []
        for sid in subjects:
            out.append({
                "subject_id": sid,
                "n_chunks": chunk_counts.get(sid, 0),
                "n_concepts": len(self.get_concepts(sid)),
            })
        return out

    def get_concepts(self, subject_id: Optional[str] = None) -> dict[str, Any]:
        """Return concepts for one subject, or all concepts if subject_id is None."""
        if subject_id is None:
            return self.concepts
        sid = normalize_subject_id(subject_id)
        inferred = {
            cid for c in self.chunks if c.subject_id == sid for cid in c.concept_ids
        }
        out: dict[str, Any] = {}
        for cid, cdata in self.concepts.items():
            c_subject = cdata.get("subject_id")
            if c_subject == sid or (not c_subject and cid in inferred):
                out[cid] = cdata
        return out

    def get_graph(self, subject_id: Optional[str] = None) -> dict[str, Any]:
        """Return the prerequisite graph scoped to one subject."""
        if subject_id is None:
            return self.graph
        sid = normalize_subject_id(subject_id)
        concepts = self.get_concepts(sid)
        allowed = set(concepts)
        topics = []
        for topic in self.graph.get("topics", []):
            t_subject = topic.get("subject_id")
            if t_subject == sid or (
                not t_subject
                and any(cdata.get("topic") == topic.get("id") for cdata in concepts.values())
            ):
                topics.append(topic)
        # Ensure every concept topic is represented even for legacy graphs.
        seen = {t.get("id") for t in topics}
        for cdata in concepts.values():
            tid = cdata.get("topic")
            if tid and tid not in seen:
                label = tid.split("__", 1)[-1].replace("_", " ").title()
                topics.append({"id": tid, "name": label, "subject_id": sid})
                seen.add(tid)
        edges = [
            [u, v]
            for u, v in self.graph.get("edges", [])
            if u in allowed and v in allowed
        ]
        return {"subject_id": sid, "topics": topics, "edges": edges}

    def has_subject(self, subject_id: str) -> bool:
        sid = normalize_subject_id(subject_id)
        return any(c.subject_id == sid for c in self.chunks) or bool(self.get_concepts(sid))


_index_instance: Optional[Index] = None
_index_lock = threading.RLock()


def _dispose_index_locked() -> None:
    """Close and drop the cached index client. Caller must hold _index_lock."""
    global _index_instance
    inst = _index_instance
    _index_instance = None
    if inst is not None:
        try:
            inst.client.close()
        except Exception:
            logger.debug("Index client close failed", exc_info=True)


def reset_index() -> None:
    """Drop the in-memory index singleton (used after rebuilding data or in tests)."""
    with _index_lock:
        _dispose_index_locked()


def clear_index() -> None:
    """Remove the persisted vector and BM25 indexes (e.g. when the last resource is deleted)."""
    with _index_lock:
        _dispose_index_locked()
        try:
            if settings.QDRANT_DIR.exists():
                shutil.rmtree(settings.QDRANT_DIR, ignore_errors=True)
            settings.QDRANT_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            logger.warning("Could not clear Qdrant storage", exc_info=True)
        try:
            settings.BM25_PATH.unlink(missing_ok=True)
        except Exception:
            logger.warning("Could not clear BM25 index", exc_info=True)


def get_index() -> Index:
    """Return the module-level singleton Index, loading lazily."""
    global _index_instance
    if _index_instance is None:
        with _index_lock:
            if _index_instance is None:
                _index_instance = Index.load()
    return _index_instance


if __name__ == "__main__":
    print("index.py syntax & imports: PASS")
