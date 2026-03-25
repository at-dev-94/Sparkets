# Sparkz Disclosure Checklist MVP

Full-stack MVP implemented from the provided requirements and design references:

- Frontend: React + TypeScript (Vite)
- Backend API + AI engine: Python + FastAPI (single process)

## Project Structure

- `frontend`: UI for upload, framework selection, and checklist result review.
- `backend-python`: API (`/api/*`), GDPR-first PII redaction, Pinecone RAG, and disclosure scoring.

## How It Works

1. User submits company, framework, and financial statement text (or file) in the React app.
2. FastAPI loads checklist items for the framework from `backend-python/database/*.json`, caps rows via `CHECKLIST_MAX_ITEMS` (default 300).
3. Python:
   - redacts PII (emails, phones, personal IDs, names),
   - chunks document content,
   - embeds and stores vectors in Pinecone,
   - retrieves evidence per requirement and scores `Missing` / `Partially Met` / `Fully Met`.
4. Frontend renders summary stats and full checklist table; CSV/PDF export calls the same Python server.

## Run Locally

Use **two terminals** so the UI proxy can reach the API (avoids “Failed to fetch”).

**Terminal A — Python API**

```bash
cd backend-python
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8011 --reload
```

**Terminal B — Frontend**

```bash
cd frontend
npm install
npm run dev
```

Shortcut from `frontend`: `npm run api` starts uvicorn on **8011** with **`--reload`** (same as the default Vite proxy). After changing `app.py`, the API restarts automatically; if you still see **404** on `/api/extract-preview`, stop all uvicorn processes and run `npm run api` again.

Configure `.env` in `backend-python` (see `backend-python/.env.example`). This project uses **Pinecone only** for vector storage: set `PINECONE_API_KEY` and install dependencies (`pip install -r backend-python/requirements.txt`). In-memory vector fallback is disabled. OpenAI/Llama keys improve embedding quality.

Frontend runs on `http://localhost:5173`. In dev, **Vite proxies** `/api` and `/health` to FastAPI. The default proxy target is **`http://127.0.0.1:8011`** (see `frontend/vite.config.ts` and optional `frontend/.env.development` → `VITE_PROXY_TARGET`). If you run uvicorn on **8000** instead, set `VITE_PROXY_TARGET=http://127.0.0.1:8000`. For `npm run build`, set `VITE_API_BASE` to your public API URL.

## API Endpoints (FastAPI)

- `GET /health` — service health
- `GET /api/frameworks` — accounting frameworks
- `GET /api/integration-status` — readiness
- `POST /api/analyze` — JSON body: `companyName`, `framework`, `documentText`
- `POST /api/analyze-upload` — multipart: `companyName`, `framework`, `file`
- `POST /api/export/csv` — analysis JSON → CSV
- `POST /api/export/pdf` — analysis JSON → PDF

Legacy internal routes `/analyze`, `/analyze-file`, `/ingest-file` remain for direct testing.

