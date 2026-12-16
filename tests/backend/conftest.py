import sys
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi_service import config as config_mod
from fastapi_service import rag as rag_mod
from fastapi_service import storage as storage_mod
from fastapi_service.citation_registry import clear_citation_registry
from fastapi_service.http_retry import clear_domain_cache, close_all_sessions
from fastapi_service.main import app
from fastapi_service.rate_limit import limiter


@pytest.fixture(autouse=True)
def reset_runtime_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[None]:
    """Ensure deterministic offline test isolation with an isolated temporary SQLite DB."""
    db_file = tmp_path / "prophecy_test.db"

    monkeypatch.setenv("PROPHECY_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_AUTH_TOKEN", "")
    monkeypatch.setenv("REQUIRE_AUTH", "false")
    monkeypatch.setenv("TRUSTED_PROXIES", "")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1,::1")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("COOKIE_SECURE", "")
    monkeypatch.setenv("SESSION_TTL_SECONDS", "86400")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("SERPAPI_API_KEY", "")

    monkeypatch.setattr(config_mod.settings, "prophecy_db_path", str(db_file), raising=False)
    monkeypatch.setattr(config_mod.settings, "app_env", "development", raising=False)
    monkeypatch.setattr(config_mod.settings, "api_auth_token", "", raising=False)
    monkeypatch.setattr(config_mod.settings, "require_auth", False, raising=False)
    monkeypatch.setattr(config_mod.settings, "trusted_proxies", "", raising=False)
    monkeypatch.setattr(
        config_mod.settings, "trusted_proxy_ips", "127.0.0.1,::1", raising=False
    )
    monkeypatch.setattr(config_mod.settings, "rate_limit_enabled", True, raising=False)
    monkeypatch.setattr(config_mod.settings, "cookie_secure", "", raising=False)
    monkeypatch.setattr(config_mod.settings, "gemini_api_key", "", raising=False)
    monkeypatch.setattr(config_mod.settings, "serpapi_api_key", "", raising=False)
    config_mod._CLIENT_CACHE.clear()

    storage_mod.close_all_db_connections()
    clear_domain_cache()
    clear_citation_registry()
    if getattr(limiter, "_storage", None) is not None and hasattr(
        limiter._storage, "reset"
    ):
        limiter._storage.reset()

    reset_ce = getattr(rag_mod, "_reset_cross_encoder_state", None)
    if callable(reset_ce):
        reset_ce()

    yield

    config_mod._CLIENT_CACHE.clear()
    clear_domain_cache()
    clear_citation_registry()
    if getattr(limiter, "_storage", None) is not None and hasattr(
        limiter._storage, "reset"
    ):
        limiter._storage.reset()
    if callable(reset_ce):
        reset_ce()
    close_all_sessions()
    storage_mod.close_all_db_connections()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
