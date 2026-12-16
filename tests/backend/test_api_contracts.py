from types import SimpleNamespace
from typing import Any, Dict

import pytest
import requests
from fastapi.datastructures import Headers
from pydantic import ValidationError

from fastapi_service import search_api
from fastapi_service.rate_limit import get_client_ip
from fastapi_service.schemas import ProphecyReportLLMOutput


def _build_valid_report_payload() -> Dict[str, Any]:
    source_template = {
        "id": "src-1",
        "pillar": "academic",
        "tier": 1,
        "tierLabel": "Tier 1: Peer-Reviewed",
        "title": "Epigraphic Survey of Ugarit",
        "authorOrSource": "Dr. M. Smith",
        "yearOrEra": "2018",
        "work": "Journal of Near Eastern Studies",
        "primaryExcerpt": "Tablet fragments confirm storm-god liturgy.",
        "surroundingContext": "Comparative Bronze Age context.",
        "extendedContextWindow": "Full comparative survey.",
        "stance": "Supports",
    }

    def _pillar(name: str) -> Dict[str, Any]:
        src = dict(source_template, id=f"src-{name}", pillar=name)
        return {
            "stanceSummary": f"{name} synthesis summary",
            "confidenceScore": 80,
            "evidenceStatus": "Verified",
            "keyFindings": ["Finding 1"],
            "sources": [src],
        }

    return {
        "entityType": "Mystical Concept",
        "quickKnowledgeSummary": "Concise scholarly overview.",
        "verdict": {
            "epistemologicalStance": "Syncretic Origin",
            "confidenceScore": 78,
            "confidenceLabel": "High",
            "executiveSummary": "Executive summary.",
            "falsifiabilityStatus": "Historically Testable",
            "strictHierarchyAudit": "Tier 1 evidence takes precedence.",
            "syncretismRootSummary": "Cross-cultural transmission noted.",
        },
        "pillars": {
            "academic": _pillar("academic"),
            "historical": _pillar("historical"),
            "scriptural": _pillar("scriptural"),
            "esoteric": _pillar("esoteric"),
        },
        "physicalManuscriptLocations": [
            {
                "id": "loc-1",
                "manuscriptName": "RS 24.244",
                "shelfmark": "AO 16636",
                "institutionName": "Louvre Museum",
                "city": "Paris",
                "country": "France",
                "latitude": 48.8606,
                "longitude": 2.3376,
                "accessStatus": "Public Collection",
                "googleMapsUrl": "https://www.google.com/maps/search/?api=1&query=Louvre+Museum",
                "historicalSignificance": "Ugaritic cuneiform witness.",
                "associatedPillar": "historical",
            }
        ],
        "recommendedBooks": [
            {
                "title": "The Early History of God",
                "author": "Mark S. Smith",
                "era": "Modern Academic Scholar",
                "centuryOrYear": "2002",
                "keyWork": "Eerdmans Monograph",
                "relevanceExplanation": "Synthesizes Ugaritic epigraphy.",
            }
        ],
        "timeline": [
            {
                "yearOrEra": "1300 BCE",
                "eraOrder": 1,
                "title": "Ugarit Archive",
                "civilizationOrTradition": "Ugaritic",
                "description": "Clay tablets inscribed.",
                "keyArtifactOrManuscript": "KTU 1.3",
                "evolutionVector": "Liturgical canonization",
            }
        ],
        "etymologyAndLinguisticRoots": [
            {
                "rootTerm": "b-'-l",
                "language": "Northwest Semitic",
                "literalMeaning": "Lord or Master",
                "historicalDrift": "Later polemicized",
            }
        ],
        "criticalCounterarguments": ["Regional variance exists."],
        "openScholarlyQuestions": ["Extent of Bronze Age transmission?"],
    }


def test_health_is_public_and_fails_closed_503_when_misconfigured(
    client, monkeypatch: pytest.MonkeyPatch
):
    # Healthy when auth configured
    monkeypatch.setenv("API_AUTH_TOKEN", "top-secret-token")
    monkeypatch.setenv("REQUIRE_AUTH", "true")

    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    # Security headers must be present on responses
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


def test_protected_endpoints_enforce_api_auth_token(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "my-secret-token")

    missing = client.get("/api/v1/locations?q=")
    assert missing.status_code == 401

    wrong = client.get(
        "/api/v1/locations?q=",
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert wrong.status_code == 401

    ok_bearer = client.get(
        "/api/v1/locations?q=",
        headers={"Authorization": "bearer my-secret-token"},
    )
    assert ok_bearer.status_code == 200

    ok_key = client.get(
        "/api/v1/locations?q=",
        headers={"X-API-Key": "my-secret-token"},
    )
    assert ok_key.status_code == 200


def test_require_auth_without_token_fails_closed_503(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "")
    monkeypatch.setenv("REQUIRE_AUTH", "true")

    resp = client.get("/api/v1/locations?q=")
    assert resp.status_code == 503
    assert "API_AUTH_TOKEN" in resp.json()["detail"]


def test_httponly_cookie_auth_login_session_and_logout_flow(
    client, monkeypatch: pytest.MonkeyPatch
):
    # Login fails closed 503 when token is not configured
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
    authed_loc = client.get("/api/v1/locations?q=")
    assert authed_loc.status_code == 200

    authed_sess = client.get("/api/v1/auth/session")
    assert authed_sess.status_code == 200
    assert authed_sess.json()["authenticated"] is True

    # Logout revokes SQLite session and clears cookie
    logout_resp = client.post("/api/v1/auth/logout")
    assert logout_resp.status_code == 200
    assert logout_resp.json()["authenticated"] is False

    # Reusing the previously minted cookie after logout must fail with 401
    stale_resp = client.get(
        "/api/v1/locations?q=",
        headers={"Cookie": f"prophecy_session={session_val}"},
    )
    assert stale_resp.status_code == 401


def test_get_client_ip_uses_rightmost_untrusted_xff_and_unknown_when_no_client(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("TRUSTED_PROXIES", "127.0.0.1,10.0.0.5")

    # Rightmost untrusted XFF hop after stripping trusted 10.0.0.5
    trusted_req = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers=Headers({"X-Forwarded-For": "1.1.1.1, 203.0.113.9, 10.0.0.5"}),
    )
    assert get_client_ip(trusted_req) == "203.0.113.9"

    # client=None must return "unknown" (never default to 127.0.0.1)
    no_client_req = SimpleNamespace(
        client=None,
        headers=Headers({"X-Forwarded-For": "203.0.113.9"}),
    )
    assert get_client_ip(no_client_req) == "unknown"

    # Untrusted peer spoofing X-Forwarded-For / X-Real-IP must be ignored
    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.77"),
        headers=Headers(
            {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"}
        ),
    )
    assert get_client_ip(untrusted_req) == "198.51.100.77"

    # Production with empty TRUSTED_PROXIES ignores XFF even from 127.0.0.1
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TRUSTED_PROXIES", "")
    prod_req = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers=Headers({"X-Forwarded-For": "203.0.113.9"}),
    )
    assert get_client_ip(prod_req) == "127.0.0.1"


def test_rate_limit_runs_before_auth_so_401_flood_hits_429(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "strict-secret")

    statuses = []
    hit_429 = None
    for _ in range(35):
        resp = client.get("/api/v1/locations?q=")
        statuses.append(resp.status_code)
        if resp.status_code == 429:
            hit_429 = resp
            break

    assert 401 in statuses
    assert hit_429 is not None, "Expected 401 flood to be rate limited at 429 before auth"
    body = hit_429.json()
    assert "detail" in body and body["detail"]
    assert "error" in body and body["error"]
    assert body["detail"] == body["error"]
    assert hit_429.headers.get("retry-after")


def test_rate_limit_429_returns_both_detail_and_error(client):
    hit_429 = None
    for _ in range(35):
        resp = client.get("/api/v1/locations?q=")
        if resp.status_code == 429:
            hit_429 = resp
            break

    assert hit_429 is not None, "Expected 429 rate limit response after exceeding 30/minute"
    body = hit_429.json()
    assert "detail" in body and body["detail"]
    assert "error" in body and body["error"]
    assert body["detail"] == body["error"]


def test_input_bounds_reject_oversized_payloads_and_bad_limit(client):
    bad_limit = client.get("/api/v1/locations?q=London&limit=999")
    assert bad_limit.status_code == 422

    oversized_eval = client.post(
        "/api/v1/evaluate",
        json={"claim": "x" * 2005, "category": "Occult History"},
    )
    assert oversized_eval.status_code == 422

    oversized_chat = client.post(
        "/api/v1/chat",
        json={"question": "q" * 4005, "topicOrClaim": "Test"},
    )
    assert oversized_chat.status_code == 422


def test_serpapi_url_key_decodes_params_and_locations_502_is_sanitized(
    client, monkeypatch: pytest.MonkeyPatch
):
    captured: Dict[str, Any] = {}

    class _OkResp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "organic_results": [
                    {
                        "title": "Sample Result",
                        "snippet": "Test snippet",
                        "link": "https://example.org/item",
                        "displayed_link": "example.org",
                    }
                ]
            }

    class _FakeSession:
        def get(self, url, params=None, **kwargs):
            captured["url"] = url
            captured["params"] = params
            return _OkResp()

    monkeypatch.setenv(
        "SERPAPI_API_KEY",
        "https://serpapi.com/search.json?api_key=decoded_secret&hl=en&location=Austin%2C%20Texas",
    )
    if hasattr(search_api, "safe_get"):
        monkeypatch.setattr(
            search_api,
            "safe_get",
            lambda url, params=None, **kwargs: _FakeSession().get(url, params=params, **kwargs),
        )
    if hasattr(search_api, "get_retry_session"):
        monkeypatch.setattr(search_api, "get_retry_session", lambda: _FakeSession())

    web_resp = client.get("/api/v1/search/web?q=emerald+tablet")
    assert web_resp.status_code == 200
    assert captured["params"]["api_key"] == "decoded_secret"
    assert captured["params"]["location"] == "Austin, Texas"

    class _FailingSession:
        def get(self, url, params=None, **kwargs):
            err = requests.exceptions.HTTPError(
                "Connection failed for https://serpapi.com?api_key=SECRET_LEAK_TOKEN"
            )
            err.response = SimpleNamespace(status_code=503)
            raise err

    if hasattr(search_api, "safe_get"):
        monkeypatch.setattr(
            search_api,
            "safe_get",
            lambda url, params=None, **kwargs: _FailingSession().get(url, params=params, **kwargs),
        )
    if hasattr(search_api, "get_retry_session"):
        monkeypatch.setattr(search_api, "get_retry_session", lambda: _FailingSession())

    loc_resp = client.get("/api/v1/locations?q=London")
    assert loc_resp.status_code == 502
    detail = loc_resp.json()["detail"]
    assert "SECRET_LEAK_TOKEN" not in detail
    assert "503" in detail


def test_prophecy_report_llm_output_enforces_strict_enums_and_bounds():
    schema = ProphecyReportLLMOutput.model_json_schema()
    assert "properties" in schema

    valid = _build_valid_report_payload()
    parsed = ProphecyReportLLMOutput.model_validate(valid)
    assert parsed.verdict.confidenceScore == 78

    bad_entity = _build_valid_report_payload()
    bad_entity["entityType"] = "Astral Fiction"
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_entity)

    bad_score = _build_valid_report_payload()
    bad_score["verdict"]["confidenceScore"] = 120
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_score)

    bad_lat = _build_valid_report_payload()
    bad_lat["physicalManuscriptLocations"][0]["latitude"] = 95.5
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_lat)

    bad_lon = _build_valid_report_payload()
    bad_lon["physicalManuscriptLocations"][0]["longitude"] = -185.0
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_lon)

    bad_tier = _build_valid_report_payload()
    bad_tier["pillars"]["academic"]["sources"][0]["tier"] = 5
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_tier)
