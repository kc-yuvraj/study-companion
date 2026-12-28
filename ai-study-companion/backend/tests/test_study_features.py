"""End-to-end tests for the offline/demo study flow and new grading/planning features."""
from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from app import db
from app.assessment import grade as grade_module
from app.assessment.grade import _GradePoint, grade_answer
from app.config import settings
from app.ingestion.common import load_chunks
from app.learner import profile as learner_profile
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
    monkeypatch.setattr(teach_back_module, "lesson_or_default", lambda *_: fake_lesson)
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


def test_zero_attempt_subject_is_not_started_and_weak_topics_exclude_untouched():
    with TestClient(app) as c:
        sid = _new_student(c, "Fresh Subject Test")
        _enroll(c, sid, ("thermodynamics",))
        subs = c.get(f"/subjects?student_id={sid}").json()
        thermo = next(s for s in subs if s["subject_id"] == "thermodynamics")
        assert thermo["studied_count"] == 0
        assert thermo["n_attempts"] == 0
        assert thermo["mastery"] == 0.0
        assert thermo["started"] is False
        dash = c.get(f"/dashboard/{sid}").json()
        assert dash["weak_concepts"] == []
        assert dash["stuck"] is None

        # One genuine attempt makes the concept eligible, but an untouched prior is not "weak".
        db.upsert_mastery(sid, "thermo__carnot", 0.2, n_attempts=1, n_correct=0, streak=0,
                          last_seen="2026-12-28T00:00:00+00:00")
        dash2 = c.get(f"/dashboard/{sid}").json()
        weak_ids = {w["concept_id"] for w in dash2["weak_concepts"]}
        assert "thermo__carnot" in weak_ids
        carnot = next(w for w in dash2["weak_concepts"] if w["concept_id"] == "thermo__carnot")
        assert carnot["n_attempts"] == 1
        untouched = {"thermo__energy", "thermo__entropy", "thermo__boltzmann", "thermo__free_energy"}
        assert not (set(weak_ids) & untouched)
        assert all(p["concept_id"] not in untouched for p in carnot["weak_prerequisites"])
        subs2 = c.get(f"/subjects?student_id={sid}").json()
        thermo2 = next(s for s in subs2 if s["subject_id"] == "thermodynamics")
        assert thermo2["studied_count"] == 1 and thermo2["started"] is True


def test_delete_resource_removes_files_chunks_concepts_and_index():
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Aldol condensation forms a carbon-carbon bond between an enolate and a carbonyl compound. "
        "The enolate attacks the carbonyl carbon and the product loses water during dehydration.",
        fontsize=11,
    )
    pdf_bytes = doc.tobytes()
    doc.close()

    with TestClient(app) as c:
        r = c.post("/ingest", files={"file": ("aldol_notes.pdf", pdf_bytes, "application/pdf")},
                   data={"subject_id": "Organic Delete Test"})
        assert r.status_code == 200, r.text
        assert c.get(f"/ingest/{r.json()['job_id']}").json()["status"] == "done"
        sid = "organic_delete_test"
        assert any(f["subject_id"] == sid and f["source"] == "aldol_notes.pdf"
                   for f in c.get("/library").json())
        assert (settings.UPLOAD_DIR / sid / "aldol_notes.pdf").exists()
        assert c.get("/graph", params={"subject_id": sid}).json()["nodes"]

        r = c.delete(f"/library/{sid}/aldol_notes.pdf")
        assert r.status_code == 200, r.text
        assert r.json()["deleted_chunks"] >= 1
        assert not any(f["subject_id"] == sid for f in c.get("/library").json())
        assert not (settings.UPLOAD_DIR / sid / "aldol_notes.pdf").exists()
        assert all(ch.subject_id != sid for ch in load_chunks(settings.CHUNKS_PATH))
        assert c.get("/graph", params={"subject_id": sid}).json()["nodes"] == []
        r404 = c.delete(f"/library/{sid}/aldol_notes.pdf")
        assert r404.status_code == 404


def test_delete_subject_with_resources_and_upload_size_guard(monkeypatch):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Photosynthesis converts light energy into chemical energy stored in glucose molecules "
        "inside chloroplasts using chlorophyll pigments and releasing oxygen.",
        fontsize=11,
    )
    pdf_bytes = doc.tobytes()
    doc.close()

    with TestClient(app) as c:
        sid = _new_student(c, "Delete Subject Test")
        r = c.post(f"/students/{sid}/subjects", json={"name": "Plant Delete Test"})
        assert r.status_code == 200
        subject_id = "plant_delete_test"
        r = c.post("/ingest", files={"file": ("plant.pdf", pdf_bytes, "application/pdf")},
                   data={"subject_id": subject_id})
        assert c.get(f"/ingest/{r.json()['job_id']}").json()["status"] == "done"

        # Deleting without the flag removes enrollment only and keeps resources.
        r = c.delete(f"/students/{sid}/subjects/{subject_id}")
        assert r.status_code == 200
        assert any(f["subject_id"] == subject_id for f in c.get("/library").json())
        assert (settings.UPLOAD_DIR / subject_id / "plant.pdf").exists()

        # Re-enroll, then delete with resources.
        c.post(f"/students/{sid}/subjects", json={"subject_id": subject_id})
        r = c.delete(f"/students/{sid}/subjects/{subject_id}?delete_resources=true")
        assert r.status_code == 200
        assert not any(f["subject_id"] == subject_id for f in c.get("/library").json())
        assert not (settings.UPLOAD_DIR / subject_id).exists()
        assert all(ch.subject_id != subject_id for ch in load_chunks(settings.CHUNKS_PATH))

        monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
        too_big = b"%PDF-1.4\n" + b"x" * (1024 * 1024 + 100)
        r = c.post("/ingest", files={"file": ("too_big.pdf", too_big, "application/pdf")},
                   data={"subject_id": "size_guard_test"})
        assert r.status_code == 413
        assert "MB" in r.json()["detail"]
        assert not any(f["source"] == "too_big.pdf" for f in c.get("/library").json())


def test_concept_name_normalization_and_noise_filters():
    from app.ingestion.concepts import (
        is_incidental_math,
        is_noise_concept,
        normalize_concept_name,
    )

    assert normalize_concept_name("Sn2_Rate") == "SN2 Rate"
    assert normalize_concept_name("Steric_Hindrance") == "Steric Hindrance"
    assert normalize_concept_name("Mechanism_Prediction") == "Mechanism Prediction"
    assert normalize_concept_name("Zaitsev'S Rule") == "Zaitsev's Rule"
    assert normalize_concept_name("B-Elimination") == "β-Elimination"
    assert normalize_concept_name("Acidity Of B Hydrogen") == "Acidity of β-Hydrogen"
    for noise in ("Examples", "Reaction", "Base", "Mechanism", "Substitution", "Oxygen", "Carbon", "Stability"):
        assert is_noise_concept(noise) is True
    assert is_noise_concept("Entropy") is False
    assert is_incidental_math("Partial Fractions", "photochem") is True
    assert is_incidental_math("Partial Fractions", "calculus") is False


def test_second_upload_merges_new_concepts_and_preserves_existing_ids():
    import pymupdf

    def make_pdf(text: str) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=11)
        data = doc.tobytes()
        doc.close()
        return data

    with TestClient(app) as c:
        sid = "merge_upload_test"
        r = c.post("/ingest", files={"file": ("first_notes.pdf", make_pdf(
            "Kinetics studies how fast reactions proceed and how concentration changes with time."
        ), "application/pdf")}, data={"subject_id": sid})
        assert c.get(f"/ingest/{r.json()['job_id']}").json()["status"] == "done"
        first_nodes = {n["id"]: n for n in c.get("/graph", params={"subject_id": sid}).json()["nodes"]}
        assert first_nodes

        r = c.post("/ingest", files={"file": ("second_notes.pdf", make_pdf(
            "Catalysts lower activation energy and increase the rate of a chemical reaction."
        ), "application/pdf")}, data={"subject_id": sid})
        assert c.get(f"/ingest/{r.json()['job_id']}").json()["status"] == "done"
        second_nodes = {n["id"]: n for n in c.get("/graph", params={"subject_id": sid}).json()["nodes"]}
        # Existing concept ids are preserved and a new concept from the second file is merged in.
        assert set(first_nodes).issubset(second_nodes)
        assert len(second_nodes) >= len(first_nodes) + 1
        chunks = [ch for ch in load_chunks(settings.CHUNKS_PATH) if ch.subject_id == sid]
        assert all(ch.concept_ids for ch in chunks)
        for concept_id in first_nodes:
            assert any(concept_id in ch.concept_ids for ch in chunks)


def test_attach_untagged_chunks_requires_positive_overlap():
    from app.api.ingest import _attach_untagged_chunks
    from app.schemas import Chunk

    concepts = {
        "s__entropy": {"name": "Entropy", "topic": "s__general", "chunk_ids": []},
        "s__enthalpy": {"name": "Enthalpy", "topic": "s__general", "chunk_ids": []},
    }
    unrelated = Chunk(
        id="aaaaaaaa", subject_id="s", text="Photosynthesis uses light in chloroplasts.",
        type="pdf", source="s/a.pdf", source_title="A", location={"page": 1},
        topic=None, concept_ids=[],
    )
    related = Chunk(
        id="bbbbbbbb", subject_id="s", text="Entropy increases when energy is dispersed.",
        type="pdf", source="s/a.pdf", source_title="A", location={"page": 2},
        topic=None, concept_ids=[],
    )
    assert _attach_untagged_chunks([unrelated, related], concepts) is True
    assert unrelated.concept_ids == []
    assert related.concept_ids == ["s__entropy"]
    assert related.topic == "s__general"


def test_library_lists_zero_chunk_files_and_rejects_bad_delete_paths():
    with TestClient(app) as c:
        ghost_dir = settings.UPLOAD_DIR / "ghost_subject"
        ghost_dir.mkdir(parents=True, exist_ok=True)
        ghost_file = ghost_dir / "failed.pdf"
        ghost_file.write_bytes(b"%PDF-1.4 failed")
        incoming = settings.UPLOAD_DIR / "_incoming"
        incoming.mkdir(parents=True, exist_ok=True)
        hidden_file = incoming / "hidden.pdf"
        hidden_file.write_bytes(b"%PDF-1.4 hidden")
        try:
            lib = c.get("/library").json()
            entry = next((f for f in lib if f["subject_id"] == "ghost_subject"
                          and f["source"] == "failed.pdf"), None)
            assert entry is not None and entry["n_chunks"] == 0
            assert not any(f["source"] == "hidden.pdf" for f in lib)

            r = c.delete("/library", params={"subject_id": "ghost_subject", "filename": "../secret.pdf"})
            assert r.status_code == 400
            r = c.delete("/library/ghost_subject/..%2Fsecret.pdf")
            assert r.status_code == 400

            r = c.delete("/library/ghost_subject/failed.pdf")
            assert r.status_code == 200, r.text
            assert not ghost_file.exists()
        finally:
            hidden_file.unlink(missing_ok=True)
            ghost_file.unlink(missing_ok=True)
            try:
                ghost_dir.rmdir()
            except OSError:
                pass


def test_files_route_blocks_staging_and_serves_safe_uploads():
    with TestClient(app) as c:
        safe = settings.UPLOAD_DIR / "safe_test_file.pdf"
        safe.write_bytes(b"%PDF-1.4 safe")
        staging = settings.UPLOAD_DIR / "_incoming" / "secret_test.pdf"
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.write_bytes(b"%PDF-1.4 secret")
        try:
            assert c.get("/files/safe_test_file.pdf").status_code == 200
            assert c.get("/files/_incoming/secret_test.pdf").status_code == 404
            assert c.get("/files/%2e%2e/README.md").status_code == 404
            assert c.get("/files/..%5CREADME.md").status_code == 404
        finally:
            safe.unlink(missing_ok=True)
            staging.unlink(missing_ok=True)


def test_delete_subject_progress_cascades_only_when_resources_deleted():
    sid = "s_progress_cascade_test"
    if db.get_student(sid) is None:
        db.create_student(sid, "Cascade Test", None, 60, {})
    subject = "cascade_subject"
    concept = "cascade_subject__concept"
    db.upsert_mastery(sid, concept, 0.4, 2, 1, 0, "2026-12-28T00:00:00+00:00")
    db.create_backlog_item(sid, activity_type="review", title="Review cascade", subject_id=subject,
                           concept_id=concept)
    db.add_activity(sid, "review", subject_id=subject, concept_id=concept, minutes=5)
    db.create_teachback_session("tb_cascade_test", sid, concept, subject, "explanation",
                                [], [], 0.0, "?", [])
    db.create_teach_plan("tp_cascade_test", sid, [subject], [concept], [
        {"step_type": "lesson", "concept_id": concept, "subject_id": subject, "title": "Learn"},
    ])
    counts = db.delete_subject_progress(sid, subject, {concept})
    assert counts["mastery"] >= 1
    assert counts["teachback_sessions"] >= 1
    assert counts["teach_plans"] >= 1
    assert counts["backlog_items"] >= 1
    assert counts["study_activity"] >= 1
    assert db.get_mastery(sid).get(concept) is None
    assert db.get_teach_plan("tp_cascade_test", sid) is None
    assert all(r["subject_id"] != subject for r in db.get_recent_activity(sid, limit=20))
    assert db.get_teachback_session("tb_cascade_test") is None
    assert all(item.get("subject_id") != subject for item in db.get_backlog(sid, include_done=True))


def test_self_levels_used_for_uninitialized_concept_topic():
    sid = "s_self_level_topic_test"
    if db.get_student(sid) is None:
        db.create_student(sid, "Self Level Test", None, 60, {"calc__limits": "confident"})
    masteries = learner_profile.get_concept_masteries(sid, ["calc__limits"])
    assert masteries["calc__limits"] == 0.55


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
