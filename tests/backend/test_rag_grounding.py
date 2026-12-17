import pathlib
import sys

from fastapi_service import citation_registry, rag
from fastapi_service.grounding import (
    TIER_GROUNDED_SUMMARY,
    TIER_UNVERIFIED_LEAD,
    TIER_VERIFIED_DIRECT_QUOTE,
    classify_tier,
    find_best_matching_source,
    normalize_unicode_text,
    titles_match_strict,
    tokenize_unicode,
    verify_verbatim_quote,
)
from fastapi_service.schemas import PillarEvaluationModel, RagDocument, SourceCitationModel


def test_bm25_tokenizer_supports_unicode_scripts_and_transliteration_folding():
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

    quran = rag._tokenize_bm25("Qur'an and Qurʾān")
    assert "quran" in quran


def test_zero_chromadb_sentence_transformers_onnx_or_curated_constants():
    rag_source = pathlib.Path(rag.__file__).read_text(encoding="utf-8")
    for forbidden in ("chromadb", "sentence_transformers", "onnxruntime", "serpapi"):
        assert forbidden not in rag_source.lower()
    assert "chromadb" not in sys.modules
    assert "sentence_transformers" not in sys.modules

    reg_source = pathlib.Path(citation_registry.__file__).read_text(encoding="utf-8")
    assert "CURATED_REPORT_" not in reg_source
    assert "baal-jinn-prophet-sulaiman" not in reg_source
    assert not hasattr(citation_registry, "CURATED_REPORT_URLS")


def test_per_pillar_quota_retention_and_granularity_propagation():
    docs = []
    for i in range(6):
        docs.append(
            RagDocument(
                source="OpenAlex",
                content=f"Academic Dead Sea Scrolls radiocarbon dating study {i} confirms Qumran parchment age.",
                paragraphs=[
                    f"Academic Dead Sea Scrolls radiocarbon dating study {i} confirms Qumran parchment age."
                ],
                metadata={
                    "title": f"Dead Sea Scrolls Radiocarbon Paper {i}",
                    "url": f"https://openalex.org/W{100 + i}",
                    "pillar": "Academic Literature",
                    "sub_query_index": 0,
                    "is_full_text": False,
                    "contentGranularity": "abstract",
                    "origin": "openalex",
                    "sourceType": "academic_paper",
                },
            )
        )
    for j in range(4):
        docs.append(
            RagDocument(
                source="Wikipedia",
                content=f"Dead Sea Scrolls historical Qumran cave narrative {j} in Judea.",
                paragraphs=[
                    f"Dead Sea Scrolls historical Qumran cave narrative {j} in Judea."
                ],
                metadata={
                    "title": f"Dead Sea Scrolls Cave History {j}",
                    "url": f"https://en.wikipedia.org/wiki/Dead_Sea_Scrolls_{j}",
                    "pillar": "Historical Manuscripts",
                    "sub_query_index": 1,
                    "is_full_text": True,
                    "contentGranularity": "full_text",
                    "origin": "wikipedia",
                    "sourceType": "encyclopedia",
                },
            )
        )

    verdict = rag.execute_ephemeral_rag("Dead Sea Scrolls Qumran", docs)
    assert verdict.optimization_stats.reranker_model == rag.RANKER_NAME
    assert "Hybrid Lexical Ranker" in verdict.optimization_stats.reranker_model

    acad_chunks = [c for c in verdict.inflated_chunks if c.pillar == "Academic Literature"]
    hist_chunks = [c for c in verdict.inflated_chunks if c.pillar == "Historical Manuscripts"]
    assert 1 <= len(acad_chunks) <= 4
    assert 3 <= len(hist_chunks) <= 4
    assert all(c.contentGranularity == "abstract" and c.is_full_text is False for c in acad_chunks)
    assert all(c.contentGranularity == "full_text" and c.is_full_text is True for c in hist_chunks)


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


def test_three_tier_grounding_classification_full_text_abstract_and_unverified_lead():
    full_text = (
        "Radiocarbon stratigraphy from Qumran cave parchment fragments confirms Second Temple "
        "paleographic dating between the third century BCE and first century CE."
    )
    # Tier 1: full_text + verbatim substring -> Verified Direct Quote
    t1 = classify_tier(
        claimed_quote="Qumran cave parchment fragments confirms Second Temple paleographic dating",
        claimed_title="Dead Sea Scrolls",
        claimed_url="https://en.wikipedia.org/wiki/Dead_Sea_Scrolls",
        source_text=full_text,
        source_title="Dead Sea Scrolls",
        source_url="https://en.wikipedia.org/wiki/Dead_Sea_Scrolls",
        content_granularity="full_text",
        is_full_text=True,
    )
    assert t1.grounding_tier == TIER_VERIFIED_DIRECT_QUOTE
    assert t1.quote_verified is True
    assert t1.verified_url == "https://en.wikipedia.org/wiki/Dead_Sea_Scrolls"

    # Tier 2: abstract-only source keeps its real URL, quote_verified=False, Grounded Summary
    abstract_text = (
        "CRISPR-Cas9 programmable RNA-guided endonucleases cleave target DNA sequences "
        "in eukaryotic genomes with high specificity."
    )
    t2 = classify_tier(
        claimed_quote="CRISPR-Cas9 RNA-guided endonucleases target and cleave DNA in eukaryotic genomes.",
        claimed_title="A Programmable Dual-RNA-Guided DNA Endonuclease",
        claimed_url="https://doi.org/10.1126/science.1225829",
        source_text=abstract_text,
        source_title="A Programmable Dual-RNA-Guided DNA Endonuclease",
        source_url="https://doi.org/10.1126/science.1225829",
        content_granularity="abstract",
        is_full_text=False,
    )
    assert t2.grounding_tier == TIER_GROUNDED_SUMMARY
    assert t2.quote_verified is False
    assert t2.verified_url == "https://doi.org/10.1126/science.1225829"
    assert t2.content_granularity == "abstract"

    # Tier 3: identity mismatch or hallucinated content -> Unverified Lead with verified_url=None
    t3 = classify_tier(
        claimed_quote="Atlantis underwater observatory built the Emerald Tablet in Antarctica.",
        claimed_title="Totally Fabricated Codex",
        claimed_url="https://hallucinated.example/fake",
        source_text=abstract_text,
        source_title="A Programmable Dual-RNA-Guided DNA Endonuclease",
        source_url="https://doi.org/10.1126/science.1225829",
        content_granularity="abstract",
        is_full_text=False,
    )
    assert t3.grounding_tier == TIER_UNVERIFIED_LEAD
    assert t3.quote_verified is False
    assert t3.verified_url is None

    # find_best_matching_source picks Tier 1 over Tier 2 when both candidates exist
    candidates = [
        {
            "title": "Dead Sea Scrolls",
            "url": "https://doi.org/10.1000/abstract-only",
            "content": full_text,
            "contentGranularity": "abstract",
            "is_full_text": False,
        },
        {
            "title": "Dead Sea Scrolls",
            "url": "https://en.wikipedia.org/wiki/Dead_Sea_Scrolls",
            "content": full_text,
            "contentGranularity": "full_text",
            "is_full_text": True,
        },
    ]
    best, best_cls = find_best_matching_source(
        claimed_title="Dead Sea Scrolls",
        claimed_url=None,
        claimed_quote="Qumran cave parchment fragments confirms Second Temple paleographic dating",
        candidates=candidates,
    )
    assert best is not None
    assert best_cls.grounding_tier == TIER_VERIFIED_DIRECT_QUOTE
    assert best_cls.verified_url == "https://en.wikipedia.org/wiki/Dead_Sea_Scrolls"


def test_citation_registry_accepts_tier1_tier2_rejects_google_grounding_and_unverified_leads():
    report_id = "briefing-test-grounding"
    citation_registry.register_report_citations(
        report_id,
        urls=[
            "https://en.wikipedia.org/wiki/CRISPR",
            "https://openalex.org/W999",
            "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc123",
        ],
        citations=[
            {
                "id": "c1",
                "title": "CRISPR",
                "url": "https://en.wikipedia.org/wiki/CRISPR",
                "groundingTier": TIER_VERIFIED_DIRECT_QUOTE,
                "contentGranularity": "full_text",
                "origin": "wikipedia",
            },
            {
                "id": "c2",
                "title": "CRISPR-Cas9 Abstract",
                "url": "https://openalex.org/W999",
                "groundingTier": TIER_GROUNDED_SUMMARY,
                "contentGranularity": "abstract",
                "origin": "openalex",
            },
            {
                "id": "c3",
                "title": "Google Grounded Web Hit",
                "url": "https://news.example.org/crispr",
                "origin": "google_search",
                "isGoogleGrounded": True,
            },
            {
                "id": "c4",
                "title": "Hallucinated Lead",
                "url": "https://fake.example.org/lead",
                "groundingTier": TIER_UNVERIFIED_LEAD,
            },
        ],
        context_summary="Authoritative CRISPR summary.",
    )

    assert citation_registry.is_citation_url_owned(report_id, "https://en.wikipedia.org/wiki/CRISPR") is True
    assert citation_registry.is_citation_url_owned(report_id, "https://openalex.org/W999") is True
    # Google-grounded redirect & google_search origin citations MUST NEVER be registered
    assert (
        citation_registry.is_citation_url_owned(
            report_id,
            "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc123",
        )
        is False
    )
    assert citation_registry.is_citation_url_owned(report_id, "https://news.example.org/crispr") is False
    assert citation_registry.is_citation_url_owned(report_id, "https://fake.example.org/lead") is False

    registered = citation_registry.get_report_verified_citations(report_id)
    assert [c["id"] for c in registered] == ["c1", "c2"]

    # Unknown and former curated IDs return empty / False / None cleanly
    assert citation_registry.is_citation_url_owned("baal-jinn-prophet-sulaiman", "https://quran.com/34/12-14") is False
    assert citation_registry.get_report_verified_citations("unknown-report-id") == []
    assert citation_registry.get_report_context_summary("unknown-report-id") is None


def test_pillar_model_allows_null_confidence_score_and_insufficient_evidence():
    pillar = PillarEvaluationModel(
        stanceSummary="No relevant sources retrieved for this lens.",
        confidenceScore=None,
        evidenceStatus="Insufficient Evidence",
        keyFindings=[],
        sources=[],
        unverifiedLeads=[
            SourceCitationModel(
                id="lead-1",
                pillar="esoteric",
                tier=4,
                tierLabel="Tradition / Folklore",
                title="Unretrieved Treatise",
                authorOrSource="Unknown",
                yearOrEra="",
                work="",
                primaryExcerpt="",
                surroundingContext="",
                stance=None,
                groundingTier=TIER_UNVERIFIED_LEAD,
                quoteVerified=False,
                onlineSourceUrl=None,
            )
        ],
    )
    assert pillar.confidenceScore is None
    assert pillar.evidenceStatus == "Insufficient Evidence"
    assert len(pillar.unverifiedLeads) == 1
    assert pillar.unverifiedLeads[0].stance is None
    assert verify_verbatim_quote("short", "different text") is False
