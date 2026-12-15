# Prophecy Engine

Scholarly 4-Pillar Cross-Evaluation & Epistemic Synthesis platform backed by a unified FastAPI service (`:8000`) and a React 19 + Vite frontend (`:5173`).

## Architecture

- **Backend (`fastapi_service/main.py` on `:8000`):** Single FastAPI application serving all `/api/v1/*` and `/api/health` routes, plus static production SPA bundles from `dist/` when built.
- **Frontend (`src/` on `:5173` during development):** React 19 + Vite SPA with Vite proxy forwarding `/api/*` requests to `http://127.0.0.1:8000` (override target via `FASTAPI_URL`, with `xfwd: true` and optional `API_AUTH_TOKEN` proxy header injection).

## Environment Setup

1. Copy `.env.example` to `.env` and configure the variables below:

   **Core AI & Search Keys:**
   - `GEMINI_API_KEY` — Gemini API key for briefings, 4-pillar synthesis, query distillation, linguistic root recovery, and follow-up chat.
   - `SERPAPI_API_KEY` — SerpApi key (bare token or full SerpApi URL) for live Google / Google Scholar web search and location lookup.
   - `GEMINI_FAST_MODEL` (optional, default `gemini-2.5-flash`) — Fast-tier Gemini model.
   - `GEMINI_REASONING_MODEL` (optional, default `gemini-2.5-pro`) — Reasoning-tier Gemini model.

   **Authentication, Proxy & CORS:**
   - `API_AUTH_TOKEN` — Shared API authentication token enforced via `Authorization: Bearer <token>` or `X-API-Key: <token>` on all `/api/v1/*` routes (`GET /api/health` remains public). Also forwarded by the Vite dev/preview proxy when set.
   - `REQUIRE_AUTH` (`false` by default) — When `true` and `API_AUTH_TOKEN` is empty, `/api/v1/*` routes fail closed with HTTP `503`.
   - `TRUSTED_PROXY_IPS` (default `127.0.0.1,::1`) — Comma-separated proxy peer IPs (or `*`) trusted for `X-Forwarded-For` / `X-Real-IP` client IP extraction in rate limiting.
   - `CORS_ALLOW_ORIGINS` (default `http://localhost:5173,http://localhost:3000`) — Comma-separated allowed browser origins.
   - `VITE_API_AUTH_TOKEN` (optional frontend build/dev env) — Injects `X-API-Key` from browser `apiFetch` when serving frontend separately from the Vite proxy.

   **Scholarly Retrieval & Polite-Pool Keys (Optional):**
   - `SEMANTIC_SCHOLAR_API_KEY` — Semantic Scholar API key (`x-api-key`) for higher rate limits.
   - `OPENALEX_EMAIL` — Email address sent to OpenAlex polite pool (`mailto`).
   - `OPENALEX_API_KEY` — OpenAlex API key (`api_key`).
   - `GOOGLE_BOOKS_API_KEY` — Google Books API key (`key`) for higher search quotas.
   - `CONTACT_EMAIL` — Contact email included in the User-Agent (`mailto:...`) and Crossref polite-pool queries (or override via `CROSSREF_MAILTO`).

2. Backend dependencies (`.venv`):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r fastapi_service\requirements.txt
   .\.venv\Scripts\pip.exe install -r fastapi_service\requirements-dev.txt
   ```
3. Frontend dependencies:
   ```powershell
   npm install
   ```

## Running Locally (Development)

Start both processes in separate terminals:

1. **FastAPI Backend (`:8000`):**
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn fastapi_service.main:app --reload --port 8000
   ```
2. **React + Vite Frontend (`:5173`):**
   ```powershell
   npm run dev
   ```

## Production Serving (FastAPI Single-Origin & Docker)

When `dist/` has been built (`npm run build`), `fastapi_service.main:app` automatically serves `/assets/*` and the SPA fallback (`dist/index.html`) directly on `:8000` while keeping unmatched `/api/*` paths returning JSON 404s.

### Serve Locally via FastAPI
```powershell
npm run build
.\.venv\Scripts\python.exe -m uvicorn fastapi_service.main:app --host 0.0.0.0 --port 8000
```

### Build & Run with Docker
```bash
docker build -t prophecy-engine:latest .
docker run --rm -p 8000:8000 --env-file .env prophecy-engine:latest
```

## Testing & Verification

- **Backend tests (`pytest`):**
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -v
  ```
- **Frontend unit & component tests (`vitest`):**
  ```powershell
  npm test
  ```
- **Frontend typecheck (`tsc --noEmit`):**
  ```powershell
  npm run lint
  ```
- **Clean build directory:**
  ```powershell
  npm run clean
  ```

## Consolidated API Endpoints

- `GET /api/health` — Public service health status
- `GET /api/v1/search/web` — Live SerpApi web/scholar search with LLM query distillation
- `GET /api/v1/locations` — SerpApi location lookup
- `POST /api/v1/search/briefing` — Fast Gemini knowledge briefing and recommended reading
- `POST /api/v1/evaluate` — Intent routing, ephemeral hybrid RAG, and 4-pillar cross-evaluation
- `POST /api/v1/evaluate/stream` — Server-Sent Events (SSE) progress streaming for 4-pillar evaluation
- `POST /api/v1/verify-myth` — Preference-weighted 4-domain verification matrix
- `POST /api/v1/linguistic-roots` — Grounded diachronic philology and semantic drift analysis across 4 strata
- `POST /api/v1/chat` — Multi-turn contextual follow-up chat with server-verified citation ownership
