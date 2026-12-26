"""End-to-end tests for the offline/demo study flow and new grading/planning features."""
from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from app.assessment.grade import grade_answer
from app.main import app
from app.retrieval.search import retrieve
from app.schemas import QuestionFull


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
        assert d["backlog_count"] >= 1
        assert d["online_mode"]["mode"] in ("demo", "live")
        assert any(w["weak_prerequisites"] for w in d["weak_concepts"])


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
