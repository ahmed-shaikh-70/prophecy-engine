import os
import re
import time
from pathlib import Path
from typing import Callable, List, Optional, TypeVar

from dotenv import load_dotenv
from google import genai
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# Load repo-root .env (and CWD .env if present) into os.environ before any SDK client initializes
load_dotenv(dotenv_path=ENV_FILE)
load_dotenv()

T = TypeVar("T")

DEFAULT_FAST_MODEL = "gemini-2.5-flash"
DEFAULT_REASONING_MODEL = "gemini-2.5-pro"
DEFAULT_CORS_ORIGINS = ["http://localhost:5173", "http://localhost:3000"]


class Settings(BaseSettings):
    gemini_api_key: str = ""
    serpapi_api_key: str = ""
    gemini_fast_model: str = DEFAULT_FAST_MODEL
    gemini_reasoning_model: str = DEFAULT_REASONING_MODEL
    cors_allow_origins: str = ",".join(DEFAULT_CORS_ORIGINS)

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

_CLIENT_CACHE: dict[str, genai.Client] = {}


def get_fast_model() -> str:
    """Return the configured fast Gemini model identifier."""
    return (os.getenv("GEMINI_FAST_MODEL") or settings.gemini_fast_model or DEFAULT_FAST_MODEL).strip()


def get_reasoning_model() -> str:
    """Return the configured reasoning Gemini model identifier."""
    return (
        os.getenv("GEMINI_REASONING_MODEL")
        or settings.gemini_reasoning_model
        or DEFAULT_REASONING_MODEL
    ).strip()


def get_model_chain(prefer_reasoning: bool = False) -> List[str]:
    """Return deduplicated [primary, fallback] Gemini model names."""
    fast = get_fast_model()
    reasoning = get_reasoning_model()
    ordered = [reasoning, fast] if prefer_reasoning else [fast, reasoning]
    chain: List[str] = []
    for m in ordered:
        if m and m not in chain:
            chain.append(m)
    return chain


def get_cors_origins() -> List[str]:
    """Return allowed CORS origins parsed from CORS_ALLOW_ORIGINS."""
    raw = os.getenv("CORS_ALLOW_ORIGINS") or settings.cors_allow_origins or ""
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins or list(DEFAULT_CORS_ORIGINS)


def get_genai_client() -> Optional[genai.Client]:
    """Return a cached Gemini client if GEMINI_API_KEY is configured, else None."""
    key = (os.getenv("GEMINI_API_KEY") or settings.gemini_api_key or "").strip()
    if not key:
        return None
    client = _CLIENT_CACHE.get(key)
    if client is None:
        client = genai.Client(api_key=key)
        _CLIENT_CACHE[key] = client
    return client


def with_retry(fn: Callable[[], T], attempts: int = 3, base_delay: float = 1.0) -> T:
    """Retry transient Gemini API failures (429 / 502 / 503 / 504) with exponential backoff."""
    for idx in range(attempts):
        try:
            return fn()
        except Exception as exc:
            transient = bool(
                re.search(
                    r"\b(429|502|503|504)\b|UNAVAILABLE|RESOURCE_EXHAUSTED|DEADLINE_EXCEEDED",
                    str(exc),
                )
            )
            if not transient or idx >= attempts - 1:
                raise
            time.sleep(base_delay * (2**idx))
    raise RuntimeError("with_retry exhausted attempts")
