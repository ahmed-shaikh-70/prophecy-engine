import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, List, Optional, TypeVar

from dotenv import load_dotenv
from google import genai
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# Load repo-root .env (and CWD .env if present) into os.environ before any SDK client initializes
load_dotenv(dotenv_path=ENV_FILE)
load_dotenv()

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_FAST_MODEL = "gemini-2.5-flash"
DEFAULT_REASONING_MODEL = "gemini-2.5-pro"
DEFAULT_CORS_ORIGINS = ["http://localhost:5173", "http://localhost:3000"]
DEFAULT_DB_PATH = "data/prophecy_engine.db"
DEFAULT_SESSION_TTL_SECONDS = 86400

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})


class Settings(BaseSettings):
    app_env: str = "development"
    prophecy_db_path: str = DEFAULT_DB_PATH
    gemini_api_key: str = ""
    serpapi_api_key: str = ""
    gemini_fast_model: str = DEFAULT_FAST_MODEL
    gemini_reasoning_model: str = DEFAULT_REASONING_MODEL
    cors_allow_origins: str = ",".join(DEFAULT_CORS_ORIGINS)
    api_auth_token: str = ""
    require_auth: bool = False
    session_ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS
    cookie_secure: str = ""
    rate_limit_enabled: bool = True
    trusted_proxies: str = ""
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

    @property
    def gemini_model_fast(self) -> str:
        return self.gemini_fast_model

    @gemini_model_fast.setter
    def gemini_model_fast(self, value: str) -> None:
        self.gemini_fast_model = value

    @property
    def gemini_model_reasoning(self) -> str:
        return self.gemini_reasoning_model

    @gemini_model_reasoning.setter
    def gemini_model_reasoning(self, value: str) -> None:
        self.gemini_reasoning_model = value


settings = Settings()

_CLIENT_CACHE: dict[str, genai.Client] = {}


def get_app_env() -> str:
    """Return normalized application environment ('development', 'production', etc.)."""
    raw = os.getenv("APP_ENV")
    if raw is not None and raw.strip():
        return raw.strip().lower()
    return (settings.app_env or "development").strip().lower() or "development"


def get_db_path() -> str:
    """Return configured SQLite database path from PROPHECY_DB_PATH or settings."""
    raw = os.getenv("PROPHECY_DB_PATH")
    if raw is not None and raw.strip():
        return raw.strip()
    return (settings.prophecy_db_path or DEFAULT_DB_PATH).strip() or DEFAULT_DB_PATH


def get_api_auth_token() -> str:
    """Return the configured API authentication token from env or settings."""
    env_val = os.getenv("API_AUTH_TOKEN")
    if env_val is not None:
        return env_val.strip()
    return (settings.api_auth_token or "").strip()


def is_auth_required() -> bool:
    """Return True if fail-closed server authentication is required (production or REQUIRE_AUTH=true)."""
    if get_app_env() == "production":
        return True
    raw = os.getenv("REQUIRE_AUTH")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in _TRUTHY
    return bool(settings.require_auth)


def get_session_ttl_seconds() -> int:
    """Return session cookie & SQLite session TTL in seconds (default 86400)."""
    raw = os.getenv("SESSION_TTL_SECONDS")
    if raw is not None and raw.strip():
        try:
            val = int(raw.strip())
            if val > 0:
                return val
        except ValueError:
            logger.warning("Invalid SESSION_TTL_SECONDS=%r; using default %d", raw, DEFAULT_SESSION_TTL_SECONDS)
    val = int(getattr(settings, "session_ttl_seconds", DEFAULT_SESSION_TTL_SECONDS) or DEFAULT_SESSION_TTL_SECONDS)
    return val if val > 0 else DEFAULT_SESSION_TTL_SECONDS


def is_cookie_secure(request: Any = None) -> bool:
    """
    Return True if session cookies should set the Secure attribute.
    Honors explicit COOKIE_SECURE env override, otherwise inspects HTTPS scheme / X-Forwarded-Proto.
    """
    raw = os.getenv("COOKIE_SECURE")
    if raw is None or not raw.strip():
        raw = getattr(settings, "cookie_secure", "") or ""
    norm = raw.strip().lower()
    if norm in _TRUTHY:
        return True
    if norm in _FALSY:
        return False

    if request is not None:
        url_obj = getattr(request, "url", None)
        if url_obj is not None and str(getattr(url_obj, "scheme", "")).lower() == "https":
            return True
        headers = getattr(request, "headers", None)
        if headers is not None:
            xfp = headers.get("x-forwarded-proto")
            if xfp is None:
                for k, v in headers.items():
                    if str(k).lower() == "x-forwarded-proto":
                        xfp = v
                        break
            if xfp:
                first_proto = str(xfp).split(",")[0].strip().lower()
                if first_proto == "https":
                    return True
    return False


def is_rate_limit_enabled() -> bool:
    """Return True unless RATE_LIMIT_ENABLED is explicitly disabled."""
    raw = os.getenv("RATE_LIMIT_ENABLED")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() not in _FALSY
    return bool(getattr(settings, "rate_limit_enabled", True))


def get_trusted_proxies() -> List[str]:
    """
    Return ordered list of trusted proxy IPs/CIDRs from TRUSTED_PROXIES (or legacy TRUSTED_PROXY_IPS).
    Defaults to empty list '' in production unless explicitly configured.
    """
    raw = os.getenv("TRUSTED_PROXIES")
    if raw is None:
        legacy = os.getenv("TRUSTED_PROXY_IPS")
        if legacy is not None:
            raw = legacy
        elif settings.trusted_proxies:
            raw = settings.trusted_proxies
        elif get_app_env() != "production":
            raw = settings.trusted_proxy_ips
        else:
            raw = ""
    return [ip.strip() for ip in (raw or "").split(",") if ip.strip()]


def get_trusted_proxy_ips() -> set[str]:
    """Return the set of trusted reverse-proxy IPs/CIDRs."""
    return set(get_trusted_proxies())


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
    return (
        os.getenv("GEMINI_FAST_MODEL")
        or os.getenv("GEMINI_MODEL_FAST")
        or settings.gemini_model_fast
        or DEFAULT_FAST_MODEL
    ).strip()


def get_reasoning_model() -> str:
    """Return the configured reasoning Gemini model identifier."""
    return (
        os.getenv("GEMINI_REASONING_MODEL")
        or os.getenv("GEMINI_MODEL_REASONING")
        or settings.gemini_model_reasoning
        or DEFAULT_REASONING_MODEL
    ).strip()


def get_model_chain(prefer_reasoning: bool = False) -> List[str]:
    """
    Return Gemini model fallback chain.
    When prefer_reasoning=False, returns [fast] ONLY to prevent 10-15x Pro cost spikes.
    When prefer_reasoning=True, returns [reasoning, fast] (deduplicated).
    """
    fast = get_fast_model()
    if not prefer_reasoning:
        return [fast] if fast else [DEFAULT_FAST_MODEL]

    reasoning = get_reasoning_model()
    chain: List[str] = []
    for m in (reasoning, fast):
        if m and m not in chain:
            chain.append(m)
    return chain or [DEFAULT_FAST_MODEL]


def log_gemini_usage(endpoint: str, model: str, response: Any) -> None:
    """Log prompt, candidate, and total token counts from Gemini response.usage_metadata."""
    if response is None:
        return
    usage = getattr(response, "usage_metadata", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage_metadata")
    if usage is None:
        return

    if isinstance(usage, dict):
        prompt_tokens = usage.get("prompt_token_count")
        candidates_tokens = usage.get("candidates_token_count")
        total_tokens = usage.get("total_token_count")
    else:
        prompt_tokens = getattr(usage, "prompt_token_count", None)
        candidates_tokens = getattr(usage, "candidates_token_count", None)
        total_tokens = getattr(usage, "total_token_count", None)

    logger.info(
        "gemini_usage endpoint=%s model=%s prompt_token_count=%s candidates_token_count=%s total_token_count=%s",
        endpoint,
        model,
        prompt_tokens,
        candidates_tokens,
        total_tokens,
    )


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
