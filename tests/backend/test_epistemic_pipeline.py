import json
from typing import Any, Dict, List

import pytest

from fastapi_service import evaluate_api, llm_gateway
from fastapi_service.citation_registry import (
    get_report_context_summary,
    is_citation_url_owned,
)
from fastapi_service.grounding import (
    EVIDENCE_INSUFFICIENT,
    EVIDENCE_NOT_APPLICABLE,
    TIER_GROUNDED_SUMMARY,
    TIER_UNVERIFIED_LEAD,
    TIER_VERIFIED_DIRECT_QUOTE,
)
from fastapi_service.schemas import (
    InflatedContextChunk,
    PipelineOptimizationStats,
    ProphecyReportLLMOutput,
    RagVerdict,
)


def _sample_evaluate_llm_output() -> ProphecyReportLLMOutput:
    return ProphecyReportLLMOutput.model_validate(
        {
            "entityType": "Text / Manuscript",
            "quickKnowledgeSummary": "The Dead Sea Scrolls are Second Temple manuscripts from Qumran.",
            "verdict": {
                "epistemologicalStance": "Historically Supported",
                "confidenceScore": 90,
                "confidenceLabel": "High",
                "executiveSummary": "Radiocarbon and paleography date the Qumran scrolls to the Second Temple era.",
                "falsifiabilityStatus": "Historically Testable",
                "strictHierarchyAudit": "Full-text and peer-reviewed abstract sources govern.",
                "syncretismRootSummary": None,
            },
            "pillars": {
                "academic": {
                    "stanceSummary": "Peer-reviewed AMS radiocarbon abstracts confirm dating.",
                    "confidenceScore": 88,
                    "evidenceStatus": "Grounded Summary (Abstract/Snippet Only)",
                    "keyFindings": ["AMS radiocarbon dating aligns with paleographic chronology."],
                    "sources": [
                        {
                            "id": "src-acad-1",
                            "pillar": "academic",
                            "tier": 1,
                            "tierLabel": "Primary / Peer-reviewed",
                            "title": "AMS Radiocarbon Dating of Qumran Parchments",
                            "authorOrSource": "Bonani et al.",
                            "yearOrEra": "1992",
                            "work": "Radiocarbon",
                            "primaryExcerpt": "AMS radiocarbon dating of Qumran parchments agrees closely with paleographic age ranges.",
                            "surroundingContext": "Abstract summary.",
                            "stance": "Supports",
                            "onlineSourceUrl": "https://doi.org/10.1000/qumran-ams",
                            "sourcePlatform": "OpenAlex",
                        }
                    ],
                },
                "historical": {
                    "stanceSummary": "Full-text Wikipedia witness verifies Qumran cave provenance.",
                    "confidenceScore": 92,
                    "evidenceStatus": "Verified Direct Quote",
                    "keyFindings": ["Manuscripts were recovered across eleven Qumran caves."],
                    "sources": [
                        {
                            "id": "src-hist-1",
                            "pillar": "historical",
                            "tier": 1,
                            "tierLabel": "Primary / Peer-reviewed",
                            "title": "Dead Sea Scrolls",
                            "authorOrSource": "Wikipedia contributors",
                            "yearOrEra": "2026",
                            "work": "Wikipedia",
                            "primaryExcerpt": "The Dead Sea Scrolls are ancient Jewish religious manuscripts found in the Qumran Caves.",
                            "surroundingContext": "Qumran overview.",
                            "stance": "Supports",
                            "onlineSourceUrl": "https://en.wikipedia.org/wiki/Dead_Sea_Scrolls",
                            "sourcePlatform": "Wikipedia",
                        },
                        {
                            "id": "src-hist-bad",
                            "pillar": "historical",
                            "tier": 2,
                            "tierLabel": "Classical / Secondary",
                            "title": "Unretrieved Secret Diary",
                            "authorOrSource": "Fabricated Author",
                            "yearOrEra": "1901",
                            "work": "Imaginary Monograph",
                            "primaryExcerpt": "Completely invented quote from model memory.",
                            "surroundingContext": "Fabricated.",
                            "stance": "Supports",
                            "onlineSourceUrl": "https://fabricated.example/never-retrieved",
                            "sourcePlatform": "Memory",
                        },
                    ],
                },
                "scriptural": {
                    "stanceSummary": "Hallucinated scriptural source not in chunks.",
                    "confidenceScore": 70,
                    "evidenceStatus": "Grounded Summary (Abstract/Snippet Only)",
                    "keyFindings": ["Should be cleared because no grounded source survives."],
                    "sources": [
                        {
                            "id": "src-scr-fake",
                            "pillar": "scriptural",
                            "tier": 2,
                            "tierLabel": "Classical / Secondary",
                            "title": "Unretrieved Commentary",
                            "authorOrSource": "Unknown",
                            "yearOrEra": "500 CE",
                            "work": "Lost Scroll",
                            "primaryExcerpt": "Fabricated passage.",
                            "surroundingContext": "",
                            "stance": "Provides Context",
                            "onlineSourceUrl": "https://fabricated.example/lost",
                        }
                    ],
                },
                "esoteric": {
                    "stanceSummary": "Not applicable to radiocarbon dating.",
                    "confidenceScore": 50,
                    "evidenceStatus": "Not Applicable",
                    "keyFindings": ["Should be cleared."],
                    "sources": [],
                },
            },
            "physicalManuscriptLocations": [
                {
                    "id": "loc-fake",
                    "manuscriptName": "Secret Mars Tablet",
                    "shelfmark": "MARS-999",
                    "institutionName": "Imaginary Lunar Archive",
                    "city": "Nowhere",
                    "country": "None",
                    "associatedPillar": "historical",
                }
            ],
            "recommendedBooks": [
                {
                    "title": "Unretrieved Hallucinated Book",
                    "author": "Ghost Writer",
                    "era": "Modern Academic Scholar",
                    "centuryOrYear": "2020",
                    "keyWork": "Phantom Press",
                    "relevanceExplanation": "Not retrieved.",
                    "archiveOrSearchUrl": "https://fabricated.example/book",
                },
                {
                    "title": "AMS Radiocarbon Dating of Qumran Parchments",
                    "author": "Bonani et al.",
                    "era": "Modern Academic Scholar",
                    "centuryOrYear": "1992",
                    "keyWork": "Radiocarbon",
                    "relevanceExplanation": "Retrieved peer-reviewed AMS study.",
                    "archiveOrSearchUrl": "https://doi.org/10.1000/qumran-ams",
                },
            ],
            "timeline": [],
            "etymologyAndLinguisticRoots": [],
            "criticalCounterarguments": ["Debate over Qumran settlement identity."],
            "openScholarlyQuestions": ["Origin of Copper Scroll treasure list?"],
        }
    )


def _make_mock_rag_verdict() -> RagVerdict:
    acad_chunk = InflatedContextChunk(
        chunk_id="doc_0_para_0",
        source="OpenAlex",
        pillar="Academic Literature",
        title="AMS Radiocarbon Dating of Qumran Parchments",
        url="https://doi.org/10.1000/qumran-ams",
        is_full_text=False,
        contentGranularity="abstract",
        origin="openalex",
        sourceType="academic_paper",
        bm25_sparse_score=0.72,
        dense_vector_score=0.81,
        hybrid_rrf_score=0.77,
        cross_encoder_score=0.83,
        preceding_2_paragraphs=[],
        matched_paragraph="AMS radiocarbon dating of Qumran parchments agrees closely with paleographic age ranges between 200 BCE and 70 CE.",
        following_2_paragraphs=[],
        inflated_window_text="AMS radiocarbon dating of Qumran parchments agrees closely with paleographic age ranges between 200 BCE and 70 CE.",
    )
    hist_chunk = InflatedContextChunk(
        chunk_id="doc_1_para_1",
        source="Wikipedia",
        pillar="Historical Manuscripts",
        title="Dead Sea Scrolls",
        url="https://en.wikipedia.org/wiki/Dead_Sea_Scrolls",
        is_full_text=True,
        contentGranularity="full_text",
        origin="wikipedia",
        sourceType="encyclopedia",
        bm25_sparse_score=0.88,
        dense_vector_score=0.90,
        hybrid_rrf_score=0.89,
        cross_encoder_score=0.93,
        preceding_2_paragraphs=["Earlier discovery background paragraph."],
        matched_paragraph="The Dead Sea Scrolls are ancient Jewish religious manuscripts found in the Qumran Caves.",
        following_2_paragraphs=["Subsequent conservation paragraph."],
        inflated_window_text=(
            "Earlier discovery background paragraph.\n\n"
            "The Dead Sea Scrolls are ancient Jewish religious manuscripts found in the Qumran Caves.\n\n"
            "Subsequent conservation paragraph."
        ),
    )
    return RagVerdict(
        stance_verdict="Retrieved telemetry summary.",
        context_used=[acad_chunk.inflated_window_text, hist_chunk.inflated_window_text],
        inflated_chunks=[acad_chunk, hist_chunk],
        optimization_stats=PipelineOptimizationStats(
            total_paragraphs_fetched=10,
            hybrid_candidates_evaluated=6,
            noise_discard_percentage=66.7,
            discarded_chunk_count=4,
            surviving_precision_chunks=2,
            reranker_model="Hybrid Lexical Ranker (BM25 + TF-IDF Cosine)",
        ),
    )


def test_evaluate_three_tier_grounding_null_scores_quarantine_and_caching(
    client, monkeypatch: pytest.MonkeyPatch
):
    retrieval_calls = {"count": 0}
    llm_calls = {"count": 0}

    async def _fake_retrieval(claim: str, sub_queries, *, deadline_s: float = 12.0):
        retrieval_calls["count"] += 1
        return (
            _make_mock_rag_verdict(),
            [
                {"source": "OpenAlex", "status": "ok", "count": 1},
                {"source": "Wikipedia", "status": "ok", "count": 1},
            ],
        )

    async def _fake_generate_json(**kwargs: Any):
        llm_calls["count"] += 1
        return _sample_evaluate_llm_output()

    monkeypatch.setattr(evaluate_api, "run_cross_verify_retrieval_async", _fake_retrieval)
    monkeypatch.setattr(llm_gateway, "generate_json", _fake_generate_json)

    resp = client.post(
        "/api/v1/evaluate",
        json={"claim": "Dead Sea Scrolls radiocarbon dating", "category": "Archaeology"},
    )
    assert resp.status_code == 200
    assert retrieval_calls["count"] == 1
    assert llm_calls["count"] == 1

    report = resp.json()["report"]
    assert report["id"].startswith("eval-")
    assert len(report["id"]) > 12

    # 1. Academic pillar: abstract-only -> Tier 2 Grounded Summary (keeps real URL, quoteVerified=False, score capped <=75)
    acad = report["pillars"]["academic"]
    assert acad["evidenceStatus"] == TIER_GROUNDED_SUMMARY
    assert acad["confidenceScore"] is not None and acad["confidenceScore"] <= 75
    assert len(acad["sources"]) == 1
    assert acad["sources"][0]["groundingTier"] == TIER_GROUNDED_SUMMARY
    assert acad["sources"][0]["quoteVerified"] is False
    assert acad["sources"][0]["onlineSourceUrl"] == "https://doi.org/10.1000/qumran-ams"

    # 2. Historical pillar: full_text verbatim -> Tier 1 Verified Direct Quote; fabricated source quarantined
    hist = report["pillars"]["historical"]
    assert hist["evidenceStatus"] == TIER_VERIFIED_DIRECT_QUOTE
    assert len(hist["sources"]) == 1
    assert hist["sources"][0]["groundingTier"] == TIER_VERIFIED_DIRECT_QUOTE
    assert hist["sources"][0]["quoteVerified"] is True
    assert hist["sources"][0]["onlineSourceUrl"] == "https://en.wikipedia.org/wiki/Dead_Sea_Scrolls"
    assert hist["sources"][0]["precedingTwoParagraphs"] == ["Earlier discovery background paragraph."]

    assert len(hist["unverifiedLeads"]) == 1
    lead = hist["unverifiedLeads"][0]
    assert lead["groundingTier"] == TIER_UNVERIFIED_LEAD
    assert lead["onlineSourceUrl"] is None
    assert lead["urlOrArchiveRef"] is None
    assert lead["primaryExcerpt"] == ""
    assert lead["stance"] is None

    # 3. Scriptural pillar: 0 surviving grounded sources -> Insufficient Evidence, confidenceScore=None, keyFindings=[]
    scr = report["pillars"]["scriptural"]
    assert scr["evidenceStatus"] == EVIDENCE_INSUFFICIENT
    assert scr["confidenceScore"] is None
    assert scr["sources"] == []
    assert scr["keyFindings"] == []
    assert len(scr["unverifiedLeads"]) == 1

    # 4. Esoteric pillar: model said Not Applicable & 0 chunks -> Not Applicable, confidenceScore=None
    eso = report["pillars"]["esoteric"]
    assert eso["evidenceStatus"] == EVIDENCE_NOT_APPLICABLE
    assert eso["confidenceScore"] is None
    assert eso["keyFindings"] == []

    # 5. Unretrieved locations & books stripped; retrieved book kept
    assert report["physicalManuscriptLocations"] == []
    assert [b["title"] for b in report["recommendedBooks"]] == [
        "AMS Radiocarbon Dating of Qumran Parchments"
    ]

    # 6. Citation registry registers Tier 1 & Tier 2 URLs, never quarantined leads
    assert is_citation_url_owned(report["id"], "https://en.wikipedia.org/wiki/Dead_Sea_Scrolls") is True
    assert is_citation_url_owned(report["id"], "https://doi.org/10.1000/qumran-ams") is True
    assert is_citation_url_owned(report["id"], "https://fabricated.example/never-retrieved") is False
    assert get_report_context_summary(report["id"]) is not None

    # 7. Second identical call hits SQLite v3:evaluate cache
    cached_resp = client.post(
        "/api/v1/evaluate",
        json={"claim": "Dead Sea Scrolls radiocarbon dating", "category": "Archaeology"},
    )
    assert cached_resp.status_code == 200
    assert retrieval_calls["count"] == 1
    assert llm_calls["count"] == 1


def test_evaluate_stream_emits_coverage_stages_and_result_event(
    client, monkeypatch: pytest.MonkeyPatch
):
    async def _fake_retrieval(claim: str, sub_queries, *, deadline_s: float = 12.0):
        return (
            _make_mock_rag_verdict(),
            [{"source": "Wikipedia", "status": "ok", "count": 1}],
        )

    async def _fake_generate_json(**kwargs: Any):
        return _sample_evaluate_llm_output()

    monkeypatch.setattr(evaluate_api, "run_cross_verify_retrieval_async", _fake_retrieval)
    monkeypatch.setattr(llm_gateway, "generate_json", _fake_generate_json)

    with client.stream(
        "POST",
        "/api/v1/evaluate/stream",
        json={"claim": "Dead Sea Scrolls stream test", "category": "Archaeology"},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")
        raw_text = "".join(resp.iter_text())

    events = []
    for frame in raw_text.strip().split("\n\n"):
        ev_name = ""
        ev_data = ""
        for line in frame.splitlines():
            if line.startswith("event: "):
                ev_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                ev_data = line[len("data: ") :].strip()
        if ev_name and ev_data:
            events.append((ev_name, json.loads(ev_data)))

    stage_events = [d for name, d in events if name == "stage"]
    result_events = [d for name, d in events if name == "result"]
    assert len(stage_events) >= 2
    assert any(
        s.get("stage") == "coverage" and "Wikipedia: 1" in s.get("message", "")
        for s in stage_events
    )
    assert len(result_events) == 1
    assert result_events[0]["report"]["id"].startswith("eval-")
    assert result_events[0]["report"]["coverage"] == [
        {"source": "Wikipedia", "status": "ok", "count": 1}
    ]


def test_evaluate_returns_sanitized_503_when_no_api_key(client):
    resp = client.post(
        "/api/v1/evaluate",
        json={"claim": "Dead Sea Scrolls without key"},
    )
    assert resp.status_code == 503
    assert "AIza" not in resp.text
