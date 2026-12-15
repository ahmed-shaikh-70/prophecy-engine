import copy
import re
import threading
from typing import Any, Optional, Tuple

import requests
from cachetools import TTLCache
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

RETRYABLE_STATUS_CODES: Tuple[int, ...] = (429, 502, 503, 504)

_THREAD_LOCAL = threading.local()

_CACHE_LOCK = threading.RLock()
_DOMAIN_CACHE: TTLCache = TTLCache(maxsize=256, ttl=600)


def get_retry_session(
    retries: int = 4,
    backoff_factor: float = 1.0,
    status_forcelist: Tuple[int, ...] = RETRYABLE_STATUS_CODES,
) -> requests.Session:
    """
    Return a thread-local requests.Session configured with exponential backoff
    for HTTP 429, 502, 503, and 504, honoring Retry-After headers.
    """
    cache = getattr(_THREAD_LOCAL, "sessions", None)
    if cache is None:
        cache = {}
        _THREAD_LOCAL.sessions = cache

    key = (int(retries), float(backoff_factor), tuple(status_forcelist))
    session = cache.get(key)
    if session is not None:
        return session

    session = requests.Session()
    retry_strategy = Retry(
        total=retries,
        connect=retries,
        read=retries,
        status=retries,
        status_forcelist=status_forcelist,
        allowed_methods=frozenset(["GET", "POST", "PUT", "DELETE", "OPTIONS"]),
        backoff_factor=backoff_factor,
        respect_retry_after_header=True,
    )

    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    cache[key] = session
    return session


def normalize_query(query: str) -> str:
    """Normalize whitespace and casing for consistent TTL cache keys."""
    return re.sub(r"\s+", " ", (query or "")).strip().lower()


def get_cached_domain_result(domain: str, query: str) -> Optional[Any]:
    """Look up a deep copy of a cached result keyed by (domain, normalized_query)."""
    cache_key = (domain, normalize_query(query))
    with _CACHE_LOCK:
        val = _DOMAIN_CACHE.get(cache_key)
        return copy.deepcopy(val) if val is not None else None


def set_cached_domain_result(domain: str, query: str, value: Any) -> None:
    """Store a deep copy of a result under (domain, normalized_query) in the TTL cache."""
    cache_key = (domain, normalize_query(query))
    with _CACHE_LOCK:
        _DOMAIN_CACHE[cache_key] = copy.deepcopy(value)


def clear_domain_cache() -> None:
    """Clear all entries from the in-memory domain TTL cache."""
    with _CACHE_LOCK:
        _DOMAIN_CACHE.clear()
