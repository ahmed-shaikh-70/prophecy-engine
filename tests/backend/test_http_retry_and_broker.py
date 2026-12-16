import asyncio
import io
import socket
from types import SimpleNamespace

import pytest
import requests

from fastapi_service import evidence_broker, http_retry, search_adapters
from fastapi_service.http_retry import (
    MAX_RETRY_AFTER_SECONDS,
    SAFE_ALLOWED_METHODS,
    CappedRetry,
    SSRFBlockedError,
    read_bounded_text,
    safe_get,
    validate_public_url,
)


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


def test_ssrf_blocks_dns_resolving_to_private_ip(monkeypatch: pytest.MonkeyPatch):
    def _private_dns(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.30.40", port))]

    monkeypatch.setattr(socket, "getaddrinfo", _private_dns)
    with pytest.raises(SSRFBlockedError):
        validate_public_url("https://rebind.example.org/data")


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


def test_retry_after_is_capped_and_post_delete_never_retried():
    assert MAX_RETRY_AFTER_SECONDS == 5.0
    assert SAFE_ALLOWED_METHODS == frozenset(["GET", "HEAD", "OPTIONS"])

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


def test_read_bounded_text_caps_streaming_payload_and_closes():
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


def test_broker_fetch_bytes_caps_stream_size(monkeypatch: pytest.MonkeyPatch):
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
            "https://archive.org/download/sample/sample_djvu.txt",
            max_bytes=5000,
        )
    )
    assert status == 200
    assert len(body) == 5000



def test_pmcid_and_ia_identifier_regex_validation():
    assert search_adapters.validate_pmcid("PMC123456") == "PMC123456"
    assert search_adapters.validate_pmcid("pmc987") == "PMC987"
    for bad_pmcid in ("", "../etc/passwd", "PMC12/34", "PMC12?x=1", "PMC12#frag", "12345", "PMC"):
        assert search_adapters.validate_pmcid(bad_pmcid) is None

    assert search_adapters.validate_ia_identifier("hermetica_1924.v1") == "hermetica_1924.v1"
    assert search_adapters.validate_ia_identifier("ugarit-tablets-01") == "ugarit-tablets-01"
    for bad_ia in ("", ".", "..", "../secret", "book/page", "book\\page", "id?a=1", "id#top", "has space"):
        assert search_adapters.validate_ia_identifier(bad_ia) is None


def test_internet_archive_uses_bounded_stream_and_skips_invalid_identifiers(
    monkeypatch: pytest.MonkeyPatch,
):
    requested: list[tuple[str, dict]] = []

    class _FakeJsonResp:
        status_code = 200

        def __init__(self, payload: dict):
            self._payload = payload

        def json(self):
            return self._payload

        def iter_content(self, chunk_size=16384):
            import json
            yield json.dumps(self._payload).encode("utf-8")

        def close(self):
            return None

    class _FakeStreamTxtResp:
        status_code = 206
        encoding = "utf-8"

        def iter_content(self, chunk_size=16384):
            yield (
                b"Digitized by Google\n\n"
                b"Ancient Levantine inscriptions describe Ugarit temple rituals and storm deity liturgy in detail across bronze tablets.\n\n"
                + b"X" * 200000
            )

        def close(self):
            return None

    def _fake_safe_get(url: str, **kwargs):
        requested.append((url, kwargs))
        if "advancedsearch.php" in url:
            return _FakeJsonResp(
                {
                    "response": {
                        "docs": [
                            {
                                "identifier": "../malicious_traversal",
                                "title": "Evil Traversal Entry",
                            },
                            {
                                "identifier": "valid_ugarit_1932",
                                "title": "Ugarit Temple Rituals",
                                "creator": ["C. Virolleaud"],
                                "year": "1932",
                                "description": "Fallback description",
                            },
                        ]
                    }
                }
            )
        assert url == "https://archive.org/download/valid_ugarit_1932/valid_ugarit_1932_djvu.txt"
        assert kwargs.get("stream") is True
        assert kwargs.get("max_bytes") == 131072
        assert kwargs.get("headers", {}).get("Range") == "bytes=0-131072"
        return _FakeStreamTxtResp()

    monkeypatch.setattr(search_adapters, "safe_get", _fake_safe_get)

    docs = search_adapters.search_internet_archive("Ugarit temple rituals")
    assert len(docs) == 1
    assert docs[0].metadata["identifier"] == "valid_ugarit_1932"
    assert docs[0].metadata["is_full_text"] is True
    assert not any("malicious_traversal" in u for u, _ in requested)
