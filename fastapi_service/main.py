import logging
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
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
    get_api_auth_token,
    get_app_env,
    get_cors_origins,
    is_auth_required,
)
from .evaluate_api import router as evaluate_router  # noqa: E402
from .evidence_broker import close_broker  # noqa: E402
from .http_retry import close_all_sessions  # noqa: E402
from .linguistic_api import router as linguistic_router  # noqa: E402
from .rate_limit import RateLimitMiddleware, limiter  # noqa: E402
from .search_api import router as search_router  # noqa: E402
from .storage import check_db_health, close_all_db_connections  # noqa: E402
from .verify_myth import router as verify_myth_router  # noqa: E402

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
    """Initialize SQLite storage and log security mode on startup; close pools/DBs on shutdown."""
    check_db_health()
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
        for label, cleanup in (
            ("evidence_broker", close_broker),
            ("http_sessions", close_all_sessions),
            ("sqlite_connections", close_all_db_connections),
        ):
            try:
                if label == "evidence_broker":
                    await cleanup()
                else:
                    cleanup()
            except Exception as exc:
                logger.warning("Cleanup for %s failed on shutdown: %s", label, exc)


app = FastAPI(title="Prophecy Engine API", version="2.0.0", lifespan=lifespan)

app.state.limiter = limiter

# Starlette applies add_middleware in LIFO order (last added is outermost):
# Request -> CORSMiddleware -> SecurityHeadersMiddleware -> RateLimitMiddleware -> Router/Auth
cors_origins = get_cors_origins()
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials="*" not in cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key"],
)

# Public/session auth endpoints (login, session status, logout)
app.include_router(auth_router)

# Protected epistemic/research routers
_auth_dependencies = [Depends(verify_api_auth)]
app.include_router(search_router, dependencies=_auth_dependencies)
app.include_router(evaluate_router, dependencies=_auth_dependencies)
app.include_router(verify_myth_router, dependencies=_auth_dependencies)
app.include_router(linguistic_router, dependencies=_auth_dependencies)
app.include_router(chat_router, dependencies=_auth_dependencies)


@app.get("/api/health")
def health_check():
    """
    Public health check verifying SQLite connectivity and fail-closed auth configuration.
    Returns 503 if SQLite is unreachable or if auth is required while API_AUTH_TOKEN is empty.
    """
    if not check_db_health():
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "service": "prophecy-engine",
                "version": "2.0",
                "database": "error",
            },
        )

    if is_auth_required() and not get_api_auth_token():
        return JSONResponse(
            status_code=503,
            content={
                "status": "misconfigured",
                "service": "prophecy-engine",
                "version": "2.0",
                "database": "ok",
                "detail": "Authentication is required but API_AUTH_TOKEN is not configured.",
            },
        )

    return {
        "status": "ok",
        "service": "prophecy-engine",
        "version": "2.0",
        "database": "ok",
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
