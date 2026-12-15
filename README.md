# Prophecy Engine

Scholarly 4-Pillar Cross-Evaluation & Epistemic Synthesis platform backed by a unified FastAPI service (`:8000`) and a unified React + Vite frontend (`:5173`).

## Architecture

- **Backend (`fastapi_service/main.py` on `:8000`):** Single FastAPI application serving all `/api/v1/*` and `/api/health` routes.
- **Frontend (`src/` on `:5173`):** React 19 + Vite SPA with Vite proxy forwarding `/api/*` requests to `http://127.0.0.1:8000` (override target via `FASTAPI_URL`).

## Environment Setup

1. Copy `.env.example` to `.env` and configure:
   - `GEMINI_API_KEY` (for briefings, 4-pillar synthesis, query distillation, linguistic root recovery, and follow-up chat)
   - `SERPAPI_API_KEY` (for live Google / Google Scholar web search and location lookup)
2. Backend dependencies (`.venv`):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r fastapi_service\requirements.txt
   ```
3. Frontend dependencies:
   ```powershell
   npm install
   ```

## Running Locally

Start both processes in separate terminals:

1. **FastAPI Backend (`:8000`):**
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn fastapi_service.main:app --reload --port 8000
   ```
2. **React + Vite Frontend (`:5173`):**
   ```powershell
   npm run dev
   ```

## Consolidated API Endpoints

- `GET /api/health` — Service health status
- `GET /api/v1/search/web` — Live SerpApi web/scholar search with LLM query distillation
- `GET /api/v1/locations` — SerpApi location lookup
- `POST /api/v1/search/briefing` — Fast Gemini knowledge briefing and recommended reading
- `POST /api/v1/evaluate` — Intent routing, ephemeral hybrid RAG, and 4-pillar cross-evaluation
- `POST /api/v1/verify-myth` — Preference-weighted 4-domain verification matrix
- `POST /api/v1/linguistic-roots` — Diachronic philology and semantic drift analysis across 4 strata
- `POST /api/v1/chat` — Multi-turn contextual follow-up chat
