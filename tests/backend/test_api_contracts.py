from types import SimpleNamespace
from typing import Any, Dict

import pytest
from fastapi.datastructures import Headers
from pydantic import ValidationError

from fastapi_service.rate_limit import get_client_ip, resolve_rate_limit
from fastapi_service.schemas import ProphecyReportLLMOutput


def _build_valid_report_payload() -> Dict[str, Any]:
    source_template = {
        "id": "src-1",
        "pillar": "academic",
        "tier": 1,
        "tierLabel": "Primary / Peer-reviewed",
        "title": "Epigraphic Survey of Qumran",
        "authorOrSource": "Dr. M. Smith",
        "yearOrEra": "2018",
        "work": "Journal of Near Eastern Studies",
        "primaryExcerpt": "Parchment fragments confirm Second Temple dating.",
        "surroundingContext": "Comparative paleographic context.",
        "extendedContextWindow": "Full comparative survey.",
        "stance": "Supports",
        "groundingTier": "Verified Direct Quote",
        "contentGranularity": "full_text",
    }

    def _pillar(name: str) -> Dict[str, Any]:
        src = dict(source_template, id=f"src-{name}", pillar=name)
        return {
            "stanceSummary": f"{name} synthesis summary",
            "confidenceScore": 80,
            "evidenceStatus": "Verified Direct Quote",
            "keyFindings": ["Finding 1"],
            "sources": [src],
        }

    return {
        "entityType": "Historical Event",
        "quickKnowledgeSummary": "Concise scholarly overview.",
        "verdict": {
            "epistemologicalStance": "Historically Supported",
            "confidenceScore": 78,
            "confidenceLabel": "High",
            "executiveSummary": "Executive summary.",
            "falsifiabilityStatus": "Historically Testable",
            "strictHierarchyAudit": "Primary evidence takes precedence.",
            "syncretismRootSummary": None,
        },
        "pillars": {
            "academic": _pillar("academic"),
            "historical": _pillar("historical"),
            "scriptural": _pillar("scriptural"),
            "esoteric": {
                "stanceSummary": "Not applicable to this query.",
                "confidenceScore": None,
                "evidenceStatus": "Not Applicable",
                "keyFindings": [],
                "sources": [],
            },
        },
        "physicalManuscriptLocations": [],
        "recommendedBooks": [],
        "timeline": [],
        "etymologyAndLinguisticRoots": [],
        "criticalCounterarguments": ["Regional variance exists."],
        "openScholarlyQuestions": ["Earliest surviving witness?"],
    }


def test_health_is_public_reports_models_grounding_and_fails_closed_503(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "top-secret-token")
    monkeypatch.setenv("REQUIRE_AUTH", "true")

    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["models"] == {
        "lite": "gemini-3.5-flash-lite",
        "fast": "gemini-3.8-flash",
        "reasoning": "gemini-3.8-flash",
    }
    assert body["grounding"]["enabled"] is False
    assert "top-secret-token" not in resp.text

    # Request ID + security headers must be present on responses
    assert resp.headers.get("x-request-id")
    assert resp.headers.get("content-security-policy")
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    # Fail-closed 503 when REQUIRE_AUTH=true and API_AUTH_TOKEN empty
    monkeypatch.setenv("API_AUTH_TOKEN", "")
    monkeypatch.setenv("REQUIRE_AUTH", "true")
    misconfig = client.get("/api/health")
    assert misconfig.status_code == 503
    assert misconfig.json()["status"] == "misconfigured"

    # Fail-closed 503 in APP_ENV=production with empty API_AUTH_TOKEN
    monkeypatch.setenv("REQUIRE_AUTH", "false")
    monkeypatch.setenv("APP_ENV", "production")
    prod_misconfig = client.get("/api/health")
    assert prod_misconfig.status_code == 503
    assert prod_misconfig.json()["status"] == "misconfigured"


def test_deleted_legacy_endpoints_are_removed(client):
    from fastapi_service.main import app

    route_paths = {getattr(r, "path", "") for r in app.routes}
    for removed in (
        "/api/v1/search/web",
        "/api/v1/locations",
        "/api/v1/verify-myth",
        "/api/v1/linguistic-roots",
    ):
        assert removed not in route_paths

    assert client.get("/api/v1/search/web?q=test").status_code == 404
    assert client.get("/api/v1/locations?q=London").status_code == 404
    assert client.post("/api/v1/verify-myth", json={"myth_prompt": "test"}).status_code in (404, 405)
    assert client.post("/api/v1/linguistic-roots", json={"query": "test"}).status_code in (404, 405)


def test_protected_endpoints_enforce_api_auth_token(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "my-secret-token")

    missing = client.post("/api/v1/search/briefing", json={"query": "a"})
    assert missing.status_code == 401

    wrong = client.post(
        "/api/v1/search/briefing",
        json={"query": "a"},
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert wrong.status_code == 401

    # Valid Bearer or X-API-Key passes auth and reaches validation (400/422)
    ok_bearer = client.post(
        "/api/v1/search/briefing",
        json={"query": "a"},
        headers={"Authorization": "bearer my-secret-token"},
    )
    assert ok_bearer.status_code in (400, 422)

    ok_key = client.post(
        "/api/v1/search/briefing",
        json={"query": "a"},
        headers={"X-API-Key": "my-secret-token"},
    )
    assert ok_key.status_code in (400, 422)


def test_require_auth_without_token_fails_closed_503(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "")
    monkeypatch.setenv("REQUIRE_AUTH", "true")

    resp = client.post("/api/v1/search/briefing", json={"query": "Dead Sea Scrolls"})
    assert resp.status_code == 503
    assert "API_AUTH_TOKEN" in resp.json()["detail"]


def test_httponly_cookie_auth_login_session_and_logout_flow(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "")
    unconfigured = client.post("/api/v1/auth/login", json={"token": "anything"})
    assert unconfigured.status_code == 503

    monkeypatch.setenv("API_AUTH_TOKEN", "cookie-auth-secret")

    initial = client.get("/api/v1/auth/session")
    assert initial.status_code == 200
    assert initial.json() == {
        "authenticated": False,
        "authRequired": True,
        "misconfigured": False,
    }

    bad_login = client.post("/api/v1/auth/login", json={"token": "wrong"})
    assert bad_login.status_code == 401

    ok_login = client.post("/api/v1/auth/login", json={"token": "cookie-auth-secret"})
    assert ok_login.status_code == 200
    assert ok_login.json()["authenticated"] is True
    set_cookie = ok_login.headers.get("set-cookie", "")
    assert "prophecy_session=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()

    session_val = ok_login.cookies.get("prophecy_session")
    assert session_val

    # Cookie authenticates protected endpoint without Authorization / X-API-Key headers
    authed_req = client.post("/api/v1/search/briefing", json={"query": "a"})
    assert authed_req.status_code in (400, 422)

    authed_sess = client.get("/api/v1/auth/session")
    assert authed_sess.status_code == 200
    assert authed_sess.json()["authenticated"] is True

    # Logout revokes SQLite session and clears cookie
    logout_resp = client.post("/api/v1/auth/logout")
    assert logout_resp.status_code == 200
    assert logout_resp.json()["authenticated"] is False

    # Reusing the previously minted cookie after logout must fail with 401
    stale_resp = client.post(
        "/api/v1/search/briefing",
        json={"query": "Dead Sea Scrolls"},
        headers={"Cookie": f"prophecy_session={session_val}"},
    )
    assert stale_resp.status_code == 401


def test_get_client_ip_uses_rightmost_untrusted_xff_and_unknown_when_no_client(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("TRUSTED_PROXIES", "127.0.0.1,10.0.0.5")

    trusted_req = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers=Headers({"X-Forwarded-For": "1.1.1.1, 203.0.113.9, 10.0.0.5"}),
    )
    assert get_client_ip(trusted_req) == "203.0.113.9"

    no_client_req = SimpleNamespace(
        client=None,
        headers=Headers({"X-Forwarded-For": "203.0.113.9"}),
    )
    assert get_client_ip(no_client_req) == "unknown"

    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.77"),
        headers=Headers({"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"}),
    )
    assert get_client_ip(untrusted_req) == "198.51.100.77"

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TRUSTED_PROXIES", "")
    prod_req = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers=Headers({"X-Forwarded-For": "203.0.113.9"}),
    )
    assert get_client_ip(prod_req) == "127.0.0.1"


def test_rate_limit_table_and_401_flood_hits_429_before_auth(
    client, monkeypatch: pytest.MonkeyPatch
):
    assert resolve_rate_limit("/api/v1/search/briefing") == ("search_briefing", 15, 60)
    assert resolve_rate_limit("/api/v1/evaluate") == ("evaluate", 5, 60)
    assert resolve_rate_limit("/api/v1/evaluate/stream") == ("evaluate", 5, 60)
    assert resolve_rate_limit("/api/v1/chat") == ("chat", 15, 60)

    monkeypatch.setenv("API_AUTH_TOKEN", "strict-secret")

    statuses = []
    hit_429 = None
    for _ in range(8):
        resp = client.post("/api/v1/evaluate", json={"claim": "test claim"})
        statuses.append(resp.status_code)
        if resp.status_code == 429:
            hit_429 = resp
            break

    assert statuses[:5] == [401, 401, 401, 401, 401]
    assert hit_429 is not None
    body = hit_429.json()
    assert body["detail"] and body["detail"] == body["error"]
    assert hit_429.headers.get("retry-after")


def test_input_bounds_reject_oversized_payloads(client):
    oversized_eval = client.post(
        "/api/v1/evaluate",
        json={"claim": "x" * 2005, "category": "History"},
    )
    assert oversized_eval.status_code == 422

    oversized_chat = client.post(
        "/api/v1/chat",
        json={"question": "q" * 4005, "topicOrClaim": "Test"},
    )
    assert oversized_chat.status_code == 422

    oversized_brief = client.post(
        "/api/v1/search/briefing",
        json={"query": "z" * 2005},
    )
    assert oversized_brief.status_code == 422


def test_prophecy_report_llm_output_enforces_strict_enums_nullable_scores_and_bounds():
    valid = _build_valid_report_payload()
    parsed = ProphecyReportLLMOutput.model_validate(valid)
    assert parsed.verdict.confidenceScore == 78
    assert parsed.pillars.esoteric.confidenceScore is None
    assert parsed.physicalManuscriptLocations == []

    # Optional entityType and nullable verdict score are valid
    valid_null = _build_valid_report_payload()
    valid_null["entityType"] = None
    valid_null["verdict"]["confidenceScore"] = None
    parsed_null = ProphecyReportLLMOutput.model_validate(valid_null)
    assert parsed_null.entityType is None
    assert parsed_null.verdict.confidenceScore is None

    bad_entity = _build_valid_report_payload()
    bad_entity["entityType"] = "Astral Fiction"
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_entity)

    bad_score = _build_valid_report_payload()
    bad_score["verdict"]["confidenceScore"] = 120
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_score)

    bad_lat = _build_valid_report_payload()
    bad_lat["physicalManuscriptLocations"] = [
        {
            "id": "loc-1",
            "manuscriptName": "4Q175",
            "institutionName": "Israel Museum",
            "city": "Jerusalem",
            "country": "Israel",
            "latitude": 95.5,
            "longitude": 35.2,
            "associatedPillar": "historical",
        }
    ]
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_lat)

    bad_tier = _build_valid_report_payload()
    bad_tier["pillars"]["academic"]["sources"][0]["tier"] = 5
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_tier)
