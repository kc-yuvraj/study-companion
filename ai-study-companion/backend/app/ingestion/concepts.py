"""
app/ingestion/concepts.py
Concept extraction, canonicalization, topic clustering, prerequisite graph construction, and chunk tagging.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np
from pydantic import BaseModel

from app.config import settings
from app.llm import chat_json, embed_texts
from app.schemas import Chunk
from app.subjects import normalize_subject_id

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
# Pydantic schemas for LLM extraction
# ------------------------------------------------------------------ #

class ConceptItem(BaseModel):
    name: str
    has_formula: bool = False


class ExtractionItem(BaseModel):
    i: int
    concepts: list[ConceptItem] = []
    prerequisites: list[list[str]] = []


class ExtractionOut(BaseModel):
    items: list[ExtractionItem] = []


class TopicGroup(BaseModel):
    id: str
    name: str
    concepts: list[str] = []


class TopicsOut(BaseModel):
    topics: list[TopicGroup] = []


class PrereqEdgesOut(BaseModel):
    edges: list[list[str]] = []


def slug(name: str) -> str:
    """Convert string to slug: lowercase, ascii, spaces to underscores."""
    s = name.lower().strip()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[\s-]+", "_", s)
    return s.strip("_") or "concept"


# ------------------------------------------------------------------ #
# Pass 1: Extract concepts
# ------------------------------------------------------------------ #

def _pass1_extract(chunks: list[Chunk]) -> tuple[dict[int, list[ConceptItem]], list[tuple[str, str]]]:
    """Batched extraction of 5 chunks per LLM call."""
    chunk_concepts: dict[int, list[ConceptItem]] = defaultdict(list)
    raw_edges: list[tuple[str, str]] = []

    batch_size = 5
    for start_idx in range(0, len(chunks), batch_size):
        batch = chunks[start_idx : start_idx + batch_size]
        excerpts_text = ""
        for i, c in enumerate(batch, start=1):
            excerpts_text += f"\n--- Excerpt {i} ({c.type}, {c.source_title}) ---\n{c.text[:800]}\n"

        prompt = (
            "For each numbered course excerpt, return JSON:\n"
            '{"items":[{"i":1,"concepts":[{"name":"...","has_formula":true|false}],'
            '"prerequisites":[["concept","needs_concept"],...]}]}\n'
            'Rules: use short standard textbook names (e.g. "entropy", not "the entropy of the system").\n'
            "2-4 concepts per excerpt. Only list prerequisites that are clearly required to understand the concept.\n"
            f"EXCERPTS:\n{excerpts_text}"
        )

        try:
            res: ExtractionOut = chat_json(prompt, ExtractionOut, role="gen", temperature=0.2)
            for item in res.items:
                global_idx = start_idx + (item.i - 1)
                if 0 <= global_idx < len(chunks):
                    chunk_concepts[global_idx].extend(item.concepts)
                    for edge in item.prerequisites:
                        if len(edge) == 2 and edge[0] and edge[1]:
                            raw_edges.append((edge[0].strip(), edge[1].strip()))
        except Exception as exc:
            logger.warning("Extraction batch failed [%d..%d]: %s", start_idx, start_idx + batch_size, exc)

    return chunk_concepts, raw_edges


# ------------------------------------------------------------------ #
# Pass 2: Canonicalize concepts
# ------------------------------------------------------------------ #

def _pass2_canonicalize(
    all_raw_concepts: list[ConceptItem],
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """Embed all concept names, cluster similar ones, choose canonical forms."""
    if not all_raw_concepts:
        # Fallback if no concepts extracted
        return {}, {}

    surface_counts: Counter[str] = Counter()
    formula_map: dict[str, bool] = defaultdict(bool)
    for c in all_raw_concepts:
        name_clean = c.name.strip().title()
        if name_clean:
            surface_counts[name_clean] += 1
            if c.has_formula:
                formula_map[name_clean] = True

    unique_names = list(surface_counts.keys())
    if not unique_names:
        return {}, {}

    vectors = embed_texts(unique_names)

    # Union-find data structure
    parent = {i: i for i in range(len(unique_names))}

    def find(i: int) -> int:
        if parent[i] != i:
            parent[i] = find(parent[i])
        return parent[i]

    def union(i: int, j: int) -> None:
        root_i = find(i)
        root_j = find(j)
        if root_i != root_j:
            parent[root_j] = root_i

    # Cosine similarity clustering
    sim_matrix = np.dot(vectors, vectors.T)
    thresh = settings.CONCEPT_MERGE_SIM

    for i in range(len(unique_names)):
        for j in range(i + 1, len(unique_names)):
            if sim_matrix[i, j] >= thresh:
                union(i, j)

    # Group clusters
    clusters: dict[int, list[str]] = defaultdict(list)
    for idx, name in enumerate(unique_names):
        clusters[find(idx)].append(name)

    name_to_canonical_id: dict[str, str] = {}
    canonical_concepts: dict[str, dict[str, Any]] = {}

    for root_idx, members in clusters.items():
        # Pick most frequent surface form; tie-break with shortest length
        canonical_name = max(members, key=lambda m: (surface_counts[m], -len(m)))
        c_id = slug(canonical_name)
        has_formula = any(formula_map[m] for m in members)

        for m in members:
            name_to_canonical_id[m.lower()] = c_id
            name_to_canonical_id[m] = c_id

        canonical_concepts[c_id] = {
            "name": canonical_name,
            "has_formula": has_formula,
            "topic": None,
            "chunk_ids": [],
        }

    return name_to_canonical_id, canonical_concepts


# ------------------------------------------------------------------ #
# Pass 3: Topics grouping
# ------------------------------------------------------------------ #

def _pass3_topics(canonical_concepts: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Group canonical concepts into 6-10 topics via LLM."""
    if not canonical_concepts:
        return []

    c_names = [data["name"] for data in canonical_concepts.values()]
    prompt = (
        "Group these course concepts into 6-10 topics in pedagogical order.\n"
        'Return JSON: {"topics":[{"id":"slug","name":"Title","concepts":["concept name",...]}]}\n'
        "Every concept must appear in exactly one topic. Order topics in teaching order.\n"
        f"CONCEPTS:\n{json.dumps(c_names)}"
    )

    try:
        res: TopicsOut = chat_json(prompt, TopicsOut, role="gen", temperature=0.2)
        assigned_names = set()
        topics_list = []

        for idx, t in enumerate(res.topics, start=1):
            tid = slug(t.id or t.name)
            topics_list.append({"id": tid, "name": t.name, "order": idx})
            for c_name in t.concepts:
                c_id = slug(c_name)
                if c_id in canonical_concepts:
                    canonical_concepts[c_id]["topic"] = tid
                    assigned_names.add(c_id)

        # Fallback for unassigned concepts: assign to first topic
        if topics_list:
            first_tid = topics_list[0]["id"]
            for cid, data in canonical_concepts.items():
                if data["topic"] is None:
                    data["topic"] = first_tid

        return topics_list
    except Exception as exc:
        logger.warning("Topic grouping LLM call failed: %s. Using default topic.", exc)
        default_tid = "general"
        for data in canonical_concepts.values():
            data["topic"] = default_tid
        return [{"id": default_tid, "name": "General Topics", "order": 1}]


# ------------------------------------------------------------------ #
# Pass 4: Prerequisites DAG
# ------------------------------------------------------------------ #

def _pass4_prerequisites(
    raw_edges: list[tuple[str, str]],
    name_to_cid: dict[str, str],
    canonical_concepts: dict[str, dict[str, Any]],
    topics_list: list[dict[str, Any]],
) -> list[tuple[str, str]]:
    """Build directed acyclic graph (DAG) of prerequisites."""
    edge_counts: Counter[tuple[str, str]] = Counter()

    for prereq_name, concept_name in raw_edges:
        p_id = name_to_cid.get(prereq_name.lower()) or name_to_cid.get(prereq_name)
        c_id = name_to_cid.get(concept_name.lower()) or name_to_cid.get(concept_name)
        if p_id and c_id and p_id != c_id and p_id in canonical_concepts and c_id in canonical_concepts:
            edge_counts[(p_id, c_id)] += 1

    # Ask LLM for missing edges per topic
    for topic in topics_list:
        tid = topic["id"]
        topic_concepts = [c["name"] for c in canonical_concepts.values() if c["topic"] == tid]
        if len(topic_concepts) >= 2:
            prompt = (
                f"Given these concepts in topic '{topic['name']}':\n{json.dumps(topic_concepts)}\n"
                'List essential prerequisite relationships. Return JSON: {"edges":[["prerequisite","dependent"],...]}'
            )
            try:
                res: PrereqEdgesOut = chat_json(prompt, PrereqEdgesOut, role="gen", temperature=0.2)
                for edge in res.edges:
                    if len(edge) == 2:
                        p_id = slug(edge[0])
                        c_id = slug(edge[1])
                        if p_id in canonical_concepts and c_id in canonical_concepts and p_id != c_id:
                            edge_counts[(p_id, c_id)] += 1
            except Exception:
                pass

    # Build networkx DiGraph and ensure DAG (break cycles)
    G = nx.DiGraph()
    for cid in canonical_concepts:
        G.add_node(cid)

    for (u, v), count in edge_counts.items():
        G.add_edge(u, v, weight=count)

    while not nx.is_directed_acyclic_graph(G):
        try:
            cycle = nx.find_cycle(G, orientation="original")
            # Remove lowest-weight edge in cycle
            min_edge = min(cycle, key=lambda e: G[e[0]][e[1]].get("weight", 1))
            G.remove_edge(min_edge[0], min_edge[1])
            logger.info("Cycle broken: removed edge (%s -> %s)", min_edge[0], min_edge[1])
        except Exception:
            break

    return list(G.edges())


# ------------------------------------------------------------------ #
# Pass 5: Tag chunks & build output
# ------------------------------------------------------------------ #

def _scoped_id(subject_id: str, local_id: str) -> str:
    """Namespace concept/topic IDs by subject so equal names stay isolated."""
    return f"{normalize_subject_id(subject_id)}__{local_id}"


def _build_subject_concepts(
    chunks: list[Chunk], subject_id: str
) -> tuple[list[Chunk], dict, dict]:
    """Run the concept pipeline for chunks belonging to one subject."""
    # Reset tags when rebuilding so old subject-prefixed tags cannot leak in.
    for c in chunks:
        c.concept_ids = []
        c.topic = None

    logger.info(
        "Extracting concepts for subject=%s from %d chunks...", subject_id, len(chunks)
    )
    chunk_raw_map, raw_edges = _pass1_extract(chunks)

    all_raw_concepts = [c for c_list in chunk_raw_map.values() for c in c_list]

    logger.info("Canonicalizing %d raw concepts for subject=%s...", len(all_raw_concepts), subject_id)
    name_to_cid, canonical_concepts = _pass2_canonicalize(all_raw_concepts)

    logger.info("Grouping %d concepts into topics for subject=%s...", len(canonical_concepts), subject_id)
    topics_list = _pass3_topics(canonical_concepts)

    logger.info("Building prerequisite DAG for subject=%s...", subject_id)
    dag_edges = _pass4_prerequisites(raw_edges, name_to_cid, canonical_concepts, topics_list)

    # Tag chunks with local IDs first; namespacing happens below.
    for idx, c in enumerate(chunks):
        extracted = chunk_raw_map.get(idx, [])
        assigned_cids = []
        for item in extracted:
            c_id = name_to_cid.get(item.name.lower()) or name_to_cid.get(item.name)
            if c_id and c_id in canonical_concepts and c_id not in assigned_cids:
                assigned_cids.append(c_id)
                if len(assigned_cids) >= 3:
                    break

        c.concept_ids = assigned_cids
        if assigned_cids:
            first_c = canonical_concepts[assigned_cids[0]]
            c.topic = first_c.get("topic")
            for cid in assigned_cids:
                canonical_concepts[cid]["chunk_ids"].append(c.id)

    # Assign nearest concept to chunks with no assigned concept.
    unassigned = [c for c in chunks if not c.concept_ids]
    if unassigned and canonical_concepts:
        concept_ids_ordered = list(canonical_concepts.keys())
        concept_names = [canonical_concepts[cid]["name"] for cid in concept_ids_ordered]
        c_vecs = embed_texts(concept_names)
        chunk_vecs = embed_texts([c.text[:300] for c in unassigned])

        for c_obj, c_vec in zip(unassigned, chunk_vecs):
            sims = np.dot(c_vecs, c_vec)
            best_idx = int(np.argmax(sims))
            if sims[best_idx] > 0.5:
                best_cid = concept_ids_ordered[best_idx]
                c_obj.concept_ids = [best_cid]
                c_obj.topic = canonical_concepts[best_cid]["topic"]
                canonical_concepts[best_cid]["chunk_ids"].append(c_obj.id)

    # Namespace concept/topic IDs, graph edges, and chunk tags by subject.
    def sid(local_id: str | None) -> str | None:
        return _scoped_id(subject_id, local_id) if local_id else None

    scoped_concepts: dict[str, dict] = {}
    for local_cid, cdata in canonical_concepts.items():
        scoped_concepts[_scoped_id(subject_id, local_cid)] = {
            **cdata,
            "subject_id": subject_id,
            "topic": sid(cdata.get("topic")),
        }
    scoped_topics = [
        {**topic, "id": _scoped_id(subject_id, topic["id"]), "subject_id": subject_id}
        for topic in topics_list
    ]
    scoped_edges = [[_scoped_id(subject_id, u), _scoped_id(subject_id, v)] for u, v in dag_edges]

    for c in chunks:
        c.concept_ids = [_scoped_id(subject_id, cid) for cid in c.concept_ids]
        c.topic = sid(c.topic)

    graph_dict = {"topics": scoped_topics, "edges": scoped_edges}
    return chunks, scoped_concepts, graph_dict


def build_subject_concepts(
    chunks: list[Chunk], subject_id: str
) -> tuple[list[Chunk], dict, dict]:
    """Build concept tags, topics, and graph for one subject's chunks."""
    return _build_subject_concepts(chunks, normalize_subject_id(subject_id))


def build_concepts(chunks: list[Chunk]) -> tuple[list[Chunk], dict, dict]:
    """Build subject-isolated concepts, topics, and dependency graphs from chunks."""
    groups: dict[str, list[Chunk]] = {}
    for c in chunks:
        c.subject_id = normalize_subject_id(c.subject_id)
        groups.setdefault(c.subject_id, []).append(c)

    all_concepts: dict[str, dict] = {}
    all_topics: list[dict] = []
    all_edges: list[list[str]] = []

    for subject_id, subject_chunks in groups.items():
        _, subject_concepts, subject_graph = _build_subject_concepts(
            subject_chunks, subject_id
        )
        all_concepts.update(subject_concepts)
        all_topics.extend(subject_graph["topics"])
        all_edges.extend(subject_graph["edges"])

    # Preserve teaching order: topic order within each subject, subjects in input order.
    graph_dict = {
        "topics": all_topics,
        "edges": all_edges,
        "subject_ids": list(groups.keys()),
    }

    print("\n--- Concept & Graph Summary ---")
    print(f"Subjects                  : {len(groups)} ({', '.join(groups.keys())})")
    print(f"Total Canonical Concepts  : {len(all_concepts)}")
    print(f"Total Topics              : {len(all_topics)}")
    print(f"Total Prerequisite Edges  : {len(all_edges)}")
    print("--------------------------------\n")

    return chunks, all_concepts, graph_dict


if __name__ == "__main__":
    print("concepts.py syntax & imports: PASS")
