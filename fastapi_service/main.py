import contextvars
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")
load_dotenv()

REQUEST_ID_CTX: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_ORIG_LOG_RECORD_FACTORY = logging.getLogRecordFactory()


def _request_id_log_record_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
    record = _ORIG_LOG_RECORD_FACTORY(*args, **kwargs)
    if not hasattr(record, "request_id"):
        record.request_id = REQUEST_ID_CTX.get("-")
    return record


logging.setLogRecordFactory(_request_id_log_record_factory)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] [req=%(request_id)s] %(message)s",
)
logger = logging.getLogger(__name__)

from fastapi import Depends, FastAPI, HTTPException  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.datastructures import Headers, MutableHeaders  # noqa: E402
from starlette.types import ASGIApp, Message, Receive, Scope, Send  # noqa: E402

from . import config as _config  # noqa: E402, F401
from .auth import auth_router, verify_api_auth  # noqa: E402
from .chat_api import router as chat_router  # noqa: E402
from .config import (  # noqa: E402
    close_genai_clients,
    get_api_auth_token,
    get_app_env,
    get_cors_origins,
    get_fast_model,
    get_lite_model,
    get_reasoning_model,
    is_auth_required,
    is_google_grounding_enabled,
    log_startup_model_config,
)
from .evaluate_api import router as evaluate_router  # noqa: E402
from .evidence_broker import close_broker  # noqa: E402
from .http_retry import close_all_sessions  # noqa: E402
from .llm_gateway import close_llm_clients, get_grounding_status  # noqa: E402
from .rate_limit import RateLimitMiddleware, limiter  # noqa: E402
from .storage import check_db_health, close_all_db_connections  # noqa: E402
from .universal_search_api import router as universal_search_router  # noqa: E402

DIST_DIR = Path(__file__).resolve().parent.parent / "dist"

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: https:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)


def get_current_request_id() -> str:
    """Return the active request ID from ContextVar (or '-' outside a request)."""
    return REQUEST_ID_CTX.get("-")


class RequestIdMiddleware:
    """
    Pure ASGI middleware assigning a validated or generated X-Request-ID to every HTTP request,
    binding it to REQUEST_ID_CTX for structured logging, and echoing it in response headers
    without buffering StreamingResponse SSE streams.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        req_headers = Headers(scope=scope)
        incoming = str(req_headers.get("x-request-id") or "").strip()
        request_id = incoming if _SAFE_REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex[:16]

        token = REQUEST_ID_CTX.set(request_id)
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.monotonic()
        status_code_holder = [500]

        async def send_with_request_id(message: Message) -> None:
            if message.get("type") == "http.response.start":
                status_code_holder[0] = int(message.get("status", 500))
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            duration_ms = round((time.monotonic() - started) * 1000.0, 1)
            path = str(scope.get("path") or "/")
            if path.startswith("/api"):
                logger.info(
                    "http_request method=%s path=%s status=%d duration_ms=%.1f",
                    scope.get("method", "GET"),
                    path,
                    status_code_holder[0],
                    duration_ms,
                )
            REQUEST_ID_CTX.reset(token)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware attaching strict security headers without buffering SSE streams."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        req_headers = Headers(scope=scope)
        scheme = str(scope.get("scheme") or "").lower()
        xfp = str(req_headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        is_https = scheme == "https" or xfp == "https"

        async def send_with_security_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                headers.setdefault(
                    "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
                )
                if is_https:
                    headers.setdefault(
                        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                    )
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite storage and model/security config on startup; close clients/pools/DBs on shutdown."""
    check_db_health()
    log_startup_model_config()
    token = get_api_auth_token()
    auth_req = is_auth_required()
    if not token and auth_req:
        logger.error(
            "Authentication is required (APP_ENV=%s, REQUIRE_AUTH=%s) but API_AUTH_TOKEN is empty; "
            "protected endpoints and /api/health will fail closed with 503.",
            get_app_env(),
            auth_req,
        )
    elif not token and not auth_req:
        logger.warning(
            "API_AUTH_TOKEN is empty and REQUIRE_AUTH is false; "
            "API endpoints are running in open local-dev mode."
        )

    try:
        yield
    finally:
        for label, cleanup, is_async in (
            ("llm_clients", close_llm_clients, True),
            ("genai_sync_clients", close_genai_clients, False),
            ("evidence_broker", close_broker, True),
            ("http_sessions", close_all_sessions, False),
            ("sqlite_connections", close_all_db_connections, False),
        ):
            try:
                if is_async:
                    await cleanup()
                else:
                    cleanup()
            except Exception as exc:
                logger.warning("Cleanup for %s failed on shutdown: %s", label, exc)


app = FastAPI(title="Prophecy Engine API", version="3.0.0", lifespan=lifespan)

app.state.limiter = limiter

# Starlette applies add_middleware in LIFO order (last added is outermost):
# Request -> RequestIdMiddleware -> CORSMiddleware -> SecurityHeadersMiddleware -> RateLimitMiddleware -> Router/Auth
cors_origins = get_cors_origins()
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials="*" not in cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)
app.add_middleware(RequestIdMiddleware)

# Public/session auth endpoints (login, session status, logout)
app.include_router(auth_router)

# Protected epistemic/research routers
_auth_dependencies = [Depends(verify_api_auth)]
app.include_router(universal_search_router, dependencies=_auth_dependencies)
app.include_router(evaluate_router, dependencies=_auth_dependencies)
app.include_router(chat_router, dependencies=_auth_dependencies)


def _health_runtime_info() -> dict[str, Any]:
    grounding = get_grounding_status()
    return {
        "models": {
            "lite": get_lite_model(),
            "fast": get_fast_model(),
            "reasoning": get_reasoning_model(),
        },
        "grounding": {
            "enabled": is_google_grounding_enabled(),
            "available": bool(grounding.get("available", False)),
            "reason": grounding.get("reason"),
        },
    }


@app.get("/api/health")
def health_check():
    """
    Public health check verifying SQLite connectivity, active model configuration, grounding flag,
    and fail-closed auth configuration (never exposes secrets).
    Returns 503 if SQLite is unreachable or if auth is required while API_AUTH_TOKEN is empty.
    """
    runtime_info = _health_runtime_info()
    if not check_db_health():
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "service": "prophecy-engine",
                "version": "3.0",
                "database": "error",
                **runtime_info,
            },
        )

    if is_auth_required() and not get_api_auth_token():
        return JSONResponse(
            status_code=503,
            content={
                "status": "misconfigured",
                "service": "prophecy-engine",
                "version": "3.0",
                "database": "ok",
                "detail": "Authentication is required but API_AUTH_TOKEN is not configured.",
                **runtime_info,
            },
        )

    return {
        "status": "ok",
        "service": "prophecy-engine",
        "version": "3.0",
        "database": "ok",
        **runtime_info,
    }


if (DIST_DIR / "index.html").is_file():
    if (DIST_DIR / "assets").is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=str(DIST_DIR / "assets")),
            name="assets",
        )

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        """Serve built SPA static assets or index.html fallback without masking /api/* 404s."""
        rel_path = full_path.lstrip("/")
        if (
            full_path == "api"
            or full_path.startswith("api/")
            or rel_path == "api"
            or rel_path.startswith("api/")
        ):
            raise HTTPException(status_code=404, detail="API endpoint not found.")

        dist_root = DIST_DIR.resolve()
        if rel_path:
            candidate = (dist_root / rel_path).resolve()
            try:
                candidate.relative_to(dist_root)
                is_inside = True
            except ValueError:
                is_inside = False
            if is_inside and candidate.is_file():
                return FileResponse(candidate)

        return FileResponse(dist_root / "index.html")
