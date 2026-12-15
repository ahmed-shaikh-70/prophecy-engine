import json
import sys
import types as pytypes
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from fastapi_service import evaluate_api, rag, router
from fastapi_service.schemas import (
    InflatedContextChunk,
    IntentRouterResponse,
    PipelineOptimizationStats,
    RagDocument,
    RagVerdict,
    SubQueries,
)
from fastapi_service.search_adapters import build_ordered_paragraphs


class _FakeModels:
    def __init__(self, handler):
        self._handler = handler

    def generate_content(self, **kwargs: Any):
        return self._handler(**kwargs)


class _FakeClient:
    def __init__(self, handler):
        self.models = _FakeModels(handler)


def _sample_report_llm_json(
    matched_url: str = "https://hallucinated.example/wrong-url",
    unmatched_url: str = "https://fabricated.example/never-retrieved",
) -> str:
    def _pillar(p_key: str, sources: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "stanceSummary": f"{p_key} evaluation",
            "confidenceScore": 75,
            "evidenceStatus": "Evaluated",
            "keyFindings": [f"Finding for {p_key}"],
            "sources": sources,
        }

    matched_source = {
        "id": "src-matched",
        "pillar": "academic",
        "tier": 1,
        "tierLabel": "Tier 1: Peer-Reviewed",
        "title": "Voynich Manuscript Carbon Dating Study",
        "authorOrSource": "Hodgins et al.",
        "yearOrEra": "2011",
        "work": "University of Arizona Radiocarbon Lab",
        "primaryExcerpt": "Vellum dated to 1404-1438 CE.",
        "surroundingContext": "AMS radiocarbon testing on four folios.",
        "extendedContextWindow": "Full radiocarbon methodology.",
        "stance": "Supports",
        "onlineSourceUrl": matched_url,
        "urlOrArchiveRef": matched_url,
        "sourcePlatform": "OpenAlex",
    }
    unmatched_source = {
        "id": "src-unmatched",
        "pillar": "historical",
        "tier": 2,
        "tierLabel": "Tier 2: Classical Commentary",
        "title": "Unretrieved Memory Citation",
        "authorOrSource": "A. Historian",
        "yearOrEra": "1612",
        "work": "Archival Notes",
        "primaryExcerpt": "Referenced from model memory.",
        "surroundingContext": "Background commentary.",
        "extendedContextWindow": "Extended commentary.",
        "stance": "Provides Context",
        "onlineSourceUrl": unmatched_url,
        "urlOrArchiveRef": unmatched_url,
        "sourcePlatform": "Memory",
    }

    payload = {
        "entityType": "Manuscript / Artifact",
        "quickKnowledgeSummary": "Early 15th-century vellum codex.",
        "verdict": {
            "epistemologicalStance": "Archaeological Ambiguity",
            "confidenceScore": 82,
            "confidenceLabel": "High",
            "executiveSummary": "Physical parchment dates to early 15th century; script remains undeciphered.",
            "falsifiabilityStatus": "Historically Testable",
            "strictHierarchyAudit": "AMS radiocarbon dating overrides speculative attributions.",
            "syncretismRootSummary": "Northern Italian botanical iconography.",
        },
        "pillars": {
            "academic": _pillar("academic", [matched_source]),
            "historical": _pillar("historical", [unmatched_source]),
            "scriptural": _pillar("scriptural", []),
            "esoteric": _pillar("esoteric", []),
        },
        "physicalManuscriptLocations": [
            {
                "id": "loc-beinecke",
                "manuscriptName": "MS 408",
                "shelfmark": "Beinecke MS 408",
                "institutionName": "Beinecke Rare Book Library",
                "city": "New Haven",
                "country": "USA",
                "latitude": 41.3116,
                "longitude": -72.9273,
                "accessStatus": "Special Collections",
                "digitalScanUrl": "https://fabricated-scan.example/ms408",
                "googleMapsUrl": "https://wrong.example/map",
                "historicalSignificance": "Sole extant vellum codex.",
                "associatedPillar": "historical",
            }
        ],
        "recommendedBooks": [
            {
                "title": "The Voynich Manuscript",
                "author": "Raymond Clemens",
                "era": "Modern Academic Scholar",
                "centuryOrYear": "2016",
                "keyWork": "Yale University Press Facsimile",
                "relevanceExplanation": "Comprehensive codicological survey.",
                "archiveOrSearchUrl": "https://fabricated-book.example/yale",
            }
        ],
        "timeline": [
            {
                "yearOrEra": "1404-1438 CE",
                "eraOrder": 1,
                "title": "Vellum Preparation",
                "civilizationOrTradition": "Northern Italy",
                "description": "Calfskin parchment prepared.",
                "keyArtifactOrManuscript": "Beinecke MS 408",
                "evolutionVector": "Codex compilation",
            }
        ],
        "etymologyAndLinguisticRoots": [
            {
                "rootTerm": "Voynichese",
                "language": "Undeciphered Glyph System",
                "literalMeaning": "Unknown",
                "historicalDrift": "Modern cryptographic nomenclature",
            }
        ],
        "criticalCounterarguments": ["Hoax hypothesis remains debated."],
        "openScholarlyQuestions": ["Statistical Zipf distribution source?"],
    }
    return json.dumps(payload)


def test_router_fallback_has_zero_hardcoded_jinn_baal_terms(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(router, "get_genai_client", lambda: None)

    result = router.route_intent(
        "Did the Voynich Manuscript originate in 15th-century Northern Italy?"
    )
    assert result.execution_path == "PROPHECY_EVALUATION"
    assert result.sub_queries is not None
    assert result.domain_vocabulary_mapping is not None

    serialized = json.dumps(result.model_dump()).lower()
    for forbidden in ("jinn", "baal", "enuma elish", "bm 38283", "utukku", "ras shamra"):
        assert forbidden not in serialized


def test_evaluate_runs_rag_on_general_search_grounding_and_ttl_cache(
    client, monkeypatch: pytest.MonkeyPatch
):
    rag_calls = {"count": 0, "synthesize_verdict": None}
    llm_calls = {"count": 0}

    monkeypatch.setattr(
        evaluate_api,
        "route_intent",
        lambda claim: IntentRouterResponse(
            execution_path="GENERAL_SEARCH",
            general_query=claim,
            sub_queries=None,
        ),
    )

    real_rag_url = "https://openalex.org/W99887766"

    def _fake_pipeline(claim: str, sub_queries: SubQueries, synthesize_verdict: bool = True):
        rag_calls["count"] += 1
        rag_calls["synthesize_verdict"] = synthesize_verdict
        chunk = InflatedContextChunk(
            chunk_id="doc_0_para_1",
            source="OpenAlex",
            pillar="Academic Literature",
            title="Voynich Manuscript Carbon Dating Study",
            url=real_rag_url,
            bm25_sparse_score=0.77,
            dense_vector_score=0.84,
            hybrid_rrf_score=0.81,
            cross_encoder_score=0.91,
            preceding_2_paragraphs=["Earlier folio analysis paragraph."],
            matched_paragraph="Vellum dated to 1404-1438 CE.",
            following_2_paragraphs=["Subsequent ink composition paragraph."],
            inflated_window_text="Earlier folio analysis paragraph.\n\nVellum dated to 1404-1438 CE.",
        )
        return RagVerdict(
            stance_verdict="Retrieved telemetry summary.",
            context_used=[chunk.inflated_window_text],
            inflated_chunks=[chunk],
            optimization_stats=PipelineOptimizationStats(
                total_paragraphs_fetched=10,
                hybrid_candidates_evaluated=8,
                noise_discard_percentage=87.5,
                discarded_chunk_count=7,
                surviving_precision_chunks=1,
                reranker_model="Token-Overlap Heuristic",
            ),
        )

    monkeypatch.setattr(evaluate_api, "run_evaluation_pipeline", _fake_pipeline)

    def _fake_eval_llm(**kwargs: Any):
        llm_calls["count"] += 1
        return SimpleNamespace(text=_sample_report_llm_json())

    monkeypatch.setattr(
        evaluate_api, "get_genai_client", lambda: _FakeClient(_fake_eval_llm)
    )

    resp = client.post(
        "/api/v1/evaluate",
        json={
            "claim": "Voynich Manuscript 15th-century radiocarbon dating",
            "category": "Ancient Archaeology",
            "run_rag": True,
        },
    )
    assert resp.status_code == 200
    assert rag_calls["count"] == 1
    assert rag_calls["synthesize_verdict"] is False
    assert llm_calls["count"] == 1

    report = resp.json()["report"]
    assert report["domainExpansion"] is not None

    # Matched citation gets real RAG URL + telemetry + Verified Retrieved status
    acad_src = report["pillars"]["academic"]["sources"][0]
    assert acad_src["verificationStatus"] == "Verified Retrieved"
    assert acad_src["onlineSourceUrl"] == real_rag_url
    assert acad_src["urlOrArchiveRef"] == real_rag_url
    assert acad_src["bm25Score"] == 0.77
    assert acad_src["denseVectorScore"] == 0.84
    assert acad_src["crossEncoderScore"] == 0.91
    assert acad_src["precedingTwoParagraphs"] == ["Earlier folio analysis paragraph."]

    # Unmatched citation gets Unverified (Model Memory) and URLs stripped to None
    hist_src = report["pillars"]["historical"]["sources"][0]
    assert hist_src["verificationStatus"] == "Unverified (Model Memory)"
    assert hist_src["onlineSourceUrl"] is None
    assert hist_src["urlOrArchiveRef"] is None

    # Locations & Books URLs are sanitized/deterministic
    loc = report["physicalManuscriptLocations"][0]
    assert loc["googleMapsUrl"].startswith("https://www.google.com/maps/search/?api=1&query=")
    assert loc["digitalScanUrl"] is None
    book = report["recommendedBooks"][0]
    assert book["archiveOrSearchUrl"].startswith("https://scholar.google.com/scholar?q=")

    # Second identical request hits evaluation TTL cache without re-running RAG or Gemini
    cached_resp = client.post(
        "/api/v1/evaluate",
        json={
            "claim": "Voynich Manuscript 15th-century radiocarbon dating",
            "category": "Ancient Archaeology",
            "run_rag": True,
        },
    )
    assert cached_resp.status_code == 200
    assert rag_calls["count"] == 1
    assert llm_calls["count"] == 1


def test_evaluate_stream_emits_sse_stage_and_result_events(
    client, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        evaluate_api,
        "route_intent",
        lambda claim: IntentRouterResponse(
            execution_path="PROPHECY_EVALUATION",
            sub_queries=router.build_default_sub_queries(claim),
            domain_vocabulary_mapping=router.build_default_expansion(claim),
        ),
    )
    monkeypatch.setattr(
        evaluate_api,
        "run_evaluation_pipeline",
        lambda claim, sq, synthesize_verdict=False: RagVerdict(
            stance_verdict="Telemetry",
            context_used=[],
            inflated_chunks=[],
            optimization_stats=PipelineOptimizationStats(
                total_paragraphs_fetched=0,
                hybrid_candidates_evaluated=0,
                noise_discard_percentage=0.0,
                discarded_chunk_count=0,
                surviving_precision_chunks=0,
                reranker_model="None (0 candidates)",
            ),
        ),
    )
    monkeypatch.setattr(
        evaluate_api,
        "get_genai_client",
        lambda: _FakeClient(lambda **_: SimpleNamespace(text=_sample_report_llm_json())),
    )

    with client.stream(
        "POST",
        "/api/v1/evaluate/stream",
        json={"claim": "Voynich Manuscript codex provenance", "category": "Occult History"},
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
                ev_name = line[len("event: "):].strip()
            elif line.startswith("data: "):
                ev_data = line[len("data: "):].strip()
        if ev_name and ev_data:
            events.append((ev_name, json.loads(ev_data)))

    stage_events = [d for name, d in events if name == "stage"]
    result_events = [d for name, d in events if name == "result"]
    assert len(stage_events) >= 2
    assert len(result_events) == 1
    assert "report" in result_events[0]
    assert result_events[0]["report"]["query"] == "Voynich Manuscript codex provenance"


def test_rag_dedup_non_saturating_rrf_cross_encoder_lock_and_abbreviations(
    monkeypatch: pytest.MonkeyPatch,
):
    # 1. Deduplication across Semantic Scholar, OpenAlex, and Crossref keeping richer doc
    s2_thin = RagDocument(
        source="Semantic Scholar",
        content="Short abstract paragraph for duplicate paper.",
        paragraphs=["Short abstract paragraph for duplicate paper."],
        metadata={
            "title": "Ancient Levantine Epigraphy!",
            "url": "https://example.org/paper-1/",
            "doi": "10.1000/lev.1",
            "is_full_text": False,
        },
    )
    oa_rich = RagDocument(
        source="OpenAlex",
        content="Full text para 1.\n\nFull text para 2.",
        paragraphs=["Full text para 1 is substantial.", "Full text para 2 adds depth."],
        metadata={
            "title": "Ancient Levantine Epigraphy",
            "url": "https://openalex.org/W42",
            "doi": "https://doi.org/10.1000/LEV.1",
            "is_full_text": True,
        },
    )
    cr_dup_title = RagDocument(
        source="Crossref",
        content="Crossref abstract.",
        paragraphs=["Crossref abstract."],
        metadata={
            "title": "ancient levantine epigraphy",
            "url": "https://doi.org/10.1000/other",
            "doi": "",
            "is_full_text": False,
        },
    )

    monkeypatch.setattr(rag, "search_semantic_scholar", lambda q, p: [s2_thin])
    monkeypatch.setattr(rag, "search_openalex", lambda q, p: [oa_rich])
    monkeypatch.setattr(rag, "search_crossref", lambda q, p: [cr_dup_title])
    monkeypatch.setattr(rag, "search_google_books", lambda q, p: [])
    monkeypatch.setattr(rag, "search_internet_archive", lambda q, p: [])

    deduped = rag.fetch_all_sources_parallel(
        router.build_default_sub_queries("Levantine epigraphy")
    )
    assert len(deduped) == 1
    assert deduped[0].source == "OpenAlex"
    assert deduped[0].metadata["is_full_text"] is True

    # 2. Non-saturating RRF bounded in [0.0, 1.0]
    hybrid = rag.hybrid_search_rrf([1.0, 0.85, 0.2], [1.0, 0.75, 0.1])
    assert all(0.0 <= score <= 1.0 for _, score in hybrid)

    # 3. Cross-encoder load failure cached once under lock
    rag._reset_cross_encoder_state()
    load_attempts = {"count": 0}

    class _FailingCrossEncoder:
        def __init__(self, *args, **kwargs):
            load_attempts["count"] += 1
            raise RuntimeError("No local model cache")

    fake_st = pytypes.ModuleType("sentence_transformers")
    fake_st.CrossEncoder = _FailingCrossEncoder  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)

    chunks_meta = [
        {"paragraph_text": "Voynich parchment analysis from 1404 CE."},
        {"paragraph_text": "Unrelated medieval herbarium commentary."},
    ]
    candidates = [(0, 0.8), (1, 0.3)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(
            pool.map(
                lambda _: rag.cross_encoder_rerank_and_prune(
                    "Voynich parchment", candidates, chunks_meta
                ),
                range(4),
            )
        )

    assert load_attempts["count"] == 1
    assert all(model_name == "Token-Overlap Heuristic" for _, model_name in outcomes)

    # 4. build_ordered_paragraphs preserves Dr., St., Vol., B.C. without mid-sentence split
    long_prose = (
        "In 1922, Dr. Howard Carter examined inscriptions from St. Catherine's Archive "
        "documented in Vol. 4 of the Cairo catalogue dating back to 1250 B.C. alongside "
        "parallel Levantine stelae discovered near coastal strata in northern Syria. "
        "Later petrographic microscopy confirmed the basalt provenance across multiple "
        "excavation trenches reported in the subsequent archaeological monograph series "
        "published by the institute after extensive stratigraphic calibration across sectors."
    )
    assert len(long_prose) > 380
    paras = build_ordered_paragraphs(long_prose)
    assert len(paras) >= 1
    joined_first = paras[0]
    assert "Dr. Howard" in joined_first
    assert "St. Catherine's" in joined_first
    assert "Vol. 4" in joined_first
    assert "1250 B.C." in joined_first
    assert not any(p.rstrip().endswith(("Dr.", "St.", "Vol.", "B.C.")) for p in paras)
