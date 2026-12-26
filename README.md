# Study Companion

**Don’t just get the answer. Prove you understand it.**

Study Companion is a course-grounded AI tutor and learning loop built for students who want durable understanding, not the feeling of understanding. It turns your course notes into a guided loop of:

**Ask from your notes → check the source → take a short quiz → teach it back → follow an adaptive study plan.**

Built by extending the earlier AI Study Companion backend prototype from the Multimodal AI Hackathon into a complete, student-facing product.

---

## What is new

The original repository (baseline commit `ce417b7`) was a backend-only prototype with no frontend, no demo data, a placeholder README, and hardcoded metrics in an evaluation script. This version adds:

- **A complete React + TypeScript student app** served by FastAPI
- **Grounded tutor chat** with clickable `[n]` citations and a **View original source** modal (page image + exact excerpt + open PDF)
- **Teach It Back** — the student explains a concept closed-book; the tutor returns multiple strengths and gaps, exactly one follow-up question, source comparison, and a mastery update
- **Teach Me** — turns a subject, multiple subjects, or a selected set of concepts into a guided path of lessons, quick checks, Teach It Back moments, and review breaks
- **Prerequisite gate** — weak prerequisites get a booster step before the dependent concept
- **Backlog** — skipping a task defers it into a visible backlog instead of deleting it; completing the matching Teach It Back clears it
- **Multi-subject study planner** — exam dates, priorities, daily minutes, mastery and prerequisites produce an interleaved plan; supports one subject or several
- **Unit-aware numerical grading + structured scientific-notation input**; optional photo-of-work step review via a vision-language model
- **One-way voice input** on chat, short answers, Teach It Back and follow-ups (browser Web Speech API; optional Sarvam server transcription)
- **Image input** (PNG/JPG/JPEG) for questions about notes, diagrams or problems
- **Active study streak** with no harsh loss mechanics
- **Subject-scoped data** (`subject_id`) across chunks, questions, concepts, retrieval and quiz selection
- **Real evaluation script** (`backend/eval/run_eval.py`) replacing the old hardcoded “RAGAS” numbers
- **Built-in demo course** (two original, rights-safe lecture packs) and demo student so a fresh clone works immediately

---

## Why this design?

The product is deliberately built around evidence-based learning principles, not just “chat with a PDF”:

| Design choice | Evidence |
|---|---|
| Hints and checks instead of answer dumping | Bastani et al. (2025, PNAS) found unfettered GPT-4 access hurt unassisted exam performance; safeguards mitigated the harm |
| Retrieval practice, quick checks | Roediger & Karpicke (2006): testing improved long-term retention more than restudying |
| Teach It Back / self-explanation | Bisra et al. (2018) meta-analysis; Chase et al. (2009) protégé effect with teachable agents |
| Show original source & fade simplification | Kalyuga (2007): expertise reversal — support should fade as knowledge grows |
| Spaced, interleaved planning | Cepeda et al. (2006); Rohrer et al. (2015) |
| Hidden tests + active generation instead of passive AI use | Fan et al. (2025): ChatGPT improved essay scores but not transfer; “metacognitive laziness” risk |

These are design principles, not proof that this specific product improves learning. We do not claim an RCT result; see [Evaluation](#evaluation).

---

## Quick start (Windows / PowerShell)

Requires Git, Python 3.12+ (tested on 3.14), and Node 20+ only if rebuilding the frontend.

```powershell
git clone https://github.com/kc-yuvraj/ai-study-companion.git
cd ai-study-companion

py -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install backend dependencies
pip install -r ai-study-companion\backend\requirements-serve.txt

# Start the app (backend + prebuilt frontend)
cd ai-study-companion\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**.

On first start the app:
1. copies the tracked demo course from `backend/seed/demo` into the ignored `backend/data` runtime directory;
2. builds the small local retrieval index (downloads `BAAI/bge-small-en-v1.5` and `cross-encoder/ms-marco-MiniLM-L-6-v2` once);
3. seeds the demo student (`s_demo`, “Ananya”), two subjects, mastery state, streak history and one backlog item.

If PowerShell blocks `.venv` activation, use `..\..\.venv\Scripts\python.exe` directly.

### Run modes

| Mode | How | What works |
|---|---|---|
| **Demo mode** (default) | Leave API keys blank | Full UI, 18-question quiz bank, citations and source viewer, extracted answers from passages, offline rubric Teach It Back, planner, streak, backlog, unit grading |
| **Live mode** | Add API keys in `backend/.env` | LLM-written grounded explanations, AI verification, AI-written Teach It Back feedback, AI step/photo review |

> Demo mode answers in chat are extractive summaries from your course, clearly distinct from live AI answers. The sidebar shows which mode is active.

---

## API keys (optional for Demo mode)

A ready-to-copy template is at **`ai-study-companion/backend/.env.example`**.

```powershell
copy ai-study-companion\backend\.env.example ai-study-companion\backend\.env
```

Fill the keys/models you have:

- **Primary reasoning provider — NVIDIA NIM** (`GEN_BASE_URL`, `GEN_API_KEY`, `GEN_MODEL`)
  - Use a strong instruct model for tutoring/generation.
  - Use a second model (ideally another family) for `VERIFY_MODEL`.
  - Use a vision-language model for `VISION_MODEL` (PNG/JPG input + handwritten numerical steps).
- **Optional fallback — OpenCode Go** (`FALLBACK_BASE_URL=https://opencode.ai/inference/go/openai/v1`, `FALLBACK_API_KEY`, `FALLBACK_MODEL`). Calls automatically try the fallback when the primary fails. The backend sends the required `x-opencode-session` header and a non-generic User-Agent. Pick a Go model from `https://opencode.ai/inference/go/v1/models` using your key. OpenCode Go is intended for coding-agent traffic, so treat it as a dev/fallback provider rather than the main classroom runtime.
- **Optional voice — Sarvam** (`SARVAM_API_KEY`, `SARVAM_STT_MODEL`, default `saaras:v4`). Without a key, the UI’s microphone button uses browser Web Speech in Chrome/Edge.

Keys are read server-side only; `.env` is gitignored and never sent to the browser. No provider key is required to explore the demo.

---

## Demo course

Original, short, rights-safe lecture notes are generated by `backend/scripts/build_demo_seed.py` and committed under `backend/seed/demo/`:

- **Thermodynamics: Energy, Entropy, and Cycles** — 6 pages / 5 concepts
- **Calculus I: Limits, Derivatives, and Optimization** — 4 pages / 4 concepts
- 18 original verified questions (MCQ, short answer, numerical with units)
- 9 authored micro-lessons and Teach It Back rubrics

Rebuild the seed (optional):

```powershell
cd ai-study-companion\backend
python scripts\build_demo_seed.py
```

To reset the demo student/progress, stop the server, delete `backend\data\app.db` (generated, ignored), and restart.

---

## Project structure

```text
ai-study-companion/
├── README.md                       # this file
├── ai-study-companion/
│   ├── backend/
│   │   ├── app/
│   │   │   ├── main.py             # FastAPI app + startup seed + frontend serving
│   │   │   ├── config.py           # providers, models, paths
│   │   │   ├── llm.py              # API calls, fallback, local embeddings, vision
│   │   │   ├── db.py               # SQLite: students, quizzes, mastery, backlog, plans, teach-back
│   │   │   ├── demo_seed.py        # runtime bootstrap of demo data
│   │   │   ├── subjects.py         # subject ID normalisation
│   │   │   ├── api/                # chat, ingest, learner, media, quiz + study, vision/voice
│   │   │   ├── retrieval/          # hybrid retrieval, citations, index
│   │   │   ├── assessment/         # quiz generation/selection, grading, verification, report
│   │   │   ├── learner/            # BKT mastery, forgetting decay, single-subject scheduler
│   │   │   └── services/           # planner, teach_me, teach_back, lessons, progress, text_match
│   │   ├── seed/demo/              # tracked demo PDFs, page images, JSON data
│   │   ├── scripts/                # build_demo_seed.py, smoke_test.py, build_kb.py, build_bank.py
│   │   ├── tests/                  # pytest suite (isolated temp data dir)
│   │   ├── eval/run_eval.py        # real retrieval/refusal evaluation
│   │   ├── requirements-serve.txt  # run the app/demo
│   │   └── requirements-build.txt  # optional offline ingestion/building stack
│   └── frontend/                   # React + Vite + TypeScript + hand-written CSS
│       ├── src/                    # views + components + api.ts + styles.css
│       └── dist/                   # production build served by FastAPI
└── docs/                           # updated guides + measured evaluation report
```

---

## Main flows to try

1. **Today** — shows one next best step. On a fresh demo, it highlights *Entropy and the Second Law* as the weak prerequisite behind weaker concepts. Click **Teach me Entropy** or **Quick quiz instead**.
2. **Study → Ask the tutor** — ask *“Can entropy decrease in a refrigerator?”*; click an inline `[1]` citation or **View original source** to see the page image and excerpt. Answer the inline check question.
3. **Study → Teach Me** — pick Thermodynamics or a few concepts; the path contains lesson → quick check → Teach It Back → review breaks. Use **Skip for now** on any step to see it move to Backlog.
4. **Practice** — run a 3–5 question quiz. For numerical questions use the value/exponent/unit fields or upload a photo of your work.
5. **Teach Back** — explain a concept closed-book (type or dictate), get multiple strengths and gaps, answer the single follow-up, and compare with the original source.
6. **Plan** — inspect the interleaved multi-subject week, edit exam dates/minutes, add or remove subjects; **New plan** remains flexible.
7. **Backlog** — sidebar badge; clear skipped items after revisiting them.

---

## API overview (new/extended)

Existing API (from the original backend) remains available: `/chat`, `/students`, `/learner/{id}/mastery`, `/schedule`, `/flashcards`, `/graph`, `/topics`, `/quiz`, `/ingest`, `/library`, `/source/{chunk_id}`.

New endpoints:

| Method | Path | Purpose |
|---|---|---|
| GET | `/dashboard/{student_id}` | Aggregated home data, next action, weak concepts, mode, streak, backlog count |
| GET | `/subjects?student_id=` | Catalog + enrolled subjects with mastery and exam countdown |
| POST / DELETE | `/students/{id}/subjects` | Add/update/remove a subject, exam date, priority, daily minutes |
| GET | `/plan/{student_id}` | Multi-subject, exam-aware, interleaved study plan |
| GET | `/backlog/{student_id}` | Open skipped items |
| POST | `/backlog` / `/backlog/{student_id}/{item_id}/resolve` | Create / clear backlog item |
| GET / POST | `/streak/{id}`, `/activity` | Active-study streak |
| POST | `/teach-me/plan` | Build a Teach Me path (with automatic weak-prerequisite boosters) |
| GET | `/teach-me/{plan_id}` | Serialized plan with progress and current step |
| POST | `/teach-me/{plan_id}/step/{step_id}/complete` or `/skip` | Advance plan; skipping creates Backlog |
| GET | `/lesson/{student_id}/{concept_id}` | Lesson, key points, citations, original excerpt |
| POST | `/teach-back/evaluate` | Evaluate a closed-book explanation (multiple strengths/gaps, one follow-up) |
| POST | `/teach-back/{session_id}/follow-up` | Evaluate the single follow-up, update mastery, clear backlog |
| POST | `/vision/chat` | PNG/JPG/JPEG image question (requires vision model) |
| POST | `/quiz/{quiz_id}/questions/{question_id}/steps` | Review handwritten numerical steps from a photo (requires vision model) |
| POST | `/voice/transcribe` | Optional Sarvam speech-to-text |

---

## Evaluation

Old `eval/run_ragas.py` contained hardcoded values (`faithfulness = 0.94`, etc.) and was removed. The replacement is:

```powershell
cd ai-study-companion\backend
python -B eval\run_eval.py
```

It measures actual retrieval/refusal performance on the 18 seeded questions and 8 off-topic questions, writing `docs/results/evaluation.md` and `.json`. It never reports an invented RAGAS score and does not claim a learning-outcome trial.

**Important:** the 18 in-scope questions were authored alongside the demo pages, so they are not a held-out benchmark. A high score is a wiring/sanity check (does retrieval find the intended page and reject unrelated topics?), not evidence of generalisation. Live answer quality should be evaluated separately once API keys are configured.

**Verified learning-science references**

- Bastani, H. et al. (2025). Generative AI without guardrails can harm learning: Evidence from high school mathematics. *PNAS*, 122(26), e2422633122. https://doi.org/10.1073/pnas.2422633122
- Kestin, G. et al. (2025). AI tutoring outperforms in-class active learning. *Scientific Reports*, 15, 17458. https://doi.org/10.1038/s41598-025-97652-6
- Fan, Y. et al. (2025). Beware of metacognitive laziness. *British Journal of Educational Technology*, 56(2), 489–530. https://doi.org/10.1111/bjet.13544
- Roediger, H. L., & Karpicke, J. D. (2006). Test-enhanced learning. *Psychological Science*, 17(3), 249–255. https://doi.org/10.1111/j.1467-9280.2006.01693.x
- Bisra, K. et al. (2018). Inducing self-explanation: A meta-analysis. *Educational Psychology Review*, 30, 703–725. https://doi.org/10.1007/s10648-018-9434-x
- Chase, C. C. et al. (2009). Teachable agents and the protégé effect. *Journal of Science Education and Technology*, 18, 334–352. https://doi.org/10.1007/s10956-009-9180-4
- Rohrer, D. et al. (2015). Interleaved practice improves mathematics learning. *Journal of Educational Psychology*, 107(3), 900–908. https://doi.org/10.1037/edu0000001
- Cepeda, N. J. et al. (2006). Distributed practice in verbal recall tasks. *Psychological Bulletin*, 132(3), 354–380. https://doi.org/10.1037/0033-2909.132.3.354
- Kalyuga, S. (2007). Expertise reversal effect and its implications for learner-tailored instruction. *Educational Psychology Review*, 19, 509–539. https://doi.org/10.1007/s10648-007-9054-3

---

## Testing

```powershell
cd ai-study-companion\backend
python -B -m pytest -q
```

The suite uses an isolated temp data directory, hash embeddings and no network/API calls. It covers BKT, grading (including units and offline rubrics), retrieval scoping, chat + check question, Teach It Back, Teach Me skip/backlog/streak, multi-subject planning, dashboard state, and vision/voice unavailability messages.

---

## Limitations & honest notes

- Single demo learner; no authentication or multi-tenant security layer (out of scope for this hackathon build).
- Demo-mode chat answers are extractive passages, not fluent LLM explanations; live quality depends on the configured API model.
- Vision and server-side voice endpoints return a clear configuration message until keys/models are added.
- The demo course is small (10 pages); the evaluation is a retrieval/refusal pilot, not a classroom efficacy study.
- The old PDF/video ingestion path remains in the backend but is not the primary demo flow; ingestion in the UI is intentionally deferred so the core learning loop stays reliable.
- `ragas` is not installed/used; the fake scoring script was deleted.

---

## AI use disclosure

AI coding assistants (OpenCode agent, including this build session) were used for software engineering, UI/CSS, test writing, seed lecture-note drafting, and documentation. The product calls external LLMs only when the user configures API keys; offline Demo mode uses local embeddings, a local reranker and deterministic rubric/heuristic grading. All learning claims are design rationale grounded in cited research, not claims of measured efficacy for this build.
