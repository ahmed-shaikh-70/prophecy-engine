import json
import logging
import queue
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from google.genai import types

from .citation_registry import register_report_citations
from .config import get_genai_client, get_model_chain, with_retry
from .http_retry import get_cached_domain_result, set_cached_domain_result
from .rag import run_evaluation_pipeline
from .rate_limit import limiter
from .router import build_default_expansion, build_default_sub_queries, route_intent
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

logger = logging.getLogger(__name__)

router = APIRouter()


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _norm_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _sanitize_http_url(url: Optional[str]) -> Optional[str]:
    raw = (url or "").strip()
    if not raw:
        return None
    parsed = urlsplit(raw)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return raw
    return None


def _briefing_report_id(query: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")
    return f"search-{slug}"


def _format_sse(event_name: str, payload: Any) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


def _fetch_briefing_sources(query: str) -> Dict[str, List[Dict[str, Any]]]:
    """Query live web and scholarly adapters in parallel with TTL caching and zero synthetic/unsafe URLs."""
    cached = get_cached_domain_result("briefing", query)
    if cached is not None:
        return cached

    google_results: List[Dict[str, Any]] = []
    recommended_sources: List[Dict[str, Any]] = []

    def _get_web():
        try:
            return live_search(q=query, engine="google").get("results", [])
        except Exception as exc:
            logger.debug("Briefing web search failed: %s", exc)
            return []

    def _safe_adapter(fn, pillar: str) -> List[RagDocument]:
        try:
            return fn(query, pillar)
        except Exception as exc:
            logger.debug(
                "Briefing adapter %s failed: %s",
                getattr(fn, "__name__", str(fn)),
                exc,
            )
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
            safe_url = _sanitize_http_url(item.get("url"))
            title = (item.get("title") or "").strip()
            if not safe_url or not title or _norm_url(safe_url) in seen_web_urls:
                continue
            seen_web_urls.add(_norm_url(safe_url))
            google_results.append(
                {
                    "title": title,
                    "url": safe_url,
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
            safe_url = _sanitize_http_url(str(meta.get("url") or ""))
            dedupe_key = _norm_url(safe_url or "") or _norm_key(title)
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
                    "url": safe_url,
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
    Strips unsafe URLs and registers live citation ownership server-side.
    """
    query = (req.query or "").strip()
    category = (req.category or "General Inquiry").strip()
    if len(query) < 2:
        raise HTTPException(
            status_code=400, detail="Please enter a valid search term (minimum 2 characters)."
        )

    fetched = _fetch_briefing_sources(query)

    google_results: List[Dict[str, Any]] = []
    for item in fetched.get("googleResults", []):
        safe_url = _sanitize_http_url(item.get("url"))
        if safe_url:
            google_results.append({**item, "url": safe_url})

    recommended_sources: List[Dict[str, Any]] = []
    for item in fetched.get("recommendedSources", []):
        safe_url = _sanitize_http_url(item.get("url"))
        recommended_sources.append({**item, "url": safe_url})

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

    briefing_urls = [
        u
        for u in (
            [r["url"] for r in google_results]
            + [s["url"] for s in recommended_sources if s.get("url")]
        )
        if u
    ]
    if briefing_urls:
        register_report_citations(_briefing_report_id(query), briefing_urls)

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
                logger.warning("Grounded briefing synthesis (%s) failed: %s", model_name, exc)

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


def _extract_verified_urls_from_payload(payload: Dict[str, Any]) -> List[str]:
    """Collect verified retrieved URLs from a cached or synthesized evaluation payload."""
    urls: List[str] = []
    report = payload.get("report") or {}
    pillars = report.get("pillars") or {}
    for p_key in ("academic", "historical", "scriptural", "esoteric"):
        for src in (pillars.get(p_key) or {}).get("sources") or []:
            if src.get("verificationStatus") == "Verified Retrieved":
                safe_u = _sanitize_http_url(src.get("onlineSourceUrl") or src.get("urlOrArchiveRef"))
                if safe_u:
                    urls.append(safe_u)
    rag_verdict = payload.get("rag_verdict") or {}
    for chunk in rag_verdict.get("inflated_chunks") or []:
        safe_u = _sanitize_http_url(chunk.get("url"))
        if safe_u:
            urls.append(safe_u)
    return urls


def _evaluate_claim_core(
    claim_text: str,
    category: str,
    run_rag: bool,
    on_stage: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, Any]:
    """Core 4-pillar epistemic evaluation with TTL caching, RAG grounding, and strict citation verification."""

    def _emit_stage(stage: str, message: str) -> None:
        if on_stage is not None:
            on_stage(stage, message)

    cache_key = f"{claim_text}||{category}||{run_rag}"
    cached = get_cached_domain_result("evaluate", cache_key)
    if cached is not None:
        _emit_stage("cache", "Returning cached 4-pillar epistemic dossier...")
        cached_report_id = (cached.get("report") or {}).get("id")
        if cached_report_id:
            cached_urls = _extract_verified_urls_from_payload(cached)
            if cached_urls:
                register_report_citations(cached_report_id, cached_urls)
        return cached

    client = get_genai_client()
    if client is None:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY is not configured.")

    _emit_stage("routing", "Analyzing claim intent & generating cross-linguistic vectors...")
    router_response = route_intent(claim_text)
    effective_sub_queries = router_response.sub_queries or build_default_sub_queries(claim_text)
    effective_expansion = (
        router_response.domain_vocabulary_mapping or build_default_expansion(claim_text)
    )

    rag_verdict = None
    if run_rag:
        _emit_stage(
            "rag",
            "Querying primary cuneiform, scriptural corpora & academic databases...",
        )
        try:
            rag_verdict = run_evaluation_pipeline(
                claim_text,
                effective_sub_queries,
                synthesize_verdict=False,
            )
        except Exception as exc:
            logger.warning("Ephemeral RAG stage skipped due to error: %s", exc)

    rag_context_block = ""
    if rag_verdict:
        chunk_blocks: List[str] = []
        if rag_verdict.inflated_chunks:
            for idx, chunk in enumerate(rag_verdict.inflated_chunks[:8], 1):
                chunk_url = _sanitize_http_url(chunk.url) or "N/A"
                chunk_blocks.append(
                    f"[CHUNK {idx}]\n"
                    f"Title: {chunk.title}\n"
                    f"Source: {chunk.source} | Pillar: {chunk.pillar} | URL: {chunk_url}\n"
                    f"{chunk.inflated_window_text}"
                )
        elif rag_verdict.context_used:
            for idx, ctx in enumerate(rag_verdict.context_used[:6], 1):
                chunk_blocks.append(f"[CHUNK {idx}]\n{ctx}")

        if chunk_blocks:
            joined = "\n\n---\n\n".join(chunk_blocks)
            rag_context_block = f"""
RETRIEVED GROUNDING CONTEXT (CITE RELEVANT CHUNKS BELOW BY EXACT TITLE & URL; NEVER INVENT OR FABRICATE URLs):
{joined}

RAG TELEMETRY NOTE:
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
   - Leave `digitalScanUrl` null unless it comes verbatim from a `[CHUNK i]` URL above.

3. 4-PILLAR VERIFICATION:
   - Populate `pillars` (`academic`, `historical`, `scriptural`, `esoteric`), each with `stanceSummary`, `confidenceScore` (0-100), `evidenceStatus`, `keyFindings`, and `sources`.
   - For each source include: `id`, `pillar`, `tier` (1=Primary/Peer-reviewed, 2=Classical Scholarly, 3=Secondary/Historiography, 4=Folkloric/Occult), `tierLabel`, `title`, `authorOrSource`, `yearOrEra`, `work`, `manuscriptOrCatalogId`, `primaryExcerpt`, `surroundingContext`, `extendedContextWindow`, `stance` (Supports | Refutes | Provides Context | Debunked), `onlineSourceUrl`, `sourcePlatform`, `methodologyOrProvenance`, and `physicalLocationId`.
   - When citing a retrieved `[CHUNK i]` passage above, use its exact `title` and `URL` in `onlineSourceUrl`. NEVER invent, guess, or fabricate URLs — if a source is not from a retrieved chunk above, set `onlineSourceUrl` and `urlOrArchiveRef` to null.
   - Do NOT invent `bm25Score`, `denseVectorScore`, `crossEncoderScore`, `precedingTwoParagraphs`, or `followingTwoParagraphs` — leave them unset (null); real retrieval telemetry is attached by the backend pipeline.

4. DOMAIN-SPECIFIC QUERY EXPANSION:
   - Populate `domainExpansion` with `academicVector`, `scripturalVector`, `manuscriptVector`, `esotericVector`, `academicTerms`, `scripturalRootsAndStrongNumbers`, `manuscriptArtifactsAndShelfmarks`, and `esotericMotifIndexCodes`.

5. VERDICT & ENUM CONSTRAINTS:
   - `verdict.epistemologicalStance`: one of "Unverifiable Metaphysical Claim", "Scientifically Proven", "Historically Debunked", "Allegorical / Symbolic", "Scripturally Supported", "Syncretic Origin", "Archaeological Ambiguity".
   - `verdict.confidenceLabel`: one of "Very High", "High", "Moderate", "Inconclusive", "Metaphysical Boundary".
   - `verdict.falsifiabilityStatus`: one of "Empirically Falsifiable", "Historically Testable", "Unverifiable Metaphysical", "Partially Testable Archeological".

6. RECOMMENDED BOOKS, TIMELINE, ETYMOLOGY & COUNTERARGUMENTS:
   - `recommendedBooks`: 3 to 5 books across `era` ("Early Classical Scholar" | "Modern Academic Scholar"). Set `archiveOrSearchUrl` to null unless copied verbatim from a retrieved `[CHUNK i]` URL above.
   - `timeline`: chronological nodes with `yearOrEra`, `eraOrder` (integer), `title`, `civilizationOrTradition`, `description`, `keyArtifactOrManuscript`, `evolutionVector`.
   - `etymologyAndLinguisticRoots`: rootTerm, language, literalMeaning, historicalDrift.
   - `criticalCounterarguments` and `openScholarlyQuestions`.
   - Only cite real, historically documented manuscripts, shelfmarks, and repositories.
"""

    _emit_stage(
        "synthesis",
        "Synthesizing 4-pillar cross-evaluation, historical timeline & strict hierarchy audit...",
    )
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
            logger.warning("4-pillar synthesis (%s) failed: %s", model_name, exc)

    if parsed_report is None:
        raise HTTPException(
            status_code=502,
            detail=f"Evaluation synthesis failed: {last_err or 'Empty model response.'}",
        )

    _emit_stage(
        "grounding",
        "Auditing citation provenance, manuscript URLs & retrieval telemetry...",
    )

    # Backfill domainExpansion from effective router/default vectors if omitted
    if not parsed_report.get("domainExpansion"):
        parsed_report["domainExpansion"] = {
            "academicVector": effective_sub_queries.academic_literature,
            "scripturalVector": effective_sub_queries.scriptural_texts,
            "manuscriptVector": effective_sub_queries.historical_manuscripts,
            "esotericVector": effective_sub_queries.esoteric_origins,
            "academicTerms": effective_expansion.academic_terminology,
            "scripturalRootsAndStrongNumbers": effective_expansion.scriptural_roots_and_concordance,
            "manuscriptArtifactsAndShelfmarks": effective_expansion.manuscript_codices_and_artifacts,
            "esotericMotifIndexCodes": effective_expansion.esoteric_folklore_motifs,
        }

    # Build lookup of real retrieved RAG chunks for strict citation grounding
    retrieved_url_set: set[str] = set()
    chunk_by_url: Dict[str, Any] = {}
    chunk_by_title: Dict[str, Any] = {}
    verified_urls: List[str] = []

    if rag_verdict and rag_verdict.inflated_chunks:
        for chunk in rag_verdict.inflated_chunks:
            safe_chunk_url = _sanitize_http_url(chunk.url)
            if safe_chunk_url:
                norm_u = _norm_url(safe_chunk_url)
                retrieved_url_set.add(norm_u)
                chunk_by_url[norm_u] = chunk
                verified_urls.append(safe_chunk_url)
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
            for field_name in ("onlineSourceUrl", "urlOrArchiveRef"):
                cand_url = _sanitize_http_url(src.get(field_name))
                if cand_url and _norm_url(cand_url) in chunk_by_url:
                    matched_chunk = chunk_by_url[_norm_url(cand_url)]
                    break

            if matched_chunk is None:
                src_title = _norm_key(src.get("title") or "")
                if src_title and src_title in chunk_by_title:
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
                src["verificationStatus"] = "Verified Retrieved"
                matched_url = _sanitize_http_url(matched_chunk.url)
                src["onlineSourceUrl"] = matched_url
                if matched_url:
                    src["urlOrArchiveRef"] = matched_url
                    verified_urls.append(matched_url)
                elif _sanitize_http_url(src.get("urlOrArchiveRef")):
                    src["urlOrArchiveRef"] = None
            else:
                src["verificationStatus"] = "Unverified (Model Memory)"
                src["onlineSourceUrl"] = None
                src["urlOrArchiveRef"] = None

    for loc in parsed_report.get("physicalManuscriptLocations") or []:
        inst = (loc.get("institutionName") or "").strip()
        city = (loc.get("city") or "").strip()
        country = (loc.get("country") or "").strip()
        maps_query = f"{inst} {city} {country}".strip()
        loc["googleMapsUrl"] = (
            f"https://www.google.com/maps/search/?api=1&query={quote_plus(maps_query)}"
        )
        scan_url = _sanitize_http_url(loc.get("digitalScanUrl"))
        if scan_url and _norm_url(scan_url) in retrieved_url_set:
            loc["digitalScanUrl"] = scan_url
            verified_urls.append(scan_url)
        else:
            loc["digitalScanUrl"] = None

    for book in parsed_report.get("recommendedBooks") or []:
        arch_url = _sanitize_http_url(book.get("archiveOrSearchUrl"))
        if arch_url and _norm_url(arch_url) in retrieved_url_set:
            book["archiveOrSearchUrl"] = arch_url
            verified_urls.append(arch_url)
        else:
            b_title = (book.get("title") or "").strip()
            b_author = (book.get("author") or "").strip()
            book["archiveOrSearchUrl"] = (
                f"https://scholar.google.com/scholar?q={quote_plus(f'{b_title} {b_author}'.strip())}"
            )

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

    report_id = f"eval-{int(time.time() * 1000)}"
    full_report = {
        "id": report_id,
        "query": claim_text,
        "category": category,
        "timestamp": _utc_iso_now(),
        "searchOptimizationTelemetry": telemetry,
        **parsed_report,
    }

    if verified_urls:
        register_report_citations(report_id, verified_urls)

    result_payload = {
        "report": full_report,
        "router_data": router_response.model_dump(),
        "rag_verdict": rag_verdict.model_dump() if rag_verdict else None,
    }
    set_cached_domain_result("evaluate", cache_key, result_payload)
    return result_payload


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

    return _evaluate_claim_core(claim_text, category, req.run_rag)


@router.post("/api/v1/evaluate/stream")
@limiter.limit("10/minute")
def evaluate_claim_stream(request: Request, req: EvaluateRequest):
    """Server-Sent Events (SSE) stream of 4-Pillar Epistemic Evaluation stages and final dossier."""
    claim_text = (req.claim or req.query or "").strip()
    category = (req.category or "Occult History").strip()

    if len(claim_text) < 3:
        raise HTTPException(
            status_code=400, detail="Please provide a valid query (minimum 3 characters)."
        )

    event_queue: queue.Queue[Optional[Tuple[str, Any]]] = queue.Queue()

    def _on_stage(stage: str, message: str) -> None:
        event_queue.put(("stage", {"stage": stage, "message": message}))

    def _worker() -> None:
        try:
            payload = _evaluate_claim_core(
                claim_text,
                category,
                req.run_rag,
                on_stage=_on_stage,
            )
            event_queue.put(("result", payload))
        except HTTPException as exc:
            event_queue.put(("error", {"detail": exc.detail}))
        except Exception as exc:
            logger.exception("SSE evaluation stream failed")
            event_queue.put(("error", {"detail": str(exc)}))
        finally:
            event_queue.put(None)

    threading.Thread(target=_worker, daemon=True).start()

    def _event_generator():
        while True:
            item = event_queue.get()
            if item is None:
                break
            event_name, payload = item
            yield _format_sse(event_name, payload)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
