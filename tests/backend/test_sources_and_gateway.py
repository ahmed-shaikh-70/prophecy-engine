import asyncio
import logging
from types import SimpleNamespace
from typing import Any, List

import pytest
from pydantic import BaseModel

from fastapi_service import config, llm_gateway, router
from fastapi_service.schemas import RagDocument
from fastapi_service.sources import (
    arxiv,
    crossref,
    europe_pmc,
    google_books,
    internet_archive,
    openalex,
    relevance,
    semantic_scholar,
    wikimedia,
)


class _DummyOutput(BaseModel):
    answer: str


def test_config_model_roles_failover_chains_and_retired_25_remap(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    assert config.get_lite_model() == "gemini-3.5-flash-lite"
    assert config.get_fast_model() == "gemini-3.8-flash"
    assert config.get_reasoning_model() == "gemini-3.8-flash"
    assert config.get_model_chain("fast") == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert config.get_model_chain("lite") == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    assert config.get_model_chain("reasoning") == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]

    # Opt-in reasoning model prepends to failover chain
    monkeypatch.setenv("GEMINI_REASONING_MODEL", "gemini-4-carbon")
    assert config.get_model_chain("reasoning") == [
        "gemini-4-carbon",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ]

    # Retired 2.5 / 2.0 / 1.5 models auto-remap loudly to active defaults
    config.reset_model_remap_warnings()
    monkeypatch.setenv("GEMINI_FAST_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("GEMINI_REASONING_MODEL", "models/gemini-2.5-pro")
    monkeypatch.setenv("GEMINI_LITE_MODEL", "gemini-2.0-flash")

    with caplog.at_level(logging.WARNING):
        assert config.get_fast_model() == "gemini-3.8-flash"
        assert config.get_reasoning_model() == "gemini-3.8-flash"
        assert config.get_lite_model() == "gemini-3.5-flash-lite"

    assert any("DEPRECATED MODEL REMAP" in rec.message for rec in caplog.records)
    assert not hasattr(config.settings, "serpapi_api_key")


def test_llm_gateway_no_temperature_failover_503_cooldown_and_no_retry_on_404_429(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-AIzaFakeSecret12345")

    async def _no_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(llm_gateway.asyncio, "sleep", _no_sleep)

    # 1. 503 on primary triggers <=1 retry then fails over to lite model & enters 30s cooldown
    calls: List[dict[str, Any]] = []

    class _FakeAioModels503:
        async def generate_content(self, *, model: str, contents: Any, config: Any):
            calls.append({"model": model, "config": config})
            if model == "gemini-3.8-flash":
                err = RuntimeError("503 UNAVAILABLE overloaded")
                err.status_code = 503  # type: ignore[attr-defined]
                raise err
            return SimpleNamespace(
                text='{"answer": "failover ok"}',
                usage_metadata=SimpleNamespace(
                    prompt_token_count=10,
                    candidates_token_count=5,
                    thoughts_token_count=3,
                    total_token_count=18,
                ),
            )

    fake_client = SimpleNamespace(aio=SimpleNamespace(models=_FakeAioModels503()))
    monkeypatch.setattr(llm_gateway, "_get_async_client", lambda: fake_client)

    result = asyncio.run(
        llm_gateway.generate_json(
            "fast", "Test prompt", _DummyOutput, max_output_tokens=8192, endpoint="test"
        )
    )
    assert result.answer == "failover ok"
    # 3.8-flash attempted twice (1 initial + 1 jittered retry -> 2 consecutive 503s -> cooldown),
    # then 3.5-flash-lite succeeded
    assert [c["model"] for c in calls] == [
        "gemini-3.8-flash",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ]

    # Verify config obeys Gemini 3+ contract: no temperature/top_p/top_k, explicit http_options timeout
    for c in calls:
        cfg = c["config"]
        assert getattr(cfg, "temperature", None) is None
        assert getattr(cfg, "top_p", None) is None
        assert getattr(cfg, "top_k", None) is None
        assert getattr(cfg, "http_options", None) is not None
        assert cfg.http_options.timeout >= 1000

    # Subsequent call while 3.8-flash is in cooldown goes directly to 3.5-flash-lite
    calls.clear()
    result2 = asyncio.run(
        llm_gateway.generate_json("fast", "Second prompt", _DummyOutput, endpoint="test")
    )
    assert result2.answer == "failover ok"
    assert [c["model"] for c in calls] == ["gemini-3.5-flash-lite"]

    # 2. Never retry 404 or 429 on same model (immediately fail over)
    llm_gateway.reset_gateway_state()
    calls.clear()

    class _FakeAioModels404Then429:
        async def generate_content(self, *, model: str, contents: Any, config: Any):
            calls.append({"model": model})
            if model == "gemini-3.8-flash":
                err = RuntimeError("404 NOT_FOUND model missing")
                err.status_code = 404  # type: ignore[attr-defined]
                raise err
            err = RuntimeError("429 RESOURCE_EXHAUSTED quota")
            err.status_code = 429  # type: ignore[attr-defined]
            raise err

    monkeypatch.setattr(
        llm_gateway,
        "_get_async_client",
        lambda: SimpleNamespace(aio=SimpleNamespace(models=_FakeAioModels404Then429())),
    )
    with pytest.raises(llm_gateway.LLMUnavailableError) as exc_info:
        asyncio.run(llm_gateway.generate_text("fast", "Test 404/429", endpoint="test"))
    assert [c["model"] for c in calls] == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert "AIzaFakeSecret" not in exc_info.value.public_message


def test_llm_gateway_grounding_flag_off_and_circuit_breaker_on_403(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ENABLE_GOOGLE_SEARCH_GROUNDING", "false")

    with pytest.raises(llm_gateway.GroundingUnavailableError) as off_exc:
        asyncio.run(llm_gateway.grounded_text("CRISPR gene editing"))
    assert off_exc.value.reason == "disabled"

    # When enabled, 403/billing error trips the circuit breaker cleanly
    monkeypatch.setenv("ENABLE_GOOGLE_SEARCH_GROUNDING", "true")

    class _FakeForbiddenGrounding:
        async def generate_content(self, *, model: str, contents: Any, config: Any):
            err = RuntimeError("403 PERMISSION_DENIED Google Search grounding requires billing")
            err.status_code = 403  # type: ignore[attr-defined]
            raise err

    monkeypatch.setattr(
        llm_gateway,
        "_get_async_client",
        lambda: SimpleNamespace(aio=SimpleNamespace(models=_FakeForbiddenGrounding())),
    )
    with pytest.raises(llm_gateway.GroundingUnavailableError):
        asyncio.run(llm_gateway.grounded_text("CRISPR gene editing"))

    status = llm_gateway.get_grounding_status()
    assert status["circuit_open"] is True
    assert status["available"] is False


def test_adapter_parsers_with_recorded_style_fixtures(monkeypatch: pytest.MonkeyPatch):
    # 1. Wikipedia (skips disambiguation, yields full_text)
    async def _fake_wiki_fetch(url: str, *, params=None, **kwargs):
        if params.get("list") == "search":
            return {
                "query": {
                    "search": [
                        {"pageid": 1, "title": "Dead Sea Scrolls (disambiguation)", "snippet": "may refer to:"},
                        {"pageid": 42, "title": "Dead Sea Scrolls", "snippet": "Ancient Jewish manuscripts"},
                    ]
                }
            }
        return {
            "query": {
                "pages": [
                    {
                        "pageid": 42,
                        "title": "Dead Sea Scrolls",
                        "fullurl": "https://en.wikipedia.org/wiki/Dead_Sea_Scrolls",
                        "extract": (
                            "The Dead Sea Scrolls are ancient Jewish religious manuscripts found in the Qumran Caves.\n\n"
                            "Radiocarbon and paleographic analysis date them between the 3rd century BCE and 1st century CE.\n\n"
                            "== References ==\nIgnored footnote text."
                        ),
                    }
                ]
            }
        }

    monkeypatch.setattr(wikimedia, "broker_fetch_json", _fake_wiki_fetch)
    wiki_out = asyncio.run(wikimedia.search_wikipedia_async("Dead Sea Scrolls"))
    assert wiki_out.status == "ok"
    assert len(wiki_out.documents) == 1
    assert wiki_out.documents[0].metadata["contentGranularity"] == "full_text"
    assert wiki_out.documents[0].metadata["is_full_text"] is True
    assert "Ignored footnote text" not in wiki_out.documents[0].content

    # 2. Wikisource (falls back to action=parse prop=text when extract is empty)
    async def _fake_ws_fetch(url: str, *, params=None, **kwargs):
        if params.get("list") == "search":
            return {"query": {"search": [{"pageid": 99, "title": "Emerald Tablet", "snippet": "Hermetic text"}]}}
        if params.get("action") == "parse":
            return {
                "parse": {
                    "text": '<div class="ws-noexport">Header</div><p>That which is below is like that which is above, to accomplish the miracles of one thing.</p>'
                }
            }
        return {
            "query": {
                "pages": [
                    {
                        "pageid": 99,
                        "title": "Emerald Tablet",
                        "fullurl": "https://en.wikisource.org/wiki/Emerald_Tablet",
                        "extract": "",
                    }
                ]
            }
        }

    monkeypatch.setattr(wikimedia, "broker_fetch_json", _fake_ws_fetch)
    ws_out = asyncio.run(wikimedia.search_wikisource_async("Emerald Tablet"))
    assert ws_out.status == "ok"
    assert ws_out.documents[0].metadata["contentGranularity"] == "full_text"
    assert "miracles of one thing" in ws_out.documents[0].content

    # 3. OpenAlex (reconstructs inverted abstract, prefers HTTPS OA URL, zero HTML scraping)
    oa_fixture = {
        "results": [
            {
                "id": "https://openalex.org/W123",
                "title": "Programmable CRISPR-Cas9 Genome Editing",
                "publication_year": 2012,
                "doi": "https://doi.org/10.1126/science.1225829",
                "authorships": [{"author": {"display_name": "Jennifer Doudna"}}],
                "best_oa_location": {"landing_page_url": "https://europepmc.org/articles/PMC123"},
                "primary_location": {"source": {"display_name": "Science"}},
                "abstract_inverted_index": {
                    "CRISPR-Cas9": [0],
                    "enables": [1],
                    "programmable": [2],
                    "RNA-guided": [3],
                    "DNA": [4],
                    "cleavage": [5],
                    "in": [6],
                    "living": [7],
                    "cells.": [8],
                },
            }
        ]
    }
    oa_docs = openalex._parse_openalex_docs(oa_fixture)
    assert len(oa_docs) == 1
    assert oa_docs[0].metadata["contentGranularity"] == "abstract"
    assert oa_docs[0].metadata["is_full_text"] is False
    assert oa_docs[0].metadata["url"] == "https://europepmc.org/articles/PMC123"
    assert "CRISPR-Cas9 enables programmable RNA-guided DNA cleavage" in oa_docs[0].content

    # 4. Crossref (strips JATS tags -> abstract; retains abstract-less item -> metadata)
    cr_fixture = {
        "message": {
            "items": [
                {
                    "title": ["Arabic Hermetica and the Emerald Tablet"],
                    "DOI": "10.1000/hermetica.1",
                    "author": [{"given": "Kevin", "family": "van Bladel"}],
                    "issued": {"date-parts": [[2009]]},
                    "container-title": ["Oxford Studies"],
                    "abstract": "<jats:p>Earliest extant witness appears in <jats:italic>Kitab Sirr al-Khaliqa</jats:italic>.</jats:p>",
                },
                {
                    "title": ["Catalog of Hermetic Manuscripts"],
                    "DOI": "10.1000/hermetica.2",
                    "author": [{"given": "Julius", "family": "Ruska"}],
                    "issued": {"date-parts": [[1926]]},
                },
            ]
        }
    }
    cr_docs = crossref._parse_crossref_docs(cr_fixture)
    assert len(cr_docs) == 2
    assert cr_docs[0].metadata["contentGranularity"] == "abstract"
    assert "<jats:" not in cr_docs[0].content
    assert cr_docs[1].metadata["contentGranularity"] == "metadata"

    # 5. arXiv (Atom XML parser + DOCTYPE rejection + query escaping)
    arxiv_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2401.12345v1</id>
        <title>CRISPR-Cas9 Off-Target Prediction</title>
        <summary>Deep learning predicts CRISPR-Cas9 cleavage specificity across human loci.</summary>
        <published>2024-01-15T00:00:00Z</published>
        <author><name>A. Researcher</name></author>
      </entry>
    </feed>"""
    ax_docs = arxiv._parse_arxiv_atom(arxiv_xml)
    assert len(ax_docs) == 1
    assert ax_docs[0].metadata["contentGranularity"] == "abstract"
    assert ax_docs[0].metadata["url"] == "https://arxiv.org/abs/2401.12345v1"
    assert arxiv._parse_arxiv_atom("<!DOCTYPE foo><feed/>") == []
    assert "AND" in arxiv._escape_arxiv_query("CRISPR-Cas9 gene editing")

    # 6. Europe PMC (core JSON + PMCID full-text map -> full_text; fallback -> abstract)
    epmc_fixture = {
        "resultList": {
            "result": [
                {
                    "title": "CRISPR Therapeutic Editing",
                    "pmcid": "PMC7654321",
                    "pubYear": "2023",
                    "authorString": "E. Charpentier",
                    "abstractText": "Short abstract.",
                },
                {
                    "title": "Base Editing Review",
                    "pmid": "33445566",
                    "pubYear": "2022",
                    "authorString": "D. Liu",
                    "abstractText": "Base editors introduce point mutations without double-strand breaks.",
                },
            ]
        }
    }
    epmc_docs = europe_pmc._parse_europe_pmc_items(
        epmc_fixture,
        fulltext_by_pmcid={
            "PMC7654321": "Full text paragraph detailing clinical CRISPR-Cas9 editing efficacy and safety outcomes."
        },
    )
    assert len(epmc_docs) == 2
    assert epmc_docs[0].metadata["contentGranularity"] == "full_text"
    assert epmc_docs[0].metadata["is_full_text"] is True
    assert epmc_docs[1].metadata["contentGranularity"] == "abstract"

    # 7. Internet Archive (metadata only, skips path traversal IDs, Lucene escaping)
    ia_fixture = {
        "response": {
            "docs": [
                {"identifier": "../evil_traversal", "title": "Bad"},
                {
                    "identifier": "tabula_smaragdina_1926",
                    "title": "Tabula Smaragdina",
                    "creator": ["Julius Ruska"],
                    "year": "1926",
                    "description": "Historical investigation of the Arabic and Latin Emerald Tablet corpus.",
                },
            ]
        }
    }
    ia_docs = internet_archive._parse_internet_archive_docs(ia_fixture)
    assert len(ia_docs) == 1
    assert ia_docs[0].metadata["contentGranularity"] == "metadata"
    assert ia_docs[0].metadata["is_full_text"] is False
    assert ia_docs[0].metadata["url"] == "https://archive.org/details/tabula_smaragdina_1926"
    assert "\\:" in internet_archive._escape_lucene_query("jinn: quran AND fire")

    # 8. Optional key-gated adapters disabled when keys unset
    assert semantic_scholar.is_semantic_scholar_enabled() is False
    assert google_books.is_google_books_enabled() is False


def test_relevance_gate_rescue_pass_and_honest_insufficient_state():
    off_topic = RagDocument(
        source="OpenAlex",
        content="Marine phytoplankton chlorophyll dynamics in the Southern Ocean.",
        paragraphs=["Marine phytoplankton chlorophyll dynamics in the Southern Ocean."],
        metadata={
            "title": "Southern Ocean Phytoplankton",
            "url": "https://openalex.org/Woff",
            "contentGranularity": "abstract",
        },
    )
    on_topic_1 = RagDocument(
        source="Wikipedia",
        content="The Emerald Tablet is a compact cryptic Hermetic text attributed to Hermes Trismegistus.",
        paragraphs=["The Emerald Tablet is a compact cryptic Hermetic text attributed to Hermes Trismegistus."],
        metadata={
            "title": "Emerald Tablet",
            "url": "https://en.wikipedia.org/wiki/Emerald_Tablet",
            "contentGranularity": "full_text",
            "is_full_text": True,
        },
    )
    on_topic_2 = RagDocument(
        source="OpenAlex",
        content="Historical analysis of Hermes Trismegistus and the Arabic transmission of the Emerald Tablet.",
        paragraphs=["Historical analysis of Hermes Trismegistus and the Arabic transmission of the Emerald Tablet."],
        metadata={
            "title": "Hermes Trismegistus and the Emerald Tablet",
            "url": "https://openalex.org/W2",
            "contentGranularity": "abstract",
        },
    )

    # Case A: <2 relevant initially -> triggers ONE rescue pass -> reaches Verified (>=2)
    rescue_calls: List[str] = []

    async def _rescue_hits(rq: str, _deadline: float):
        rescue_calls.append(rq)
        return ([on_topic_2], [{"source": "OpenAlex", "status": "ok", "count": 1}])

    res_verified = asyncio.run(
        relevance.ensure_min_sources(
            "Did Hermes Trismegistus write the Emerald Tablet",
            [on_topic_1, off_topic],
            coverage=[{"source": "Wikipedia", "status": "ok", "count": 1}],
            rescue_fn=_rescue_hits,
        )
    )
    assert res_verified.rescue_attempted is True
    assert len(rescue_calls) == 1
    assert res_verified.retrieval_status == "Verified"
    assert len(res_verified.documents) == 2
    assert all("Phytoplankton" not in d.metadata.get("title", "") for d in res_verified.documents)

    # Case B: zero relevant even after rescue -> honest Insufficient Evidence (never padded!)
    async def _rescue_empty(rq: str, _deadline: float):
        return ([off_topic], [{"source": "OpenAlex", "status": "empty", "count": 0}])

    res_insuff = asyncio.run(
        relevance.ensure_min_sources(
            "Did Hermes Trismegistus write the Emerald Tablet",
            [off_topic],
            rescue_fn=_rescue_empty,
        )
    )
    assert res_insuff.rescue_attempted is True
    assert res_insuff.retrieval_status == "Insufficient Evidence"
    assert res_insuff.documents == []


def test_neutral_router_expander_has_zero_occult_injection_and_preserves_unicode():
    sq = router.expand_pillar_queries("CRISPR gene editing")
    combined = " ".join(
        [
            sq.academic_literature,
            sq.historical_manuscripts,
            sq.scriptural_texts,
            sq.esoteric_origins,
        ]
    ).lower()
    assert "crispr" in combined
    for forbidden in ("cuneiform", "strong's", "stith thompson", "baal", "jinn", "ras shamra"):
        assert forbidden not in combined

    arabic = router.route_intent("الجن في القرآن")
    assert arabic.sub_queries is not None
    assert "الجن" in arabic.sub_queries.academic_literature
