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


def test_health_is_public_even_when_auth_configured(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "top-secret-token")
    monkeypatch.setenv("REQUIRE_AUTH", "true")

    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_protected_endpoints_enforce_api_auth_token(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "my-secret-token")

    # Missing token -> 401
    missing = client.get("/api/v1/locations?q=")
    assert missing.status_code == 401

    # Wrong token -> 401
    wrong = client.get(
        "/api/v1/locations?q=",
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert wrong.status_code == 401

    # Matching Bearer (case-insensitive scheme) -> 200
    ok_bearer = client.get(
        "/api/v1/locations?q=",
        headers={"Authorization": "bearer my-secret-token"},
    )
    assert ok_bearer.status_code == 200

    # Matching X-API-Key -> 200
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


def test_get_client_ip_respects_trusted_proxies(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1,10.0.0.5")

    trusted_req = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers=Headers({"X-Forwarded-For": "203.0.113.9, 10.0.0.5"}),
    )
    assert get_client_ip(trusted_req) == "203.0.113.9"

    # Untrusted peer spoofing X-Forwarded-For must be ignored
    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.77"),
        headers=Headers(
            {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"}
        ),
    )
    assert get_client_ip(untrusted_req) == "198.51.100.77"


def test_rate_limit_429_returns_both_detail_and_error(client):
    # /api/v1/locations has @limiter.limit("30/minute") and empty q returns [] without network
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
    monkeypatch.setattr(search_api, "get_retry_session", lambda: _FakeSession())

    web_resp = client.get("/api/v1/search/web?q=emerald+tablet")
    assert web_resp.status_code == 200
    assert captured["params"]["api_key"] == "decoded_secret"
    assert captured["params"]["location"] == "Austin, Texas"

    # Locations error must NOT leak raw exception string
    class _FailingSession:
        def get(self, url, params=None, **kwargs):
            err = requests.exceptions.HTTPError(
                "Connection failed for https://serpapi.com?api_key=SECRET_LEAK_TOKEN"
            )
            err.response = SimpleNamespace(status_code=503)
            raise err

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

    # Invalid Literal entityType
    bad_entity = _build_valid_report_payload()
    bad_entity["entityType"] = "Astral Fiction"
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_entity)

    # Invalid confidenceScore (> 100)
    bad_score = _build_valid_report_payload()
    bad_score["verdict"]["confidenceScore"] = 120
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_score)

    # Invalid latitude (> 90)
    bad_lat = _build_valid_report_payload()
    bad_lat["physicalManuscriptLocations"][0]["latitude"] = 95.5
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_lat)

    # Invalid longitude (< -180)
    bad_lon = _build_valid_report_payload()
    bad_lon["physicalManuscriptLocations"][0]["longitude"] = -185.0
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_lon)

    # Invalid source tier (> 4)
    bad_tier = _build_valid_report_payload()
    bad_tier["pillars"]["academic"]["sources"][0]["tier"] = 5
    with pytest.raises(ValidationError):
        ProphecyReportLLMOutput.model_validate(bad_tier)
