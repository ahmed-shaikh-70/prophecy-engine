import asyncio
import ipaddress
import logging
from typing import Any, Callable, Iterable, Optional, Tuple

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import get_trusted_proxies, is_rate_limit_enabled
from .storage import clear_rate_limits, rate_limit_hit

logger = logging.getLogger(__name__)

_KNOWN_OTHER_API_PATHS = frozenset(
    {
        "/api/v1/auth/session",
        "/api/v1/auth/logout",
    }
)


def _get_header_ci(request: Request, name: str) -> str:
    headers = getattr(request, "headers", None)
    if headers is None:
        return ""
    if hasattr(headers, "getlist"):
        values = headers.getlist(name)
        if values:
            return ", ".join(str(v) for v in values if v)
    val = headers.get(name)
    if val is not None:
        return str(val)
    target = name.lower()
    for k, v in headers.items():
        if str(k).lower() == target:
            return str(v)
    return ""


def _parse_ip(candidate: str) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        return ipaddress.ip_address(candidate.strip())
    except ValueError:
        return None


def _matches_trusted_entry(
    candidate: str,
    trusted_entries: Iterable[str],
    *,
    allow_wildcard: bool,
) -> bool:
    cleaned = candidate.strip()
    if not cleaned:
        return False
    ip_obj = _parse_ip(cleaned)
    for raw_entry in trusted_entries:
        entry = raw_entry.strip()
        if not entry:
            continue
        if entry == "*":
            if allow_wildcard:
                return True
            continue
        if cleaned == entry:
            return True
        if ip_obj is None:
            continue
        try:
            if "/" in entry:
                net = ipaddress.ip_network(entry, strict=False)
                if ip_obj.version == net.version and ip_obj in net:
                    return True
            else:
                trusted_ip = ipaddress.ip_address(entry)
                if ip_obj == trusted_ip:
                    return True
        except ValueError:
            continue
    return False


def get_client_ip(request: Request) -> str:
    """
    Determine client IP address for rate limiting.
    - Returns 'unknown' when request.client or host is None (never defaults to 127.0.0.1).
    - Only parses X-Forwarded-For / X-Real-IP when immediate peer matches TRUSTED_PROXIES.
    - Walks X-Forwarded-For RIGHT-TO-LEFT, skipping trusted proxy hops and invalid entries,
      returning the rightmost untrusted valid IP address.
    """
    client = getattr(request, "client", None)
    raw_host = getattr(client, "host", None) if client is not None else None
    peer = str(raw_host).strip() if raw_host is not None else ""
    if not peer:
        return "unknown"

    trusted = get_trusted_proxies()
    if trusted and _matches_trusted_entry(peer, trusted, allow_wildcard=True):
        xff = _get_header_ci(request, "x-forwarded-for")
        if xff:
            hops = [part.strip() for part in xff.split(",") if part.strip()]
            for hop in reversed(hops):
                ip_obj = _parse_ip(hop)
                if ip_obj is None:
                    continue
                if _matches_trusted_entry(str(ip_obj), trusted, allow_wildcard=False):
                    continue
                return str(ip_obj)

        x_real_ip = _get_header_ci(request, "x-real-ip").strip()
        if x_real_ip:
            ip_obj = _parse_ip(x_real_ip)
            if ip_obj is not None and not _matches_trusted_entry(
                str(ip_obj), trusted, allow_wildcard=False
            ):
                return str(ip_obj)

    return peer


def resolve_rate_limit(path: str) -> Tuple[str, int, int]:
    """
    Authoritative rate-limit table mapping HTTP paths to (bucket_group, limit, window_seconds):
    - /api/v1/search/briefing: 15/min
    - /api/v1/evaluate, /api/v1/evaluate/stream: 5/min
    - /api/v1/chat: 15/min
    - /api/v1/auth/login: 10/min
    - /api/health: 120/min
    """
    norm = "/" + (path or "/").strip("/")
    if norm == "/api/health":
        return ("health", 120, 60)
    if norm == "/api/v1/auth/login":
        return ("auth_login", 10, 60)
    if norm == "/api/v1/search/briefing":
        return ("search_briefing", 15, 60)
    if norm in ("/api/v1/evaluate", "/api/v1/evaluate/stream"):
        return ("evaluate", 5, 60)
    if norm == "/api/v1/chat":
        return ("chat", 15, 60)
    if norm in _KNOWN_OTHER_API_PATHS:
        return (f"api:{norm}", 30, 60)
    if norm == "/api" or norm.startswith("/api/"):
        return ("api_other", 30, 60)
    return ("spa", 120, 60)


class RateLimitMiddleware:
    """
    Pure ASGI rate-limiting middleware backed by persistent SQLite storage executed off the
    event loop via `asyncio.to_thread`. Executes OUTSIDE route dependencies (before auth) so
    even 401 floods are throttled, without buffering SSE responses.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or not is_rate_limit_enabled():
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        bucket_group, limit, window_seconds = resolve_rate_limit(request.url.path)
        client_ip = get_client_ip(request)
        bucket_key = f"{bucket_group}:{client_ip}"

        allowed, remaining, retry_after = await asyncio.to_thread(
            rate_limit_hit,
            bucket_key,
            limit=limit,
            window_seconds=window_seconds,
        )
        if not allowed:
            msg = f"Rate limit exceeded: {limit} requests per {window_seconds} seconds."
            resp = JSONResponse(
                status_code=429,
                content={"error": msg, "detail": msg},
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
            await resp(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-RateLimit-Limit"] = str(limit)
                headers["X-RateLimit-Remaining"] = str(remaining)
            await send(message)

        await self.app(scope, receive, send_with_headers)


def reset_rate_limits() -> int:
    """Clear all rate-limit counters in SQLite."""
    return clear_rate_limits()


class _LimiterStorageCompatShim:
    """Compatibility shim so test fixtures calling `limiter._storage.reset()` clear SQLite buckets."""

    def reset(self) -> None:
        clear_rate_limits()


class _LimiterCompatShim:
    """
    Compatibility shim only — all real rate limiting is enforced in `RateLimitMiddleware`
    using `resolve_rate_limit()`. Do not rely on `@limiter.limit(...)` to configure route limits.
    """

    def __init__(self) -> None:
        self._storage = _LimiterStorageCompatShim()

    def limit(self, _limit_value: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            return func

        return decorator

    def _inject_headers(self, response: Any, _view_rate_limit: Any = None) -> Any:
        return response


limiter = _LimiterCompatShim()
