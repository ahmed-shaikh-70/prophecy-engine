import copy
import ipaddress
import logging
import re
import socket
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import storage

logger = logging.getLogger(__name__)

# Never retry 404 or 429 (fail fast to overlapping free adapters instead of compounding rate limits).
RETRYABLE_STATUS_CODES: Tuple[int, ...] = (502, 503, 504)
SAFE_ALLOWED_METHODS = frozenset(["GET", "HEAD", "OPTIONS"])
MAX_RETRY_AFTER_SECONDS: float = 5.0
DEFAULT_MAX_BYTES: int = 262144

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_HOSTNAMES = frozenset({"localhost", "metadata.google.internal"})
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".metadata.google.internal")

_THREAD_LOCAL = threading.local()
_SESSIONS_LOCK = threading.Lock()
_ALL_SESSIONS: List[requests.Session] = []


class SSRFBlockedError(ValueError):
    """Raised when a URL targets a private, loopback, link-local, metadata, or non-HTTP(S) destination."""


def _validate_ip_is_public(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    host_label: str,
) -> None:
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            _validate_ip_is_public(ip_obj.ipv4_mapped, host_label)
            return
        if ip_obj.sixtofour is not None:
            _validate_ip_is_public(ip_obj.sixtofour, host_label)
        if ip_obj.teredo is not None:
            _validate_ip_is_public(ip_obj.teredo[0], host_label)
            _validate_ip_is_public(ip_obj.teredo[1], host_label)

    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        raise SSRFBlockedError(f"Blocked CGNAT IP destination for host '{host_label}': {ip_obj}")

    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    ):
        raise SSRFBlockedError(f"Blocked non-public IP destination for host '{host_label}': {ip_obj}")


def validate_url_syntax_and_literal_ip(url: str) -> Tuple[str, Optional[str], int]:
    """
    Validate URL scheme, credentials, port, blocked hostnames, and literal IP ranges without DNS I/O.
    Returns (cleaned_url, hostname_requiring_dns_or_None, lookup_port).
    If the host is a valid public literal IP, hostname_requiring_dns is None.
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise SSRFBlockedError("Empty URL is not allowed.")

    try:
        parsed = urlsplit(cleaned)
        port = parsed.port
    except ValueError as exc:
        raise SSRFBlockedError(f"Malformed URL: {exc}") from exc

    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise SSRFBlockedError(f"Disallowed URL scheme '{scheme}': only http/https are permitted.")

    if parsed.username is not None or parsed.password is not None:
        raise SSRFBlockedError("Embedded URL credentials are not permitted.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SSRFBlockedError("URL has an empty host.")

    if hostname in _BLOCKED_HOSTNAMES or any(
        hostname.endswith(suffix) for suffix in _BLOCKED_HOST_SUFFIXES
    ):
        raise SSRFBlockedError(f"Blocked internal/local hostname: '{hostname}'.")

    lookup_port = port or (443 if scheme == "https" else 80)

    # Literal IP check
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        _validate_ip_is_public(literal_ip, hostname)
        return (cleaned, None, lookup_port)

    return (cleaned, hostname, lookup_port)


def validate_public_url(url: str) -> str:
    """
    Validate that `url` is a public HTTP(S) URL whose literal IP or DNS-resolved IP(s)
    are strictly public (blocking localhost, .local/.internal, metadata, loopback, private,
    link-local, multicast, reserved, unspecified, and 100.64.0.0/10 CGNAT ranges).
    """
    cleaned, hostname, lookup_port = validate_url_syntax_and_literal_ip(url)
    if hostname is None:
        return cleaned

    # DNS resolution check (fail closed if DNS fails or returns any non-public IP)
    try:
        addr_infos = socket.getaddrinfo(hostname, lookup_port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SSRFBlockedError(f"DNS resolution failed for host '{hostname}': {exc}") from exc

    if not addr_infos:
        raise SSRFBlockedError(f"DNS returned no addresses for host '{hostname}'.")

    for info in addr_infos:
        sockaddr = info[4]
        raw_ip = str(sockaddr[0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise SSRFBlockedError(f"Invalid resolved address '{raw_ip}' for '{hostname}'.") from exc
        _validate_ip_is_public(resolved_ip, hostname)

    return cleaned


class CappedRetry(Retry):
    """
    urllib3 Retry subclass that:
    - Restricts retries strictly to safe idempotent methods (GET, HEAD, OPTIONS)
    - Caps server-supplied Retry-After delays to <= MAX_RETRY_AFTER_SECONDS (5.0s)
    """

    MAX_RETRY_AFTER_SECONDS: float = MAX_RETRY_AFTER_SECONDS
    DEFAULT_ALLOWED_METHODS = SAFE_ALLOWED_METHODS

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        requested = kwargs.get("allowed_methods", SAFE_ALLOWED_METHODS)
        filtered = frozenset(
            str(m).upper() for m in (requested or ()) if str(m).upper() in SAFE_ALLOWED_METHODS
        )
        kwargs["allowed_methods"] = filtered or SAFE_ALLOWED_METHODS
        super().__init__(*args, **kwargs)
        self.retry_after_max = min(
            float(
                getattr(self, "retry_after_max", self.MAX_RETRY_AFTER_SECONDS)
                or self.MAX_RETRY_AFTER_SECONDS
            ),
            self.MAX_RETRY_AFTER_SECONDS,
        )

    def parse_retry_after(self, retry_after: str) -> float:
        seconds = super().parse_retry_after(retry_after)
        return min(max(0.0, float(seconds)), self.MAX_RETRY_AFTER_SECONDS)

    def get_retry_after(self, response: Any) -> Optional[float]:
        seconds = super().get_retry_after(response)
        if seconds is None:
            return None
        return min(max(0.0, float(seconds)), self.MAX_RETRY_AFTER_SECONDS)


def get_retry_session(
    retries: int = 2,
    backoff_factor: float = 0.5,
    status_forcelist: Tuple[int, ...] = RETRYABLE_STATUS_CODES,
) -> requests.Session:
    """
    Return a thread-local requests.Session configured with CappedRetry exponential backoff
    for HTTP 502, 503, and 504 on safe read-only methods (never retries 404 or 429).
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
    retry_strategy = CappedRetry(
        total=retries,
        connect=retries,
        read=retries,
        status=retries,
        status_forcelist=status_forcelist,
        allowed_methods=SAFE_ALLOWED_METHODS,
        backoff_factor=backoff_factor,
        respect_retry_after_header=True,
    )

    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    cache[key] = session
    with _SESSIONS_LOCK:
        _ALL_SESSIONS.append(session)
    return session


def close_all_sessions() -> None:
    """Close all created requests.Session instances across threads."""
    with _SESSIONS_LOCK:
        sessions = list(_ALL_SESSIONS)
        _ALL_SESSIONS.clear()
    for sess in sessions:
        try:
            sess.close()
        except Exception:
            pass
    if hasattr(_THREAD_LOCAL, "sessions"):
        _THREAD_LOCAL.sessions = {}


def safe_get(
    url: str,
    *,
    params: Any = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 10,
    stream: bool = False,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_redirects: int = 5,
    retries: int = 2,
    backoff_factor: float = 0.5,
) -> requests.Response:
    """
    Perform an SSRF-protected GET request with manual hop-by-hop redirect validation
    and bounded Retry-After behavior (no retries on 404 or 429).
    """
    current_url = validate_public_url(url)
    current_params = params
    session = get_retry_session(retries=retries, backoff_factor=backoff_factor)

    for _ in range(max(0, int(max_redirects)) + 1):
        current_url = validate_public_url(current_url)
        resp = session.get(
            current_url,
            params=current_params,
            headers=headers,
            timeout=timeout,
            stream=stream,
            allow_redirects=False,
        )
        current_params = None

        status_code = getattr(resp, "status_code", 200)
        if status_code in (301, 302, 303, 307, 308):
            resp_headers = getattr(resp, "headers", None) or {}
            location = resp_headers.get("Location") or resp_headers.get("location")
            if hasattr(resp, "close"):
                try:
                    resp.close()
                except Exception:
                    pass
            if not location:
                return resp
            next_url = urljoin(current_url, str(location))
            current_url = validate_public_url(next_url)
            continue

        if not stream:
            resp_headers = getattr(resp, "headers", None) or {}
            raw_cl = resp_headers.get("Content-Length") or resp_headers.get("content-length")
            if raw_cl is not None:
                try:
                    if int(raw_cl) > max_bytes:
                        if hasattr(resp, "close"):
                            resp.close()
                        raise ValueError(
                            f"Response Content-Length ({raw_cl}) exceeds max_bytes={max_bytes}"
                        )
                except ValueError as exc:
                    if "exceeds max_bytes" in str(exc):
                        raise

        return resp

    raise requests.TooManyRedirects(f"Exceeded max_redirects={max_redirects}")


def read_bounded_text(resp: Any, max_bytes: int = DEFAULT_MAX_BYTES) -> str:
    """Safely read at most `max_bytes` from a streaming or buffered Response and close it."""
    cap = max(1, int(max_bytes))
    try:
        if hasattr(resp, "iter_content"):
            chunks: List[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=16384):
                if not chunk:
                    continue
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8", errors="replace")
                remaining = cap - total
                if remaining <= 0:
                    break
                chunks.append(chunk[:remaining])
                total += min(len(chunk), remaining)
                if total >= cap:
                    break
            raw_bytes = b"".join(chunks)
            if raw_bytes:
                encoding = getattr(resp, "encoding", None) or "utf-8"
                return raw_bytes.decode(encoding, errors="replace")

        raw_content = getattr(resp, "content", None)
        if isinstance(raw_content, (bytes, bytearray)):
            encoding = getattr(resp, "encoding", None) or "utf-8"
            return bytes(raw_content[:cap]).decode(encoding, errors="replace")

        raw_text = getattr(resp, "text", "") or ""
        return str(raw_text)[:cap]
    finally:
        if hasattr(resp, "close"):
            try:
                resp.close()
            except Exception:
                pass


def normalize_query(query: str) -> str:
    """Normalize whitespace and casing for consistent cache keys."""
    return re.sub(r"\s+", " ", (query or "")).strip().lower()


def _to_json_safe(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, list):
        return [_to_json_safe(v) for v in value]
    if isinstance(value, tuple):
        return [_to_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _to_json_safe(v) for k, v in value.items()}
    return value


def get_cached_domain_result(domain: str, query: str) -> Optional[Any]:
    """Look up a deep copy of a cached result keyed by (domain, normalized_query) in SQLite."""
    val = storage.cache_get(domain, normalize_query(query))
    return copy.deepcopy(val) if val is not None else None


def set_cached_domain_result(
    domain: str,
    query: str,
    value: Any,
    ttl_seconds: int = 600,
) -> None:
    """Persist a result under (domain, normalized_query) in SQLite cache_entries."""
    storage.cache_set(
        domain,
        normalize_query(query),
        _to_json_safe(copy.deepcopy(value)),
        ttl_seconds=ttl_seconds,
    )


def clear_domain_cache() -> None:
    """Clear all entries from the persistent SQLite cache_entries table."""
    storage.cache_delete()
