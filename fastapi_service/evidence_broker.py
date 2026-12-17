import asyncio
import email.utils
import json
import logging
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Dict, Iterable, List, Optional, Tuple, TypeVar
from urllib.parse import urljoin, urlsplit

import httpx

from .http_retry import (
    DEFAULT_MAX_BYTES,
    MAX_RETRY_AFTER_SECONDS,
    RETRYABLE_STATUS_CODES,
    validate_public_url,
    validate_url_syntax_and_literal_ip,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_POOL_LIMITS = httpx.Limits(
    max_connections=32,
    max_keepalive_connections=16,
    keepalive_expiry=30.0,
)
DEFAULT_PER_HOST_CONCURRENCY = 4
DNS_CACHE_TTL_SECONDS = 60.0
DNS_CACHE_MAX_ENTRIES = 512


@dataclass(frozen=True)
class HostPolicy:
    concurrency: int = DEFAULT_PER_HOST_CONCURRENCY
    min_interval_s: float = 0.0


DEFAULT_HOST_POLICY = HostPolicy(concurrency=DEFAULT_PER_HOST_CONCURRENCY, min_interval_s=0.0)
HOST_POLICIES: Dict[str, HostPolicy] = {
    "export.arxiv.org": HostPolicy(concurrency=1, min_interval_s=3.0),
}


def get_host_policy(host: str) -> HostPolicy:
    """Return concurrency and minimum pacing interval policy for a normalized hostname."""
    norm = (host or "").strip().lower().rstrip(".")
    return HOST_POLICIES.get(norm, DEFAULT_HOST_POLICY)


@dataclass
class _LoopBrokerState:
    client: httpx.AsyncClient
    host_semaphores: Dict[str, asyncio.Semaphore] = field(default_factory=dict)
    host_pace_locks: Dict[str, asyncio.Lock] = field(default_factory=dict)
    host_last_request_at: Dict[str, float] = field(default_factory=dict)


_BROKER_STATES: Dict[int, Tuple[asyncio.AbstractEventLoop, _LoopBrokerState]] = {}

# Short-TTL cache of validated public DNS lookups:
# (hostname, port, id(socket.getaddrinfo), id(validate_public_url)) -> expires_at_monotonic
_DNS_CACHE_LOCK = threading.Lock()
_DNS_VALID_CACHE: Dict[Tuple[str, int, int, int], float] = {}
_ORIG_VALIDATE_PUBLIC_URL = validate_public_url


def clear_dns_cache() -> None:
    """Clear the short-TTL DNS validation cache."""
    with _DNS_CACHE_LOCK:
        _DNS_VALID_CACHE.clear()


async def validate_public_url_async(url: str) -> str:
    """
    SSRF-validate `url` off the asyncio event loop with a short-TTL DNS cache.
    Blocks private, loopback, link-local, metadata, CGNAT, and non-HTTP(S) destinations.
    """
    # If validate_public_url was monkeypatched (e.g. in tests), delegate directly off-loop.
    if validate_public_url is not _ORIG_VALIDATE_PUBLIC_URL:
        return await asyncio.to_thread(validate_public_url, url)

    cleaned, hostname, lookup_port = validate_url_syntax_and_literal_ip(url)
    if hostname is None:
        return cleaned

    cache_key = (hostname, lookup_port, id(socket.getaddrinfo), id(validate_public_url))
    now = time.monotonic()
    with _DNS_CACHE_LOCK:
        expires_at = _DNS_VALID_CACHE.get(cache_key)
        if expires_at is not None and expires_at > now:
            return cleaned

    validated = await asyncio.to_thread(validate_public_url, cleaned)
    now = time.monotonic()
    with _DNS_CACHE_LOCK:
        if len(_DNS_VALID_CACHE) >= DNS_CACHE_MAX_ENTRIES:
            expired = [k for k, exp in _DNS_VALID_CACHE.items() if exp <= now]
            for k in expired:
                _DNS_VALID_CACHE.pop(k, None)
            if len(_DNS_VALID_CACHE) >= DNS_CACHE_MAX_ENTRIES:
                # Evict oldest entry
                oldest_key = min(_DNS_VALID_CACHE, key=_DNS_VALID_CACHE.get)  # type: ignore[arg-type]
                _DNS_VALID_CACHE.pop(oldest_key, None)
        _DNS_VALID_CACHE[cache_key] = now + DNS_CACHE_TTL_SECONDS
    return validated


def _create_async_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        limits=DEFAULT_POOL_LIMITS,
        timeout=httpx.Timeout(10.0, connect=5.0),
        follow_redirects=False,
    )


def _get_loop_state() -> _LoopBrokerState:
    loop = asyncio.get_running_loop()
    loop_id = id(loop)

    # Prune stale entries for closed event loops
    for key in [k for k, (lp, _) in list(_BROKER_STATES.items()) if lp.is_closed()]:
        _BROKER_STATES.pop(key, None)

    entry = _BROKER_STATES.get(loop_id)
    if entry is not None and entry[0] is loop and not entry[1].client.is_closed:
        return entry[1]

    state = _LoopBrokerState(client=_create_async_client())
    _BROKER_STATES[loop_id] = (loop, state)
    return state


def _get_host_key(url: str) -> str:
    return (urlsplit(url).hostname or "").strip().lower().rstrip(".") or "_default"


def _get_host_semaphore(state: _LoopBrokerState, url: str) -> asyncio.Semaphore:
    host = _get_host_key(url)
    sem = state.host_semaphores.get(host)
    if sem is None:
        policy = get_host_policy(host)
        sem = asyncio.Semaphore(max(1, int(policy.concurrency)))
        state.host_semaphores[host] = sem
    return sem


async def _enforce_host_pacing(state: _LoopBrokerState, url: str) -> None:
    host = _get_host_key(url)
    policy = get_host_policy(host)
    if policy.min_interval_s <= 0.0:
        return
    lock = state.host_pace_locks.get(host)
    if lock is None:
        lock = asyncio.Lock()
        state.host_pace_locks[host] = lock
    async with lock:
        last_at = state.host_last_request_at.get(host)
        if last_at is not None:
            wait_s = policy.min_interval_s - (time.monotonic() - last_at)
            if wait_s > 0.0:
                await asyncio.sleep(wait_s)
        state.host_last_request_at[host] = time.monotonic()


def _parse_capped_retry_after(header_val: Optional[str]) -> Optional[float]:
    if not header_val:
        return None
    raw = str(header_val).strip()
    if not raw:
        return None
    if re.match(r"^[0-9]+(?:\.[0-9]+)?$", raw):
        seconds = float(raw)
    else:
        parsed_tuple = email.utils.parsedate_tz(raw)
        if parsed_tuple is None:
            return None
        try:
            target_ts = email.utils.mktime_tz(parsed_tuple)
            seconds = target_ts - time.time()
        except (ValueError, OverflowError):
            return None
    return min(max(0.0, seconds), MAX_RETRY_AFTER_SECONDS)


def _extract_charset(headers: httpx.Headers) -> str:
    content_type = headers.get("content-type", "")
    match = re.search(r"charset=([^\s;\"']+)", content_type, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return "utf-8"


async def close_broker() -> None:
    """Close shared async httpx clients for the current loop and discard closed-loop entries."""
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    to_close: List[httpx.AsyncClient] = []
    for key in list(_BROKER_STATES.keys()):
        loop, state = _BROKER_STATES[key]
        if loop.is_closed() or (current_loop is not None and loop is current_loop) or current_loop is None:
            _BROKER_STATES.pop(key, None)
            if not state.client.is_closed and not loop.is_closed():
                to_close.append(state.client)

    for client in to_close:
        try:
            await client.aclose()
        except Exception as exc:
            logger.debug("Error closing async evidence broker client: %s", exc)


async def broker_fetch_bytes(
    url: str,
    *,
    params: Any = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 10.0,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_redirects: int = 5,
    retries: int = 2,
    backoff_factor: float = 0.5,
    raise_for_status: bool = True,
) -> Tuple[int, Dict[str, str], bytes]:
    """
    Fetch an external URL via the shared async httpx pool with:
    - Off-event-loop SSRF hop-by-hop validation on initial URL and every redirect target
    - Per-host policies (export.arxiv.org: concurrency 1 + 3.0s min interval; others: concurrency 4)
    - Retries ONLY on 502/503/504 and transient transport errors (NEVER retries 404 or 429)
    - Retry-After capped at <= 5.0s
    - Streaming body cap at `max_bytes` (default 262144 bytes)
    """
    cap = max(1, int(max_bytes))
    max_attempts = max(1, int(retries) + 1)
    state = _get_loop_state()

    last_exc: Optional[Exception] = None
    for attempt in range(max_attempts):
        current_url = await validate_public_url_async(url)
        current_params = params
        retry_delay: Optional[float] = None

        try:
            for _ in range(max(0, int(max_redirects)) + 1):
                current_url = await validate_public_url_async(current_url)
                host_sem = _get_host_semaphore(state, current_url)

                async with host_sem:
                    await _enforce_host_pacing(state, current_url)
                    async with state.client.stream(
                        "GET",
                        current_url,
                        params=current_params,
                        headers=headers,
                        timeout=timeout,
                    ) as resp:
                        current_params = None

                        if resp.status_code in (301, 302, 303, 307, 308):
                            location = resp.headers.get("location")
                            if not location:
                                return (resp.status_code, dict(resp.headers), b"")
                            next_url = urljoin(current_url, location)
                            current_url = await validate_public_url_async(next_url)
                            continue

                        # Never retry 404 or 429; only retry transient 502/503/504.
                        if (
                            resp.status_code in RETRYABLE_STATUS_CODES
                            and resp.status_code not in (404, 429)
                            and attempt < max_attempts - 1
                        ):
                            ra = _parse_capped_retry_after(resp.headers.get("retry-after"))
                            retry_delay = (
                                ra
                                if ra is not None
                                else min(MAX_RETRY_AFTER_SECONDS, backoff_factor * (2**attempt))
                            )
                            break

                        if raise_for_status and resp.status_code >= 400:
                            raise httpx.HTTPStatusError(
                                f"HTTP {resp.status_code} for {current_url}",
                                request=resp.request,
                                response=resp,
                            )

                        chunks: List[bytes] = []
                        total = 0
                        async for chunk in resp.aiter_bytes():
                            if not chunk:
                                continue
                            remaining = cap - total
                            if remaining <= 0:
                                break
                            chunks.append(chunk[:remaining])
                            total += min(len(chunk), remaining)
                            if total >= cap:
                                break
                        return (resp.status_code, dict(resp.headers), b"".join(chunks))
            else:
                raise httpx.TooManyRedirects(
                    f"Exceeded max_redirects={max_redirects}",
                    request=httpx.Request("GET", current_url),
                )
        except httpx.TransportError as exc:
            last_exc = exc
            if attempt >= max_attempts - 1:
                raise
            retry_delay = min(MAX_RETRY_AFTER_SECONDS, backoff_factor * (2**attempt))

        if retry_delay is not None:
            await asyncio.sleep(min(MAX_RETRY_AFTER_SECONDS, max(0.0, retry_delay)))
            continue

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("broker_fetch_bytes exhausted retry attempts")


async def broker_fetch_text(
    url: str,
    *,
    params: Any = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 10.0,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_redirects: int = 5,
    retries: int = 2,
    backoff_factor: float = 0.5,
    raise_for_status: bool = True,
) -> str:
    """Fetch bounded text from a validated public URL using the shared async broker."""
    _, resp_headers, raw = await broker_fetch_bytes(
        url,
        params=params,
        headers=headers,
        timeout=timeout,
        max_bytes=max_bytes,
        max_redirects=max_redirects,
        retries=retries,
        backoff_factor=backoff_factor,
        raise_for_status=raise_for_status,
    )
    charset = _extract_charset(httpx.Headers(resp_headers))
    return raw.decode(charset, errors="replace")


async def broker_fetch_json(
    url: str,
    *,
    params: Any = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 10.0,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_redirects: int = 5,
    retries: int = 2,
    backoff_factor: float = 0.5,
    raise_for_status: bool = True,
) -> Any:
    """Fetch bounded JSON from a validated public URL using the shared async broker."""
    text = await broker_fetch_text(
        url,
        params=params,
        headers=headers,
        timeout=timeout,
        max_bytes=max_bytes,
        max_redirects=max_redirects,
        retries=retries,
        backoff_factor=backoff_factor,
        raise_for_status=raise_for_status,
    )
    return json.loads(text)


async def broker_gather_bounded(
    coros: Iterable[Awaitable[T]],
    max_concurrency: int = 8,
    *,
    return_exceptions: bool = False,
) -> List[Any]:
    """Execute awaitables concurrently while bounding total active tasks to `max_concurrency`."""
    coro_list = list(coros)
    if not coro_list:
        return []
    sem = asyncio.Semaphore(max(1, int(max_concurrency)))

    async def _run_one(aw: Awaitable[T]) -> T:
        async with sem:
            return await aw

    tasks = [asyncio.ensure_future(_run_one(aw)) for aw in coro_list]
    try:
        return await asyncio.gather(*tasks, return_exceptions=return_exceptions)
    except BaseException:
        for t in tasks:
            if not t.done():
                t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


async def broker_gather_with_deadline(
    coros: Iterable[Awaitable[T]],
    deadline_s: float,
    *,
    max_concurrency: int = 8,
    return_exceptions: bool = True,
) -> List[Any]:
    """
    Execute awaitables concurrently (bounded by `max_concurrency`) with an overall soft deadline.
    Cancels any tasks still running when `deadline_s` expires and awaits their cleanup.

    Return format:
    - When `return_exceptions=True` (default): positional list matching input order where
      completed items hold their result `T`, failed items hold their `BaseException`, and
      timed-out items hold `TimeoutError`.
    - When `return_exceptions=False`: list of only the completed non-exception results `T`
      in input order.
    """
    coro_list = list(coros)
    if not coro_list:
        return []

    sem = asyncio.Semaphore(max(1, int(max_concurrency)))

    async def _run_one(aw: Awaitable[T]) -> T:
        async with sem:
            return await aw

    tasks = [asyncio.ensure_future(_run_one(aw)) for aw in coro_list]
    timeout = max(0.0, float(deadline_s))

    try:
        _, pending = await asyncio.wait(tasks, timeout=timeout)
    except BaseException:
        for t in tasks:
            if not t.done():
                t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    if pending:
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    results: List[Any] = []
    for t in tasks:
        if t in pending:
            if return_exceptions:
                results.append(TimeoutError(f"Task exceeded soft deadline of {timeout:.2f}s"))
            continue
        if t.cancelled():
            if return_exceptions:
                results.append(asyncio.CancelledError())
            continue
        exc = t.exception()
        if exc is not None:
            if return_exceptions:
                results.append(exc)
            continue
        results.append(t.result())
    return results
