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

from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from slowapi.errors import RateLimitExceeded  # noqa: E402
from slowapi.middleware import SlowAPIMiddleware  # noqa: E402

from . import config as _config  # noqa: E402, F401
from .auth import verify_api_auth  # noqa: E402
from .chat_api import router as chat_router  # noqa: E402
from .config import get_api_auth_token, get_cors_origins, is_auth_required  # noqa: E402
from .evaluate_api import router as evaluate_router  # noqa: E402
from .linguistic_api import router as linguistic_router  # noqa: E402
from .rate_limit import limiter  # noqa: E402
from .search_api import router as search_router  # noqa: E402
from .verify_myth import router as verify_myth_router  # noqa: E402

DIST_DIR = Path(__file__).resolve().parent.parent / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Log security mode notice once on server startup."""
    if not get_api_auth_token() and not is_auth_required():
        logger.warning(
            "API_AUTH_TOKEN is empty and REQUIRE_AUTH is false; "
            "API endpoints are running in open local-dev mode."
        )
    yield


async def rate_limit_exceeded_handler(
    request: Request, exc: RateLimitExceeded
) -> JSONResponse:
    """Return consistent JSON 429 payload containing both `detail` and `error`."""
    message = f"Rate limit exceeded: {exc.detail}"
    response = JSONResponse(
        status_code=429,
        content={"detail": message, "error": message},
    )
    view_rate_limit = getattr(request.state, "view_rate_limit", None)
    if view_rate_limit is not None:
        response = request.app.state.limiter._inject_headers(response, view_rate_limit)
    return response


app = FastAPI(title="Prophecy Engine API", version="2.0.0", lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

# Register SlowAPIMiddleware first so CORSMiddleware stays outermost (wraps 429 responses too)
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key"],
)

_auth_dependencies = [Depends(verify_api_auth)]
app.include_router(search_router, dependencies=_auth_dependencies)
app.include_router(evaluate_router, dependencies=_auth_dependencies)
app.include_router(verify_myth_router, dependencies=_auth_dependencies)
app.include_router(linguistic_router, dependencies=_auth_dependencies)
app.include_router(chat_router, dependencies=_auth_dependencies)


@app.get("/api/health")
def health_check():
    """Public health check for the consolidated Prophecy Engine FastAPI service."""
    return {"status": "ok", "service": "prophecy-engine", "version": "2.0"}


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
        if full_path == "api" or full_path.startswith("api/") or rel_path == "api" or rel_path.startswith("api/"):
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
