import asyncio
import io
import socket
import time
from types import SimpleNamespace

import httpx
import pytest

from fastapi_service import evidence_broker, http_retry
from fastapi_service.http_retry import (
    MAX_RETRY_AFTER_SECONDS,
    RETRYABLE_STATUS_CODES,
    SAFE_ALLOWED_METHODS,
    CappedRetry,
    SSRFBlockedError,
    read_bounded_text,
    safe_get,
    validate_public_url,
)
from fastapi_service.sources.base import validate_ia_identifier, validate_pmcid


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1/admin",
        "http://10.0.0.1/internal",
        "http://172.16.0.5/metrics",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/loopback",
        "http://100.64.0.1/cgnat",
        "http://localhost:8000/api/health",
        "http://sub.localhost/api",
        "http://printer.local/status",
        "http://service.internal/secret",
        "http://metadata.google.internal/computeMetadata/v1/",
        "file:///etc/passwd",
        "ftp://example.org/pub/file.txt",
        "javascript:alert(1)",
        "",
    ],
)
def test_ssrf_blocks_private_loopback_metadata_and_non_http_urls(blocked_url: str):
    with pytest.raises(SSRFBlockedError):
        validate_public_url(blocked_url)
    with pytest.raises(SSRFBlockedError):
        asyncio.run(evidence_broker.validate_public_url_async(blocked_url))


def test_ssrf_blocks_dns_resolving_to_private_ip(monkeypatch: pytest.MonkeyPatch):
    def _private_dns(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.30.40", port))]

    monkeypatch.setattr(socket, "getaddrinfo", _private_dns)
    with pytest.raises(SSRFBlockedError):
        validate_public_url("https://rebind.example.org/data")
    with pytest.raises(SSRFBlockedError):
        asyncio.run(evidence_broker.validate_public_url_async("https://rebind.example.org/data"))


def test_ssrf_blocks_redirect_chain_to_metadata_in_sync_and_async(
    monkeypatch: pytest.MonkeyPatch,
):
    def _dns_switch(host, port, *args, **kwargs):
        if host == "public.example.org":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))]

    monkeypatch.setattr(socket, "getaddrinfo", _dns_switch)

    # 1. Sync safe_get redirect 302 -> http://169.254.169.254/latest/meta-data/
    requested_urls = []

    class _FakeSyncSession:
        def get(self, url, **kwargs):
            requested_urls.append(url)
            return SimpleNamespace(
                status_code=302,
                headers={"Location": "http://169.254.169.254/latest/meta-data/"},
                close=lambda: None,
            )

    monkeypatch.setattr(http_retry, "get_retry_session", lambda **_: _FakeSyncSession())
    with pytest.raises(SSRFBlockedError):
        safe_get("https://public.example.org/start")
    assert requested_urls == ["https://public.example.org/start"]

    # 2. Async broker_fetch_text redirect 302 -> http://169.254.169.254/latest/meta-data/
    async_urls = []

    class _FakeStreamCtx:
        def __init__(self, url: str):
            self._url = url

        async def __aenter__(self):
            async_urls.append(self._url)
            return SimpleNamespace(
                status_code=302,
                headers={"location": "http://169.254.169.254/latest/meta-data/"},
                aiter_bytes=None,
            )

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _FakeAsyncClient:
        is_closed = False

        def stream(self, method, url, **kwargs):
            return _FakeStreamCtx(url)

    monkeypatch.setattr(
        evidence_broker,
        "_get_loop_state",
        lambda: evidence_broker._LoopBrokerState(client=_FakeAsyncClient()),
    )
    with pytest.raises(SSRFBlockedError):
        asyncio.run(evidence_broker.broker_fetch_text("https://public.example.org/start"))
    assert async_urls == ["https://public.example.org/start"]


def test_retry_after_is_capped_post_delete_never_retried_and_429_404_excluded():
    assert MAX_RETRY_AFTER_SECONDS == 5.0
    assert SAFE_ALLOWED_METHODS == frozenset(["GET", "HEAD", "OPTIONS"])
    assert 404 not in RETRYABLE_STATUS_CODES
    assert 429 not in RETRYABLE_STATUS_CODES
    assert set(RETRYABLE_STATUS_CODES) == {502, 503, 504}

    retry = CappedRetry(allowed_methods=frozenset(["GET", "POST", "DELETE", "PUT"]))
    assert "POST" not in retry.allowed_methods
    assert "DELETE" not in retry.allowed_methods
    assert "PUT" not in retry.allowed_methods
    assert retry.allowed_methods == frozenset(["GET"])

    # 24-hour (86400s) Retry-After header must be clamped <= 5.0s
    assert retry.parse_retry_after("86400") <= 5.0
    fake_resp = SimpleNamespace(headers={"Retry-After": "86400"})
    assert retry.get_retry_after(fake_resp) <= 5.0

    # Async broker Retry-After parser also caps at <= 5.0s
    capped_async = evidence_broker._parse_capped_retry_after("86400")
    assert capped_async is not None and capped_async <= 5.0


@pytest.mark.parametrize("status_code", [404, 429])
def test_broker_never_retries_on_404_or_429(monkeypatch: pytest.MonkeyPatch, status_code: int):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    attempts = {"count": 0}

    class _FakeStreamCtx:
        async def __aenter__(self):
            attempts["count"] += 1
            return SimpleNamespace(
                status_code=status_code,
                headers={"retry-after": "1"},
                request=httpx.Request("GET", "https://api.example.org/works"),
            )

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _FakeAsyncClient:
        is_closed = False

        def stream(self, method, url, **kwargs):
            return _FakeStreamCtx()

    monkeypatch.setattr(
        evidence_broker,
        "_get_loop_state",
        lambda: evidence_broker._LoopBrokerState(client=_FakeAsyncClient()),
    )

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(
            evidence_broker.broker_fetch_text(
                "https://api.example.org/works",
                retries=2,
                backoff_factor=0.01,
            )
        )
    assert attempts["count"] == 1


def test_broker_retries_503_with_capped_retry_after_and_succeeds(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    attempts = {"count": 0}
    slept: list[float] = []

    async def _fake_sleep(secs: float) -> None:
        slept.append(secs)

    monkeypatch.setattr(evidence_broker.asyncio, "sleep", _fake_sleep)

    class _FakeStreamCtx:
        async def __aenter__(self):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return SimpleNamespace(
                    status_code=503,
                    headers={"retry-after": "86400"},
                    request=httpx.Request("GET", "https://api.example.org/works"),
                )

            async def _aiter_bytes():
                yield b'{"ok": true}'

            return SimpleNamespace(
                status_code=200,
                headers={"content-type": "application/json"},
                aiter_bytes=_aiter_bytes,
                request=httpx.Request("GET", "https://api.example.org/works"),
            )

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _FakeAsyncClient:
        is_closed = False

        def stream(self, method, url, **kwargs):
            return _FakeStreamCtx()

    monkeypatch.setattr(
        evidence_broker,
        "_get_loop_state",
        lambda: evidence_broker._LoopBrokerState(client=_FakeAsyncClient()),
    )

    data = asyncio.run(
        evidence_broker.broker_fetch_json("https://api.example.org/works", retries=2)
    )
    assert data == {"ok": True}
    assert attempts["count"] == 2
    assert len(slept) == 1 and slept[0] <= MAX_RETRY_AFTER_SECONDS


def test_arxiv_host_policy_and_pacing_enforcement(monkeypatch: pytest.MonkeyPatch):
    policy = evidence_broker.get_host_policy("export.arxiv.org")
    assert policy.concurrency == 1
    assert policy.min_interval_s == 3.0

    other = evidence_broker.get_host_policy("api.openalex.org")
    assert other.concurrency == 4
    assert other.min_interval_s == 0.0

    slept: list[float] = []

    async def _fake_sleep(secs: float) -> None:
        slept.append(secs)

    monkeypatch.setattr(evidence_broker.asyncio, "sleep", _fake_sleep)

    async def _run_two_paced_calls():
        state = evidence_broker._LoopBrokerState(client=SimpleNamespace(is_closed=False))
        await evidence_broker._enforce_host_pacing(state, "https://export.arxiv.org/api/query")
        # Immediate second call must sleep ~3.0s
        await evidence_broker._enforce_host_pacing(state, "https://export.arxiv.org/api/query")

    asyncio.run(_run_two_paced_calls())
    assert len(slept) == 1
    assert 2.5 <= slept[0] <= 3.05


def test_broker_gather_with_deadline_returns_partial_results_and_cancels_slow_tasks():
    cancelled_flag = {"cancelled": False}

    async def _fast() -> str:
        await asyncio.sleep(0.01)
        return "fast-ok"

    async def _slow() -> str:
        try:
            await asyncio.sleep(5.0)
            return "too-late"
        except asyncio.CancelledError:
            cancelled_flag["cancelled"] = True
            raise

    started = time.monotonic()
    results = asyncio.run(
        evidence_broker.broker_gather_with_deadline(
            [_fast(), _slow()],
            deadline_s=0.12,
            return_exceptions=True,
        )
    )
    elapsed = time.monotonic() - started

    assert elapsed < 1.0
    assert results[0] == "fast-ok"
    assert isinstance(results[1], TimeoutError)
    assert cancelled_flag["cancelled"] is True


def test_read_bounded_text_and_broker_fetch_bytes_cap_stream_size(
    monkeypatch: pytest.MonkeyPatch,
):
    closed = {"done": False}
    payload = b"A" * 10000 + b"B" * 10000

    class _StreamingResp:
        encoding = "utf-8"

        def iter_content(self, chunk_size=16384):
            stream = io.BytesIO(payload)
            while True:
                chunk = stream.read(1024)
                if not chunk:
                    break
                yield chunk

        def close(self):
            closed["done"] = True

    text = read_bounded_text(_StreamingResp(), max_bytes=4096)
    assert len(text) == 4096
    assert text == "A" * 4096
    assert closed["done"] is True

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )

    class _FakeStreamCtx:
        async def __aenter__(self):
            async def _aiter_bytes():
                for _ in range(10):
                    yield b"X" * 2048

            return SimpleNamespace(
                status_code=200,
                headers={"content-type": "text/plain; charset=utf-8"},
                aiter_bytes=_aiter_bytes,
                raise_for_status=lambda: None,
            )

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _FakeAsyncClient:
        is_closed = False

        def stream(self, method, url, **kwargs):
            return _FakeStreamCtx()

    monkeypatch.setattr(
        evidence_broker,
        "_get_loop_state",
        lambda: evidence_broker._LoopBrokerState(client=_FakeAsyncClient()),
    )

    status, _headers, body = asyncio.run(
        evidence_broker.broker_fetch_bytes(
            "https://example.org/large-text",
            max_bytes=5000,
        )
    )
    assert status == 200
    assert len(body) == 5000


def test_pmcid_and_ia_identifier_regex_validation():
    assert validate_pmcid("PMC123456") == "PMC123456"
    assert validate_pmcid("pmc987") == "PMC987"
    for bad_pmcid in ("", "../etc/passwd", "PMC12/34", "PMC12?x=1", "PMC12#frag", "12345", "PMC"):
        assert validate_pmcid(bad_pmcid) is None

    assert validate_ia_identifier("hermetica_1924.v1") == "hermetica_1924.v1"
    assert validate_ia_identifier("ugarit-tablets-01") == "ugarit-tablets-01"
    for bad_ia in ("", ".", "..", "../secret", "book/page", "book\\page", "id?a=1", "id#top", "has space"):
        assert validate_ia_identifier(bad_ia) is None
