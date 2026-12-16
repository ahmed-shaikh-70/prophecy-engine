# Prophecy Engine

Scholarly 4-Pillar Cross-Evaluation & Epistemic Synthesis platform backed by a unified FastAPI service (`:8000`) and a React 19 + Vite frontend (`:5173`).

## Architecture

- **Backend (`fastapi_service/main.py` on `:8000`):** Unified FastAPI application with persistent SQLite WAL storage (`PROPHECY_DB_PATH`), HttpOnly cookie authentication (`/api/v1/auth/*`), proxy-aware SQLite rate limiting, SSRF-guarded async evidence brokering, pure-NumPy TF-IDF + Unicode BM25 hybrid retrieval, and Vercel AI SDK UI Message Stream v1 SSE chat.
- **Frontend (`src/` on `:5173` during development):** React 19 + Vite SPA communicating via `credentials: 'include'` session cookies (zero client-side bearer tokens) and `@ai-sdk/react` `useChat` streaming.

## Environment Setup

1. Copy `.env.example` to `.env` and configure the variables below:

   **Runtime, Storage & Security:**
   - `APP_ENV` (`development` by default; set to `production` for fail-closed auth & strict production posture)
   - `PROPHECY_DB_PATH` (default `data/prophecy_engine.db`, `/app/data/prophecy_engine.db` in Docker) — SQLite WAL file storing hashed session tokens, rate-limit buckets, citation ownership records, and TTL caches.
   - `API_AUTH_TOKEN` — Shared server authentication secret validated via `POST /api/v1/auth/login` (minting an `HttpOnly` `prophecy_session` cookie) or `Authorization: Bearer` / `X-API-Key` headers.
   - `REQUIRE_AUTH` (`false` by default; automatically `true` when `APP_ENV=production`) — When enabled with an empty `API_AUTH_TOKEN`, `/api/health` and all `/api/v1/*` routes fail closed with HTTP `503`.
   - `SESSION_TTL_SECONDS` (default `86400`) — Lifetime for `prophecy_session` cookies and SQLite session records.
   - `COOKIE_SECURE` (optional `true`/`false`) — Overrides automatic `HTTPS` / `X-Forwarded-Proto` detection for the `Secure` cookie attribute.
   - `TRUSTED_PROXIES` (empty in production unless configured; dev fallback `TRUSTED_PROXY_IPS=127.0.0.1,::1`) — Comma-separated reverse-proxy IPs or CIDRs trusted for right-to-left `X-Forwarded-For` client IP extraction.
   - `RATE_LIMIT_ENABLED` (`true` by default) — Enables persistent SQLite rate limiting outside auth dependencies.
   - `CORS_ALLOW_ORIGINS` (default `http://localhost:5173,http://localhost:3000`) — Comma-separated allowed browser origins.

   **Core AI & Search Keys:**
   - `GEMINI_API_KEY` — Gemini API key for briefings, 4-pillar synthesis, query distillation, linguistic root recovery, and follow-up chat.
   - `SERPAPI_API_KEY` — SerpApi key (bare token or full SerpApi URL) for live Google / Google Scholar web search and location lookup.
   - `GEMINI_FAST_MODEL` (optional, default `gemini-2.5-flash`) — Fast-tier Gemini model.
   - `GEMINI_REASONING_MODEL` (optional, default `gemini-2.5-pro`) — Reasoning-tier Gemini model.

   **Scholarly Retrieval & Polite-Pool Keys (Optional):**
   - `SEMANTIC_SCHOLAR_API_KEY` — Semantic Scholar API key (`x-api-key`) for higher rate limits.
   - `OPENALEX_EMAIL` / `OPENALEX_API_KEY` — OpenAlex polite pool (`mailto`) and API key.
   - `GOOGLE_BOOKS_API_KEY` — Google Books API key (`key`).
   - `CONTACT_EMAIL` / `CROSSREF_MAILTO` — Polite User-Agent and Crossref `mailto` contact email.

2. Backend dependencies (`.venv`, pinned without heavy PyTorch/ChromaDB runtime bloat):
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
   When `API_AUTH_TOKEN` is set in backend `.env`, users sign in through the UI's Sign In modal (`POST /api/v1/auth/login`), which sets an `HttpOnly`, `SameSite=lax` `prophecy_session` cookie forwarded automatically through the Vite `/api` proxy (never embedded into client JS bundles).

## Production Serving (Single-Origin & Non-Root Docker)

When `dist/` has been built (`npm run build`), `fastapi_service.main:app` serves `/assets/*` and `dist/index.html` directly on `:8000` with strict `Content-Security-Policy`, `X-Frame-Options: DENY`, and `X-Content-Type-Options: nosniff` headers while returning JSON 404s for unknown `/api/*` paths.

### Serve Locally via FastAPI
```powershell
npm run build
$env:APP_ENV = "production"
$env:API_AUTH_TOKEN = "replace-with-strong-random-secret"
.\.venv\Scripts\python.exe -m uvicorn fastapi_service.main:app --host 0.0.0.0 --port 8000
```

### Build & Run Non-Root Docker Container
The multi-stage `Dockerfile` runs as non-root user `appuser` with `APP_ENV=production`, `PROPHECY_DB_PATH=/app/data/prophecy_engine.db` (writable `/app/data`), and a `/api/health` `HEALTHCHECK`:
```bash
docker build -t prophecy-engine:latest .
docker run --rm -p 8000:8000 \
  -e API_AUTH_TOKEN="replace-with-strong-random-secret" \
  -e GEMINI_API_KEY="your-gemini-key" \
  -v prophecy_data:/app/data \
  prophecy-engine:latest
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

- `GET /api/health` — Public health and configuration status (`503` if DB fails or auth required without `API_AUTH_TOKEN`)
- `POST /api/v1/auth/login` — Validates `API_AUTH_TOKEN` and sets an `HttpOnly` `prophecy_session` cookie
- `GET /api/v1/auth/session` — Returns `{ authenticated, authRequired, misconfigured }`
- `POST /api/v1/auth/logout` — Invalidates SQLite session and clears `prophecy_session` cookie
- `GET /api/v1/search/web` — Live SerpApi web/scholar search with LLM query distillation
- `GET /api/v1/locations` — SerpApi location lookup
- `POST /api/v1/search/briefing` — Fast Gemini knowledge briefing and recommended reading
- `POST /api/v1/evaluate` — Intent routing, ephemeral hybrid RAG, and 4-pillar cross-evaluation
- `POST /api/v1/evaluate/stream` — Async SSE progress streaming with keepalives for 4-pillar evaluation
- `POST /api/v1/verify-myth` — Async bounded 4-domain verification matrix
- `POST /api/v1/linguistic-roots` — Grounded diachronic philology and semantic drift analysis across 4 strata
- `POST /api/v1/chat` — AI SDK UI Message Stream v1 (`/api/v1/chat`) contextual follow-up chat with server-verified citation ownership
