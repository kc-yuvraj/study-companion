# AI Study Companion — Team Guide & Quick Start

Multimodal AI Hackathon 2026 · Track D: Personalized Tutoring & Adaptive Learning

---

## 1. Quick Start

### Phase A: Offline Knowledge Base Build (Kaggle/Colab GPU)
1. Upload your course lecture videos (.mp4), textbooks (.pdf), and slide decks (.pdf/.pptx) to `data/uploads/`.
2. Configure `.env` with your API keys.
3. Install build dependencies:
   ```bash
   pip install -r requirements-build.txt
   ```
4. Run the knowledge base ingestion & concept DAG build:
   ```bash
   python scripts/build_kb.py --input data/uploads --stages ingest,concepts,index
   ```
5. Pre-build and verify the question bank:
   ```bash
   python scripts/build_bank.py
   ```
6. Compress the `data/` directory and download to your local serving machine.

---

### Phase B: Local Serving (Laptop)
1. Unzip `data/` into `backend/data/`.
2. Install lightweight serving dependencies:
   ```bash
   pip install -r requirements-serve.txt
   ```
3. Run the backend server:
   ```bash
   uvicorn app.main:app --port 8000 --reload
   ```
4. Run pre-demo smoke tests:
   ```bash
   python scripts/smoke_test.py
   ```

---

## 2. API Contract Summary

Base URL: `http://localhost:8000` (FastAPI Swagger interactive docs at `/docs`)

| Route | Method | Description |
|---|---|---|
| `/health` | GET | Check service and knowledge base status |
| `/students` | POST | Register student with onboarding diagnostic intake |
| `/chat` | POST | Grounded Q&A with citations, refusal, and check question |
| `/source/{chunk_id}` | GET | Returns chunk metadata and exact file page/time link |
| `/quiz` | POST | Generate adaptive or diagnostic quiz |
| `/quiz/{quiz_id}/submit` | POST | Grade submission, update BKT, return citations |
| `/quiz/{quiz_id}/report` | GET | Post-quiz analysis, misconceptions & study links |
| `/learner/{id}/mastery` | GET | Per-topic and per-concept mastery with forgetting decay |
| `/learner/{id}/schedule` | GET | Personalized study schedule with forgetting curve |
| `/learner/{id}/flashcards` | GET | Flashcard revision for weak concepts |
| `/graph` | GET | Concept dependency graph with mastery coloring |
| `/library` | GET | List indexed course materials |
| `/ingest` | POST | Demo-sized multipart upload |
