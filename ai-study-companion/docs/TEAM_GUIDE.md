# Study Companion — Developer Quick Start

The full guide is in the repository root [`README.md`](../../README.md).

## Run the demo

```powershell
# from the repository root
.\.venv\Scripts\Activate.ps1

cd ai-study-companion\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. The first start builds the tracked demo course in `backend/seed/demo`.

## Optional API keys

Copy `backend/.env.example` to `backend/.env` and fill the provider/model values. With no keys, the app runs in **Demo mode** (local retrieval, seeded bank, offline rubric grading). With keys, chat/Teach It Back/vision switch to live LLM calls.

## Useful commands

```powershell
# tests (isolated temp data, hash embeddings, no network)
cd ai-study-companion\backend
python -B -m pytest -q

# measured retrieval/refusal pilot
python -B eval\run_eval.py

# rebuild tracked demo course seed
python scripts\build_demo_seed.py
```

## Frontend

The built React app is in `ai-study-companion/frontend/dist` and served by FastAPI. To work on it:

```powershell
cd ai-study-companion\frontend
npm install
npm run dev            # http://127.0.0.1:5173 with backend at :8000
npm run build          # re-creates dist/ for FastAPI to serve
```

## Where things live

- `app/api/study.py` — dashboard, subjects, backlog, streak, plan, Teach Me, Teach It Back, lessons
- `app/api/vision.py` — image chat, handwritten numerical step review, optional Sarvam transcription
- `app/services/` — planner, teach_me, teach_back, lessons, progress, text matching
- `app/demo_seed.py` — idempotent runtime seed/bootstrap
- `app/db.py` — SQLite schema + helpers for new tables
- `backend/seed/demo/` — tracked original course pages, JSON seed, PDFs
- `backend/eval/run_eval.py` — real measured retrieval/refusal evaluation
