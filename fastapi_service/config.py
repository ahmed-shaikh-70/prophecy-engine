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
    api_auth_token: str = ""
    require_auth: bool = False
    trusted_proxy_ips: str = "127.0.0.1,::1"
    contact_email: str = ""
    openalex_email: str = ""
    openalex_api_key: str = ""
    semantic_scholar_api_key: str = ""
    google_books_api_key: str = ""
    crossref_mailto: str = ""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

_CLIENT_CACHE: dict[str, genai.Client] = {}


def get_api_auth_token() -> str:
    """Return the configured API authentication token from env or settings."""
    env_val = os.getenv("API_AUTH_TOKEN")
    if env_val is not None:
        return env_val.strip()
    return (settings.api_auth_token or "").strip()


def is_auth_required() -> bool:
    """Return True if fail-closed server authentication is required."""
    raw = os.getenv("REQUIRE_AUTH")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    return bool(settings.require_auth)


def get_trusted_proxy_ips() -> set[str]:
    """Return the set of trusted reverse-proxy IPs from TRUSTED_PROXY_IPS."""
    raw = os.getenv("TRUSTED_PROXY_IPS")
    if raw is None:
        raw = settings.trusted_proxy_ips
    elif not raw.strip():
        return set()
    return {ip.strip() for ip in (raw or "").split(",") if ip.strip()}


def get_contact_email() -> str:
    """Return optional contact email for scholarly API polite User-Agent headers."""
    return (os.getenv("CONTACT_EMAIL") or settings.contact_email or "").strip()


def get_openalex_email() -> str:
    """Return optional email for OpenAlex polite pool."""
    return (os.getenv("OPENALEX_EMAIL") or settings.openalex_email or "").strip()


def get_openalex_api_key() -> str:
    """Return optional OpenAlex API key."""
    return (os.getenv("OPENALEX_API_KEY") or settings.openalex_api_key or "").strip()


def get_semantic_scholar_api_key() -> str:
    """Return optional Semantic Scholar API key."""
    return (
        os.getenv("SEMANTIC_SCHOLAR_API_KEY") or settings.semantic_scholar_api_key or ""
    ).strip()


def get_google_books_api_key() -> str:
    """Return optional Google Books API key."""
    return (os.getenv("GOOGLE_BOOKS_API_KEY") or settings.google_books_api_key or "").strip()


def get_crossref_mailto() -> str:
    """Return optional Crossref polite-pool contact email."""
    return (os.getenv("CROSSREF_MAILTO") or settings.crossref_mailto or "").strip()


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
