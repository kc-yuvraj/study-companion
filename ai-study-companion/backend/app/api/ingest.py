"""
app/api/ingest.py
POST /ingest  — multipart upload + background ingestion job.
GET  /ingest/{job_id} — poll job status.
GET  /library  — list uploaded source files.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import secrets
import shutil
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile

from app.config import settings
from app.schemas import JobOut, Chunk
from app.ingestion.common import load_chunks, title_from_filename, write_chunks
from app.subjects import normalize_subject_id

router = APIRouter()
logger = logging.getLogger(__name__)

# In-memory job store (sufficient for single-server deployment)
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
# Serialize read-merge-write of chunks/concepts/graph and index rebuilds across upload jobs.
_ingest_lock = threading.Lock()
_qseed_lock = threading.RLock()
_qseed_inflight: set[str] = set()
# Bumped on every upload/delete for a subject so a stale seed thread aborts before inserting.
_subject_generation: dict[str, int] = {}

_JOB_TTL_SECONDS = 60 * 60
_MAX_FINISHED_JOBS = 100

SUPPORTED_EXTS = {".pdf", ".pptx", ".mp4", ".mkv", ".webm", ".png", ".jpg", ".jpeg"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg"}


def _set_job(job_id: str, **kwargs: Any) -> None:
    now = time.time()
    with _jobs_lock:
        if job_id not in _jobs:
            _jobs[job_id] = {"created_at": now}
        job = _jobs[job_id]
        job.update(kwargs)
        job["updated_at"] = now
        if kwargs.get("status") in ("done", "error"):
            job["finished_at"] = now
        elif "status" in kwargs:
            job.pop("finished_at", None)


def _prune_jobs() -> None:
    """Drop old/finished ingestion job records so the in-memory store stays bounded."""
    now = time.time()
    with _jobs_lock:
        finished = [
            (jid, job) for jid, job in _jobs.items()
            if job.get("status") in ("done", "error")
        ]
        for jid, job in finished:
            finished_at = float(job.get("finished_at") or job.get("updated_at") or 0)
            if now - finished_at > _JOB_TTL_SECONDS:
                _jobs.pop(jid, None)
        finished = [
            (jid, job) for jid, job in _jobs.items()
            if job.get("status") in ("done", "error")
        ]
        if len(finished) > _MAX_FINISHED_JOBS:
            finished.sort(
                key=lambda item: float(
                    item[1].get("finished_at") or item[1].get("updated_at") or 0
                )
            )
            for jid, _ in finished[: len(finished) - _MAX_FINISHED_JOBS]:
                _jobs.pop(jid, None)


def _bump_subject_generation(subject_id: str) -> int:
    with _qseed_lock:
        generation = _subject_generation.get(subject_id, 0) + 1
        _subject_generation[subject_id] = generation
        return generation


def _current_subject_generation(subject_id: str) -> int:
    with _qseed_lock:
        return _subject_generation.get(subject_id, 0)


def _seed_is_current(
    subject_id: str,
    generation: int | None,
    concept_ids: list[str],
    source_chunk_ids: list[str] | None = None,
) -> bool:
    """Confirm the subject/concepts/source chunks still exist before inserting seeded questions."""
    if generation is not None and _current_subject_generation(subject_id) != generation:
        return False
    try:
        current_chunks = load_chunks(settings.CHUNKS_PATH) if settings.CHUNKS_PATH.exists() else []
    except Exception:
        return False
    subject_chunks = [c for c in current_chunks if c.subject_id == subject_id]
    if not subject_chunks:
        return False
    current_chunk_ids = {c.id for c in subject_chunks}
    if source_chunk_ids and not all(sid in current_chunk_ids for sid in source_chunk_ids):
        return False
    if concept_ids:
        concepts_path = settings.CONCEPTS_PATH
        if concepts_path.exists():
            try:
                stored_concepts = json.loads(concepts_path.read_text(encoding="utf-8"))
            except Exception:
                stored_concepts = {}
            if not any(cid in stored_concepts for cid in concept_ids) and not any(
                cid in chunk.concept_ids for chunk in subject_chunks for cid in concept_ids
            ):
                return False
        elif not any(cid in chunk.concept_ids for chunk in subject_chunks for cid in concept_ids):
            return False
    return True


def _validate_resource_filename(filename: str) -> None:
    if (
        not filename
        or filename in (".", "..")
        or "/" in filename
        or "\\" in filename
        or ".." in filename
        or filename != Path(filename).name
    ):
        raise HTTPException(status_code=400, detail="Invalid resource filename.")


def _ingest_image(image_path: Path, filename: str, subject_id: str) -> list[Chunk]:
    """Caption an uploaded image with the vision model and return one figure chunk."""
    from app.ingestion.figures import caption_image
    from app.llm import llm_available

    if not llm_available("vision"):
        raise ValueError(
            "Image notes need a vision model. Configure VISION_API_KEY and VISION_MODEL "
            "(for example the Gemini AI Studio OpenAI-compatible endpoint) in backend/.env. "
            "PDFs, slides, and text resources still work without vision."
        )

    media_folder = settings.MEDIA_DIR / "uploads"
    media_folder.mkdir(parents=True, exist_ok=True)
    stored_name = f"{secrets.token_hex(4)}_{filename}"
    media_copy = media_folder / stored_name
    shutil.copy2(image_path, media_copy)

    chunk = caption_image(
        image_path=str(media_copy),
        source=filename,
        source_title=Path(filename).stem.replace("_", " ").title(),
        location={"image": 1},
        hint=f"Uploaded course image: {filename}",
        subject_id=subject_id,
    )
    if chunk is None:
        try:
            media_copy.unlink(missing_ok=True)
        except Exception:
            pass
        raise ValueError(
            "No readable text or educational content could be extracted from this image. "
            "Check that the image is clear and that a vision model is configured."
        )
    chunk.image_path = f"uploads/{stored_name}"
    return [chunk]


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


_FALLBACK_STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "at", "by", "for",
    "with", "from", "as", "is", "are", "was", "were", "be", "been", "being", "it", "its",
    "this", "that", "these", "those", "he", "she", "his", "her", "they", "them", "their",
    "we", "our", "you", "your", "me", "him", "who", "whom", "which", "what", "when",
    "where", "why", "how", "all", "any", "both", "few", "many", "some", "such", "only",
    "own", "same", "so", "than", "too", "very", "can", "will", "just", "should", "now",
    "then", "there", "here", "up", "out", "off", "above", "between", "do", "does", "did",
    "doing", "has", "had", "having", "no", "nor", "am", "my",
    "about", "after", "again", "against", "almost", "along", "already", "also", "although",
    "always", "among", "another", "answer", "around", "asked", "away", "because", "became",
    "before", "began", "begin", "behind", "being", "below", "beside", "between", "both",
    "came", "cannot", "chapter", "could", "did", "does", "done", "down", "during", "each",
    "either", "else", "even", "ever", "every", "everything", "example", "explain", "figure",
    "first", "found", "from", "further", "gave", "gets", "going", "good", "grade", "great",
    "hand", "have", "having", "here", "herself", "himself", "however", "into", "itself",
    "just", "keep", "know", "last", "later", "least", "lesson", "less", "like", "line",
    "lines", "little", "made", "make", "many", "maybe", "mean", "more", "most", "much",
    "must", "near", "need", "never", "next", "none", "nothing", "often", "once", "only",
    "other", "ought", "over", "page", "part", "passage", "people", "perhaps", "place",
    "question", "quite", "rather", "read", "really", "right", "said", "same", "saw", "say",
    "section", "see", "seem", "seen", "several", "shall", "should", "show", "since", "some",
    "something", "still", "story", "such", "take", "taken", "tell", "text", "than", "that",
    "their", "them", "then", "there", "these", "they", "thing", "think", "this", "those",
    "though", "three", "through", "time", "title", "told", "took", "toward", "under",
    "until", "upon", "used", "using", "very", "want", "well", "went", "were", "what",
    "when", "where", "which", "while", "who", "whole", "whose", "will", "with", "within",
    "without", "word", "words", "would", "write", "your", "yourself",
}

# Common adjectives/adverbs/function-y words that are rarely useful as standalone concepts.
# Kept separate from stopwords so phrases such as "White Rabbit" stay intact.
_FALLBACK_WEAK_WORDS = {
    "suddenly", "slowly", "quickly", "little", "large", "small", "long", "short", "good",
    "bad", "old", "new", "young", "great", "high", "low", "deep", "near", "far", "early",
    "late", "white", "black", "red", "blue", "green", "yellow", "dark", "light", "happy",
    "sad", "quite", "rather", "really", "almost", "enough", "something", "nothing",
    "anything", "everything", "someone", "anyone", "everyone", "towards", "across",
    "behind", "beneath", "beside", "beyond", "around", "among", "inside", "outside",
    "away", "back", "down", "again", "once", "twice", "soon", "later", "here", "where",
    "would", "could", "should", "might", "shall", "whether", "every", "another", "other",
    "others", "different", "several", "hundred", "thousand", "four", "five", "six",
    "seven", "eight", "nine", "ten", "sentence", "paragraph", "author", "morning",
    "evening", "night", "day", "time", "place", "thing", "things", "mother", "father",
    "sister", "brother", "friend", "children", "child", "actually", "indeed", "together",
    "further", "instead", "dioxide",
}


_FALLBACK_VERBS = {
    "started", "start", "starts", "sat", "sit", "sits", "looked", "look", "looks", "took",
    "take", "takes", "saw", "see", "sees", "said", "say", "says", "ran", "run", "runs",
    "went", "go", "goes", "came", "come", "comes", "began", "begin", "begins", "found",
    "find", "finds", "heard", "hear", "felt", "feel", "knew", "know", "thought", "think",
    "made", "make", "makes", "gave", "give", "gives", "told", "tell", "asked", "ask",
    "answered", "turned", "opened", "closed", "jumped", "fell", "fall", "falls", "stood",
    "stand", "walked", "hurried", "called", "laughed", "cried", "smiled", "waited",
    "wondered", "seemed", "happened", "happens", "occurred", "occurs", "uses", "use",
    "used", "produces", "produce", "converts", "convert", "releases", "release", "splits",
    "split", "absorbs", "absorb", "affects", "affect", "becomes", "become", "requires",
    "require", "enters", "enter", "contains", "contain", "includes", "include", "plays",
    "forms", "form", "shows", "show", "means", "mean", "allows", "allow", "causes",
    "cause", "helps", "help", "works", "work", "changes", "change", "moves", "move",
    "grows", "grow", "lives", "live", "dies", "die", "keeps", "keep", "leaves", "leave",
}


def _without_leading_heading(text: str) -> str:
    """Drop a standalone title line at the top of a page chunk before mining concepts."""
    lines = [line.strip() for line in (text or "").split("\n") if line.strip()]
    if not lines:
        return ""
    first = lines[0]
    words = first.split()
    alpha = re.findall(r"[A-Za-z][A-Za-z'-]*", first)
    cap_ratio = sum(1 for w in alpha if w[:1].isupper()) / max(1, len(alpha))
    if len(words) <= 12 and not re.search(r"[.!?]$", first) and (cap_ratio >= 0.5 or ":" in first):
        lines = lines[1:]
    return "\n".join(lines)


def _fallback_content_concepts(subject_chunks: list[Chunk], subject_id: str) -> list[dict[str, Any]]:
    """Derive a handful of content-based concept names without an LLM.

    Proper-noun phrases and repeated salient terms (excluding filename/title tokens) are
    preferred over the document title so an uploaded chapter produces actual study topics
    instead of a single concept named after the file.
    """
    if not subject_chunks:
        return []
    from app.ingestion.concepts import is_incidental_math, is_noise_concept, normalize_concept_name, slug
    from app.services.text_match import semantic_terms

    title_tokens: set[str] = set()
    for chunk in subject_chunks:
        for field in (chunk.source_title or "", Path(chunk.source.rsplit("/", 1)[-1]).stem):
            title_tokens |= {w.lower() for w in re.findall(r"[A-Za-z0-9]+", field)}
    generic_title_tokens = {"chapter", "grade", "unit", "lesson", "part", "book", "notes", "pdf", "doc", "final", "draft", "copy", "class"}

    phrase_counts: Counter[str] = Counter()
    phrase_display: dict[str, Counter[str]] = defaultdict(Counter)
    phrase_chunks: dict[str, set[int]] = defaultdict(set)
    word_counts: Counter[str] = Counter()
    word_display: dict[str, Counter[str]] = defaultdict(Counter)
    word_chunks: dict[str, set[int]] = defaultdict(set)
    mid_cap_counts: Counter[str] = Counter()

    for idx, chunk in enumerate(subject_chunks):
        text = _without_leading_heading(chunk.text or "")
        # Capitalized multi-word phrases (spaces/tabs only: never merge across a line break).
        for match in re.finditer(r"\b([A-Z][a-z]{2,}(?:[ \t]+[A-Z][a-z]{2,}){0,2})\b", text):
            surface = re.sub(r"[ \t]+", " ", match.group(1)).strip()
            words = surface.lower().split()
            # Trim sentence-start words like "The" instead of discarding the whole phrase.
            while words and words[0] in _FALLBACK_STOPWORDS:
                words.pop(0)
            while words and words[-1] in _FALLBACK_STOPWORDS:
                words.pop()
            if not words or any(w in generic_title_tokens for w in words):
                continue
            surface = " ".join(surface.split()[-len(words):])
            key = " ".join(words)
            if len(words) == 1:
                before = text[: match.start()].rstrip()
                if not before or before[-1] in '.!?"\n:;':
                    continue  # sentence-start capital, handled by the word loop below
            phrase_counts[key] += 1
            phrase_display[key][surface] += 1
            phrase_chunks[key].add(idx)
        # Proper noun + common noun inside a sentence, e.g. "Calvin cycle" -> "Calvin Cycle".
        for match in re.finditer(r"\b([A-Z][a-z]{2,})[ \t]+([a-z][a-z]{2,})\b", text):
            first_word, second_word = match.group(1), match.group(2)
            before = text[: match.start()].rstrip()
            if not before or before[-1] in '.!?"\n:;':
                continue
            if (
                first_word.lower() in _FALLBACK_STOPWORDS
                or second_word in _FALLBACK_STOPWORDS
                or second_word in _FALLBACK_WEAK_WORDS
                or second_word in _FALLBACK_VERBS
                or first_word.lower() in generic_title_tokens
                or second_word in generic_title_tokens
                or (first_word.lower() in title_tokens and second_word in title_tokens)
            ):
                continue
            surface = f"{first_word} {second_word[:1].upper()}{second_word[1:]}"
            key = f"{first_word.lower()} {second_word}"
            phrase_counts[key] += 1
            phrase_display[key][surface] += 1
            phrase_chunks[key].add(idx)
        for match in re.finditer(r"\b[A-Za-z][A-Za-z'-]{3,}\b", text):
            low = match.group(0).lower()
            if low in _FALLBACK_STOPWORDS or len(low) < 4:
                continue
            word_counts[low] += 1
            word_display[low][match.group(0)] += 1
            word_chunks[low].add(idx)
            if match.group(0)[:1].isupper():
                before = text[: match.start()].rstrip()
                if before and before[-1] not in '.!?"\n:;':
                    mid_cap_counts[low] += 1

    candidates: list[tuple[float, str, str]] = []  # (score, display_name, source_kind)
    for key, count in phrase_counts.items():
        words = key.split()
        # Skip phrases made only of filename words (e.g. "Alice Chapter"), but keep
        # real content phrases that merely share one title word.
        if all(w in title_tokens for w in words):
            continue
        if len(words) == 1 and (mid_cap_counts.get(key, 0) == 0 or key in _FALLBACK_WEAK_WORDS):
            continue
        doc_freq = len(phrase_chunks[key])
        multiword_bonus = 12.0 if len(words) > 1 else 0.0
        score = count * 1.6 + doc_freq * 1.8 + multiword_bonus
        surface = phrase_display[key].most_common(1)[0][0]
        candidates.append((score, surface, "phrase"))
    for low, count in word_counts.items():
        if low in title_tokens:
            # Filename words alone are not reliable concepts (avoids "Alice Chapter" style labels).
            continue
        if low in _FALLBACK_WEAK_WORDS and mid_cap_counts.get(low, 0) == 0:
            continue
        if mid_cap_counts.get(low, 0) == 0 and count < 3:
            # Lowercase word must recur across the material to be a meaningful concept.
            continue
        doc_freq = len(word_chunks[low])
        score = count * 1.2 + doc_freq * 1.5 + (2.0 if mid_cap_counts.get(low, 0) else 0.0)
        surfaces = word_display[low]
        # Prefer a proper-noun surface form when the word is capitalized mid-sentence.
        surface = (
            phrase_display[low].most_common(1)[0][0]
            if mid_cap_counts.get(low, 0) and low in phrase_display
            else surfaces.most_common(1)[0][0]
        )
        candidates.append((score, surface, "word"))

    candidates.sort(key=lambda item: (-item[0], item[1]))
    if len(subject_chunks) <= 1:
        max_concepts = 2
    else:
        max_concepts = min(6, max(2, math.ceil(len(subject_chunks) * 0.55)))
    chosen: list[tuple[str, str]] = []  # (display name, kind)
    chosen_terms: list[set[str]] = []
    for score, surface, kind in candidates:
        name = normalize_concept_name(surface)
        if not name or len(name) > 60 or is_noise_concept(name) or is_incidental_math(name, subject_id):
            continue
        terms = semantic_terms(name)
        if not terms:
            continue
        # Avoid near-duplicates such as "White Rabbit" and "Rabbit".
        if any(terms <= existing or existing <= terms for existing in chosen_terms):
            continue
        if kind == "word" and any(terms <= semantic_terms(prev_name) for prev_name, _ in chosen):
            continue
        chosen.append((name, kind))
        chosen_terms.append(terms)
        if len(chosen) >= max_concepts:
            break
    if not chosen:
        # Very short/odd upload: fall back to the most salient cleaned words in the text.
        combined = " ".join(c.text for c in subject_chunks)
        top = semantic_terms(combined)
        if not top:
            return []
        chosen = [(normalize_concept_name(w.replace("_", " ")), "word") for w in sorted(top)[:2]]
        chosen = [(name, kind) for name, kind in chosen if name]
        chosen_terms = [semantic_terms(name) for name, _ in chosen]
        if not chosen:
            return []

    # Assign chunks to concepts by phrase/token overlap (max 2 concepts per chunk).
    assignment: list[list[str]] = [[] for _ in subject_chunks]
    counts = [0] * len(chosen)
    for idx, chunk in enumerate(subject_chunks):
        text_low = (chunk.text or "").lower()
        chunk_terms = semantic_terms(chunk.text or "")
        scored: list[tuple[float, int]] = []
        for ci, (name, _) in enumerate(chosen):
            phrase = name.lower()
            exact = bool(re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text_low))
            terms = chosen_terms[ci]
            shared = len(terms & chunk_terms)
            if exact or shared:
                score = (2.0 if exact else 0.0) + shared
                scored.append((score, ci))
        scored.sort(key=lambda item: (-item[0], item[1]))
        picked: list[str] = []
        for _, ci in scored:
            terms = chosen_terms[ci]
            shared = len(terms & chunk_terms)
            exact = chosen[ci][0].lower() in text_low
            if not exact and shared < math.ceil(len(terms) * 0.5):
                continue
            picked.append(f"{subject_id}__{slug(chosen[ci][0])}")
            counts[ci] += 1
            if len(picked) >= 2:
                break
        assignment[idx] = picked
    # Give every concept at least one chunk and tag leftover chunks with the best overlap
    # or the least-used concept.
    for idx, picked in enumerate(assignment):
        if picked:
            continue
        chunk_terms = semantic_terms(subject_chunks[idx].text or "")
        best_ci, best_overlap = 0, 0
        for ci, terms in enumerate(chosen_terms):
            overlap = len(terms & chunk_terms)
            if overlap > best_overlap:
                best_ci, best_overlap = ci, overlap
        if best_overlap == 0:
            best_ci = min(range(len(chosen)), key=lambda ci: counts[ci])
        assignment[idx] = [f"{subject_id}__{slug(chosen[best_ci][0])}"]
        counts[best_ci] += 1
    for ci, (_name, _) in enumerate(chosen):
        if counts[ci] == 0:
            idx = min(range(len(assignment)), key=lambda i: len(assignment[i]))
            assignment[idx] = [f"{subject_id}__{slug(chosen[ci][0])}"]
            counts[ci] += 1

    topic_id = f"{subject_id}__key_ideas"
    by_id: dict[str, list[int]] = defaultdict(list)
    for idx, picked in enumerate(assignment):
        for cid in picked:
            if idx not in by_id[cid]:
                by_id[cid].append(idx)
    out: list[dict[str, Any]] = []
    for name, _ in chosen:
        cid = f"{subject_id}__{slug(name)}"
        indices = by_id.get(cid, [])
        if not indices:
            continue
        combined = " ".join(subject_chunks[i].text or "" for i in indices)
        has_formula = bool(re.search(r"[=^]|\\frac|\bdelta\b|∫|∑|√", combined, re.IGNORECASE))
        out.append({
            "id": cid,
            "name": name,
            "has_formula": has_formula,
            "topic": topic_id,
            "chunk_ids": [subject_chunks[i].id for i in indices],
            "indices": indices,
        })
    return out


def _fallback_subject_concepts(
    subject_chunks: list[Chunk], subject_id: str
) -> tuple[dict[str, dict], dict]:
    """Deterministic content-derived concept/graph fallback when no live extraction is available."""
    from app.services.text_match import semantic_terms

    derived = _fallback_content_concepts(subject_chunks, subject_id)
    topic_id = f"{subject_id}__key_ideas"
    concepts: dict[str, dict] = {}
    assignment: list[list[str]] = [[] for _ in subject_chunks]
    for item in derived:
        cid = item["id"]
        concepts[cid] = {
            "name": item["name"],
            "has_formula": item["has_formula"],
            "topic": topic_id,
            "chunk_ids": [],
            "subject_id": subject_id,
        }
        for idx in item["indices"]:
            if cid not in assignment[idx]:
                assignment[idx].append(cid)
    for idx, chunk in enumerate(subject_chunks):
        picked = assignment[idx]
        if not picked and concepts:
            chunk_terms = semantic_terms(chunk.text or "")
            best_cid = max(
                concepts,
                key=lambda cid: len(semantic_terms(concepts[cid]["name"]) & chunk_terms),
            )
            picked = [best_cid]
        # Max 2 concepts per chunk, matching the LLM extraction tagging limit.
        chunk.concept_ids = picked[:2]
        chunk.topic = topic_id if picked else None
        for cid in chunk.concept_ids:
            if cid in concepts and chunk.id not in concepts[cid]["chunk_ids"]:
                concepts[cid]["chunk_ids"].append(chunk.id)
    # Drop concepts that somehow received no chunks.
    concepts = {cid: cdata for cid, cdata in concepts.items() if cdata["chunk_ids"]}
    topics = [{"id": topic_id, "name": "Key Ideas", "order": 1, "subject_id": subject_id}] if concepts else []
    return concepts, {"topics": topics, "edges": []}


def _attach_untagged_chunks(subject_chunks: list[Chunk], subject_concepts: dict[str, dict]) -> bool:
    """Attach untagged chunks only when a concept name has positive keyword overlap."""
    changed = False
    for chunk in subject_chunks:
        if chunk.concept_ids:
            continue
        text = (chunk.text or "").lower()
        best_cid: str | None = None
        best_score = 0
        for cid, cdata in subject_concepts.items():
            words = [
                w.strip(".,;:!?()[]{}\"'")
                for w in str(cdata.get("name", "")).lower().split()
                if len(w.strip(".,;:!?()[]{}\"'")) >= 4
            ]
            score = sum(1 for w in words if w and w in text)
            if score > best_score:
                best_score = score
                best_cid = cid
        # Zero overlap means we do not know which concept this chunk belongs to.
        if best_cid is None or best_score < 1:
            continue
        cdata = subject_concepts[best_cid]
        chunk.concept_ids = [best_cid]
        chunk.topic = cdata.get("topic")
        chunk_ids = cdata.setdefault("chunk_ids", [])
        if chunk.id not in chunk_ids:
            chunk_ids.append(chunk.id)
        changed = True
    return changed


def _extract_subject_concepts(
    chunks: list[Chunk], subject_id: str,
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Extract concepts/graph for one batch of chunks, with deterministic fallback."""
    if not chunks:
        return {}, {"topics": [], "edges": []}
    new_concepts: dict[str, dict] = {}
    new_graph: dict[str, Any] = {"topics": [], "edges": []}
    from app.llm import llm_available
    if llm_available("gen"):
        try:
            from app.ingestion.concepts import build_subject_concepts
            _, new_concepts, new_graph = build_subject_concepts(chunks, subject_id)
        except Exception:
            logger.exception("Concept extraction failed for subject %s; using fallback", subject_id)
    if not new_concepts:
        new_concepts, new_graph = _fallback_subject_concepts(chunks, subject_id)
    return new_concepts, new_graph


def _merge_subject_knowledge(
    subject_id: str,
    all_concepts: dict[str, dict],
    graph: dict[str, Any],
    subject_concepts: dict[str, dict],
    new_concepts: dict[str, dict],
    new_graph: dict[str, Any],
    touched_chunks: list[Chunk],
) -> list[str]:
    """Merge newly extracted concepts/topics/edges without replacing existing ids."""
    from app.ingestion.concepts import normalize_concept_name

    added_ids: list[str] = []
    id_remap: dict[str, str] = {}
    existing_by_name: dict[str, str] = {}
    for cid, cdata in subject_concepts.items():
        norm = normalize_concept_name(str(cdata.get("name") or "")).lower()
        if norm:
            existing_by_name[norm] = cid

    for cid, cdata in new_concepts.items():
        norm = normalize_concept_name(str(cdata.get("name") or "")).lower()
        target = cid if cid in subject_concepts else (existing_by_name.get(norm) if norm else None)
        if target:
            existing = subject_concepts[target]
            existing_ids = existing.setdefault("chunk_ids", [])
            for chunk_id in cdata.get("chunk_ids", []):
                if chunk_id not in existing_ids:
                    existing_ids.append(chunk_id)
            if not existing.get("topic") and cdata.get("topic"):
                existing["topic"] = cdata["topic"]
            if cdata.get("has_formula"):
                existing["has_formula"] = True
            if target != cid:
                id_remap[cid] = target
        else:
            stored = {**cdata, "subject_id": cdata.get("subject_id") or subject_id}
            subject_concepts[cid] = stored
            all_concepts[cid] = stored
            added_ids.append(cid)
            if norm:
                existing_by_name[norm] = cid

    # Keep merged chunk tags/topics consistent with the preserved existing concept ids.
    for chunk in touched_chunks:
        if id_remap and chunk.concept_ids:
            remapped: list[str] = []
            for cid in chunk.concept_ids:
                mapped = id_remap.get(cid, cid)
                if mapped not in remapped:
                    remapped.append(mapped)
            chunk.concept_ids = remapped
        if chunk.concept_ids:
            first_cdata = subject_concepts.get(chunk.concept_ids[0])
            if first_cdata and first_cdata.get("topic"):
                chunk.topic = first_cdata["topic"]

    topics: list[dict] = list(graph.get("topics", []))
    topic_ids = {t.get("id") for t in topics}
    for topic in new_graph.get("topics", []):
        if topic.get("id") not in topic_ids:
            topics.append(topic)
            topic_ids.add(topic.get("id"))

    subject_ids = set(subject_concepts.keys())
    edges: list[list[str]] = [
        list(e) for e in graph.get("edges", [])
        if isinstance(e, (list, tuple)) and len(e) == 2
    ]
    edge_set = {(e[0], e[1]) for e in edges}
    for edge in new_graph.get("edges", []):
        if not isinstance(edge, (list, tuple)) or len(edge) != 2:
            continue
        u = id_remap.get(edge[0], edge[0])
        v = id_remap.get(edge[1], edge[1])
        if u in subject_ids and v in subject_ids and u != v:
            pair = (u, v)
            if pair not in edge_set:
                edges.append([u, v])
                edge_set.add(pair)

    # Keep the subject subgraph acyclic, preserving existing edges where possible.
    try:
        import networkx as nx
        G = nx.DiGraph()
        G.add_nodes_from(subject_ids)
        for u, v in edges:
            if u in subject_ids and v in subject_ids:
                G.add_edge(u, v)
        changed_cycles = False
        while not nx.is_directed_acyclic_graph(G):
            cycle = nx.find_cycle(G, orientation="original")
            u, v = cycle[0][0], cycle[0][1]
            G.remove_edge(u, v)
            changed_cycles = True
        if changed_cycles:
            edges = [
                e for e in edges
                if not (e[0] in subject_ids and e[1] in subject_ids)
            ]
            edges.extend([[u, v] for u, v in G.edges()])
    except Exception:
        logger.debug("Could not validate merged concept cycles for %s", subject_id, exc_info=True)

    used_topics = {
        cdata.get("topic") for cdata in subject_concepts.values() if cdata.get("topic")
    }
    topics = [
        t for t in topics
        if t.get("subject_id") != subject_id or t.get("id") in used_topics
    ]
    graph_subject_ids = [s for s in graph.get("subject_ids", []) if s != subject_id]
    graph_subject_ids.append(subject_id)
    graph["topics"] = topics
    graph["edges"] = edges
    graph["subject_ids"] = graph_subject_ids
    return added_ids


def _regenerate_subject_topics_and_edges(
    subject_id: str,
    subject_concepts: dict[str, dict],
    graph: dict[str, Any],
    subject_chunks: list[Chunk],
) -> bool:
    """Regenerate topics, chunk topics, and prerequisite edges for the whole merged subject."""
    from app.llm import llm_available
    if not subject_concepts or not llm_available("gen"):
        return False
    try:
        from app.ingestion.concepts import (
            _pass3_topics,
            _pass4_prerequisites,
            normalize_concept_name,
            slug,
        )

        prefix = f"{subject_id}__"
        local_to_scoped: dict[str, str] = {}
        local_concepts: dict[str, dict] = {}
        for cid, cdata in subject_concepts.items():
            local = (
                cid[len(prefix):] if cid.startswith(prefix)
                else slug(normalize_concept_name(str(cdata.get("name") or cid)))
            )
            base = local or "concept"
            suffix = 2
            while local in local_to_scoped and local_to_scoped[local] != cid:
                local = f"{base}_{suffix}"
                suffix += 1
            local_to_scoped[local] = cid
            local_concepts[local] = {
                **cdata,
                "name": cdata.get("name") or local,
                "topic": None,
            }

        topics_local = _pass3_topics(local_concepts)
        scoped_topics: list[dict[str, Any]] = []
        for idx, topic in enumerate(topics_local, start=1):
            scoped_topics.append({
                "id": f"{prefix}{topic['id']}",
                "name": topic["name"],
                "order": idx,
                "subject_id": subject_id,
            })
        first_topic = scoped_topics[0]["id"] if scoped_topics else None
        for local, cdata in local_concepts.items():
            scoped = local_to_scoped[local]
            tid = cdata.get("topic")
            subject_concepts[scoped]["topic"] = f"{prefix}{tid}" if tid else first_topic

        for chunk in subject_chunks:
            if chunk.concept_ids:
                first_cdata = subject_concepts.get(chunk.concept_ids[0])
                if first_cdata and first_cdata.get("topic"):
                    chunk.topic = first_cdata["topic"]

        raw_edges: list[tuple[str, str]] = []
        for edge in graph.get("edges", []):
            if not isinstance(edge, (list, tuple)) or len(edge) != 2:
                continue
            u, v = edge[0], edge[1]
            if u in subject_concepts and v in subject_concepts:
                raw_edges.append((
                    str(subject_concepts[u].get("name") or u),
                    str(subject_concepts[v].get("name") or v),
                ))

        dag_edges = _pass4_prerequisites(raw_edges, {}, subject_concepts, scoped_topics)
        other_edges = [
            list(e) for e in graph.get("edges", [])
            if isinstance(e, (list, tuple)) and len(e) == 2
            and e[0] not in subject_concepts and e[1] not in subject_concepts
        ]
        seen_edges: set[tuple[str, str]] = set()
        merged_edges: list[list[str]] = []
        for edge in other_edges + [
            [u, v] for u, v in dag_edges
            if u in subject_concepts and v in subject_concepts
        ]:
            pair = (edge[0], edge[1])
            if pair not in seen_edges:
                seen_edges.add(pair)
                merged_edges.append([edge[0], edge[1]])
        graph["edges"] = merged_edges
        graph["topics"] = [
            t for t in graph.get("topics", []) if t.get("subject_id") != subject_id
        ] + scoped_topics
        return True
    except Exception:
        logger.warning("Could not regenerate topics/edges for subject %s", subject_id, exc_info=True)
        return False


def _update_subject_knowledge(
    subject_id: str,
    all_chunks: list[Chunk],
    new_chunks: list[Chunk] | None = None,
) -> tuple[list[str], bool]:
    """Ensure uploaded subject has concepts/graph, merging new extraction into existing. Caller holds _ingest_lock."""
    concepts_path = settings.CONCEPTS_PATH
    graph_path = settings.GRAPH_PATH
    all_concepts: dict[str, dict] = {}
    if concepts_path.exists():
        try:
            all_concepts = json.loads(concepts_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Could not read concepts.json; rebuilding subject concepts", exc_info=True)
    graph: dict[str, Any] = {"topics": [], "edges": [], "subject_ids": []}
    if graph_path.exists():
        try:
            graph = json.loads(graph_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Could not read graph.json; rebuilding subject graph", exc_info=True)

    subject_chunks = [c for c in all_chunks if c.subject_id == subject_id]
    if not subject_chunks:
        return [], False

    old_subject_ids = {
        cid for cid, cdata in all_concepts.items()
        if cdata.get("subject_id") == subject_id
    }
    subject_concepts = {
        cid: cdata for cid, cdata in all_concepts.items()
        if cid in old_subject_ids
    }
    # Drop references to chunks replaced by this upload before merging new chunk tags.
    valid_subject_chunk_ids = {c.id for c in subject_chunks}
    pruned_stale_chunks = False
    for cdata in subject_concepts.values():
        old_ids = cdata.get("chunk_ids")
        if isinstance(old_ids, list):
            pruned_ids = [x for x in old_ids if x in valid_subject_chunk_ids]
            if pruned_ids != old_ids:
                cdata["chunk_ids"] = pruned_ids
                pruned_stale_chunks = True

    if new_chunks is None:
        incoming = [c for c in subject_chunks if not c.concept_ids]
    else:
        incoming = [c for c in new_chunks if c.subject_id == subject_id]
    # Only feed still-untagged newly uploaded chunks into extraction; never reset old tags.
    incoming_untagged = [c for c in incoming if not c.concept_ids]

    added_ids: list[str] = []
    changed = pruned_stale_chunks
    if incoming_untagged:
        new_concepts, new_graph = _extract_subject_concepts(incoming_untagged, subject_id)
        added_ids = _merge_subject_knowledge(
            subject_id, all_concepts, graph, subject_concepts,
            new_concepts, new_graph, incoming_untagged,
        )
        changed = bool(new_concepts)
        if changed:
            # Adding a resource must reorganize the whole subject map, not leave stale topics/edges.
            _regenerate_subject_topics_and_edges(subject_id, subject_concepts, graph, subject_chunks)
    if not subject_concepts:
        return [], False

    attach_changed = _attach_untagged_chunks(
        incoming if incoming else [c for c in subject_chunks if not c.concept_ids],
        subject_concepts,
    )
    if changed:
        _atomic_write_json(concepts_path, all_concepts)
        _atomic_write_json(graph_path, graph)
    elif attach_changed:
        _atomic_write_json(concepts_path, all_concepts)
    return list(subject_concepts.keys()), bool(added_ids)


def _generate_practice_questions(
    subject_id: str,
    concept_ids: list[str],
    generation: int | None = None,
) -> int:
    """Best-effort live question generation + verification, guarded against concurrent deletion."""
    from app.llm import llm_available
    if not concept_ids or not llm_available("gen"):
        return 0
    from app import db
    from app.assessment.generate import generate_questions
    from app.assessment.verify import verify_question
    from app.retrieval.index import get_index

    inserted = 0
    # Bound upload time: seed up to three concepts with two verified questions each.
    for cid in list(concept_ids)[:3]:
        if not _seed_is_current(subject_id, generation, [cid]):
            return inserted
        try:
            index = get_index()
            candidates = generate_questions(
                concept_id=cid, n=2, difficulties=[1, 2], types=["mcq", "short"],
            )
        except Exception:
            logger.warning("Question generation failed for %s; continuing upload", cid, exc_info=True)
            continue
        for candidate in candidates:
            source_chunks = [index.get_chunk(x) for x in candidate.source_chunk_ids]
            source_chunks = [c for c in source_chunks if c is not None]
            if not source_chunks:
                source_chunks = [c for c in index.chunks if cid in c.concept_ids][:3]
            try:
                verified = verify_question(candidate, source_chunks)
            except Exception:
                logger.warning("Question verification failed for %s; continuing", cid, exc_info=True)
                continue
            if verified.verified:
                # Hold the generation lock across the final existence check + insert so a
                # concurrent delete cannot bump the generation and then miss this row.
                with _qseed_lock:
                    if not _seed_is_current(
                        subject_id, generation, [cid], list(candidate.source_chunk_ids),
                    ):
                        logger.info(
                            "Aborting stale seeded question for deleted/changed subject %s", subject_id,
                        )
                        return inserted
                    db.load_bank_into_db_single(verified)
                    inserted += 1
    return inserted


def _queue_practice_question_seed(subject_id: str, concept_ids: list[str]) -> bool:
    """Kick off optional starter-question seeding without blocking upload readiness."""
    from app.llm import llm_available
    if not concept_ids or not llm_available("gen"):
        return False
    with _qseed_lock:
        if subject_id in _qseed_inflight:
            return False
        _qseed_inflight.add(subject_id)
        generation = _subject_generation.get(subject_id, 0)

    def run() -> None:
        try:
            count = _generate_practice_questions(subject_id, concept_ids, generation=generation)
            logger.info("Background question seeding for %s added %d questions", subject_id, count)
        except Exception:
            logger.exception("Background question seeding failed for %s", subject_id)
        finally:
            with _qseed_lock:
                _qseed_inflight.discard(subject_id)

    threading.Thread(
        target=run, name=f"question-seed-{subject_id}", daemon=True,
    ).start()
    return True


def _resolve_media_file(image_path: str) -> Path | None:
    raw = Path(image_path)
    candidates = [raw] if raw.is_absolute() else [
        settings.MEDIA_DIR / raw,
        settings.MEDIA_DIR / "pages" / raw.name,
        settings.MEDIA_DIR / "frames" / raw.name,
        settings.MEDIA_DIR / "uploads" / raw.name,
    ]
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def _cleanup_unreferenced_media(removed_chunks: list[Chunk], kept_chunks: list[Chunk]) -> int:
    """Delete removed image/page/frame files that no remaining chunk references."""
    kept_images = {Path(c.image_path).name for c in kept_chunks if c.image_path}
    removed_images = {
        c.image_path for c in removed_chunks
        if c.image_path and Path(c.image_path).name not in kept_images
    }
    deleted = 0
    page_prefixes: set[str] = set()
    frame_prefixes: set[str] = set()
    for img in removed_images:
        name = Path(img).name
        m_page = re.match(r"^(.+)_p\d+\.(?:png|jpe?g)$", name, re.IGNORECASE)
        if m_page:
            page_prefixes.add(m_page.group(1))
        m_frame = re.match(r"^(.+)_t\d+\.(?:png|jpe?g)$", name, re.IGNORECASE)
        if m_frame:
            frame_prefixes.add(m_frame.group(1))
        candidate = _resolve_media_file(img)
        if candidate is not None:
            try:
                candidate.unlink(missing_ok=True)
                deleted += 1
            except Exception:
                logger.warning("Could not delete media file %s", candidate, exc_info=True)

    # Also remove blank/unreferenced rendered pages or frames from the same upload.
    for directory, prefixes in ((settings.PAGES_DIR, page_prefixes), (settings.FRAMES_DIR, frame_prefixes)):
        if not prefixes or not directory.exists():
            continue
        for file in directory.iterdir():
            if not file.is_file() or file.name in kept_images:
                continue
            if any(file.name.startswith(prefix + "_") for prefix in prefixes):
                try:
                    file.unlink(missing_ok=True)
                    deleted += 1
                except Exception:
                    logger.warning("Could not delete rendered file %s", file, exc_info=True)
    return deleted


def _cleanup_concepts_and_graph(subject_id: str, kept_chunks: list[Chunk]) -> set[str]:
    """Remove concepts/topics/edges orphaned after deleting a subject's resources.

    Also prunes concept tags from kept chunks if their concept disappeared.
    """
    concepts_path = settings.CONCEPTS_PATH
    graph_path = settings.GRAPH_PATH
    all_concepts: dict[str, dict] = {}
    if concepts_path.exists():
        try:
            all_concepts = json.loads(concepts_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Could not read concepts.json during cleanup", exc_info=True)
            all_concepts = {}
    graph: dict[str, Any] = {"topics": [], "edges": [], "subject_ids": []}
    if graph_path.exists():
        try:
            graph = json.loads(graph_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Could not read graph.json during cleanup", exc_info=True)

    kept_subject_chunks = [c for c in kept_chunks if c.subject_id == subject_id]
    referenced: dict[str, list[str]] = {}
    for chunk in kept_subject_chunks:
        for concept_id in chunk.concept_ids:
            referenced.setdefault(concept_id, []).append(chunk.id)

    old_subject_ids = {
        cid for cid, cdata in all_concepts.items()
        if cdata.get("subject_id") == subject_id
    }
    kept_subject_ids = old_subject_ids & set(referenced)
    removed_ids = old_subject_ids - kept_subject_ids
    for cid in removed_ids:
        all_concepts.pop(cid, None)
    for cid in kept_subject_ids:
        all_concepts[cid]["chunk_ids"] = referenced.get(cid, [])

    for chunk in kept_subject_chunks:
        new_ids = [cid for cid in chunk.concept_ids if cid in all_concepts]
        if new_ids != chunk.concept_ids:
            chunk.concept_ids = new_ids
            chunk.topic = all_concepts[new_ids[0]].get("topic") if new_ids else None

    used_topics = {
        cdata.get("topic") for cid, cdata in all_concepts.items()
        if cdata.get("topic") and (cdata.get("subject_id") != subject_id or cid in kept_subject_ids)
    }
    topics = [
        t for t in graph.get("topics", [])
        if t.get("subject_id") != subject_id or t.get("id") in used_topics
    ]
    edges = [
        [u, v] for u, v in graph.get("edges", [])
        if u in all_concepts and v in all_concepts
    ]
    has_subject = any(cdata.get("subject_id") == subject_id for cdata in all_concepts.values())
    subject_ids = [
        s for s in graph.get("subject_ids", [])
        if s != subject_id or has_subject
    ]
    if concepts_path.exists():
        _atomic_write_json(concepts_path, all_concepts)
    if graph_path.exists() or graph.get("topics") or graph.get("edges"):
        _atomic_write_json(graph_path, {
            "topics": topics, "edges": edges, "subject_ids": subject_ids,
        })
    return removed_ids


def delete_subject_resources(subject_id: str, filename: str | None = None) -> dict[str, Any]:
    """Delete one uploaded resource or every resource for a subject, then reindex.

    Removes original upload, unreferenced rendered media, chunks, orphaned
    concepts/graph entries, related quiz questions, and persisted search index.
    """
    sid = normalize_subject_id(subject_id) or "general"
    if filename is not None:
        _validate_resource_filename(filename)
    deleted_files = 0
    with _ingest_lock:
        _bump_subject_generation(sid)
        existing = load_chunks(settings.CHUNKS_PATH) if settings.CHUNKS_PATH.exists() else []
        if filename:
            removed = [
                c for c in existing
                if c.subject_id == sid and (
                    c.source == filename or Path(c.source).name == filename
                )
            ]
            removed_ids = {c.id for c in removed}
            kept = [c for c in existing if c.id not in removed_ids]
            path = settings.UPLOAD_DIR / sid / filename
            if not path.exists() and sid == "general":
                # 0-chunk files uploaded before subject scoping may sit at the upload root.
                legacy_path = settings.UPLOAD_DIR / filename
                if legacy_path.exists() and legacy_path.is_file():
                    path = legacy_path
            if path.exists() and path.is_file():
                path.unlink(missing_ok=True)
                deleted_files += 1
                try:
                    if path.parent != settings.UPLOAD_DIR and not any(path.parent.iterdir()):
                        path.parent.rmdir()
                except OSError:
                    pass
            if not removed and deleted_files == 0:
                raise FileNotFoundError(f"{filename} was not found under subject {sid}.")
        else:
            removed = [c for c in existing if c.subject_id == sid]
            kept = [c for c in existing if c.subject_id != sid]
            subject_dir = settings.UPLOAD_DIR / sid
            if subject_dir.exists() and subject_dir.is_dir():
                deleted_files = sum(1 for p in subject_dir.rglob("*") if p.is_file())
                shutil.rmtree(subject_dir, ignore_errors=True)

        removed_chunk_ids = {c.id for c in removed}
        removed_concepts = _cleanup_concepts_and_graph(sid, kept)
        deleted_media = _cleanup_unreferenced_media(removed, kept)
        if removed or removed_concepts:
            write_chunks(kept, settings.CHUNKS_PATH)

        from app import db
        if filename:
            deleted_questions = db.delete_questions_for_subject(
                sid, concept_ids=removed_concepts, chunk_ids=removed_chunk_ids,
            )
        else:
            deleted_questions = db.delete_questions_for_subject(sid)

        from app.retrieval.index import build_index, clear_index, reset_index
        if removed or removed_concepts:
            if kept:
                build_index(kept)
                reset_index()
            else:
                clear_index()

        return {
            "subject_id": sid,
            "filename": filename,
            "deleted_chunks": len(removed),
            "deleted_files": deleted_files,
            "deleted_media": deleted_media,
            "deleted_concepts": len(removed_concepts),
            "deleted_questions": deleted_questions,
        }


def rebuild_subject_graph(subject_id: str) -> dict[str, Any]:
    """Rebuild a subject's concepts/topics/edges from its already extracted chunks."""
    sid = normalize_subject_id(subject_id) or "general"
    with _ingest_lock:
        existing = load_chunks(settings.CHUNKS_PATH) if settings.CHUNKS_PATH.exists() else []
        subject_chunks = [c for c in existing if c.subject_id == sid]
        if not subject_chunks:
            raise FileNotFoundError(f"No indexed resources were found for subject {sid}.")
        _bump_subject_generation(sid)

        from app.llm import llm_available
        if llm_available("gen"):
            from app.ingestion.concepts import build_subject_concepts
            _, new_concepts, new_graph = build_subject_concepts(subject_chunks, sid)
        else:
            new_concepts, new_graph = _fallback_subject_concepts(subject_chunks, sid)

        concepts_path = settings.CONCEPTS_PATH
        graph_path = settings.GRAPH_PATH
        all_concepts: dict[str, dict] = {}
        if concepts_path.exists():
            try:
                all_concepts = json.loads(concepts_path.read_text(encoding="utf-8"))
            except Exception:
                all_concepts = {}
        graph: dict[str, Any] = {"topics": [], "edges": [], "subject_ids": []}
        if graph_path.exists():
            try:
                graph = json.loads(graph_path.read_text(encoding="utf-8"))
            except Exception:
                graph = {"topics": [], "edges": [], "subject_ids": []}

        old_subject_ids = {
            cid for cid, cdata in all_concepts.items()
            if cdata.get("subject_id") == sid
        }
        for cid in old_subject_ids:
            all_concepts.pop(cid, None)
        for cid, cdata in new_concepts.items():
            all_concepts[cid] = {**cdata, "subject_id": cdata.get("subject_id") or sid}

        touched_ids = old_subject_ids | set(new_concepts.keys())
        other_topics = [t for t in graph.get("topics", []) if t.get("subject_id") != sid]
        graph["topics"] = other_topics + list(new_graph.get("topics", []))
        kept_edges = [
            list(e) for e in graph.get("edges", [])
            if isinstance(e, (list, tuple)) and len(e) == 2
            and e[0] not in touched_ids and e[1] not in touched_ids
        ]
        seen_edges = {(e[0], e[1]) for e in kept_edges}
        for edge in new_graph.get("edges", []):
            if not isinstance(edge, (list, tuple)) or len(edge) != 2:
                continue
            pair = (edge[0], edge[1])
            if edge[0] in all_concepts and edge[1] in all_concepts and edge[0] != edge[1] and pair not in seen_edges:
                seen_edges.add(pair)
                kept_edges.append([edge[0], edge[1]])
        graph["edges"] = kept_edges
        subject_ids = [s for s in graph.get("subject_ids", []) if s != sid]
        subject_ids.append(sid)
        graph["subject_ids"] = subject_ids

        by_id = {c.id: c for c in subject_chunks}
        updated_all_chunks = [by_id.get(c.id, c) for c in existing]
        write_chunks(updated_all_chunks, settings.CHUNKS_PATH)
        _atomic_write_json(concepts_path, all_concepts)
        _atomic_write_json(graph_path, graph)

        from app.retrieval.index import build_index, reset_index
        build_index(updated_all_chunks)
        reset_index()
        return {
            "subject_id": sid,
            "n_chunks": len(subject_chunks),
            "n_concepts": len(new_concepts),
            "topics": len(new_graph.get("topics", [])),
            "edges": len(new_graph.get("edges", [])),
        }


@router.post("/subjects/{subject_id}/rebuild-graph")
async def rebuild_graph(subject_id: str) -> dict[str, Any]:
    """Regenerate a subject's concept map from existing extracted chunks (no re-upload)."""
    try:
        return rebuild_subject_graph(subject_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _run_ingestion_job(job_id: str, file_path: Path, filename: str, subject_id: str) -> None:
    """Background task: ingest one file under a subject and rebuild the index."""
    source_rel = f"{subject_id}/{filename}"
    try:
        _set_job(job_id, status="running", progress=0.05, message="Reading file...")
        ext = file_path.suffix.lower()

        chunks: list[Chunk] = []
        if ext in (".mp4", ".mkv", ".webm"):
            from app.ingestion.video import ingest_video
            chunks = ingest_video(str(file_path), subject_id=subject_id)
        elif ext == ".pptx":
            from app.ingestion.slides import ingest_slides
            chunks = ingest_slides(str(file_path), subject_id=subject_id)
        elif ext == ".pdf":
            from app.ingestion.pdf import ingest_pdf
            chunks = ingest_pdf(str(file_path), subject_id=subject_id)
        elif ext in IMAGE_EXTS:
            _set_job(job_id, progress=0.25, message="Reading image...")
            chunks = _ingest_image(file_path, filename, subject_id)
        else:
            _set_job(job_id, status="error", message=f"Unsupported file type: {ext}")
            return

        if not chunks:
            raise ValueError("No readable content was extracted from this file.")
        staged_title = title_from_filename(file_path.name)
        fallback_title = title_from_filename(filename)
        for chunk in chunks:
            # Source is the stable per-subject path served under /files; the stored upload
            # basename is unique during ingestion so media/page caches never collide.
            chunk.source = source_rel
            current_title = (chunk.source_title or "").strip()
            if not current_title or current_title == staged_title:
                # Preserve source-provided titles (e.g. image captions); only replace an
                # empty title or the staging-filename-derived title.
                chunk.source_title = fallback_title
        _set_job(job_id, progress=0.55, message=f"Extracted {len(chunks)} chunks.")

        from app.retrieval.index import build_index, reset_index
        created_concepts = False
        concept_ids: list[str] = []
        with _ingest_lock:
            final_path = settings.UPLOAD_DIR / subject_id / filename
            final_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(file_path, final_path)
            except Exception:
                shutil.move(str(file_path), str(final_path))

            # Merge with existing chunks and atomically replace the file so chunks
            # removed during re-upload do not resurface after restart.
            existing = load_chunks(settings.CHUNKS_PATH) if settings.CHUNKS_PATH.exists() else []
            replaced = [
                c for c in existing
                if c.subject_id == subject_id and c.source in (source_rel, filename)
            ]
            replaced_ids = {c.id for c in replaced}
            kept = [c for c in existing if c.id not in replaced_ids]
            all_chunks = kept + chunks
            _set_job(job_id, progress=0.67, message="Updating concepts and library...")
            concept_ids, created_concepts = _update_subject_knowledge(
                subject_id, all_chunks, new_chunks=chunks,
            )
            write_chunks(all_chunks, settings.CHUNKS_PATH)
            if replaced:
                _cleanup_unreferenced_media(replaced, all_chunks)

            _set_job(job_id, progress=0.78, message="Updating search index...")
            build_index(all_chunks)
            reset_index()
            _bump_subject_generation(subject_id)

        # Starter question generation is optional and can be slow (multiple LLM calls),
        # so mark the uploaded file ready first and seed questions in the background.
        should_seed = False
        if concept_ids:
            from app import db
            try:
                has_questions = bool(db.query_questions(subject_id=subject_id, limit=1))
            except Exception:
                has_questions = False
            should_seed = bool(created_concepts or not has_questions)
        seeding = False
        if should_seed:
            from app.llm import llm_available
            seeding = bool(llm_available("gen"))

        extra = " Practice questions are being prepared in the background." if seeding else ""
        _set_job(job_id, status="done", progress=1.0,
                 message=f"Indexed {len(chunks)} chunks from {filename}.{extra}")
        logger.info("Ingestion job %s completed: %d chunks (subject=%s)", job_id, len(chunks), subject_id)
        if seeding:
            _queue_practice_question_seed(subject_id, concept_ids)
    except Exception as exc:
        logger.exception("Ingestion job %s failed", job_id)
        try:
            if file_path.exists():
                file_path.unlink()
        except Exception:
            pass
        _set_job(job_id, status="error", message=str(exc))


@router.post("/ingest", response_model=JobOut)
async def ingest_file(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    subject_id: str | None = Form(default=None),
) -> JobOut:
    """Upload a course file (PDF, PPTX, MP4, PNG, JPG/JPEG) into a subject."""
    if not file.filename:
        raise HTTPException(status_code=422, detail="No filename provided.")
    filename = Path(file.filename).name
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type. Use: {', '.join(sorted(SUPPORTED_EXTS))}",
        )
    sid = normalize_subject_id(subject_id) or "general"
    incoming_dir = settings.UPLOAD_DIR / "_incoming"
    incoming_dir.mkdir(parents=True, exist_ok=True)
    _prune_jobs()

    job_id = "job_" + secrets.token_hex(6)
    # Unique ingestion staging path prevents two subjects uploading "notes.pdf"
    # from overwriting each other or sharing rendered page/frame files.
    dest = incoming_dir / f"{job_id}_{filename}"
    max_bytes = max(1, int(settings.MAX_UPLOAD_MB)) * 1024 * 1024
    total_bytes = 0
    try:
        with dest.open("wb") as out:
            while True:
                block = await file.read(1024 * 1024)
                if not block:
                    break
                total_bytes += len(block)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"{filename} is larger than the {settings.MAX_UPLOAD_MB} MB upload limit.",
                    )
                out.write(block)
    except Exception:
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        await file.close()

    _set_job(job_id, status="queued", progress=0.0,
             message="Uploaded. Waiting to index...", filename=filename)
    background_tasks.add_task(_run_ingestion_job, job_id, dest, filename, sid)
    return JobOut(job_id=job_id, status="queued", progress=0.0,
                  message="File uploaded. Indexing started.")


@router.get("/ingest/{job_id}", response_model=JobOut)
async def get_job(job_id: str) -> JobOut:
    """Poll a background ingestion job."""
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    return JobOut(
        job_id=job_id,
        status=job.get("status", "queued"),
        progress=job.get("progress", 0.0),
        message=job.get("message", ""),
    )


@router.delete("/library/{subject_id}/{filename:path}")
async def delete_library_resource(subject_id: str, filename: str) -> dict[str, Any]:
    """Delete one uploaded resource and its indexed content for a subject."""
    try:
        return delete_subject_resources(subject_id, filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/library")
async def delete_library_resource_query(
    subject_id: str = Query(...),
    filename: str = Query(...),
) -> dict[str, Any]:
    """Query-parameter alias for deleting one uploaded resource."""
    try:
        return delete_subject_resources(subject_id, filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _is_hidden_or_temp_file(name: str) -> bool:
    low = name.lower()
    return (
        name.startswith(".")
        or name.startswith("_")
        or name.endswith("~")
        or low.endswith((".tmp", ".temp", ".part", ".crdownload"))
    )


def _type_from_extension(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in IMAGE_EXTS:
        return "figure"
    if ext == ".pptx":
        return "slide"
    if ext in (".mp4", ".mkv", ".webm"):
        return "video"
    if ext == ".pdf":
        return "pdf"
    return ext.lstrip(".") or "file"


@router.get("/library")
async def library() -> list[dict]:
    """Return indexed sources plus on-disk uploads (including failed/0-chunk files)."""
    all_chunks = load_chunks(settings.CHUNKS_PATH) if settings.CHUNKS_PATH.exists() else []
    sources: dict[tuple[str, str], dict] = {}
    indexed_names = {Path(c.source).name for c in all_chunks}
    for c in all_chunks:
        key = (c.subject_id, Path(c.source).name)
        if key not in sources:
            sources[key] = {
                "source": Path(c.source).name,
                "subject_id": c.subject_id,
                "title": c.source_title,
                "type": c.type if c.type != "figure" else "figure",
                "n_chunks": 0,
            }
        sources[key]["n_chunks"] += 1

    upload_root = settings.UPLOAD_DIR
    if upload_root.exists():
        def register_disk_file(subject_id: str, file: Path) -> None:
            if not file.is_file() or _is_hidden_or_temp_file(file.name):
                return
            key = (subject_id, file.name)
            if key in sources:
                return
            sources[key] = {
                "source": file.name,
                "subject_id": subject_id,
                "title": title_from_filename(file.name),
                "type": _type_from_extension(file.name),
                "n_chunks": 0,
            }

        for entry in upload_root.iterdir():
            if entry.name.startswith(("_", ".")):
                continue
            if entry.is_dir():
                subject_id = normalize_subject_id(entry.name) or "general"
                for file in entry.iterdir():
                    register_disk_file(subject_id, file)
            elif entry.is_file():
                # Legacy/root-level files have no subject folder; skip ones already indexed
                # under a real subject, and surface only otherwise-unlisted files as general.
                if entry.name not in indexed_names:
                    register_disk_file("general", entry)
    return list(sources.values())
