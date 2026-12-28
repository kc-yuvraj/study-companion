"""End-to-end tests for the offline/demo study flow and new grading/planning features."""
from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from app import db
from app.assessment import grade as grade_module
from app.assessment.grade import _GradePoint, grade_answer
from app.config import settings
from app.ingestion.common import load_chunks
from app.main import app
from app.retrieval.search import retrieve
from app.schemas import QuestionFull
from app.services import teach_back as teach_back_module
from app.services.planner import _topo_weak_first


def _new_student(client: TestClient, name: str = "Test Student") -> str:
    r = client.post("/students", json={"name": name, "daily_minutes": 60, "self_levels": {}})
    assert r.status_code == 200, r.text
    return r.json()["student_id"]


def _enroll(client: TestClient, student_id: str, subjects=("thermodynamics", "calculus")) -> None:
    for sid in subjects:
        r = client.post(f"/students/{student_id}/subjects",
                        json={"subject_id": sid, "daily_minutes": 45, "priority": 1.0})
        assert r.status_code == 200, r.text


def test_numerical_unit_grading():
    q = QuestionFull(
        id="q_num_unit", type="numerical", question="Delta U?", answer="400", unit="J",
        tolerance=0.02, explanation="400 J", topic="thermo__laws",
        concept_ids=["thermo__energy"], difficulty=1, source_chunk_ids=[],
    )
    assert grade_answer(q, "400 J")[:2] == (1.0, True)
    assert grade_answer(q, "0.4 kJ")[:2] == (1.0, True)  # equivalent unit accepted
    score, correct, misc = grade_answer(q, "400")
    assert score == 0.5 and correct is False and "Unit missing" in misc
    score, correct, misc = grade_answer(q, "400 m")
    assert score == 0.5 and correct is False and "Unit mismatch" in misc
    score, correct, _ = grade_answer(q, "450 J")
    assert score == 0.0 and correct is False
    score, correct, _ = grade_answer(q, "4.0 x 10^2 J")
    assert score == 1.0 and correct is True


def test_quiz_grading_failure_returns_502_without_submitting(monkeypatch):
    with TestClient(app) as c:
        sid = _new_student(c, "Grading Failure")
        _enroll(c, sid, ("thermodynamics",))
        r = c.post("/quiz", json={
            "student_id": sid, "subject_id": "thermodynamics", "n_questions": 1,
            "types": ["short"], "mode": "practice",
        })
        assert r.status_code == 200, r.text
        quiz = r.json()
        assert quiz["questions"], "expected at least one short question"
        qid = quiz["questions"][0]["id"]

        monkeypatch.setattr(grade_module, "llm_available", lambda role="gen": True)
        def boom(*args, **kwargs):
            raise RuntimeError("provider down")
        monkeypatch.setattr(grade_module, "chat_json", boom)
        resp = c.post(f"/quiz/{quiz['quiz_id']}/submit", json={"answers": [{
            "question_id": qid,
            "answer": "Entropy is a measure of energy dispersal among microstates in an isolated system.",
        }]})
        assert resp.status_code == 502
        assert "not submitted" in resp.json()["detail"].lower()

        # Provider recovery: the same quiz can be submitted because the failure wrote nothing.
        monkeypatch.setattr(grade_module, "llm_available", lambda role="gen": False)
        retry = c.post(f"/quiz/{quiz['quiz_id']}/submit", json={"answers": [{
            "question_id": qid,
            "answer": "Entropy is a measure of energy dispersal among microstates in an isolated system.",
        }]})
        assert retry.status_code == 200, retry.text


def test_short_answer_offline_rubric_grading():
    q = QuestionFull(
        id="q_short_offline", type="short", question="Why is a refrigerator not a violation?",
        answer="Reference", rubric=[
            "Identifies the refrigerator as an open system exchanging energy and heat with surroundings",
            "States total entropy of system plus surroundings increases",
            "Mentions work input or extra heat released to surroundings",
        ],
        explanation="Second law applies to system + surroundings.",
        topic="thermo__laws", concept_ids=["thermo__entropy"], difficulty=2,
        source_chunk_ids=[],
    )
    answer = ("A refrigerator is an open system. It uses electrical work and dumps extra heat to the "
              "surroundings, so the total entropy of the system plus surroundings increases.")
    score, correct, misc = grade_answer(q, answer)
    assert score == 1.0 and correct is True and misc is None
    score, correct, misc = grade_answer(q, "It cools food and that is all.")
    assert score < 0.6 and correct is False


def test_subject_scoped_retrieval_and_quiz():
    hits_calc = retrieve("What is the derivative of x^3?", subject_id="calculus", mode="hybrid")
    hits_thermo = retrieve("What is entropy?", subject_id="thermodynamics", mode="hybrid")
    assert hits_calc and all(h.chunk.subject_id == "calculus" for h in hits_calc)
    assert hits_thermo and all(h.chunk.subject_id == "thermodynamics" for h in hits_thermo)

    with TestClient(app) as c:
        sid = _new_student(c, "Quiz Scope")
        _enroll(c, sid)
        r = c.post("/quiz", json={
            "student_id": sid, "subject_id": "calculus", "n_questions": 5,
            "types": ["mcq", "short", "numerical"], "mode": "practice",
        })
        assert r.status_code == 200, r.text
        qs = r.json()["questions"]
        assert qs and all(q["subject_id"] == "calculus" for q in qs)


def test_chat_grounded_offline_and_check_question():
    with TestClient(app) as c:
        sid = _new_student(c, "Chat Test")
        _enroll(c, sid, ("thermodynamics",))
        r = c.post("/chat", json={
            "student_id": sid, "subject_id": "thermodynamics",
            "question": "Can entropy decrease in a refrigerator?",
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["covered"] is True
        assert body["citations"] and body["check_question"] and body["check_quiz_id"]
        assert "[1]" in body["answer"]
        assert any(c["location"].get("page") == 6 for c in body["citations"])

        q = body["check_question"]
        answer = "A" if q["type"] == "mcq" else ("400" if q["type"] == "numerical" else "An open system exchanges energy.")
        sub = c.post(f"/quiz/{body['check_quiz_id']}/submit", json={
            "answers": [{"question_id": q["id"], "answer": answer, "time_taken_s": 12}],
        })
        assert sub.status_code == 200, sub.text
        assert sub.json()["n_total"] == 1


def test_teach_back_flow_updates_mastery():
    with TestClient(app) as c:
        sid = _new_student(c, "Teach Back Test")
        _enroll(c, sid, ("thermodynamics",))
        explanation = (
            "Entropy measures how energy is dispersed among arrangements. The second law says "
            "the total entropy of an isolated system cannot decrease. A refrigerator is an open "
            "system: it uses electrical work and releases extra heat to the surroundings, so the "
            "total entropy of the system plus surroundings increases."
        )
        r = c.post("/teach-back/evaluate", json={
            "student_id": sid, "concept_id": "thermo__entropy", "explanation": explanation,
        })
        assert r.status_code == 200, r.text
        ev = r.json()
        assert len(ev["strengths"]) >= 2 and ev["follow_up"]
        assert ev["rubric_coverage"] >= 0.6
        assert ev["source_excerpt"]

        fu = c.post(f"/teach-back/{ev['session_id']}/follow-up", json={
            "answer": "It is an open system. It uses work and releases heat to surroundings, so total entropy increases.",
        })
        assert fu.status_code == 200, fu.text
        out = fu.json()
        assert out["follow_up_correct"] is True
        assert out["mastery_after"] > out["mastery_before"]


def test_teach_me_plan_skip_backlog_complete_and_streak():
    with TestClient(app) as c:
        sid = _new_student(c, "Teach Me Test")
        _enroll(c, sid, ("thermodynamics", "calculus"))

        # Carlot depends on Entropy (and Energy in the transitive chain); all start weak -> boosters included.
        r = c.post("/teach-me/plan", json={
            "student_id": sid, "subject_ids": ["thermodynamics"],
            "concept_ids": ["thermo__carnot"], "include_prerequisites": True,
        })
        assert r.status_code == 200, r.text
        plan = r.json()
        assert plan["total"] > 0 and plan["current_step"]
        assert any(s["is_prerequisite_booster"] for s in plan["steps"])

        # Completing first lesson step adds activity -> streak starts.
        step = plan["current_step"]
        done = c.post(f"/teach-me/{plan['plan_id']}/step/{step['id']}/complete",
                      params={"student_id": sid})
        assert done.status_code == 200, done.text
        streak = c.get(f"/streak/{sid}").json()
        assert streak["current"] == 1 and streak["today_active"] is True

        # Skipping a step creates one backlog item and moves to the next step.
        pending = done.json()["current_step"]
        skipped = c.post(f"/teach-me/{plan['plan_id']}/step/{pending['id']}/skip",
                         params={"student_id": sid})
        assert skipped.status_code == 200, skipped.text
        assert skipped.json()["skipped"] == 1
        backlog = c.get(f"/backlog/{sid}").json()
        assert len(backlog) == 1 and backlog[0]["activity_type"] == pending["step_type"]
        resolved = c.post(f"/backlog/{sid}/{backlog[0]['id']}/resolve")
        assert resolved.status_code == 200 and resolved.json()["status"] == "done"
        assert c.get(f"/backlog/{sid}").json() == []


def test_multi_subject_plan_interleaves_subjects():
    with TestClient(app) as c:
        sid = _new_student(c, "Plan Test")
        _enroll(c, sid, ("thermodynamics", "calculus"))
        r = c.get(f"/plan/{sid}")
        assert r.status_code == 200, r.text
        plan = r.json()
        assert plan["horizon_days"] >= 1
        assert {s["subject_id"] for s in plan["subjects"]} == {"thermodynamics", "calculus"}
        first_day_subs = {
            i["concept_id"].split("__")[0] for i in plan["days"][0]["items"]
        }
        assert first_day_subs == {"thermo", "calc"}
        assert any("interleaved" in n.lower() for n in plan["notes"])

        # Remove one subject -> single-subject plan still works.
        rem = c.delete(f"/students/{sid}/subjects/calculus")
        assert rem.status_code == 200, rem.text
        single = c.get(f"/plan/{sid}").json()
        assert [s["subject_id"] for s in single["subjects"]] == ["thermodynamics"]
        assert all(i["concept_id"].startswith("thermo__") for d in single["days"] for i in d["items"])


def test_dashboard_uses_prerequisite_and_returns_mode():
    with TestClient(app) as c:
        r = c.get("/dashboard/s_demo")
        assert r.status_code == 200
        d = r.json()
        assert d["next_action"]["concept_id"] == "thermo__entropy"
        assert d["backlog_count"] == 0
        assert d["online_mode"]["mode"] in ("demo", "live")
        assert any(w["weak_prerequisites"] for w in d["weak_concepts"])
        # The old fake seeded backlog item must not exist.
        assert c.get("/backlog/s_demo").json() == []


def test_custom_subject_can_be_added_by_name():
    with TestClient(app) as c:
        sid = _new_student(c, "Custom Subject")
        r = c.post(f"/students/{sid}/subjects", json={"name": "Organic Chemistry", "exam_date": "2026-12-30"})
        assert r.status_code == 200, r.text
        subs = r.json()
        custom = next((s for s in subs if s["subject_id"] == "organic_chemistry"), None)
        assert custom and custom["enrolled"] is True and custom["status"] == "active"
        assert custom["name"] == "Organic Chemistry"
        assert any(s["subject_id"] == "organic_chemistry" for s in c.get(f"/dashboard/{sid}").json()["subjects"])


def test_subject_status_lifecycle_hides_and_restores():
    with TestClient(app) as c:
        sid = _new_student(c, "Subject Lifecycle")
        _enroll(c, sid, ("thermodynamics", "calculus"))
        dash = c.get(f"/dashboard/{sid}").json()
        assert {s["subject_id"] for s in dash["subjects"]} == {"thermodynamics", "calculus"}

        # Complete thermodynamics: disappears from dashboard/plan but stays enrolled.
        r = c.patch(f"/students/{sid}/subjects/thermodynamics", json={"status": "completed"})
        assert r.status_code == 200, r.text
        subs = r.json()
        thermo = next(s for s in subs if s["subject_id"] == "thermodynamics")
        assert thermo["enrolled"] is True and thermo["status"] == "completed"
        dash2 = c.get(f"/dashboard/{sid}").json()
        assert [s["subject_id"] for s in dash2["subjects"]] == ["calculus"]
        assert dash2["next_action"].get("subject_id") != "thermodynamics"
        plan = c.get(f"/plan/{sid}").json()
        assert all(s["subject_id"] != "thermodynamics" for s in plan["subjects"])
        assert all(i["subject_id"] != "thermodynamics" for d in plan["days"] for i in d["items"])

        # Reactivate: returns with progress/history intact.
        r = c.patch(f"/students/{sid}/subjects/thermodynamics", json={"status": "active"})
        assert r.status_code == 200, r.text
        assert any(s["subject_id"] == "thermodynamics" and s["status"] == "active" for s in r.json())
        assert any(s["subject_id"] == "thermodynamics" for s in c.get(f"/dashboard/{sid}").json()["subjects"])

        # Unknown subject status update -> 404.
        r = c.patch(f"/students/{sid}/subjects/does_not_exist", json={"status": "completed"})
        assert r.status_code == 404


def test_completed_subjects_do_not_create_next_action_when_none_active():
    with TestClient(app) as c:
        sid = _new_student(c, "No Active Subjects")
        _enroll(c, sid, ("thermodynamics",))
        assert c.patch(f"/students/{sid}/subjects/thermodynamics", json={"status": "completed"}).status_code == 200
        dash = c.get(f"/dashboard/{sid}").json()
        assert dash["subjects"] == []
        assert dash["next_action"]["type"] == "manage_subjects"
        plan = c.get(f"/plan/{sid}").json()
        assert plan["days"] == []
        assert plan["horizon_days"] == 0


def test_vision_and_voice_unavailable_messages():
    tiny_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9a5F8AAAAASUVORK5CYII="
    )
    with TestClient(app) as c:
        sid = _new_student(c, "Vision Test")
        r = c.post("/vision/chat", data={"student_id": sid, "question": "Explain this"},
                   files={"file": ("tiny.png", tiny_png, "image/png")})
        assert r.status_code == 503
        assert "VISION_API_KEY" in r.json()["detail"]

        r = c.post("/voice/transcribe", files={"file": ("clip.wav", b"RIFFxxxx", "audio/wav")})
        assert r.status_code == 503
        assert "Sarvam" in r.json()["detail"]

        # Optional step-photo review should also explain the missing vision configuration.
        r = c.post("/quiz", json={
            "student_id": sid, "subject_id": "thermodynamics", "n_questions": 2,
            "types": ["numerical"], "mode": "practice",
            "scope": {"concepts": ["thermo__energy"]},
        })
        assert r.status_code == 200, r.text
        qs = r.json()["questions"]
        assert qs and qs[0]["type"] == "numerical"
        r = c.post(f"/quiz/{r.json()['quiz_id']}/questions/{qs[0]['id']}/steps",
                   files={"file": ("work.png", tiny_png, "image/png")},
                   data={"student_id": sid})
        assert r.status_code == 503
        assert "VISION_API_KEY" in r.json()["detail"]


def test_ingest_accepts_subject_id_and_merges_library():
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Le Chatelier's principle describes how a system at equilibrium responds to change. "
        "If a reaction mixture is heated, the equilibrium shifts in the endothermic direction. "
        "If the pressure is increased, the equilibrium shifts toward the side with fewer gas molecules. "
        "Removing a product also causes the reaction to shift toward the products.",
        fontsize=11,
    )
    pdf_bytes = doc.tobytes()
    doc.close()

    with TestClient(app) as c:
        before = len(c.get("/library").json())
        r = c.post(
            "/ingest",
            files={"file": ("le_chatelier_notes.pdf", pdf_bytes, "application/pdf")},
            data={"subject_id": "Organic Chemistry"},
        )
        assert r.status_code == 200, r.text
        job_id = r.json()["job_id"]
        job = c.get(f"/ingest/{job_id}").json()
        assert job["status"] == "done", job
        # New file was merged into the library rather than replacing existing entries.
        lib = c.get("/library").json()
        assert len(lib) == before + 1
        entry = next(f for f in lib if f["source"] == "le_chatelier_notes.pdf")
        assert entry["subject_id"] == "organic_chemistry"
        assert entry["n_chunks"] >= 1
        # A newly uploaded subject gets concepts/graph nodes so Today, Teach Me,
        # Teach Back and Concept Map are usable without manual seeding.
        uploaded_chunks = [
            ch for ch in load_chunks(settings.CHUNKS_PATH)
            if ch.subject_id == "organic_chemistry" and ch.source.endswith("le_chatelier_notes.pdf")
        ]
        assert uploaded_chunks and all(ch.concept_ids for ch in uploaded_chunks)
        graph = c.get("/graph", params={"subject_id": "organic_chemistry"}).json()
        assert graph["nodes"], graph
        assert graph["nodes"][0]["name"].strip()


def test_ingest_same_filename_two_subjects_is_isolated():
    import pymupdf

    def make_pdf(text: str) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=11)
        data = doc.tobytes()
        doc.close()
        return data

    with TestClient(app) as c:
        for subject, text in [
            ("Physics Alpha", "Momentum is mass times velocity and is conserved in isolated collisions."),
            ("Chemistry Beta", "A catalyst speeds up a reaction without being consumed in the process."),
        ]:
            r = c.post(
                "/ingest",
                files={"file": ("notes.pdf", make_pdf(text), "application/pdf")},
                data={"subject_id": subject},
            )
            assert r.status_code == 200, r.text
            job = c.get(f"/ingest/{r.json()['job_id']}").json()
            assert job["status"] == "done", job

        lib = c.get("/library").json()
        alpha = [f for f in lib if f["subject_id"] == "physics_alpha" and f["source"] == "notes.pdf"]
        beta = [f for f in lib if f["subject_id"] == "chemistry_beta" and f["source"] == "notes.pdf"]
        assert len(alpha) == 1 and len(beta) == 1
        chunks = load_chunks(settings.CHUNKS_PATH)
        alpha_chunks = [c for c in chunks if c.subject_id == "physics_alpha"]
        beta_chunks = [c for c in chunks if c.subject_id == "chemistry_beta"]
        assert alpha_chunks and beta_chunks
        assert all(c.source == "physics_alpha/notes.pdf" for c in alpha_chunks)
        assert all(c.source == "chemistry_beta/notes.pdf" for c in beta_chunks)
        assert any("momentum" in c.text.lower() for c in alpha_chunks)
        assert any("catalyst" in c.text.lower() for c in beta_chunks)
        assert (settings.UPLOAD_DIR / "physics_alpha" / "notes.pdf").exists()
        assert (settings.UPLOAD_DIR / "chemistry_beta" / "notes.pdf").exists()


def test_ingest_reupload_replaces_old_chunks():
    import pymupdf

    def make_pdf(text: str) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=11)
        data = doc.tobytes()
        doc.close()
        return data

    with TestClient(app) as c:
        old_text = "Old lesson content about photosynthesis and chlorophyll in green plants."
        new_text = "New lesson content about cellular respiration and mitochondria producing ATP."
        r = c.post("/ingest", files={"file": ("bio.pdf", make_pdf(old_text), "application/pdf")},
                   data={"subject_id": "Biology Refresh"})
        assert c.get(f"/ingest/{r.json()['job_id']}").json()["status"] == "done"
        assert any("photosynthesis" in ch.text.lower() for ch in load_chunks(settings.CHUNKS_PATH)
                   if ch.subject_id == "biology_refresh")
        r = c.post("/ingest", files={"file": ("bio.pdf", make_pdf(new_text), "application/pdf")},
                   data={"subject_id": "Biology Refresh"})
        assert c.get(f"/ingest/{r.json()['job_id']}").json()["status"] == "done"
        refreshed = [ch for ch in load_chunks(settings.CHUNKS_PATH) if ch.subject_id == "biology_refresh"]
        assert refreshed
        assert all("photosynthesis" not in ch.text.lower() for ch in refreshed)
        assert any("mitochondria" in ch.text.lower() for ch in refreshed)


def test_planner_scc_cycle_breaking_keeps_concept_ids(monkeypatch):
    import networkx as nx

    def fail_condensation(*args, **kwargs):
        raise AssertionError("planner must not call nx.condensation with mismatched node ids")

    monkeypatch.setattr(nx, "condensation", fail_condensation)
    concepts = {cid: {"name": cid.title()} for cid in ("alpha", "beta", "gamma", "delta")}
    graph = {"edges": [["alpha", "beta"], ["beta", "alpha"], ["alpha", "gamma"]]}
    order = _topo_weak_first(concepts, graph, {cid: 0.3 for cid in concepts})
    assert set(order) == set(concepts)
    assert order.index("alpha") < order.index("gamma")


def test_teach_back_rejects_junk_without_streak_activity():
    with TestClient(app) as c:
        sid = _new_student(c, "Teach Back Junk")
        _enroll(c, sid, ("thermodynamics",))
        r = c.post("/teach-back/evaluate", json={
            "student_id": sid, "concept_id": "thermo__entropy", "explanation": "bcdf ghjk lmnq",
        })
        assert r.status_code == 422
        assert "clear explanation" in r.json()["detail"].lower()
        assert db.get_recent_activity(sid) == []


def test_teach_back_live_verifies_quotes_and_uses_gen(monkeypatch):
    fake_lesson = {
        "title": "Entropy",
        "summary": "",
        "key_points": [
            {"label": "Energy dispersal", "keywords": ["entropy"]},
            {"label": "Second law", "keywords": ["isolated"]},
        ],
        "follow_up": "Why does total entropy increase?",
        "follow_up_keywords": ["entropy"],
    }
    calls: dict[str, str] = {}

    def fake_chat_json(prompt, model_cls, role="gen", **kwargs):
        calls["role"] = role
        return teach_back_module._TeachBackLLM(
            points=[
                _GradePoint(present=1, quote="energy is dispersed"),
                _GradePoint(present=1, quote="entropy always decreases"),  # not in answer
            ],
            strengths=["Mentions energy dispersal."],
            gaps=["Second law not stated."],
            follow_up="Why does total entropy increase?",
        )

    monkeypatch.setattr(teach_back_module, "llm_available", lambda role="gen": True)
    monkeypatch.setattr(teach_back_module, "chat_json", fake_chat_json)
    monkeypatch.setattr(teach_back_module, "_lesson_or_default", lambda *_: fake_lesson)
    with TestClient(app) as c:
        sid = _new_student(c, "Teach Back Live")
        _enroll(c, sid, ("thermodynamics",))
        r = c.post("/teach-back/evaluate", json={
            "student_id": sid, "concept_id": "thermo__entropy",
            "explanation": "Energy is dispersed among more arrangements in the system.",
        })
        assert r.status_code == 200, r.text
        assert calls["role"] == "gen"
        # Only the verbatim supported point counts, not the LLM's unsupported claim.
        assert r.json()["rubric_coverage"] == 0.5
        assert r.json()["evaluation_mode"] == "live_llm"


def test_teach_back_llm_failure_returns_502_without_activity(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(teach_back_module, "llm_available", lambda role="gen": True)
    monkeypatch.setattr(teach_back_module, "chat_json", boom)
    with TestClient(app) as c:
        sid = _new_student(c, "Teach Back Outage")
        _enroll(c, sid, ("thermodynamics",))
        r = c.post("/teach-back/evaluate", json={
            "student_id": sid, "concept_id": "thermo__entropy",
            "explanation": "Entropy is a measure of how energy is dispersed in a system.",
        })
        assert r.status_code == 502
        assert db.get_recent_activity(sid) == []
