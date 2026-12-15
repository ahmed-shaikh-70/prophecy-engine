import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from google.genai import types

from .config import get_genai_client, get_model_chain, with_retry
from .http_retry import get_cached_domain_result, set_cached_domain_result
from .rag import run_evaluation_pipeline
from .rate_limit import limiter
from .router import route_intent
from .schemas import (
    BriefingRequest,
    EvaluateRequest,
    GroundedBriefingLLMOutput,
    ProphecyReportLLMOutput,
    RagDocument,
)
from .search_adapters import (
    search_crossref,
    search_google_books,
    search_internet_archive,
    search_openalex,
    search_semantic_scholar,
)
from .search_api import live_search

router = APIRouter()


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _norm_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _fetch_briefing_sources(query: str) -> Dict[str, List[Dict[str, Any]]]:
    """Query live web and scholarly adapters in parallel with TTL caching and zero synthetic URLs."""
    cached = get_cached_domain_result("briefing", query)
    if cached is not None:
        return cached

    google_results: List[Dict[str, Any]] = []
    recommended_sources: List[Dict[str, Any]] = []

    def _get_web():
        try:
            return live_search(q=query, engine="google").get("results", [])
        except Exception:
            return []

    def _safe_adapter(fn, pillar: str) -> List[RagDocument]:
        try:
            return fn(query, pillar)
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=6) as executor:
        fut_web = executor.submit(_get_web)
        fut_s2 = executor.submit(_safe_adapter, search_semantic_scholar, "Academic Literature")
        fut_oa = executor.submit(_safe_adapter, search_openalex, "Academic Literature")
        fut_gb = executor.submit(_safe_adapter, search_google_books, "Books & Treatises")
        fut_cr = executor.submit(_safe_adapter, search_crossref, "Scholarly Articles")
        fut_ia = executor.submit(_safe_adapter, search_internet_archive, "Historical Archives")

        seen_web_urls: set[str] = set()
        for item in fut_web.result()[:6]:
            url = (item.get("url") or "").strip()
            title = (item.get("title") or "").strip()
            if not url or not title or _norm_url(url) in seen_web_urls:
                continue
            seen_web_urls.add(_norm_url(url))
            google_results.append(
                {
                    "title": title,
                    "url": url,
                    "snippet": (item.get("snippet") or "").strip(),
                    "sourceName": (item.get("source") or "Web Result").strip(),
                }
            )

        seen_schol: set[str] = set()
        for doc in (
            fut_s2.result()
            + fut_oa.result()
            + fut_gb.result()
            + fut_cr.result()
            + fut_ia.result()
        ):
            meta = doc.metadata or {}
            title = str(meta.get("title") or "").strip()
            url = str(meta.get("url") or "").strip()
            dedupe_key = _norm_url(url) or _norm_key(title)
            if not title or not dedupe_key or dedupe_key in seen_schol:
                continue
            seen_schol.add(dedupe_key)
            snippet = (doc.paragraphs[0] if doc.paragraphs else doc.content or "").strip()
            recommended_sources.append(
                {
                    "title": title,
                    "author": str(meta.get("authors") or doc.source).strip() or doc.source,
                    "type": doc.source,
                    "work": str(
                        meta.get("venue")
                        or meta.get("publisher")
                        or meta.get("year")
                        or doc.source
                    ),
                    "description": snippet[:340],
                    "url": url or None,
                }
            )

    result = {
        "googleResults": google_results[:6],
        "recommendedSources": recommended_sources[:8],
    }
    if result["googleResults"] or result["recommendedSources"]:
        set_cached_domain_result("briefing", query, result)
    return result


@router.post("/api/v1/search/briefing")
@limiter.limit("15/minute")
def fast_search_briefing(request: Request, req: BriefingRequest):
    """
    Grounded Knowledge Briefing routed exclusively through live adapters
    (SerpApi, Semantic Scholar, OpenAlex, Google Books, Crossref, Internet Archive).
    Never invents URLs or search results.
    """
    query = (req.query or "").strip()
    category = (req.category or "General Inquiry").strip()
    if len(query) < 2:
        raise HTTPException(
            status_code=400, detail="Please enter a valid search term (minimum 2 characters)."
        )

    fetched = _fetch_briefing_sources(query)
    google_results = fetched["googleResults"]
    recommended_sources = fetched["recommendedSources"]

    if not google_results and not recommended_sources:
        return {
            "searchResult": {
                "query": query,
                "category": category,
                "timestamp": _utc_iso_now(),
                "retrievalStatus": "Insufficient Primary Evidence",
                "summary": (
                    f'Insufficient Primary Evidence: live search adapters (SerpApi, Semantic Scholar, '
                    f'OpenAlex, Google Books, Crossref, Internet Archive) returned 0 results for "{query}".'
                ),
                "keyTakeaways": [
                    "No live web or scholarly records were retrieved; no synthetic results were fabricated."
                ],
                "googleResults": [],
                "recommendedSources": [],
                "relatedTopics": [],
            }
        }

    evidence_lines: List[str] = []
    for idx, r in enumerate(google_results, 1):
        evidence_lines.append(
            f"[Web {idx}] Title: {r['title']} | Source: {r['sourceName']} | Snippet: {r['snippet']}"
        )
    for idx, s in enumerate(recommended_sources, 1):
        evidence_lines.append(
            f"[Scholar {idx}] Title: {s['title']} | Author: {s['author']} ({s['work']}) | Excerpt: {s['description']}"
        )

    summary = ""
    key_takeaways: List[str] = []
    related_topics: List[str] = []

    client = get_genai_client()
    if client is not None:
        prompt = f"""
You are a strictly grounded research briefing synthesizer for Prophecy Engine.
User query: "{query}"
Domain: "{category}"

Synthesize ONLY `summary`, `keyTakeaways` (3-5 bullets), and `relatedTopics` (3-4 strings) based STRICTLY on the live retrieved records below.
Do NOT invent facts, citations, or URLs not supported by these retrieved snippets.

RETRIEVED LIVE EVIDENCE:
{chr(10).join(evidence_lines)}
"""
        for model_name in get_model_chain(prefer_reasoning=False):
            try:
                response = with_retry(
                    lambda m=model_name: client.models.generate_content(
                        model=m,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=GroundedBriefingLLMOutput,
                            temperature=0.2,
                        ),
                    )
                )
                if response.text:
                    parsed = GroundedBriefingLLMOutput.model_validate_json(response.text)
                    summary = parsed.summary.strip()
                    key_takeaways = [k.strip() for k in parsed.keyTakeaways if k.strip()]
                    related_topics = [t.strip() for t in parsed.relatedTopics if t.strip()]
                    break
            except Exception as exc:
                print(f"Grounded briefing synthesis ({model_name}) failed: {exc}")

    if not summary:
        top_titles = [
            item["title"] for item in (google_results + recommended_sources)[:4] if item.get("title")
        ]
        summary = (
            f'Retrieved {len(google_results)} live web result(s) and {len(recommended_sources)} scholarly record(s) '
            f'for "{query}", including: {"; ".join(top_titles)}.'
        )
        key_takeaways = [
            f"{item['title']} ({item.get('sourceName') or item.get('type')})"
            for item in (google_results + recommended_sources)[:4]
        ]

    return {
        "searchResult": {
            "query": query,
            "category": category,
            "timestamp": _utc_iso_now(),
            "retrievalStatus": "Verified",
            "summary": summary,
            "keyTakeaways": key_takeaways,
            "googleResults": google_results,
            "recommendedSources": recommended_sources,
            "relatedTopics": related_topics,
        }
    }


@router.post("/api/v1/evaluate")
@limiter.limit("10/minute")
def evaluate_claim(request: Request, req: EvaluateRequest):
    """Unified 4-Pillar Epistemic Evaluation combining Intent Routing, Ephemeral RAG, and Honest Telemetry."""
    claim_text = (req.claim or req.query or "").strip()
    category = (req.category or "Occult History").strip()

    if len(claim_text) < 3:
        raise HTTPException(
            status_code=400, detail="Please provide a valid query (minimum 3 characters)."
        )

    client = get_genai_client()
    if client is None:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY is not configured.")

    router_response = route_intent(claim_text)

    rag_verdict = None
    if req.run_rag and router_response.sub_queries is not None:
        try:
            rag_verdict = run_evaluation_pipeline(claim_text, router_response.sub_queries)
        except Exception as exc:
            print(f"Ephemeral RAG stage skipped due to error: {exc}")

    rag_context_block = ""
    if rag_verdict and rag_verdict.context_used:
        joined = "\n\n---\n\n".join(rag_verdict.context_used[:6])
        rag_context_block = f"""
RETRIEVED GROUNDING CONTEXT (USE AS PRIMARY EVIDENCE WHERE APPLICABLE):
{joined}

RAG STANCE NOTE:
{rag_verdict.stance_verdict}
"""

    prompt = f"""
You are the PROPHECY ENGINE: a high-rigor, scholarly, academic investigative workspace evaluating historical mysteries, occult concepts, rituals/processes, figures, artifacts, and scriptural claims.

USER SEARCH QUERY: "{claim_text}"
DISCIPLINARY DOMAIN: "{category}"
{rag_context_block}

MANDATORY RULES & CAPABILITIES:
1. WHAT TO IDENTIFY:
   - Identify `entityType` as one of: "Mystical Figure", "Occult Process / Ritual", "Mystical Concept", "Manuscript / Artifact", "Entity / Spirit".
   - Provide an authoritative briefing in `quickKnowledgeSummary`.

2. MAP OUT PHYSICAL MANUSCRIPT / ARTIFACT GEO-LOCATIONS:
   - In `physicalManuscriptLocations`, pinpoint 2 to 4 REAL physical libraries, museums, or archives holding the primary manuscripts, tablets, papyri, or artifacts (with accurate shelfmark, city, country, latitude, longitude, accessStatus, googleMapsUrl, digitalScanUrl, historicalSignificance, and associatedPillar in academic | historical | scriptural | esoteric).

3. 4-PILLAR VERIFICATION:
   - Populate `pillars` (`academic`, `historical`, `scriptural`, `esoteric`), each with `stanceSummary`, `confidenceScore` (0-100), `evidenceStatus`, `keyFindings`, and `sources`.
   - For each source include: `id`, `pillar`, `tier` (1=Primary/Peer-reviewed, 2=Classical Scholarly, 3=Secondary/Historiography, 4=Folkloric/Occult), `tierLabel`, `title`, `authorOrSource`, `yearOrEra`, `work`, `manuscriptOrCatalogId`, `primaryExcerpt`, `surroundingContext`, `extendedContextWindow`, `stance` (Supports | Refutes | Provides Context | Debunked), `onlineSourceUrl`, `sourcePlatform`, `methodologyOrProvenance`, and `physicalLocationId`.
   - Do NOT invent `bm25Score`, `denseVectorScore`, `crossEncoderScore`, `precedingTwoParagraphs`, or `followingTwoParagraphs` — leave them unset (null); real retrieval telemetry is attached by the backend pipeline.

4. DOMAIN-SPECIFIC QUERY EXPANSION:
   - Populate `domainExpansion` with `academicVector`, `scripturalVector`, `manuscriptVector`, `esotericVector`, `academicTerms`, `scripturalRootsAndStrongNumbers`, `manuscriptArtifactsAndShelfmarks`, and `esotericMotifIndexCodes`.

5. VERDICT & ENUM CONSTRAINTS:
   - `verdict.epistemologicalStance`: one of "Unverifiable Metaphysical Claim", "Scientifically Proven", "Historically Debunked", "Allegorical / Symbolic", "Scripturally Supported", "Syncretic Origin", "Archaeological Ambiguity".
   - `verdict.confidenceLabel`: one of "Very High", "High", "Moderate", "Inconclusive", "Metaphysical Boundary".
   - `verdict.falsifiabilityStatus`: one of "Empirically Falsifiable", "Historically Testable", "Unverifiable Metaphysical", "Partially Testable Archeological".

6. RECOMMENDED BOOKS, TIMELINE, ETYMOLOGY & COUNTERARGUMENTS:
   - `recommendedBooks`: 3 to 5 books across `era` ("Early Classical Scholar" | "Modern Academic Scholar").
   - `timeline`: chronological nodes with `yearOrEra`, `eraOrder` (integer), `title`, `civilizationOrTradition`, `description`, `keyArtifactOrManuscript`, `evolutionVector`.
   - `etymologyAndLinguisticRoots`: rootTerm, language, literalMeaning, historicalDrift.
   - `criticalCounterarguments` and `openScholarlyQuestions`.
   - Only cite real, historically documented manuscripts, shelfmarks, and repositories.
"""

    parsed_report: Optional[Dict[str, Any]] = None
    last_err: Optional[Exception] = None
    for model_name in get_model_chain(prefer_reasoning=True):
        try:
            response = with_retry(
                lambda m=model_name: client.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=ProphecyReportLLMOutput,
                        temperature=0.2,
                    ),
                )
            )
            if response.text:
                parsed_report = ProphecyReportLLMOutput.model_validate_json(
                    response.text
                ).model_dump()
                break
        except Exception as exc:
            last_err = exc
            print(f"4-pillar synthesis ({model_name}) failed: {exc}")

    if parsed_report is None:
        raise HTTPException(
            status_code=502,
            detail=f"Evaluation synthesis failed: {last_err or 'Empty model response.'}",
        )

    # Backfill domainExpansion from router_response if LLM omitted it
    if (
        not parsed_report.get("domainExpansion")
        and router_response.sub_queries is not None
        and router_response.domain_vocabulary_mapping is not None
    ):
        sq = router_response.sub_queries
        dvm = router_response.domain_vocabulary_mapping
        parsed_report["domainExpansion"] = {
            "academicVector": sq.academic_literature,
            "scripturalVector": sq.scriptural_texts,
            "manuscriptVector": sq.historical_manuscripts,
            "esotericVector": sq.esoteric_origins,
            "academicTerms": dvm.academic_terminology,
            "scripturalRootsAndStrongNumbers": dvm.scriptural_roots_and_concordance,
            "manuscriptArtifactsAndShelfmarks": dvm.manuscript_codices_and_artifacts,
            "esotericMotifIndexCodes": dvm.esoteric_folklore_motifs,
        }

    # Build lookup of real retrieved RAG chunks so only genuine scores/windows are attached
    chunk_by_url: Dict[str, Any] = {}
    chunk_by_title: Dict[str, Any] = {}
    if rag_verdict and rag_verdict.inflated_chunks:
        for chunk in rag_verdict.inflated_chunks:
            if chunk.url:
                chunk_by_url[_norm_url(chunk.url)] = chunk
            nt = _norm_key(chunk.title)
            if nt:
                chunk_by_title[nt] = chunk

    pillars_dict = parsed_report.get("pillars") or {}
    for p_key in ("academic", "historical", "scriptural", "esoteric"):
        pillar_obj = pillars_dict.get(p_key) or {}
        for src in pillar_obj.get("sources") or []:
            src["bm25Score"] = None
            src["denseVectorScore"] = None
            src["crossEncoderScore"] = None
            src["precedingTwoParagraphs"] = None
            src["followingTwoParagraphs"] = None

            matched_chunk = None
            src_url = _norm_url(src.get("onlineSourceUrl") or src.get("urlOrArchiveRef") or "")
            if src_url and src_url in chunk_by_url:
                matched_chunk = chunk_by_url[src_url]
            else:
                src_title = _norm_key(src.get("title") or "")
                if src_title in chunk_by_title:
                    matched_chunk = chunk_by_title[src_title]
                elif len(src_title) >= 12:
                    for c_title, chunk in chunk_by_title.items():
                        if src_title in c_title or c_title in src_title:
                            matched_chunk = chunk
                            break

            if matched_chunk is not None:
                src["bm25Score"] = matched_chunk.bm25_sparse_score
                src["denseVectorScore"] = matched_chunk.dense_vector_score
                src["crossEncoderScore"] = matched_chunk.cross_encoder_score
                src["precedingTwoParagraphs"] = matched_chunk.preceding_2_paragraphs or None
                src["followingTwoParagraphs"] = matched_chunk.following_2_paragraphs or None

    if (
        rag_verdict is not None
        and rag_verdict.optimization_stats is not None
        and rag_verdict.optimization_stats.total_paragraphs_fetched > 0
    ):
        stats = rag_verdict.optimization_stats
        has_real_window = any(
            c.preceding_2_paragraphs or c.following_2_paragraphs
            for c in (rag_verdict.inflated_chunks or [])
        )
        telemetry = {
            "hybridCandidatesFetched": stats.hybrid_candidates_evaluated,
            "bm25SparseWeight": 0.45,
            "denseVectorWeight": 0.55,
            "crossEncoderModel": stats.reranker_model,
            "noiseDiscardPercentage": stats.noise_discard_percentage,
            "survivingPrecisionChunks": stats.surviving_precision_chunks,
            "contextWindowRadiusParagraphs": 2 if has_real_window else 0,
        }
    else:
        telemetry = {
            "hybridCandidatesFetched": 0,
            "bm25SparseWeight": 0.45,
            "denseVectorWeight": 0.55,
            "crossEncoderModel": None,
            "noiseDiscardPercentage": None,
            "survivingPrecisionChunks": 0,
            "contextWindowRadiusParagraphs": 0,
        }

    full_report = {
        "id": f"eval-{int(time.time() * 1000)}",
        "query": claim_text,
        "category": category,
        "timestamp": _utc_iso_now(),
        "searchOptimizationTelemetry": telemetry,
        **parsed_report,
    }

    return {
        "report": full_report,
        "router_data": router_response.model_dump(),
        "rag_verdict": rag_verdict.model_dump() if rag_verdict else None,
    }
