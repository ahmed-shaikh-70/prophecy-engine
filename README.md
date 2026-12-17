# Prophecy Engine

Universal Open-Corpus Search & 4-Lens Cross-Verify platform backed by a unified FastAPI service (`:8000`) and a React 19 + Vite Search-First frontend (`:5173`).

## Architecture

- **Backend (`fastapi_service/main.py` on `:8000`):** Unified FastAPI application with active Gemini model failover (`llm_gateway.py`), 7 free async open-corpus adapters over an SSRF-guarded `evidence_broker` (Wikipedia, Wikisource, OpenAlex, Crossref, arXiv, Europe PMC, Internet Archive — plus optional key-gated Semantic Scholar and Google Books), 3-tier grounding verification (`Verified Direct Quote`, `Grounded Summary (Abstract/Snippet Only)`, `Unverified Lead`), persistent SQLite WAL storage (`PROPHECY_DB_PATH`), `HttpOnly` cookie authentication (`/api/v1/auth/*`), off-loop SQLite rate limiting, pure-NumPy hybrid lexical ranking (BM25 + TF-IDF cosine), optional ephemeral Plane B Google Search grounding, and Vercel AI SDK UI Message Stream v1 SSE chat.
- **Frontend (`src/` on `:5173` during development):** Search-First React 19 + Vite SPA opening to a clean landing overview (no pre-loaded curated dossier), `localStorage` v2 history persisting both Search briefings and Cross-Verify dossiers (with automatic migration/purge of legacy curated v1 records), `SafeMarkdown` inline `[n]` citation chips, sandboxed `iframe` Google Search suggestions, `credentials: 'include'` session cookies (zero client-side bearer tokens), and `@ai-sdk/react` `useChat` streaming.

## Environment Setup

1. Copy `.env.example` to `.env` and configure the variables below:

   **Runtime, Storage & Security:**
   - `APP_ENV` (`development` by default; set to `production` for fail-closed auth & strict production posture)
   - `PROPHECY_DB_PATH` (default `data/prophecy_engine.db`, `/app/data/prophecy_engine.db` in Docker) — SQLite WAL file storing hashed session tokens, rate-limit buckets, citation ownership records, and `v3:` TTL caches.
   - `API_AUTH_TOKEN` — Shared server authentication secret validated via `POST /api/v1/auth/login` (minting an `HttpOnly` `prophecy_session` cookie) or `Authorization: Bearer` / `X-API-Key` headers.
   - `REQUIRE_AUTH` (`false` by default; automatically `true` when `APP_ENV=production`) — When enabled with an empty `API_AUTH_TOKEN`, `/api/health` and all `/api/v1/*` routes fail closed with HTTP `503`.
   - `SESSION_TTL_SECONDS` (default `86400`) — Lifetime for `prophecy_session` cookies and SQLite session records.
   - `COOKIE_SECURE` (optional `true`/`false`) — Overrides automatic `HTTPS` / `X-Forwarded-Proto` detection for the `Secure` cookie attribute.
   - `TRUSTED_PROXIES` (empty in production unless configured; dev fallback `TRUSTED_PROXY_IPS=127.0.0.1,::1`) — Comma-separated reverse-proxy IPs or CIDRs trusted for right-to-left `X-Forwarded-For` client IP extraction.
   - `RATE_LIMIT_ENABLED` (`true` by default) — Enables persistent SQLite rate limiting outside auth dependencies (`search/briefing` 15/min, `evaluate` 5/min, `chat` 15/min).
   - `CORS_ALLOW_ORIGINS` (default `http://localhost:5173,http://localhost:3000`) — Comma-separated allowed browser origins.

   **Core AI & Model Roles:**
   - `GEMINI_API_KEY` — Gemini API key for Search briefings, 4-lens Cross-Verify synthesis, and follow-up chat.
   - `GEMINI_LITE_MODEL` (optional, default `gemini-3.5-flash-lite`) — Lite-tier model role (long-query distillation and failover fallback).
   - `GEMINI_FAST_MODEL` (optional, default `gemini-3.8-flash`) — Fast-tier model role (Search briefings and follow-up chat; fails over to lite).
   - `GEMINI_REASONING_MODEL` (optional, default `gemini-3.8-flash`; `gemini-4-carbon` is opt-in for paid-tier keys) — Reasoning-tier model role (4-lens Cross-Verify synthesis; fails over through `gemini-3.8-flash` -> `gemini-3.5-flash-lite`). Retired 1.5/2.0/2.5 env values are automatically remapped to active models with a startup warning.

   **Optional Plane B Google Search Grounding (Off by Default):**
   - `ENABLE_GOOGLE_SEARCH_GROUNDING` (`false` by default) — Enables ephemeral, paid-tier Google Search grounding in Universal Search briefings. Grounded output and search suggestions are never cached, scraped, or written to the shared citation registry, and are automatically circuit-broken on 400/403/quota errors.
   - `MAX_DAILY_GROUNDED_QUERIES` (default `100`) — Daily cap on model-issued Google Search grounding queries.

   **Open-Corpus Polite-Pool & Optional Retrieval Keys:**
   - `CONTACT_EMAIL` — Contact email included in polite `User-Agent` headers for Wikimedia (Wikipedia/Wikisource), OpenAlex, and Crossref.
   - `OPENALEX_EMAIL` / `OPENALEX_API_KEY` — Optional OpenAlex polite pool (`mailto`) and API key.
   - `CROSSREF_MAILTO` — Optional Crossref polite-pool `mailto`.
   - `SEMANTIC_SCHOLAR_API_KEY` — Optional; enables the Semantic Scholar adapter only when configured.
   - `GOOGLE_BOOKS_API_KEY` — Optional; enables the Google Books adapter only when configured.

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

When `dist/` has been built (`npm run build`), `fastapi_service.main:app` serves `/assets/*` and `dist/index.html` directly on `:8000` with strict `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and `X-Request-ID` headers while returning JSON 404s for unknown `/api/*` paths.

### Serve Locally via FastAPI
```powershell
npm run build
$env:APP_ENV = "production"
$env:API_AUTH_TOKEN = "replace-with-strong-random-secret"
.\.venv\Scripts\python.exe -m uvicorn fastapi_service.main:app --host 0.0.0.0 --port 8000
```

### Build & Run Non-Root Docker Container
The multi-stage `Dockerfile` runs as non-root user `appuser` with `APP_ENV=production`, `PROPHECY_DB_PATH=/app/data/prophecy_engine.db` (writable `/app/data`), `ENABLE_GOOGLE_SEARCH_GROUNDING=false`, and a `/api/health` `HEALTHCHECK`:
```bash
docker build -t prophecy-engine:latest .
docker run --rm -p 8000:8000 \
  -e API_AUTH_TOKEN="replace-with-strong-random-secret" \
  -e GEMINI_API_KEY="your-gemini-key" \
  -e CONTACT_EMAIL="researcher@example.org" \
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
- **Clean build directory & production bundle:**
  ```powershell
  npm run clean; npm run build
  ```

## Consolidated API Endpoints

- `GET /api/health` — Public health, active model role configuration, and grounding flag state (`503` if DB fails or auth required without `API_AUTH_TOKEN`)
- `POST /api/v1/auth/login` — Validates `API_AUTH_TOKEN` and sets an `HttpOnly` `prophecy_session` cookie
- `GET /api/v1/auth/session` — Returns `{ authenticated, authRequired, misconfigured }`
- `POST /api/v1/auth/logout` — Invalidates SQLite session and clears `prophecy_session` cookie
- `POST /api/v1/search/briefing` — Universal open-corpus search with `>=2` relevance gate, rescue pass, inline-cited Markdown briefing, coverage strip, and optional ephemeral Google Search grounding
- `POST /api/v1/evaluate` — Neutral per-lens query expansion, async hybrid lexical RAG, and 4-lens Cross-Verify synthesis under 3-tier grounding
- `POST /api/v1/evaluate/stream` — Async SSE progress streaming with 15s keepalives and disconnect cancellation for 4-lens Cross-Verify
- `POST /api/v1/chat` — AI SDK UI Message Stream v1 (`/api/v1/chat`) contextual follow-up chat with model failover and server-verified Tier 1 / Tier 2 citation ownership
