import pathlib
import sys

import pytest

from fastapi_service import rag, search_adapters
from fastapi_service.grounding import (
    normalize_unicode_text,
    titles_match_strict,
    tokenize_unicode,
    verify_verbatim_quote,
)
from fastapi_service.schemas import PillarEvaluationModel, SourceCitationModel


def test_bm25_tokenizer_supports_unicode_scripts():
    arabic = rag._tokenize_bm25("الجنّ وسليمان 27:17")
    assert "الجن" in arabic
    assert "وسليمان" in arabic
    assert "27:17" in arabic

    hebrew = rag._tokenize_bm25("בַּעַל זְבוּב")
    assert "בעל" in hebrew
    assert "זבוב" in hebrew

    greek = rag._tokenize_bm25("Διόνυσος μυστήρια")
    assert "διόνυσος" in greek
    assert "μυστήρια" in greek

    cjk = rag._tokenize_bm25("道教哲学")
    assert "道教" in cjk
    assert "教哲" in cjk
    assert "哲学" in cjk

    latin = rag._tokenize_bm25("Ugaritic Baal Cycle")
    assert "ugaritic" in latin
    assert "baal" in latin


def test_zero_chromadb_or_sentence_transformers_imports():
    rag_source = pathlib.Path(rag.__file__).read_text(encoding="utf-8")
    assert "chromadb" not in rag_source
    assert "sentence_transformers" not in rag_source
    assert "chromadb" not in sys.modules
    assert "sentence_transformers" not in sys.modules


def test_per_pillar_quota_retention_prevents_pillar_starvation():
    # 10 high-scoring chunks in Academic Literature, 4 lower-scoring chunks in Esoteric
    chunks_meta = []
    candidates = []
    for i in range(10):
        chunks_meta.append(
            {
                "pillar": "Academic Literature",
                "sub_query_index": 0,
                "paragraph_text": f"Academic storm deity Ugarit study paragraph {i}.",
            }
        )
        candidates.append((i, 0.95 - i * 0.01))

    for j in range(4):
        idx = 10 + j
        chunks_meta.append(
            {
                "pillar": "Esoteric/Folklore Origins",
                "sub_query_index": 3,
                "paragraph_text": f"Folklore motif tradition paragraph {j}.",
            }
        )
        candidates.append((idx, 0.45 - j * 0.03))

    surviving, reranker_label = rag.cross_encoder_rerank_and_prune(
        "Ugarit storm deity motif",
        candidates,
        chunks_meta,
        discard_ratio=0.85,
        min_per_pillar=3,
        max_per_pillar=6,
    )
    assert reranker_label == "NumPy TF-IDF + BM25 Hybrid"

    kept_pillars = [chunks_meta[idx]["pillar"] for idx, _, _ in surviving]
    assert kept_pillars.count("Esoteric/Folklore Origins") >= 3
    assert kept_pillars.count("Academic Literature") <= 6


def test_titles_match_strict_rejects_single_word_baal_false_positives():
    assert titles_match_strict("Baal", "Baal Shem Tov and Hasidic Mysticism") is False
    assert (
        titles_match_strict(
            "Baal",
            "History of Mesopotamian Agriculture and Baal Irrigation Systems",
        )
        is False
    )
    assert (
        titles_match_strict(
            "The Early History of God",
            "The Early History of God: Yahweh and the Other Deities in Ancient Israel",
        )
        is True
    )
    assert (
        titles_match_strict(
            "Epigraphic Survey of Ugarit!",
            "epigraphic survey of ugarit",
        )
        is True
    )
    assert normalize_unicode_text("בַּעַל") == "בעל"
    assert "διονυσοσ" in tokenize_unicode("Διόνυσος")


def test_verify_verbatim_quote_and_unverified_leads_separation():
    source_text = (
        "Radiocarbon stratigraphy from Ugarit clay tablets confirms Canaanite storm deity "
        "liturgical offerings during the Late Bronze Age."
    )
    assert (
        verify_verbatim_quote(
            "Ugarit clay tablets confirms Canaanite storm deity liturgical offerings",
            source_text,
        )
        is True
    )
    assert (
        verify_verbatim_quote(
            "Secret Atlantis submarine temple excavated in Pacific Ocean",
            source_text,
        )
        is False
    )

    verified_src = SourceCitationModel(
        id="src-v",
        pillar="academic",
        tier=1,
        tierLabel="Tier 1: Peer-Reviewed",
        title="Ugaritic Tablets",
        authorOrSource="M. Smith",
        yearOrEra="2018",
        work="JNES",
        primaryExcerpt="Ugarit clay tablets confirms Canaanite storm deity",
        surroundingContext=source_text,
        extendedContextWindow=source_text,
        stance="Supports",
        onlineSourceUrl="https://openalex.org/W1",
        verificationStatus="Verified Retrieved",
        quoteVerified=True,
    )
    unverified_lead = SourceCitationModel(
        id="src-u",
        pillar="academic",
        tier=2,
        tierLabel="Tier 2: Secondary",
        title="Unverified Model Memory Citation",
        authorOrSource="Unknown",
        yearOrEra="N/A",
        work="Unverified",
        primaryExcerpt="Invented quote",
        surroundingContext="",
        extendedContextWindow="",
        stance="Provides Context",
        verificationStatus="Unverified Lead",
        quoteVerified=False,
    )
    pillar = PillarEvaluationModel(
        stanceSummary="Summary",
        confidenceScore=80,
        evidenceStatus="Verified",
        keyFindings=["Verified finding"],
        sources=[verified_src],
        unverifiedLeads=[unverified_lead],
    )
    assert len(pillar.sources) == 1
    assert pillar.sources[0].quoteVerified is True
    assert len(pillar.unverifiedLeads) == 1
    assert pillar.unverifiedLeads[0].verificationStatus == "Unverified Lead"


def test_openalex_prefers_reconstructed_abstract_over_html_scraping(
    monkeypatch: pytest.MonkeyPatch,
):
    html_scrape_called = {"called": False}

    def _fail_if_html_scraped(_url: str) -> str:
        html_scrape_called["called"] = True
        return "Accept all cookies to continue reading this article."

    monkeypatch.setattr(search_adapters, "_fetch_open_access_text", _fail_if_html_scraped)

    oa_payload = {
        "results": [
            {
                "id": "https://openalex.org/W777888",
                "title": "Ugaritic Storm Epithets in Late Bronze Age Syria",
                "publication_year": 2021,
                "doi": "https://doi.org/10.1000/ugarit.2021",
                "ids": {"doi": "https://doi.org/10.1000/ugarit.2021"},
                "authorships": [{"author": {"display_name": "N. Wyatt"}}],
                "primary_location": {
                    "landing_page_url": "https://publisher.example.org/cookie-wall",
                    "source": {"display_name": "Levant Journal"},
                },
                "best_oa_location": {
                    "landing_page_url": "https://publisher.example.org/cookie-wall",
                },
                "abstract_inverted_index": {
                    "Comparative": [0],
                    "epigraphic": [1],
                    "analysis": [2],
                    "demonstrates": [3],
                    "clear": [4],
                    "continuity": [5],
                    "between": [6],
                    "Ugaritic": [7],
                    "cloud-rider": [8],
                    "liturgy": [9],
                    "and": [10],
                    "Levantine": [11],
                    "inscriptions.": [12],
                },
            }
        ]
    }

    class _FakeResp:
        status_code = 200

        def iter_content(self, chunk_size=16384):
            import json
            yield json.dumps(oa_payload).encode("utf-8")

        def close(self):
            return None

    monkeypatch.setattr(search_adapters, "safe_get", lambda *a, **kw: _FakeResp())

    docs = search_adapters.search_openalex("Ugaritic storm epithets")
    assert len(docs) == 1
    assert html_scrape_called["called"] is False
    assert "Comparative epigraphic analysis demonstrates clear continuity" in docs[0].content
    assert "Accept all cookies" not in docs[0].content
