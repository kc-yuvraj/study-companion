# Study Companion

**Study Companion** is an AI-powered, source-grounded study app for school and college students. Upload your own course notes (PDF, slides, images, or video), and the app turns them into a personal study workspace: a cited tutor, guided Teach Me lessons, Teach It Back checks, quizzes, flashcards, and a concept map.

Repository: <https://github.com/kc-yuvraj/study-companion>

---

## Features

- **Grounded Tutor** — ask questions from your uploaded material; answers include clickable citations linking back to the source page/excerpt. Questions outside the selected course are refused instead of hallucinated.
- **Teach Me** — builds a step-by-step lesson → quick check → Teach It Back session, with prerequisite review when needed.
- **Teach It Back** — explain a concept in your own words (typed or voice) and get strengths, gaps, and a follow-up question. Works with an LLM or a keyword rubric offline.
- **Practice** — adaptive quizzes with MCQ, short-answer, numerical and unit-aware grading, handwritten-step photo review, detailed result feedback, a dynamic flashcard deck with Reload, and an interactive Concept Map.
- **Subjects & Resources** — add/rename/delete subjects, upload/manage/delete resources, drag-and-drop uploads, and timetable settings (exam dates, daily minutes, priority).
- **Teacher Voice (two-way)** — speak replies and lessons aloud with free neural voices (`edge-tts`), automatic fallback to the browser voice when offline, and browser speech recognition for hands-free Voice mode.
- **Vision** — upload a photo of notes for tutor image questions, or a photo of handwritten numerical working for per-step feedback. Works with any OpenAI-compatible vision model (NVIDIA NIM or Gemini AI Studio).
- **Personalization** — Light/Dark/System themes, daily goal, quiz/flashcard defaults, voice and speech-speed settings; preferences saved locally in the browser.
- **Offline / Demo mode** — runs without API keys using local retrieval models, extractive tutor answers, and deterministic grading fallbacks.

---

## Tech Stack

| Layer | Stack |
|---|---|
| Backend | Python, FastAPI, Pydantic, SQLite, Qdrant (embedded), rank-bm25, sentence-transformers, PyMuPDF |
| AI (optional) | OpenAI-compatible providers (NVIDIA NIM primary, OpenCode fallback), Gemini AI Studio vision support, Edge TTS, Sarvam STT (optional) |
| Frontend | React 19, TypeScript, Vite, lucide-react, KaTeX, hand-written CSS |
| Tests | pytest, FastAPI TestClient; TypeScript check + Vite build |

**Requirements:** Python 3.11+ (tested on Python 3.14) and Node.js 20+ (for frontend development/build).

---

## Quick Start (Windows / PowerShell)

The repo contains the backend and frontend under `ai-study-companion/`.

### 1. Backend setup

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r ai-study-companion\backend\requirements-build.txt
```

`requirements-build.txt` includes everything (PDF/slides/video ingestion, vision, voice).
For a lighter install without video/slide extras, use `requirements-serve.txt`.

Optional: create `ai-study-companion\backend\.env` from `ai-study-companion\backend\.env.example` if you want live AI providers. Never commit `.env` — it is gitignored.

### 2. Launch the app (recommended for demo)

Open **two PowerShell terminals** from the repository root.

**Terminal 1 — Backend (offline/demo mode, no API keys needed):**

```powershell
# Force offline/demo mode for this terminal only (overrides any keys in .env)
$env:GEN_API_KEY = ""; $env:VERIFY_API_KEY = ""; $env:VISION_API_KEY = ""; $env:FALLBACK_API_KEY = ""

cd ai-study-companion\backend
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Wait for `Application startup complete` — the first start takes about 40–60 seconds because the local embedding and reranker models load and are cached locally.

**Terminal 2 — Frontend dev server:**

```powershell
cd ai-study-companion\frontend
npm install
npm run dev
```

Then open **http://127.0.0.1:5173** in Chrome or Edge.

> The frontend dev server sends API requests to `http://127.0.0.1:8000` by default. To use another backend URL, set `VITE_API_BASE` before `npm run dev`.

### 3. Alternative: single-server mode (prebuilt frontend)

The backend serves the built React app from `frontend/dist` when present:

```powershell
# Build frontend (only needed after frontend changes)
cd ai-study-companion\frontend
npm install
npm run build

# Start backend only; it serves both API and UI
cd ..\backend
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**.

### 4. Running with live AI providers

Put keys in `ai-study-companion\backend\.env` (see `.env.example`), then start the backend **without** emptying the key variables:

```powershell
cd ai-study-companion\backend
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- **Generation:** NVIDIA NIM (`GEN_*`) is the primary tutor/grading model; optional OpenCode fallback (`FALLBACK_*`).
- **Verification:** `VERIFY_*` adds a second-model citation check; falls back to the generation model if not configured.
- **Vision:** set `VISION_*`. Gemini AI Studio is supported via its OpenAI-compatible endpoint — uncomment the Gemini lines in `.env.example` and add your key. Recommended for handwritten notes/diagrams.
- **Voice output:** `/voice/speak` uses `edge-tts` (free, no API key; needs internet) and falls back to the browser's built-in voice automatically.
- **Voice input:** browser Web Speech API is the default (Chrome/Edge). Optional server-side STT via Sarvam (`SARVAM_*`) is available but not required.

The Today page and Settings modal show whether the app is in **Live** or **Local/Demo** mode.

---

## Using the App

1. **Today** — see your next recommended study step, exam countdown, daily schedule, subject progress, and weak topics.
2. **Subjects & Resources** — add a subject, then upload PDF/PPTX/image/video notes (drag-and-drop or file picker). Existing files can be deleted from the same modal.
3. **Tutor → Ask** — ask a question from your notes. Each course keeps its own chat history. Use **Speak/Stop** or enable **Voice mode** for hands-free replies.
4. **Tutor → Teach Me** — choose concepts and build a lesson/quiz/Teach-It-Back session.
5. **Tutor → Teach It Back** — pick a concept, explain it, and review strengths, gaps, and a follow-up question.
6. **Practice** — switch between Quizzes, Flashcards, and Concept Map. Quiz types include MCQ, short answer, numerical with units, and photo-of-working review. Leaving an unfinished quiz asks for confirmation.
7. **Settings** — switch theme (Light/Dark/System), set quiz/flashcard defaults and daily goal, choose voice and speech speed, test the voice, or clear local browser cache.

### Handy URLs when running locally

| Service | URL |
|---|---|
| Frontend (dev server) | `http://127.0.0.1:5173` |
| Backend / API docs (Swagger) | `http://127.0.0.1:8000/docs` |
| Backend health | `http://127.0.0.1:8000/health` |
| Built frontend (single-server mode) | `http://127.0.0.1:8000/` |

---

## Offline vs Live behavior

| Capability | Offline / Demo mode | Live mode |
|---|---|---|
| Tutor answers | Extractive answer from retrieved chunks + citations | LLM answer grounded in sources + citation verification |
| Detailed lessons | Authored seed lessons / base lesson fallback | LLM-generated structured detailed lessons (cached on disk) |
| Short-answer grading | Synonym-aware rubric / keyword matching | LLM rubric grading with quote-backed evidence |
| Flashcards | Content-based extractive cards | LLM-generated specific cards |
| Newly uploaded subjects quiz | No auto-generated questions (guidance shown) | Verified question generation from uploaded material |
| Vision (images/handwriting) | Clear configuration guidance message | OpenAI-compatible vision model (NVIDIA or Gemini) |
| Voice output | Browser speech synthesis fallback if TTS fails | `edge-tts` neural voices with browser fallback |
| Voice input | Browser Web Speech API | Browser Web Speech API (Sarvam optional) |

---

## How It Works (short)

1. **Ingest** — documents are parsed into page/section chunks (max 300 words, 40-word overlap, never crossing pages); slides, images, and videos are supported.
2. **Index** — chunks are embedded with `BAAI/bge-small-en-v1.5`, stored in embedded Qdrant, and indexed with BM25.
3. **Retrieve** — hybrid dense + BM25 retrieval with reciprocal rank fusion and a cross-encoder reranker (`ms-marco-MiniLM-L-6-v2`).
4. **Grounded refusal** — a combined reranker + lexical-coverage gate rejects unrelated questions while accepting reading-passage answers whose reranker score alone is modest.
5. **Concepts & graph** — concepts, topics, and prerequisite edges are extracted per subject (LLM when available, content-derived fallback otherwise) and scoped by subject id.
6. **Learn** — lessons, Teach It Back, quizzes, flashcards, and the planner all read from the same subject-scoped knowledge index.
7. **Progress** — mastery is updated with a Bayesian Knowledge Tracing model; attempts, streaks, activity, and backlog are stored in SQLite.

---

## Project Structure

```text
.
├── README.md
└── ai-study-companion/
    ├── backend/
    │   ├── app/
    │   │   ├── api/            # FastAPI routes: chat, quiz, learner, study, ingest, vision, media
    │   │   ├── assessment/     # question generation/selection, grading, flashcards
    │   │   ├── ingestion/      # PDF, slides, video, image/figure and concept extraction
    │   │   ├── learner/        # BKT mastery, profile
    │   │   ├── retrieval/      # index, hybrid search, grounded answering
    │   │   ├── services/       # planner, Teach Me, Teach Back, detailed lessons, text matching
    │   │   ├── llm.py          # single LLM/vision gateway (OpenAI-compatible providers)
    │   │   ├── config.py       # settings (env-driven)
    │   │   ├── db.py           # SQLite persistence
    │   │   └── main.py         # FastAPI entry point
    │   ├── seed/demo/          # demo bootstrap data / automated-test fixtures
    │   ├── scripts/            # demo seed builder
    │   ├── tests/              # pytest regression and end-to-end tests
    │   ├── requirements-build.txt
    │   ├── requirements-serve.txt
    │   └── .env.example
    └── frontend/
        ├── src/
        │   ├── components/     # AskTutor, TeachMeRunner, TeachBackRunner, QuizRunner, Flashcards, ConceptMap, etc.
        │   ├── views/          # Today, Tutor, Practice
        │   ├── lib/            # preferences, formatting, math helpers
        │   ├── utils/          # speech playback (TTS + browser fallback)
        │   └── styles/         # hand-written CSS (base/components/views)
        ├── dist/               # prebuilt production frontend (served by FastAPI)
        ├── package.json
        └── vite.config.ts
```

Runtime data (`ai-study-companion/backend/data/`: uploads, media, SQLite DB, indexes) and `backend/.env` are gitignored and stay local.

---

## Testing

From the repository root:

```powershell
# Backend tests (isolated temp data, offline models/hash embeddings)
cd ai-study-companion\backend
..\..\.venv\Scripts\python.exe -B -m pytest -q

# Frontend type-check + production build
cd ..\frontend
npx tsc --noEmit
npm run build
```

Last verified: **74 backend tests passed** (2 non-fatal warnings), `tsc --noEmit` clean, `npm run build` clean.

---

## Configuration Reference (`.env.example`)

| Group | Variables | Notes |
|---|---|---|
| Primary generation | `GEN_BASE_URL`, `GEN_API_KEY`, `GEN_MODEL` | OpenAI-compatible chat model |
| Verification | `VERIFY_BASE_URL`, `VERIFY_API_KEY`, `VERIFY_MODEL` | Optional second opinion; falls back to generation |
| Vision | `VISION_BASE_URL`, `VISION_API_KEY`, `VISION_MODEL` | NVIDIA NIM or Gemini AI Studio OpenAI endpoint |
| Fast model | `FAST_MODEL` | Optional cheaper model for query rewriting |
| Fallback provider | `FALLBACK_BASE_URL`, `FALLBACK_API_KEY`, `FALLBACK_MODEL`, `VISION_FALLBACK_MODEL` | Optional secondary provider |
| Voice input (optional) | `SARVAM_API_KEY`, `SARVAM_STT_MODEL` | Browser Web Speech works without this |
| Retrieval models | `EMBED_MODEL`, `RERANK_MODEL`, `DEVICE` | Local Hugging Face models; downloaded once |
| Other | `DATA_DIR`, `REFUSE_SCORE_THRESHOLD`, `CORS_ORIGINS`, `NVIDIA_DISABLE_THINKING` | Sensible defaults are set in `app/config.py` |

---

## Limitations & Notes

- **First startup is slow (~40–60s)** while local embedding/reranker models load; subsequent requests are fast.
- **Offline/demo mode is intentionally limited**: no LLM-generated detailed lessons, no auto-generated quiz questions for brand-new uploads, and simpler semantic grading. Use live keys for the complete experience.
- **Vision** requires a working vision provider; if it is unconfigured or the provider fails, the app shows a clear retryable error. Gemini AI Studio via its OpenAI-compatible endpoint is recommended for handwriting.
- **Neural voice** (Edge TTS) needs internet access to the Microsoft speech service; browser speech synthesis is used automatically otherwise. Speech-recognition mic input works best in Chrome or Edge.
- **Video ingestion** uses `faster-whisper` (`large-v3`) and OpenCV keyframes; first use downloads a large model and needs appropriate CPU/GPU resources. It is not required for text/PDF demos.
- **NCERT/course PDFs**: upload your own licensed course material; files uploaded locally are not committed to Git.
- API keys are never committed; keep `.env` local.

---

## Contributing / Development

- Backend uses a single gateway in `app/llm.py` for all model calls — keep providers OpenAI-compatible.
- Frontend preferences are stored in `localStorage` under `study-companion:preferences`.
- After frontend changes, run `npm run build` so the single-server (FastAPI-served) frontend stays up to date.
- Keep runtime data isolated when testing by setting `DATA_DIR` to a temporary directory (the pytest suite does this automatically).
