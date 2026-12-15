import json
from types import SimpleNamespace
from typing import Any, List

import pytest

from fastapi_service import chat_api, linguistic_api, verify_myth
from fastapi_service.citation_registry import register_report_citations
from fastapi_service.schemas import RagDocument


class _FakeModels:
    def __init__(self, handler):
        self._handler = handler

    def generate_content(self, **kwargs: Any):
        return self._handler(**kwargs)


class _FakeClient:
    def __init__(self, handler):
        self.models = _FakeModels(handler)


def test_verify_myth_rejects_invalid_provenance_and_preferences(client):
    bad_prov = client.post(
        "/api/v1/verify-myth",
        json={
            "myth_prompt": "Did ancient mariners map Antarctica?",
            "provenance_type": "rumor_mill",
            "matching_preferences": {},
        },
    )
    assert bad_prov.status_code == 422

    bad_weight = client.post(
        "/api/v1/verify-myth",
        json={
            "myth_prompt": "Did ancient mariners map Antarctica?",
            "provenance_type": "scholarly",
            "matching_preferences": {"occult_history": 1.5},
        },
    )
    assert bad_weight.status_code == 422


def test_verify_myth_relative_endpoint_equal_weight_fallback_and_unverified_quote(
    client, monkeypatch: pytest.MonkeyPatch
):
    verbatim_sentence = (
        "Radiocarbon stratigraphy from Ugarit tablets confirms Canaanite storm deity rituals."
    )
    doc = RagDocument(
        source="OpenAlex",
        content=verbatim_sentence,
        paragraphs=[verbatim_sentence],
        metadata={
            "title": "Ugaritic Epigraphy and Storm Cults",
            "url": "https://example.org/ugarit-epigraphy",
        },
    )
    second_doc = RagDocument(
        source="Crossref",
        content="Phoenician maritime inscriptions preserve votive terminology across Cyprus.",
        paragraphs=[
            "Phoenician maritime inscriptions preserve votive terminology across Cyprus."
        ],
        metadata={
            "title": "Phoenician Inscriptions Across Cyprus",
            "url": "https://example.org/phoenician-cyprus",
        },
    )

    monkeypatch.setattr(verify_myth, "live_search", lambda **_: {"results": []})
    monkeypatch.setattr(
        verify_myth, "search_semantic_scholar", lambda q, p: [doc]
    )
    monkeypatch.setattr(verify_myth, "search_openalex", lambda q, p: [second_doc])
    monkeypatch.setattr(verify_myth, "search_google_books", lambda q, p: [])
    monkeypatch.setattr(verify_myth, "search_crossref", lambda q, p: [])
    monkeypatch.setattr(verify_myth, "search_internet_archive", lambda q, p: [])

    def _fake_nli(**kwargs: Any):
        payload = {
            "classifications": [
                {
                    "item_index": 0,
                    "stance": "SUPPORTS",
                    "stance_confidence": 0.9,
                    "evidence_quote": "Radiocarbon stratigraphy from Ugarit tablets confirms",
                },
                {
                    "item_index": 1,
                    "stance": "SUPPORTS",
                    "stance_confidence": 0.95,
                    "evidence_quote": "This fabricated quote never appears in the source text",
                },
            ]
        }
        return SimpleNamespace(text=json.dumps(payload))

    monkeypatch.setattr(verify_myth, "get_genai_client", lambda: _FakeClient(_fake_nli))

    resp = client.post(
        "/api/v1/verify-myth",
        json={
            "myth_prompt": "Ugarit storm deity ritual inscriptions",
            "provenance_type": "scholarly",
            "matching_preferences": {
                "occult_history": 0.0,
                "scriptural_concept": 0.0,
                "ancient_archaeology": 0.0,
                "scientific_myth": 0.0,
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["endpoint"] == "/api/v1/verify-myth"
    assert not body["endpoint"].startswith("http://localhost:8000")

    # Zero slider weights must fall back to equal weighting (non-zero composite score when domains > 0)
    assert body["evaluation"]["preference_match_score"] == 100
    assert body["evaluation"]["domain_scores"]["occult_history"] == 100

    top_sources = body["evidence"]["occult_history"]["top_sources"]
    by_title = {s["title"]: s for s in top_sources}

    verified = by_title["Ugaritic Epigraphy and Storm Cults"]
    assert verified["stance"] == "SUPPORTS"
    assert verified["quote_verified"] is True

    hallucinated = by_title["Phoenician Inscriptions Across Cyprus"]
    assert hallucinated["stance"] == "UNVERIFIED"
    assert hallucinated["quote_verified"] is False
    assert hallucinated["evidence_quote"] == ""
    assert hallucinated["stance_confidence"] is None
    assert hallucinated["relevance"] is None


def test_chat_normalizes_turns_and_strips_unowned_citation_urls(
    client, monkeypatch: pytest.MonkeyPatch
):
    captured: dict[str, Any] = {}

    def _fake_chat(**kwargs: Any):
        captured["contents"] = kwargs.get("contents")
        captured["config"] = kwargs.get("config")
        return SimpleNamespace(
            text=json.dumps(
                {
                    "answer": "Grounded answer referencing owned archive sources.",
                    "cited_sources": [
                        {"citation_index": 0, "interpretation_note": "Curated Qur'an ref"},
                        {"citation_index": 1, "interpretation_note": "Injected URL attempt"},
                        {"citation_index": 2, "interpretation_note": "Registered eval ref"},
                    ],
                }
            )
        )

    monkeypatch.setattr(chat_api, "get_genai_client", lambda: _FakeClient(_fake_chat))

    register_report_citations("baal-jinn-prophet-sulaiman", ["https://archive.org/details/verified-eval"])

    # 12 history turns such that turns[-10:] starts with 'model' and has consecutive same-role turns
    history = [
        {"role": "user", "content": "Old turn 1"},
        {"role": "assistant", "content": "Old turn 2"},
        {"role": "assistant", "content": "Leading model turn after slice"},
        {"role": "assistant", "content": "Second consecutive model turn"},
        {"role": "user", "content": "User turn A1"},
        {"role": "user", "content": "User turn A2"},
        {"role": "assistant", "content": "Model turn B1"},
        {"role": "user", "content": "User turn C1"},
        {"role": "assistant", "content": "Model turn D1"},
        {"role": "user", "content": "User turn E1"},
        {"role": "assistant", "content": "Model turn F1"},
    ]

    resp = client.post(
        "/api/v1/chat",
        json={
            "reportId": "baal-jinn-prophet-sulaiman",
            "topicOrClaim": "Baal Jinn & Prophet Sulaiman",
            "category": "Scriptural Concept",
            "question": "Which manuscripts document this tradition?",
            "history": history,
            "verifiedCitations": [
                {
                    "id": "curated-1",
                    "title": "Surah Saba 34:12-14",
                    "url": "https://quran.com/34/12-14",
                    "sourcePlatform": "Quran.com",
                },
                {
                    "id": "spoof-1",
                    "title": "Spoofed Citation",
                    "url": "https://attacker.example.com/malicious",
                    "sourcePlatform": "Untrusted Blog",
                },
                {
                    "id": "reg-1",
                    "title": "Registered Corpus",
                    "url": "https://archive.org/details/verified-eval",
                    "sourcePlatform": "Internet Archive",
                },
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()

    # Check normalized Gemini Content turns: must start with user and strictly alternate roles
    sent_contents: List[Any] = captured["contents"]
    assert len(sent_contents) <= 10
    assert sent_contents[0].role == "user"
    for prev_turn, next_turn in zip(sent_contents, sent_contents[1:]):
        assert prev_turn.role != next_turn.role
    assert "User turn A1\n\nUser turn A2" in sent_contents[0].parts[0].text

    # Unowned URL must be stripped from system prompt and response.sources
    sys_inst = captured["config"].system_instruction
    assert "https://attacker.example.com/malicious" not in sys_inst
    assert "https://quran.com/34/12-14" in sys_inst

    returned_urls = [s["url"] for s in body["sources"]]
    assert "https://quran.com/34/12-14" in returned_urls
    assert "https://archive.org/details/verified-eval" in returned_urls
    assert "https://attacker.example.com/malicious" not in returned_urls


def test_linguistic_roots_grounds_via_adapters_and_raises_503_without_gemini(
    client, monkeypatch: pytest.MonkeyPatch
):
    oa_doc = RagDocument(
        source="OpenAlex",
        content="The Semitic root b-'-l denotes lordship, mastery, or atmospheric fertility in Ugaritic.",
        paragraphs=[
            "The Semitic root b-'-l denotes lordship, mastery, or atmospheric fertility in Ugaritic."
        ],
        metadata={
            "title": "Semitic Lexical Semantics of Ba'al",
            "url": "https://openalex.org/W123456",
        },
    )
    cr_doc = RagDocument(
        source="Crossref",
        content="Diachronic shifts transformed title-deities into polemical daemons in Second Temple corpora.",
        paragraphs=[
            "Diachronic shifts transformed title-deities into polemical daemons in Second Temple corpora."
        ],
        metadata={
            "title": "Diachronic Polemic in Levantine Epigraphy",
            "url": "https://doi.org/10.1000/test-baal",
        },
    )

    monkeypatch.setattr(linguistic_api, "search_openalex", lambda q, p: [oa_doc])
    monkeypatch.setattr(linguistic_api, "search_crossref", lambda q, p: [cr_doc])
    monkeypatch.setattr(linguistic_api, "search_google_books", lambda q, p: [])
    monkeypatch.setattr(linguistic_api, "search_internet_archive", lambda q, p: [])

    # 1. Missing Gemini client -> strict 503 with zero hardcoded "82% Semantic Drift" fallback
    monkeypatch.setattr(linguistic_api, "get_genai_client", lambda: None)
    unavail = client.post(
        "/api/v1/linguistic-roots",
        json={"query": "Baal storm deity", "category": "Scriptural Concept"},
    )
    assert unavail.status_code == 503
    assert "82% Semantic Drift" not in unavail.text

    # 2. Grounded Gemini client -> returns grounded roots + evidenceSources and caches result
    llm_calls = {"count": 0}

    def _fake_roots(**kwargs: Any):
        llm_calls["count"] += 1
        return SimpleNamespace(
            text=json.dumps(
                {
                    "roots": [
                        {
                            "term": "Ba'al (b-'-l)",
                            "stratum": "Ancient",
                            "period": "1400-1200 BCE",
                            "rootEtymology": "Northwest Semitic",
                            "originalMeaning": "Lord, owner, or storm deity title",
                            "modernDriftMeaning": "Demonized entity name in later grimoires",
                            "driftDelta": "Polemical Demonization",
                            "scholarQuery": "Semitic root Baal Ugaritic",
                        }
                    ]
                }
            )
        )

    monkeypatch.setattr(linguistic_api, "get_genai_client", lambda: _FakeClient(_fake_roots))
    ok_resp = client.post(
        "/api/v1/linguistic-roots",
        json={"query": "Baal storm deity", "category": "Scriptural Concept"},
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["source"] == "gemini-grounded"
    assert len(body["evidenceSources"]) == 2
    assert body["evidenceSources"][0]["url"] == "https://openalex.org/W123456"
    assert body["roots"][0]["driftDelta"] == "Polemical Demonization"
    assert llm_calls["count"] == 1

    # Second identical request hits TTL cache without re-invoking Gemini
    cached_resp = client.post(
        "/api/v1/linguistic-roots",
        json={"query": "Baal storm deity", "category": "Scriptural Concept"},
    )
    assert cached_resp.status_code == 200
    assert llm_calls["count"] == 1
