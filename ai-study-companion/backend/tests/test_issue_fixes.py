"""Targeted regression tests for the user-testing issue fixes."""
from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient

from app import db
from app.api.ingest import _fallback_subject_concepts
from app.assessment import grade as grade_mod
from app.assessment.flashcards import _extractive_flashcard
from app.assessment.grade import _GradeOut, _GradePoint, grade_answer
from app.config import settings
from app.ingestion.common import new_chunk
from app.main import app
from app.retrieval.answer import _relevance_gate
from app.retrieval.search import Hit
from app.schemas import QuestionFull
from app.services.text_match import lexical_coverage, rubric_point_present
from app.services.text_norm import clean_extracted_text


def _chunk(text: str, title: str = "Alice chapter 1 grade 5 6", source: str = "alice/Alice chapter 1 grade 5 6.pdf"):
    return new_chunk(
        text=text, type="pdf", source=source, source_title=title,
        location={"page": 1}, subject_id="english_reading",
    )


def test_mojibake_and_curly_apostrophes_are_repaired():
    raw = "Aliceâ€™s White Rabbit â€“ the waistcoat-pocket wasnâ€™t empty."
    cleaned = clean_extracted_text(raw)
    assert "â€" not in cleaned
    assert "Alice's White Rabbit - the waistcoat-pocket wasn't empty." == cleaned
    chunk = _chunk(raw)
    assert "Alice's" in chunk.text


def test_relevance_gate_uses_lexical_evidence_with_low_reranker_logit(monkeypatch):
    passage = (
        "Alice was beginning to get very tired of sitting by her sister on the bank. "
        "Suddenly a White Rabbit with pink eyes ran close by her. When the Rabbit actually "
        "took a watch out of its waistcoat-pocket, and looked at it, and then hurried on, "
        "Alice started to her feet, for it flashed across her mind that she had never before "
        "seen a rabbit with either a waistcoat-pocket, or a watch to take out of it."
    )
    chunk = _chunk(passage)
    monkeypatch.setattr(settings, "REFUSE_SCORE_THRESHOLD", 0.35)

    # The observed failure: answer is present, but the raw reranker logit is well below 0.35.
    hits = [Hit(chunk=chunk, score=-1.91, rerank_score=-1.91)]
    ok, info = _relevance_gate("What did the White Rabbit take out of his waistcoat pocket?", hits)
    assert ok is True
    assert info["lexical_coverage"] >= 0.5

    # Unrelated / out-of-scope questions stay refused even with the same retrieved chunk.
    for unrelated in (
        "What is the capital of France?",
        "Explain photosynthesis in plants.",
        "Who won the 2018 World Cup?",
        "Explain entropy in thermodynamics.",
    ):
        ok, info = _relevance_gate(unrelated, [Hit(chunk=chunk, score=-11.0, rerank_score=-11.0)])
        assert ok is False, (unrelated, info)

    # Strong reranker confidence is still accepted without lexical overlap.
    ok, _ = _relevance_gate("Summarize this passage.", [Hit(chunk=chunk, score=2.0, rerank_score=2.0)])
    assert ok is True

    # Dense/RRF fallback without a reranker cannot rely on raw logits; lexical evidence decides.
    ok, _ = _relevance_gate(
        "What did the White Rabbit take out of his waistcoat pocket?",
        [Hit(chunk=chunk, score=0.03, rerank_score=None)],
    )
    assert ok is True
    ok, _ = _relevance_gate("What is the capital of France?", [Hit(chunk=chunk, score=0.03, rerank_score=None)])
    assert ok is False


def test_fallback_concepts_are_content_derived_and_flashcard_is_useful():
    passages = [
        "Alice was beginning to get very tired of sitting by her sister on the bank. Suddenly a White Rabbit with pink eyes ran close by her.",
        "When the Rabbit actually took a watch out of its waistcoat-pocket, Alice started to her feet. She had never before seen a rabbit with a waistcoat-pocket.",
        "The Caterpillar and Alice looked at each other for some time in silence. The Caterpillar took the hookah out of its mouth.",
        "The Duchess sat in a large arm-chair and nursed the baby. The cook was leaning over the fire, stirring a large cauldron of soup.",
        "The Cheshire Cat sat on the branch of a tree. It grinned when it saw Alice.",
        "The March Hare and the Hatter were having tea at a long table under a tree.",
        "The White Rabbit hurried down the path, muttering that it would be late.",
        "Alice followed the White Rabbit across the field and came to the Cheshire Cat's tree.",
        "The Duchess handed the baby to Alice and went back into the house.",
        "The Caterpillar asked Alice who she was, and Alice could not explain how she had changed.",
        "The March Hare offered Alice some tea, but there was no room at the table.",
        "The Hatter explained why a raven is like a writing desk while the tea grew cold.",
    ]
    chunks = []
    for i, text in enumerate(passages):
        c = _chunk(f"Alice chapter 1 grade 5 6\n{text}")
        c.location = {"page": i + 1}
        chunks.append(c)
    concepts, graph = _fallback_subject_concepts(chunks, "english_reading")
    names = {c["name"] for c in concepts.values()}
    assert len(concepts) >= 3
    assert names & {"White Rabbit", "Cheshire Cat", "March Hare", "Caterpillar", "Duchess", "Hatter"}
    assert not any("chapter" in n.lower() or "grade" in n.lower() for n in names)
    assert graph["topics"] and all(t["name"] != "General" for t in graph["topics"])
    # Every chunk gets grounded concept tags and every concept owns at least one chunk.
    assert all(c.concept_ids for c in chunks)
    owned = {cid for c in concepts.values() for cid in c["chunk_ids"]}
    assert len(owned) >= len(concepts)
    assert "english_reading__white_rabbit" in concepts

    chunk_text = chunks[1].text
    front, back = _extractive_flashcard("White Rabbit", chunk_text, chunks[1].source_title)
    assert "White Rabbit" in front
    assert "key idea" not in front.lower()
    assert "waistcoat" in back.lower() or "watch" in back.lower()
    assert "grade 5 6" not in back.lower()


def _free_energy_q() -> QuestionFull:
    return QuestionFull(
        id="q_short_free_energy", type="short",
        question="At constant temperature and pressure, when is a process spontaneous in terms of Gibbs free energy?",
        answer="A process is spontaneous when Delta G is negative, where Delta G = Delta H - T Delta S.",
        rubric=[
            "States that a process is spontaneous when Delta G is negative",
            "Defines Delta G = Delta H - T Delta S",
            "Notes that enthalpy and entropy terms compete",
        ],
        explanation="Gibbs free energy combines enthalpy and entropy.",
        topic="thermo__potential", concept_ids=["thermo__free_energy"], difficulty=2,
        source_chunk_ids=[],
    )


def _short_q_for_semantics(monkeypatch):
    monkeypatch.setattr(grade_mod, "llm_available", lambda role="gen": False)


def test_offline_semantic_grading_accepts_paraphrases_and_rejects_vague(monkeypatch):
    _short_q_for_semantics(monkeypatch)
    paraphrase = (
        "A reaction happens on its own when the change in Gibbs free energy is below zero. "
        "This comes from ΔG = ΔH − TΔS, where enthalpy favors order while the entropy term resists it."
    )
    score, correct, misc = grade_answer(_free_energy_q(), paraphrase)
    assert score >= 0.99 and correct is True and misc is None

    vague = "Spontaneous because energy is good and things happen."
    score, correct, _ = grade_answer(_free_energy_q(), vague)
    assert score < 0.6 and correct is False

    nonsense = "asdf qwer zxcv entropy free energy"
    score, correct, _ = grade_answer(_free_energy_q(), nonsense)
    assert score == 0.0 and correct is False


def test_offline_semantic_grading_refrigerator_paraphrase(monkeypatch):
    _short_q_for_semantics(monkeypatch)
    q = QuestionFull(
        id="q_short_fridge", type="short", question="Why is a refrigerator not a violation?",
        answer="Reference", rubric=[
            "Identifies the refrigerator as an open system exchanging energy and heat with surroundings",
            "States total entropy of system plus surroundings increases",
            "Mentions work input or extra heat released to surroundings",
        ],
        explanation="Second law applies to system + surroundings.",
        topic="thermo__laws", concept_ids=["thermo__entropy"], difficulty=2,
        source_chunk_ids=[],
    )
    paraphrase = (
        "A fridge isn't a closed box: it uses electricity to move warmth from inside to the kitchen. "
        "The room gains more heat than the food loses, so overall disorder goes up. "
        "The cooling inside is paid for by a bigger increase outside."
    )
    score, correct, _ = grade_answer(q, paraphrase)
    assert score >= 0.9 and correct is True
    assert not rubric_point_present("It cools food and that is all.", q.rubric[0])


def test_live_grading_prompt_accepts_paraphrases_and_relaxed_quotes(monkeypatch):
    q = _free_energy_q()
    answer = (
        "A reaction happens on its own when the change in Gibbs free energy is below zero. "
        "This comes from ΔG = ΔH − TΔS, where enthalpy and entropy terms compete."
    )
    captured = {}

    def fake_chat_json(prompt, model_cls, role="gen", **kwargs):
        captured["prompt"] = prompt
        captured["system"] = kwargs.get("system", "")
        return _GradeOut(
            points=[
                # Lightly reordered quote using the student's words: must still count.
                _GradePoint(present=1, quote="below zero the change in Gibbs free energy"),
                _GradePoint(present=1, quote="ΔG = ΔH − TΔS"),
                _GradePoint(present=1, quote="enthalpy and entropy terms compete"),
            ],
            misconception=None,
        )

    monkeypatch.setattr(grade_mod, "llm_available", lambda role="gen": True)
    monkeypatch.setattr(grade_mod, "chat_json", fake_chat_json)
    score, correct, _ = grade_answer(q, answer)
    assert score == 1.0 and correct is True
    joined = (captured["prompt"] + " " + captured["system"]).lower()
    assert "paraphrase" in joined and "synonym" in joined


def test_entropy_seed_lesson_is_physically_consistent():
    from app.demo_seed import settings as seed_settings
    lessons = json.loads((seed_settings.seed_dir / "lessons.json").read_text(encoding="utf-8"))
    lesson = lessons["thermo__entropy"]
    prompt = lesson["example"]["prompt"]
    steps = " ".join(lesson["example"]["steps"])
    assert re.search(r"\breversibly\b", prompt.lower()) is None
    assert "spontaneous" in prompt.lower() or "irreversible" in prompt.lower()
    assert "irreversible" in steps.lower()
    assert "two or three" not in lesson["follow_up"].lower()
    assert "one or two" in lesson["follow_up"].lower()
    builder = (seed_settings.backend_dir / "scripts" / "build_demo_seed.py").read_text(encoding="utf-8")
    assert "transfers 1000 J reversibly" not in builder
    assert "Correct the student in one or two sentences." in builder


def test_diagnostic_quiz_has_questions_for_seeded_subject():
    with TestClient(app) as c:
        r = c.post("/students", json={"name": "Diag Student", "daily_minutes": 60, "self_levels": {}})
        sid = r.json()["student_id"]
        r = c.post(f"/students/{sid}/subjects", json={"subject_id": "thermodynamics", "daily_minutes": 45, "priority": 1.0})
        assert r.status_code == 200, r.text
        r = c.post("/quiz", json={
            "student_id": sid, "subject_id": "thermodynamics", "n_questions": 3,
            "types": ["mcq", "short", "numerical"], "mode": "diagnostic",
        })
        assert r.status_code == 200, r.text
        qs = r.json()["questions"]
        assert qs, "diagnostic quiz should return verified questions"
        assert all(q["subject_id"] == "thermodynamics" for q in qs)


def test_seed_sync_preserves_runtime_course_data(tmp_path, monkeypatch):
    from app import demo_seed
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "lessons.json").write_text(json.dumps({"thermo__entropy": {"version": 2}}), encoding="utf-8")
    (seed / "chunks.jsonl").write_text("seed chunk\n", encoding="utf-8")
    (seed / "concepts.json").write_text("{}", encoding="utf-8")
    (seed / "graph.json").write_text("{}", encoding="utf-8")
    (seed / "subjects.json").write_text("[]", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    (data / "chunks.jsonl").write_text("user chunk\n", encoding="utf-8")
    (data / "lessons.json").write_text(json.dumps({"thermo__entropy": {"version": 1}}), encoding="utf-8")
    (data / ".seed_version").write_text("old-version", encoding="utf-8")
    monkeypatch.setattr(type(demo_seed.settings), "seed_dir", property(lambda self: seed))
    monkeypatch.setattr(demo_seed.settings, "DATA_DIR", str(data))
    assert demo_seed.sync_seed_files() is False
    assert (data / "chunks.jsonl").read_text(encoding="utf-8") == "user chunk\n"
    assert json.loads((data / "lessons.json").read_text(encoding="utf-8"))["thermo__entropy"]["version"] == 2
