from pathlib import Path
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")
load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from . import config as _config  # noqa: F401
from .chat_api import router as chat_router
from .config import get_cors_origins
from .evaluate_api import router as evaluate_router
from .linguistic_api import router as linguistic_router
from .rate_limit import limiter
from .search_api import router as search_router
from .verify_myth import router as verify_myth_router

app = FastAPI(title="Prophecy Engine API", version="2.0.0")

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Register SlowAPIMiddleware first so CORSMiddleware stays outermost (wraps 429 responses too)
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

app.include_router(search_router)
app.include_router(evaluate_router)
app.include_router(verify_myth_router)
app.include_router(linguistic_router)
app.include_router(chat_router)


@app.get("/api/health")
def health_check():
    """Health check for the consolidated Prophecy Engine FastAPI service."""
    return {"status": "ok", "service": "prophecy-engine", "version": "2.0"}
