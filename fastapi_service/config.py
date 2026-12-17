import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypeVar

from dotenv import load_dotenv
from google import genai
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# Load repo-root .env (and CWD .env if present) into os.environ before any SDK client initializes
load_dotenv(dotenv_path=ENV_FILE)
load_dotenv()

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_LITE_MODEL = "gemini-3.5-flash-lite"
DEFAULT_FAST_MODEL = "gemini-3.8-flash"
DEFAULT_REASONING_MODEL = "gemini-3.8-flash"
DEFAULT_MAX_DAILY_GROUNDED_QUERIES = 100
DEFAULT_CORS_ORIGINS = ["http://localhost:5173", "http://localhost:3000"]
DEFAULT_DB_PATH = "data/prophecy_engine.db"
DEFAULT_SESSION_TTL_SECONDS = 86400

# Retired model families (1.5 / 2.0 / 2.5) that return 404 on active keys.
_RETIRED_MODEL_RE = re.compile(r"^(?:models/)?gemini-(?:1\.5|2\.0|2\.5)(?:-|$)", re.IGNORECASE)

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})

_REMAP_WARNED: set[str] = set()
_CLIENT_CACHE: Dict[str, genai.Client] = {}


class Settings(BaseSettings):
    app_env: str = "development"
    prophecy_db_path: str = DEFAULT_DB_PATH
    gemini_api_key: str = ""
    gemini_lite_model: str = DEFAULT_LITE_MODEL
    gemini_fast_model: str = DEFAULT_FAST_MODEL
    gemini_reasoning_model: str = DEFAULT_REASONING_MODEL
    enable_google_search_grounding: bool = False
    max_daily_grounded_queries: int = DEFAULT_MAX_DAILY_GROUNDED_QUERIES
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


def get_gemini_api_key() -> str:
    """Return the configured Gemini API key from environment or settings."""
    raw = os.getenv("GEMINI_API_KEY")
    if raw is not None:
        return raw.strip()
    return (settings.gemini_api_key or "").strip()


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
            logger.warning(
                "Invalid SESSION_TTL_SECONDS=%r; using default %d",
                raw,
                DEFAULT_SESSION_TTL_SECONDS,
            )
    val = int(
        getattr(settings, "session_ttl_seconds", DEFAULT_SESSION_TTL_SECONDS)
        or DEFAULT_SESSION_TTL_SECONDS
    )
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
    return (os.getenv("OPENALEX_EMAIL") or settings.openalex_email or get_contact_email() or "").strip()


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
    return (os.getenv("CROSSREF_MAILTO") or settings.crossref_mailto or get_contact_email() or "").strip()


def reset_model_remap_warnings() -> None:
    """Reset the one-time remap warning tracker (used in tests)."""
    _REMAP_WARNED.clear()


def _remap_model(name: str, default: str, env_name: str) -> str:
    """Remap retired 1.5/2.0/2.5 Gemini model IDs to an active model with a loud warning."""
    cleaned = (name or "").strip()
    if cleaned.lower().startswith("models/"):
        cleaned = cleaned[len("models/") :]
    if not cleaned:
        return default
    if _RETIRED_MODEL_RE.match(cleaned):
        warn_key = f"{env_name}:{cleaned.lower()}"
        if warn_key not in _REMAP_WARNED:
            _REMAP_WARNED.add(warn_key)
            logger.warning(
                "DEPRECATED MODEL REMAP: %s=%r references a retired Gemini model family "
                "(returns 404 on active API keys). Auto-remapping to %r. "
                "Update your .env to silence this warning.",
                env_name,
                cleaned,
                default,
            )
        return default
    return cleaned


def get_lite_model() -> str:
    """Return the configured lite Gemini model identifier."""
    raw = os.getenv("GEMINI_LITE_MODEL") or settings.gemini_lite_model or DEFAULT_LITE_MODEL
    return _remap_model(raw, DEFAULT_LITE_MODEL, "GEMINI_LITE_MODEL")


def get_fast_model() -> str:
    """Return the configured fast Gemini model identifier."""
    raw = (
        os.getenv("GEMINI_FAST_MODEL")
        or os.getenv("GEMINI_MODEL_FAST")
        or settings.gemini_model_fast
        or DEFAULT_FAST_MODEL
    )
    return _remap_model(raw, DEFAULT_FAST_MODEL, "GEMINI_FAST_MODEL")


def get_reasoning_model() -> str:
    """Return the configured reasoning Gemini model identifier (gemini-4-carbon is opt-in)."""
    raw = (
        os.getenv("GEMINI_REASONING_MODEL")
        or os.getenv("GEMINI_MODEL_REASONING")
        or settings.gemini_model_reasoning
        or DEFAULT_REASONING_MODEL
    )
    return _remap_model(raw, DEFAULT_REASONING_MODEL, "GEMINI_REASONING_MODEL")


def _dedupe_models(models: List[str]) -> List[str]:
    out: List[str] = []
    for m in models:
        if m and m not in out:
            out.append(m)
    return out


def get_model_chain(
    role: Any = "fast",
    *,
    prefer_reasoning: Optional[bool] = None,
) -> List[str]:
    """
    Return the ordered failover model chain for a role:
    - 'fast':      [fast, lite] (default: ['gemini-3.8-flash', 'gemini-3.5-flash-lite'])
    - 'lite':      [lite, fast] (default: ['gemini-3.5-flash-lite', 'gemini-3.8-flash'])
    - 'reasoning': [reasoning, fast, lite] (default: ['gemini-3.8-flash', 'gemini-3.5-flash-lite'])
    Accepts legacy bool argument (`prefer_reasoning=True` or positional bool) for compatibility.
    """
    if prefer_reasoning is not None:
        resolved_role = "reasoning" if prefer_reasoning else "fast"
    elif isinstance(role, bool):
        resolved_role = "reasoning" if role else "fast"
    elif role is None:
        resolved_role = "fast"
    else:
        resolved_role = str(role).strip().lower() or "fast"

    lite = get_lite_model()
    fast = get_fast_model()
    reasoning = get_reasoning_model()

    if resolved_role == "lite":
        return _dedupe_models([lite, fast, DEFAULT_FAST_MODEL])
    if resolved_role == "reasoning":
        return _dedupe_models([reasoning, fast, DEFAULT_FAST_MODEL, lite, DEFAULT_LITE_MODEL])
    return _dedupe_models([fast, lite, DEFAULT_LITE_MODEL])


def is_google_grounding_enabled() -> bool:
    """Return True when ENABLE_GOOGLE_SEARCH_GROUNDING is enabled (default False; paid-tier only)."""
    raw = os.getenv("ENABLE_GOOGLE_SEARCH_GROUNDING")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in _TRUTHY
    return bool(settings.enable_google_search_grounding)


def get_max_daily_grounded_queries() -> int:
    """Return the daily cap on model-issued Google Search grounding queries."""
    raw = os.getenv("MAX_DAILY_GROUNDED_QUERIES")
    if raw is not None and raw.strip():
        try:
            val = int(raw.strip())
            if val >= 0:
                return val
        except ValueError:
            logger.warning("Invalid MAX_DAILY_GROUNDED_QUERIES=%r; using default.", raw)
    return max(0, int(settings.max_daily_grounded_queries))


def log_startup_model_config() -> None:
    """Resolve all model roles at startup so retired-model remap warnings surface immediately."""
    lite = get_lite_model()
    fast = get_fast_model()
    reasoning = get_reasoning_model()
    logger.info(
        "gemini_config lite=%s fast=%s reasoning=%s google_search_grounding=%s daily_grounding_cap=%d",
        lite,
        fast,
        reasoning,
        is_google_grounding_enabled(),
        get_max_daily_grounded_queries(),
    )


def log_gemini_usage(endpoint: str, model: str, response: Any) -> None:
    """Log prompt, candidate, thoughts, and total token counts from response.usage_metadata."""
    if response is None:
        return
    usage = getattr(response, "usage_metadata", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage_metadata")
    if usage is None:
        return

    def _get(field: str) -> Any:
        return usage.get(field) if isinstance(usage, dict) else getattr(usage, field, None)

    logger.info(
        "gemini_usage endpoint=%s model=%s prompt_token_count=%s candidates_token_count=%s "
        "thoughts_token_count=%s total_token_count=%s",
        endpoint,
        model,
        _get("prompt_token_count"),
        _get("candidates_token_count"),
        _get("thoughts_token_count"),
        _get("total_token_count"),
    )


def get_cors_origins() -> List[str]:
    """Return allowed CORS origins parsed from CORS_ALLOW_ORIGINS."""
    raw = os.getenv("CORS_ALLOW_ORIGINS") or settings.cors_allow_origins or ""
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins or list(DEFAULT_CORS_ORIGINS)


def get_genai_client() -> Optional[genai.Client]:
    """Return a cached Gemini client if GEMINI_API_KEY is configured, else None."""
    key = get_gemini_api_key()
    if not key:
        return None
    client = _CLIENT_CACHE.get(key)
    if client is None:
        client = genai.Client(api_key=key)
        _CLIENT_CACHE[key] = client
    return client


def close_genai_clients() -> None:
    """Close all cached synchronous Gemini clients on shutdown."""
    clients = list(_CLIENT_CACHE.values())
    _CLIENT_CACHE.clear()
    for client in clients:
        try:
            client.close()
        except Exception as exc:
            logger.debug("Error closing cached genai client: %s", exc)


def with_retry(fn: Callable[[], T], attempts: int = 2, base_delay: float = 0.75) -> T:
    """
    Legacy sync retry helper retained for backwards compatibility.
    New async endpoints should use `llm_gateway` instead.
    Retries only transient 502/503/504/UNAVAILABLE/DEADLINE_EXCEEDED errors (never 400/404/429).
    """
    for idx in range(max(1, int(attempts))):
        try:
            return fn()
        except Exception as exc:
            transient = bool(
                re.search(
                    r"\b(502|503|504)\b|UNAVAILABLE|DEADLINE_EXCEEDED",
                    str(exc),
                )
            )
            if not transient or idx >= attempts - 1:
                raise
            time.sleep(base_delay * (2**idx))
    raise RuntimeError("with_retry exhausted attempts")
