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


# Overly generic single-word labels that add noise instead of a real concept.
NOISE_CONCEPTS = {
    "example", "examples", "reaction", "reactions", "base", "bases",
    "mechanism", "mechanisms", "substitution", "substitutions",
    "oxygen", "carbon", "stability",
}

_MATH_SUBJECT_IDS = {
    "calculus", "math", "mathematics", "algebra", "pre_calculus",
    "precalculus", "linear_algebra", "statistics", "probability",
}
_MATH_UTILITY_SLUGS = {
    "partial_fractions", "partial_fraction", "partial_fraction_decomposition",
    "polynomial_division", "integration_by_parts", "trigonometric_substitution",
    "common_denominator", "long_division", "correlation_coefficient",
    "least_squares_fit", "least_squares", "linear_regression", "standard_deviation",
}
_SMALL_WORDS = {
    "a", "an", "and", "as", "at", "but", "by", "for", "from", "in",
    "into", "of", "on", "or", "the", "to", "via", "vs", "with",
}
_ACRONYM_CASE = {
    "sn1": "SN1", "sn2": "SN2", "e1": "E1", "e2": "E2",
    "ph": "pH", "pka": "pKa", "nmr": "NMR", "ir": "IR", "uv": "UV",
    "dna": "DNA", "rna": "RNA", "atp": "ATP",
}


def _cap_part(part: str) -> str:
    low = part.lower()
    if low in _ACRONYM_CASE:
        return _ACRONYM_CASE[low]
    if low == "β":
        return "β"
    m = re.match(r"^(.+)'s$", low)
    if m:
        return _cap_part(m.group(1)) + "'s"
    return low[:1].upper() + low[1:]


def normalize_concept_name(raw: str) -> str:
    """Normalize extracted concept labels for display and stable slugs."""
    s = re.sub(r"\s+", " ", (raw or "").replace("_", " ")).strip()
    if not s:
        return ""
    # Possessive casing produced by naive .title() (Zaitsev'S -> Zaitsev's).
    s = re.sub(r"(?i)([A-Za-z])['’]s\b", r"\1's", s)
    # ASCII Greek labels from extraction/OCR: B-elimination -> β-elimination, etc.
    s = re.sub(r"(?i)\bbeta\s*-\s*elimination\b", "β-elimination", s)
    s = re.sub(r"(?i)\bbeta\s+hydrogen\b", "β-hydrogen", s)
    s = re.sub(r"(?i)\bb\s*-\s*elimination\b", "β-elimination", s)
    s = re.sub(r"(?i)\bb\s+hydrogen\b", "β-hydrogen", s)
    words = s.split(" ")
    out: list[str] = []
    for i, word in enumerate(words):
        low = word.lower()
        if 0 < i < len(words) - 1 and low in _SMALL_WORDS:
            out.append(low)
        else:
            out.append("-".join(_cap_part(part) for part in word.split("-")))
    return " ".join(out)


def is_noise_concept(name: str) -> bool:
    low = (name or "").strip().lower()
    return low in NOISE_CONCEPTS


def is_incidental_math(name: str, subject_id: str = "") -> bool:
    """Filter generic math tools from non-math subjects (e.g. Partial Fractions in Photochem)."""
    if not subject_id:
        return False
    if normalize_subject_id(subject_id) in _MATH_SUBJECT_IDS:
        return False
    return slug(name) in _MATH_UTILITY_SLUGS


# ------------------------------------------------------------------ #
# Pass 1: Extract concepts
# ------------------------------------------------------------------ #

def _pass1_extract(
    chunks: list[Chunk], subject_id: str = "",
) -> tuple[dict[int, list[ConceptItem]], list[tuple[str, str]]]:
    """Batched extraction of 5 chunks per LLM call."""
    chunk_concepts: dict[int, list[ConceptItem]] = defaultdict(list)
    raw_edges: list[tuple[str, str]] = []
    subject_label = subject_id.replace("_", " ") if subject_id else "the subject"

    batch_size = 5
    for start_idx in range(0, len(chunks), batch_size):
        batch = chunks[start_idx : start_idx + batch_size]
        excerpts_text = ""
        for i, c in enumerate(batch, start=1):
            excerpts_text += f"\n--- Excerpt {i} ({c.type}, {c.source_title}) ---\n{c.text[:800]}\n"

        prompt = (
            f"Subject: {subject_label}\n"
            "For each numbered course excerpt, return JSON:\n"
            '{"items":[{"i":1,"concepts":[{"name":"...","has_formula":true|false}],'
            '"prerequisites":[["prerequisite","dependent"],...]}]}\n'
            'Rules: use short standard textbook names (e.g. "entropy", not "the entropy of the system").\n'
            "2-4 concepts per excerpt. Only list prerequisites that are clearly required to understand the concept. "
            'Edge direction is strict: ["prerequisite","dependent"] means the prerequisite MUST be understood BEFORE the dependent concept.\n'
            "Extract only core concepts taught in this subject. Ignore generic headings/words "
            "(examples, reaction, base, mechanism, substitution, oxygen, carbon, stability) and "
            "incidental math utilities used only as calculation tools (for example partial fractions "
            "inside a chemistry or photochemistry subject).\n"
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
    subject_id: str = "",
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """Normalize, filter, embed, and cluster concept names into canonical forms."""
    if not all_raw_concepts:
        # Fallback if no concepts extracted
        return {}, {}

    surface_counts: Counter[str] = Counter()
    formula_map: dict[str, bool] = defaultdict(bool)
    raw_to_clean: dict[str, str] = {}
    for c in all_raw_concepts:
        raw = (c.name or "").strip()
        if not raw:
            continue
        name_clean = normalize_concept_name(raw)
        if not name_clean or is_noise_concept(name_clean) or is_incidental_math(name_clean, subject_id):
            continue
        raw_to_clean[raw] = name_clean
        raw_to_clean[raw.lower()] = name_clean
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
        for raw, clean in raw_to_clean.items():
            if clean in members:
                name_to_canonical_id[raw] = c_id
                name_to_canonical_id[raw.lower()] = c_id

        canonical_concepts[c_id] = {
            "name": canonical_name,
            "has_formula": has_formula,
            "topic": None,
            "chunk_ids": [],
        }

    return name_to_canonical_id, canonical_concepts


# ------------------------------------------------------------------ #
# Pass 3: Topics grouping (batched, scales to any number of concepts)
# ------------------------------------------------------------------ #

TOPIC_BATCH_SIZE = 28
MAX_TOPIC_RETRY_DEPTH = 2
MAX_TOPICS = 10
FALLBACK_TOPIC_GROUP_SIZE = 5

PREREQ_BATCH_SIZE = 20
CROSS_TOPIC_BATCH_SIZE = 16
MAX_PREREQ_RETRY_DEPTH = 2
MAX_RAW_HUB_FANOUT = 4
MAX_HUB_FANOUT = 6
LLM_EDGE_WEIGHT = 3


def _concept_lookup(canonical_concepts: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Map ids, names, normalized names and slugs to canonical concept ids."""
    lookup: dict[str, str] = {}
    for cid, data in canonical_concepts.items():
        name = str(data.get("name") or "").strip()
        lookup[cid] = cid
        lookup[cid.lower()] = cid
        if name:
            lookup[name] = cid
            lookup[name.lower()] = cid
            norm = normalize_concept_name(name)
            lookup[norm] = cid
            lookup[norm.lower()] = cid
            lookup[slug(norm)] = cid
    return lookup


def _resolve_concept_id(
    raw: str,
    canonical_concepts: dict[str, dict[str, Any]],
    lookup: dict[str, str] | None = None,
) -> str | None:
    if not raw:
        return None
    lookup = lookup or _concept_lookup(canonical_concepts)
    text = str(raw).strip()
    if not text:
        return None
    norm = normalize_concept_name(text)
    for key in (text, text.lower(), norm, norm.lower(), slug(norm)):
        if key in lookup:
            return lookup[key]
    return None


def _fallback_topic_groups(
    names: list[str], lookup: dict[str, str]
) -> list[dict[str, Any]]:
    """Deterministic local grouping used only if the LLM fails after a smaller-batch retry."""
    topics: list[dict[str, Any]] = []
    for start in range(0, len(names), FALLBACK_TOPIC_GROUP_SIZE):
        group_names = names[start : start + FALLBACK_TOPIC_GROUP_SIZE]
        ids = []
        for name in group_names:
            cid = _resolve_concept_id(name, {}, lookup)
            if cid and cid not in ids:
                ids.append(cid)
        if not ids:
            continue
        title = f"{group_names[0]} and related ideas"
        topics.append({
            "id": slug(title),
            "name": title,
            "concepts": ids,
        })
    return topics


def _group_topic_batch(
    names: list[str],
    lookup: dict[str, str],
    depth: int = 0,
) -> list[dict[str, Any]]:
    """Ask the LLM to group one batch of concept names into coherent topics."""
    if not names:
        return []
    if len(names) == 1:
        cid = _resolve_concept_id(names[0], {}, lookup)
        if not cid:
            return []
        title = names[0]
        return [{"id": slug(title), "name": title, "concepts": [cid]}]

    prompt = (
        "Group these course concepts into coherent topics in pedagogical order.\n"
        'Return JSON: {"topics":[{"id":"slug","name":"Title","concepts":["concept name",...]}]}\n'
        "Use concise, reusable topic names that could apply to multiple batches of the same subject. "
        "Return between 2 and 5 topics for this batch. Every listed concept must appear in exactly one topic. "
        "Order topics in teaching order.\n"
        f"CONCEPTS:\n{json.dumps(names)}"
    )
    try:
        res: TopicsOut = chat_json(prompt, TopicsOut, role="gen", temperature=0.2)
        assigned: set[str] = set()
        topics: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        for indexed, topic in enumerate(res.topics, start=1):
            tid = slug(topic.id or topic.name or f"topic_{indexed}")
            title = (topic.name or tid).strip() or tid
            ids: list[str] = []
            for raw_name in topic.concepts:
                cid = _resolve_concept_id(raw_name, {}, lookup)
                if cid and cid not in assigned and cid not in ids:
                    ids.append(cid)
            if not ids:
                continue
            if tid in by_id:
                for cid in ids:
                    if cid not in by_id[tid]["concepts"]:
                        by_id[tid]["concepts"].append(cid)
                    assigned.add(cid)
            else:
                item = {"id": tid, "name": title, "concepts": ids}
                by_id[tid] = item
                topics.append(item)
                assigned.update(ids)
        if not topics:
            raise ValueError("LLM returned no assignable topics")
        missing = []
        for name in names:
            cid = _resolve_concept_id(name, {}, lookup)
            if cid and cid not in assigned:
                missing.append(name)
        if missing:
            if len(missing) < len(names):
                topics.extend(_group_topic_batch(missing, lookup, depth=depth))
            elif len(names) > 3 and depth < MAX_TOPIC_RETRY_DEPTH:
                mid = len(names) // 2
                topics = (
                    _group_topic_batch(names[:mid], lookup, depth=depth + 1)
                    + _group_topic_batch(names[mid:], lookup, depth=depth + 1)
                )
            else:
                topics.extend(_fallback_topic_groups(missing, lookup))
        return topics
    except Exception as exc:
        logger.warning(
            "Topic grouping LLM call failed for batch of %d concepts (depth %d): %s",
            len(names), depth, exc,
        )
        if len(names) > 3 and depth < MAX_TOPIC_RETRY_DEPTH:
            # Retry once/smaller: split the failed batch and try each half.
            mid = len(names) // 2
            return (
                _group_topic_batch(names[:mid], lookup, depth=depth + 1)
                + _group_topic_batch(names[mid:], lookup, depth=depth + 1)
            )
        return _fallback_topic_groups(names, lookup)


def _consolidate_topics(
    topics: list[dict[str, Any]], canonical_concepts: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Keep at most MAX_TOPICS coherent topics by merging overflow into the nearest kept topic."""
    if len(topics) <= MAX_TOPICS:
        return topics
    ranked = sorted(
        enumerate(topics),
        key=lambda item: (-len(item[1]["concepts"]), item[0]),
    )
    keep_pairs = sorted(ranked[:MAX_TOPICS], key=lambda item: item[0])
    drop_pairs = ranked[MAX_TOPICS:]
    kept = [item[1] for item in keep_pairs]
    try:
        dropped = [pair[1] for pair in drop_pairs]
        names = [t["name"] for t in kept] + [t["name"] for t in dropped]
        vectors = embed_texts(names)
        kept_vecs = vectors[: len(kept)]
        drop_vecs = vectors[len(kept):]
        for offset, (_, topic) in enumerate(drop_pairs):
            sims = np.dot(kept_vecs, drop_vecs[offset])
            best_idx = int(np.argmax(sims))
            target = kept[best_idx]
            for cid in topic["concepts"]:
                if cid not in target["concepts"]:
                    target["concepts"].append(cid)
    except Exception:
        logger.warning("Topic consolidation similarity failed; merging overflow sequentially", exc_info=True)
        for _, topic in drop_pairs:
            target = kept[0]
            for cid in topic["concepts"]:
                if cid not in target["concepts"]:
                    target["concepts"].append(cid)
    return kept


def _pass3_topics(canonical_concepts: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Group canonical concepts into coherent topics via batched LLM calls."""
    if not canonical_concepts:
        return []

    lookup = _concept_lookup(canonical_concepts)
    names = [str(data.get("name") or cid) for cid, data in canonical_concepts.items()]

    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def merge_topics(batch_topics: list[dict[str, Any]]) -> None:
        for topic in batch_topics:
            tid = slug(topic.get("id") or topic.get("name") or "topic") or "topic"
            title = (topic.get("name") or tid).strip() or tid
            ids = []
            for raw_name in topic.get("concepts", []):
                cid = _resolve_concept_id(raw_name, canonical_concepts, lookup)
                if cid and cid not in ids:
                    ids.append(cid)
            if not ids:
                continue
            if tid in merged:
                target = merged[tid]
                for cid in ids:
                    if cid not in target["concepts"]:
                        target["concepts"].append(cid)
            else:
                merged[tid] = {"id": tid, "name": title, "order": len(order), "concepts": ids}
                order.append(tid)

    for start in range(0, len(names), TOPIC_BATCH_SIZE):
        batch = names[start : start + TOPIC_BATCH_SIZE]
        merge_topics(_group_topic_batch(batch, lookup))

    # Catch any concepts the model omitted, using a smaller follow-up batch.
    assigned = {cid for topic in merged.values() for cid in topic["concepts"]}
    missing = [
        name for cid, name in zip(canonical_concepts.keys(), names)
        if cid not in assigned
    ]
    if missing:
        merge_topics(_group_topic_batch(missing, lookup))

    topics_list = [merged[tid] for tid in order]
    topics_list = _consolidate_topics(topics_list, canonical_concepts)
    topics_list.sort(key=lambda t: t["order"])
    if not topics_list:
        # Last-resort deterministic grouping; never collapse a large subject to one bucket unless it is tiny.
        topics_list = _fallback_topic_groups(names, lookup)

    assigned = set()
    cleaned: list[dict[str, Any]] = []
    for idx, topic in enumerate(topics_list, start=1):
        ids = []
        for cid in topic["concepts"]:
            if cid in canonical_concepts and cid not in assigned:
                ids.append(cid)
                assigned.add(cid)
        if not ids:
            continue
        tid = topic["id"]
        cleaned.append({"id": tid, "name": topic["name"], "order": idx})
        for cid in ids:
            canonical_concepts[cid]["topic"] = tid

    if not cleaned and canonical_concepts:
        # Safety net: if every topic was empty after filtering, keep concepts grouped, not dropped.
        fallback = _fallback_topic_groups(names, lookup)
        for idx, topic in enumerate(fallback, start=1):
            tid = topic["id"]
            cleaned.append({"id": tid, "name": topic["name"], "order": idx})
            for cid in topic["concepts"]:
                if cid in canonical_concepts:
                    canonical_concepts[cid]["topic"] = tid

    # Assign any concept still without a topic to the first topic.
    if cleaned:
        first_tid = cleaned[0]["id"]
        for data in canonical_concepts.values():
            if data.get("topic") is None:
                data["topic"] = first_tid
    return cleaned


# ------------------------------------------------------------------ #
# Pass 4: Prerequisites DAG
# ------------------------------------------------------------------ #

def _ask_prereq_edges(
    concept_ids: list[str],
    context_label: str,
    canonical_concepts: dict[str, dict[str, Any]],
    lookup: dict[str, str],
    depth: int = 0,
) -> list[tuple[str, str]]:
    """Ask the LLM for directed prerequisite edges among a bounded concept batch."""
    if len(concept_ids) < 2:
        return []
    allowed = set(concept_ids)
    names = [canonical_concepts[cid]["name"] for cid in concept_ids]
    prompt = (
        f"Context: {context_label}\n"
        f"Concepts:\n{json.dumps(names)}\n"
        "List essential prerequisite relationships among these concepts. "
        "Edge direction is strict: [\"prerequisite\", \"dependent\"] means the prerequisite MUST be "
        "understood BEFORE the dependent concept. Never reverse the arrow order. "
        "Only include relationships genuinely required to understand the dependent concept; "
        "usually 0-2 prerequisites per concept. Avoid weak associations and do not make one concept "
        "a prerequisite for everything.\n"
        'Return JSON: {"edges":[["prerequisite","dependent"],...]}'
    )
    try:
        res: PrereqEdgesOut = chat_json(prompt, PrereqEdgesOut, role="gen", temperature=0.15)
        out: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for edge in res.edges:
            if not isinstance(edge, (list, tuple)) or len(edge) != 2:
                continue
            p_id = _resolve_concept_id(str(edge[0]), canonical_concepts, lookup)
            c_id = _resolve_concept_id(str(edge[1]), canonical_concepts, lookup)
            if p_id and c_id and p_id != c_id and p_id in allowed and c_id in allowed:
                pair = (p_id, c_id)
                if pair not in seen:
                    seen.add(pair)
                    out.append(pair)
        return out
    except Exception as exc:
        logger.warning(
            "Prerequisite extraction failed for %s (%d concepts, depth %d): %s",
            context_label, len(concept_ids), depth, exc,
        )
        if len(concept_ids) > 4 and depth < MAX_PREREQ_RETRY_DEPTH:
            mid = len(concept_ids) // 2
            return (
                _ask_prereq_edges(concept_ids[:mid], context_label, canonical_concepts, lookup, depth + 1)
                + _ask_prereq_edges(concept_ids[mid:], context_label, canonical_concepts, lookup, depth + 1)
            )
        return []


def _pass4_prerequisites(
    raw_edges: list[tuple[str, str]],
    name_to_cid: dict[str, str],
    canonical_concepts: dict[str, dict[str, Any]],
    topics_list: list[dict[str, Any]],
) -> list[tuple[str, str]]:
    """Build a bounded, directed acyclic prerequisite graph."""
    lookup = _concept_lookup(canonical_concepts)
    if name_to_cid:
        for raw_name, cid in name_to_cid.items():
            if cid in canonical_concepts and raw_name:
                lookup.setdefault(str(raw_name), cid)
                lookup.setdefault(str(raw_name).lower(), cid)

    raw_counts: Counter[tuple[str, str]] = Counter()
    for prereq_name, concept_name in raw_edges:
        p_id = _resolve_concept_id(prereq_name, canonical_concepts, lookup)
        c_id = _resolve_concept_id(concept_name, canonical_concepts, lookup)
        if p_id and c_id and p_id != c_id:
            raw_counts[(p_id, c_id)] += 1

    # Cap raw co-occurrence fan-out per prerequisite so one hub never becomes a flat star.
    edge_counts: Counter[tuple[str, str]] = Counter()
    raw_by_source: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for (u, v), count in raw_counts.items():
        raw_by_source[u].append((count, v))
    for u, targets in raw_by_source.items():
        targets.sort(key=lambda item: (-item[0], item[1]))
        for count, v in targets[:MAX_RAW_HUB_FANOUT]:
            edge_counts[(u, v)] += count

    # Batched per-topic prerequisite extraction.
    for topic in topics_list:
        tid = topic["id"]
        member_ids = [
            cid for cid, cdata in canonical_concepts.items()
            if cdata.get("topic") == tid
        ]
        for start in range(0, len(member_ids), PREREQ_BATCH_SIZE):
            batch = member_ids[start : start + PREREQ_BATCH_SIZE]
            for pair in _ask_prereq_edges(
                batch, f"Topic '{topic.get('name', tid)}'", canonical_concepts, lookup,
            ):
                edge_counts[pair] += LLM_EDGE_WEIGHT

    # Lightweight cross-topic pass over top-level concepts (those with no intra-topic prerequisite).
    if len(topics_list) > 1:
        top_ids: list[str] = []
        seen_top: set[str] = set()
        for topic in topics_list:
            tid = topic["id"]
            members = [
                cid for cid, cdata in canonical_concepts.items()
                if cdata.get("topic") == tid
            ]
            if not members:
                continue
            top = [
                cid for cid in members
                if not any(
                    (other, cid) in edge_counts
                    for other in members if other != cid
                )
            ]
            if not top:
                top = members[:2]
            for cid in top[:3]:
                if cid not in seen_top:
                    seen_top.add(cid)
                    top_ids.append(cid)
        for start in range(0, len(top_ids), CROSS_TOPIC_BATCH_SIZE):
            batch = top_ids[start : start + CROSS_TOPIC_BATCH_SIZE]
            for pair in _ask_prereq_edges(
                batch, "Cross-topic links among top-level concepts", canonical_concepts, lookup,
            ):
                if canonical_concepts[pair[0]].get("topic") != canonical_concepts[pair[1]].get("topic"):
                    edge_counts[pair] += LLM_EDGE_WEIGHT

    # Cap final single-node hub fan-out (keeping strongest / LLM-confirmed relationships).
    final_counts: Counter[tuple[str, str]] = Counter()
    by_source: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for (u, v), weight in edge_counts.items():
        if u in canonical_concepts and v in canonical_concepts and u != v:
            by_source[u].append((weight, v))
    for u, targets in by_source.items():
        targets.sort(key=lambda item: (-item[0], item[1]))
        for weight, v in targets[:MAX_HUB_FANOUT]:
            final_counts[(u, v)] = weight

    # Build networkx DiGraph and ensure DAG (break cycles by weakest edge).
    G = nx.DiGraph()
    for cid in canonical_concepts:
        G.add_node(cid)

    for (u, v), count in sorted(final_counts.items()):
        G.add_edge(u, v, weight=count)

    while not nx.is_directed_acyclic_graph(G):
        try:
            cycle = nx.find_cycle(G, orientation="original")
            min_edge = min(
                cycle,
                key=lambda e: (G[e[0]][e[1]].get("weight", 1), e[0], e[1]),
            )
            G.remove_edge(min_edge[0], min_edge[1])
            logger.info("Cycle broken: removed edge (%s -> %s)", min_edge[0], min_edge[1])
        except Exception:
            break

    return sorted(G.edges())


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
    chunk_raw_map, raw_edges = _pass1_extract(chunks, subject_id=subject_id)

    all_raw_concepts = [c for c_list in chunk_raw_map.values() for c in c_list]

    logger.info("Canonicalizing %d raw concepts for subject=%s...", len(all_raw_concepts), subject_id)
    name_to_cid, canonical_concepts = _pass2_canonicalize(all_raw_concepts, subject_id=subject_id)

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


def cleanup_existing_concepts(subject_id: str | None = None) -> dict:
    """Normalize names and drop noise/incidental math from already-stored index data.

    Idempotent startup hygiene for data extracted by older versions; keeps concept ids
    stable for renamed concepts so mastery and history are preserved.
    """
    from app.config import settings
    from app.ingestion.common import load_chunks, write_chunks

    concepts_path = settings.CONCEPTS_PATH
    graph_path = settings.GRAPH_PATH
    chunks_path = settings.CHUNKS_PATH
    if not concepts_path.exists():
        return {"renamed": 0, "removed": 0, "chunks_updated": 0}

    try:
        all_concepts: dict[str, dict] = json.loads(concepts_path.read_text(encoding="utf-8"))
    except Exception:
        return {"renamed": 0, "removed": 0, "chunks_updated": 0}
    try:
        graph: dict[str, Any] = (
            json.loads(graph_path.read_text(encoding="utf-8")) if graph_path.exists()
            else {"topics": [], "edges": [], "subject_ids": []}
        )
    except Exception:
        graph = {"topics": [], "edges": [], "subject_ids": []}

    target_subject = normalize_subject_id(subject_id) if subject_id else None
    renamed = 0
    removed_ids: set[str] = set()
    for cid, cdata in list(all_concepts.items()):
        sid = cdata.get("subject_id") or ""
        if target_subject and sid != target_subject:
            continue
        old_name = str(cdata.get("name", ""))
        new_name = normalize_concept_name(old_name)
        if not new_name or is_noise_concept(new_name) or is_incidental_math(new_name, sid):
            removed_ids.add(cid)
            continue
        if new_name != old_name:
            cdata["name"] = new_name
            renamed += 1
    for cid in removed_ids:
        all_concepts.pop(cid, None)

    changed_chunks = False
    chunks: list[Chunk] = load_chunks(chunks_path) if chunks_path.exists() else []
    if removed_ids:
        for chunk in chunks:
            if target_subject and chunk.subject_id != target_subject:
                continue
            new_ids = [cid for cid in chunk.concept_ids if cid not in removed_ids]
            if new_ids != chunk.concept_ids:
                chunk.concept_ids = new_ids
                if not new_ids:
                    chunk.topic = None
                changed_chunks = True
        used_topics = {
            cdata.get("topic") for cdata in all_concepts.values() if cdata.get("topic")
        }
        graph["edges"] = [
            [u, v] for u, v in graph.get("edges", [])
            if u in all_concepts and v in all_concepts
        ]
        # Keep a subject's topic entries only while some concept still uses them.
        if target_subject:
            graph["topics"] = [
                t for t in graph.get("topics", [])
                if t.get("subject_id") != target_subject or t.get("id") in used_topics
            ]
            if not any(cdata.get("subject_id") == target_subject for cdata in all_concepts.values()):
                graph["subject_ids"] = [
                    s for s in graph.get("subject_ids", []) if s != target_subject
                ]
        else:
            graph["topics"] = [
                t for t in graph.get("topics", []) if t.get("id") in used_topics
            ]

    if renamed or removed_ids:
        tmp = concepts_path.with_name(concepts_path.name + ".tmp")
        tmp.write_text(json.dumps(all_concepts, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(concepts_path)
    if removed_ids:
        tmp = graph_path.with_name(graph_path.name + ".tmp")
        tmp.write_text(json.dumps(graph, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(graph_path)
    if changed_chunks and chunks_path.exists():
        write_chunks(chunks, chunks_path)
    if renamed or removed_ids:
        logger.info(
            "Concept cleanup: renamed=%d removed=%d chunks_updated=%d",
            renamed, len(removed_ids), len(chunks) if changed_chunks else 0,
        )
    return {"renamed": renamed, "removed": len(removed_ids),
            "chunks_updated": len(chunks) if changed_chunks else 0}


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
