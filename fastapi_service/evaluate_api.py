import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from google.genai import types

from . import storage
from .citation_registry import register_report_citations
from .config import get_genai_client, get_model_chain, log_gemini_usage, with_retry
from .evidence_broker import broker_gather_bounded
from .grounding import normalize_unicode_text, titles_match_strict, verify_verbatim_quote
from .rag import run_evaluation_pipeline, run_evaluation_pipeline_async
from .rate_limit import limiter
from .router import build_default_expansion, build_default_sub_queries, route_intent
from .schemas import (
    BriefingRequest,
    EvaluateRequest,
    GroundedBriefingLLMOutput,
    ProphecyReportLLMOutput,
    RagDocument,
)
from .search_adapters import search_all_adapters_async
from .search_api import live_search_async

logger = logging.getLogger(__name__)

router = APIRouter()

_EVALUATE_CACHE_TTL_SECONDS = 900
_BRIEFING_CACHE_TTL_SECONDS = 600
_STREAM_HEARTBEAT_SECONDS = 15.0
_BRIEFING_MAX_OUTPUT_TOKENS = 2048
_EVALUATE_MAX_OUTPUT_TOKENS = 8192

_DEFAULT_SYNC_RAG_PIPELINE = run_evaluation_pipeline
_DEFAULT_ASYNC_RAG_PIPELINE = run_evaluation_pipeline_async


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _norm_key(text: str) -> str:
    return normalize_unicode_text(text)


def _norm_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _sanitize_http_url(url: Optional[str]) -> Optional[str]:
    raw = (url or "").strip()
    if not raw:
        return None
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return None
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return raw
    return None


def _format_sse(event_name: str, payload: Any) -> str:
    import json

    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _briefing_cache_key(query: str) -> str:
    norm = _norm_key(query)
    return f"sources:{norm or query.strip().lower()}"


def _evaluate_cache_key(claim_text: str, category: str, run_rag: bool) -> str:
    norm_claim = _norm_key(claim_text) or claim_text.strip().lower()
    norm_cat = _norm_key(category) or category.strip().lower()
    return f"{norm_claim}||{norm_cat}||{bool(run_rag)}"


def _chunk_rank(chunk: Any) -> Tuple[float, float, float, float]:
    return (
        float(getattr(chunk, "cross_encoder_score", 0.0) or 0.0),
        float(getattr(chunk, "hybrid_rrf_score", 0.0) or 0.0),
        float(getattr(chunk, "dense_vector_score", 0.0) or 0.0),
        float(getattr(chunk, "bm25_sparse_score", 0.0) or 0.0),
    )


def _chunk_body_text(chunk: Any) -> str:
    parts: List[str] = []
    matched = getattr(chunk, "matched_paragraph", None)
    if matched:
        parts.append(str(matched))
    for p in getattr(chunk, "preceding_2_paragraphs", None) or ():
        if p:
            parts.append(str(p))
    for p in getattr(chunk, "following_2_paragraphs", None) or ():
        if p:
            parts.append(str(p))
    inflated = getattr(chunk, "inflated_window_text", None)
    if inflated:
        parts.append(str(inflated))
    return "\n".join(parts)


def _build_citation_record_from_source(src: Dict[str, Any]) -> Dict[str, Any]:
    url = _sanitize_http_url(src.get("onlineSourceUrl") or src.get("urlOrArchiveRef"))
    return {
        "id": src.get("id"),
        "title": str(src.get("title") or "").strip(),
        "authorOrSource": src.get("authorOrSource"),
        "work": src.get("work"),
        "yearOrEra": src.get("yearOrEra"),
        "pillar": src.get("pillar"),
        "tierLabel": src.get("tierLabel"),
        "stance": src.get("stance"),
        "excerpt": src.get("primaryExcerpt"),
        "url": url,
        "sourcePlatform": src.get("sourcePlatform"),
    }


def _assemble_report_summary(report: Dict[str, Any]) -> str:
    quick = str(report.get("quickKnowledgeSummary") or "").strip()
    exec_sum = str((report.get("verdict") or {}).get("executiveSummary") or "").strip()
    if exec_sum and quick and exec_sum != quick:
        combined = f"{quick}\n\n{exec_sum}"
    else:
        combined = exec_sum or quick
    return combined[:8000]


def _extract_verified_citations_from_report(
    report: Dict[str, Any],
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Collect strictly verified retrieved URLs and citation dicts from a report."""
    urls: List[str] = []
    citations: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()
    pillars = report.get("pillars") or {}
    for p_key in ("academic", "historical", "scriptural", "esoteric"):
        for src in (pillars.get(p_key) or {}).get("sources") or []:
            if not isinstance(src, dict):
                continue
            is_verified = (
                src.get("verificationStatus") == "Verified Retrieved"
                and (src.get("quoteVerified") is True or src.get("verified") is True)
            )
            if not is_verified:
                continue
            safe_u = _sanitize_http_url(
                src.get("onlineSourceUrl") or src.get("urlOrArchiveRef")
            )
            if safe_u:
                nu = _norm_url(safe_u)
                if nu not in seen_urls:
                    seen_urls.add(nu)
                    urls.append(safe_u)
                citations.append(_build_citation_record_from_source(src))
    return urls, citations


async def _fetch_briefing_sources_async(query: str) -> Dict[str, List[Dict[str, Any]]]:
    """Query live web and scholarly adapters concurrently via evidence_broker with SQLite TTL caching."""
    cache_key = _briefing_cache_key(query)
    cached = await asyncio.to_thread(storage.cache_get, "briefing", cache_key)
    if cached is not None:
        return cached

    async def _get_web() -> List[Dict[str, Any]]:
        try:
            res = await live_search_async(q=query, engine="google")
            return list(res.get("results", []) or [])
        except Exception as exc:
            logger.debug("Briefing web search failed: %s", exc)
            return []

    async def _get_scholarly() -> List[RagDocument]:
        try:
            tasks = [
                ("semantic_scholar", query, "Academic Literature"),
                ("openalex", query, "Academic Literature"),
                ("google_books", query, "Books & Treatises"),
                ("crossref", query, "Scholarly Articles"),
                ("internet_archive", query, "Historical Archives"),
            ]
            return await search_all_adapters_async(tasks=tasks)
        except Exception as exc:
            logger.debug("Briefing scholarly adapters failed: %s", exc)
            return []

    web_items, schol_docs = await broker_gather_bounded(
        [_get_web(), _get_scholarly()], max_concurrency=2, return_exceptions=False
    )

    google_results: List[Dict[str, Any]] = []
    seen_web_urls: set[str] = set()
    for item in (web_items or [])[:6]:
        if not isinstance(item, dict):
            continue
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

    recommended_sources: List[Dict[str, Any]] = []
    seen_schol: set[str] = set()
    for doc in schol_docs or []:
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
        await asyncio.to_thread(
            storage.cache_set,
            "briefing",
            cache_key,
            result,
            _BRIEFING_CACHE_TTL_SECONDS,
        )
    return result


def _synthesize_briefing_sync(prompt: str) -> Tuple[str, List[str], List[str]]:
    client = get_genai_client()
    if client is None:
        return "", [], []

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
                        max_output_tokens=_BRIEFING_MAX_OUTPUT_TOKENS,
                    ),
                )
            )
            log_gemini_usage("search_briefing", model_name, response)
            if getattr(response, "text", None):
                parsed = GroundedBriefingLLMOutput.model_validate_json(response.text)
                return (
                    parsed.summary.strip(),
                    [k.strip() for k in parsed.keyTakeaways if k.strip()],
                    [t.strip() for t in parsed.relatedTopics if t.strip()],
                )
        except Exception as exc:
            logger.warning("Grounded briefing synthesis (%s) failed: %s", model_name, exc)
    return "", [], []


@router.post("/api/v1/search/briefing")
@limiter.limit("15/minute")
async def fast_search_briefing(request: Request, req: BriefingRequest):
    """
    Grounded Knowledge Briefing routed exclusively through live adapters
    (SerpApi, Semantic Scholar, OpenAlex, Google Books, Crossref, Internet Archive).
    Assigns UUID briefing IDs, strips unsafe URLs, and registers verified citations + summary.
    """
    query = (req.query or "").strip()
    category = (req.category or "General Inquiry").strip()
    if len(query) < 2:
        raise HTTPException(
            status_code=400,
            detail="Please enter a valid search term (minimum 2 characters).",
        )

    briefing_id = f"briefing-{uuid.uuid4().hex}"
    fetched = await _fetch_briefing_sources_async(query)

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
                "reportId": briefing_id,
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

    prompt = f"""
You are a strictly grounded research briefing synthesizer for Prophecy Engine.
User query: "{query}"
Domain: "{category}"

Synthesize ONLY `summary`, `keyTakeaways` (3-5 bullets), and `relatedTopics` (3-4 strings) based STRICTLY on the live retrieved records below.
Do NOT invent facts, citations, or URLs not supported by these retrieved snippets.

RETRIEVED LIVE EVIDENCE:
{chr(10).join(evidence_lines)}
"""

    summary, key_takeaways, related_topics = await asyncio.to_thread(
        _synthesize_briefing_sync, prompt
    )

    if not summary:
        top_titles = [
            item["title"]
            for item in (google_results + recommended_sources)[:4]
            if item.get("title")
        ]
        summary = (
            f'Retrieved {len(google_results)} live web result(s) and {len(recommended_sources)} scholarly record(s) '
            f'for "{query}", including: {"; ".join(top_titles)}.'
        )
        key_takeaways = [
            f"{item['title']} ({item.get('sourceName') or item.get('type')})"
            for item in (google_results + recommended_sources)[:4]
        ]

    briefing_citations: List[Dict[str, Any]] = []
    briefing_urls: List[str] = []
    for idx, r in enumerate(google_results):
        u = r.get("url")
        if u:
            briefing_urls.append(u)
            briefing_citations.append(
                {
                    "id": f"web-{idx}",
                    "title": r.get("title") or "",
                    "sourcePlatform": r.get("sourceName"),
                    "excerpt": r.get("snippet"),
                    "url": u,
                    "pillar": "web",
                }
            )
    for idx, s in enumerate(recommended_sources):
        u = s.get("url")
        if u:
            briefing_urls.append(u)
            briefing_citations.append(
                {
                    "id": f"rec-{idx}",
                    "title": s.get("title") or "",
                    "authorOrSource": s.get("author"),
                    "work": s.get("work"),
                    "sourcePlatform": s.get("type"),
                    "excerpt": s.get("description"),
                    "url": u,
                    "pillar": "academic",
                }
            )

    if briefing_urls or summary:
        await asyncio.to_thread(
            register_report_citations,
            briefing_id,
            briefing_urls,
            briefing_citations,
            summary[:8000],
        )

    return {
        "searchResult": {
            "reportId": briefing_id,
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


def _synthesize_report_sync(prompt: str) -> Dict[str, Any]:
    client = get_genai_client()
    if client is None:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY is not configured.")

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
                        max_output_tokens=_EVALUATE_MAX_OUTPUT_TOKENS,
                    ),
                )
            )
            log_gemini_usage("evaluate_synthesis", model_name, response)
            if getattr(response, "text", None):
                return ProphecyReportLLMOutput.model_validate_json(
                    response.text
                ).model_dump()
        except Exception as exc:
            last_err = exc
            logger.warning("4-pillar synthesis (%s) failed: %s", model_name, exc)

    raise HTTPException(
        status_code=502,
        detail=f"Evaluation synthesis failed: {last_err or 'Empty model response.'}",
    )


def _apply_strict_grounding(
    parsed_report: Dict[str, Any],
    rag_verdict: Any,
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """
    Strictly match retrieved RAG chunks to synthesized pillar citations using:
    - Score-sorted chunk lists per URL and title (never overwriting higher-scoring chunks)
    - Strict Unicode title matching (`grounding.titles_match_strict`)
    - Verbatim quote verification (`grounding.verify_verbatim_quote`)
    Routes unverified or quote-mismatched leads into `pillar.unverifiedLeads`.
    Returns `(verified_urls, verified_citations)` for citation_registry.
    """
    chunks_by_url: Dict[str, List[Any]] = {}
    chunks_by_title: Dict[str, List[Any]] = {}
    all_chunks_sorted: List[Any] = []
    retrieved_url_set: set[str] = set()

    if rag_verdict and getattr(rag_verdict, "inflated_chunks", None):
        all_chunks_sorted = sorted(
            list(rag_verdict.inflated_chunks),
            key=_chunk_rank,
            reverse=True,
        )
        for chunk in all_chunks_sorted:
            safe_chunk_url = _sanitize_http_url(getattr(chunk, "url", None))
            if safe_chunk_url:
                norm_u = _norm_url(safe_chunk_url)
                retrieved_url_set.add(norm_u)
                chunks_by_url.setdefault(norm_u, []).append(chunk)
            nt = _norm_key(getattr(chunk, "title", "") or "")
            if nt:
                chunks_by_title.setdefault(nt, []).append(chunk)

    verified_urls: List[str] = []
    seen_verified_urls: set[str] = set()
    verified_citations: List[Dict[str, Any]] = []
    verified_url_set: set[str] = set()

    pillars_dict = parsed_report.get("pillars") or {}
    for p_key in ("academic", "historical", "scriptural", "esoteric"):
        pillar_obj = pillars_dict.get(p_key)
        if not isinstance(pillar_obj, dict):
            continue

        verified_sources: List[Dict[str, Any]] = []
        unverified_leads: List[Dict[str, Any]] = []

        for src in pillar_obj.get("sources") or []:
            if not isinstance(src, dict):
                continue

            src["bm25Score"] = None
            src["denseVectorScore"] = None
            src["crossEncoderScore"] = None
            src["precedingTwoParagraphs"] = None
            src["followingTwoParagraphs"] = None

            candidates: List[Any] = []
            seen_chunk_ids: set[int] = set()

            def _add_candidate(ch: Any) -> None:
                obj_id = id(ch)
                if obj_id not in seen_chunk_ids:
                    seen_chunk_ids.add(obj_id)
                    candidates.append(ch)

            for field_name in ("onlineSourceUrl", "urlOrArchiveRef"):
                cand_url = _sanitize_http_url(src.get(field_name))
                if cand_url:
                    for ch in chunks_by_url.get(_norm_url(cand_url), ()):
                        _add_candidate(ch)

            claimed_title = str(src.get("title") or "").strip()
            if claimed_title:
                norm_claimed = _norm_key(claimed_title)
                for ch in chunks_by_title.get(norm_claimed, ()):
                    _add_candidate(ch)
                for ch in all_chunks_sorted:
                    if titles_match_strict(claimed_title, getattr(ch, "title", "")):
                        _add_candidate(ch)

            candidates.sort(key=_chunk_rank, reverse=True)

            claimed_excerpt = str(src.get("primaryExcerpt") or "").strip()
            verified_chunk = None
            for cand in candidates:
                body_text = _chunk_body_text(cand)
                if verify_verbatim_quote(claimed_excerpt, body_text):
                    verified_chunk = cand
                    break

            if verified_chunk is not None:
                src["bm25Score"] = verified_chunk.bm25_sparse_score
                src["denseVectorScore"] = verified_chunk.dense_vector_score
                src["crossEncoderScore"] = verified_chunk.cross_encoder_score
                src["precedingTwoParagraphs"] = verified_chunk.preceding_2_paragraphs or None
                src["followingTwoParagraphs"] = verified_chunk.following_2_paragraphs or None
                src["verificationStatus"] = "Verified Retrieved"
                src["quoteVerified"] = True
                src["verified"] = True
                src["sourceBadge"] = "Verified Retrieved"
                matched_url = _sanitize_http_url(verified_chunk.url)
                src["onlineSourceUrl"] = matched_url
                src["urlOrArchiveRef"] = matched_url
                if matched_url:
                    nu = _norm_url(matched_url)
                    verified_url_set.add(nu)
                    if nu not in seen_verified_urls:
                        seen_verified_urls.add(nu)
                        verified_urls.append(matched_url)
                    verified_citations.append(_build_citation_record_from_source(src))
                verified_sources.append(src)
            else:
                src["verificationStatus"] = "Unverified Lead"
                src["quoteVerified"] = False
                src["verified"] = False
                src["sourceBadge"] = "Unverified Lead"
                src["onlineSourceUrl"] = None
                src["urlOrArchiveRef"] = None
                unverified_leads.append(src)

        pillar_obj["sources"] = verified_sources
        pillar_obj["unverifiedLeads"] = unverified_leads

    for loc in parsed_report.get("physicalManuscriptLocations") or []:
        if not isinstance(loc, dict):
            continue
        inst = (loc.get("institutionName") or "").strip()
        city = (loc.get("city") or "").strip()
        country = (loc.get("country") or "").strip()
        maps_query = f"{inst} {city} {country}".strip() or "Historical Manuscript Archive"
        loc["googleMapsUrl"] = (
            f"https://www.google.com/maps/search/?api=1&query={quote_plus(maps_query)}"
        )
        scan_url = _sanitize_http_url(loc.get("digitalScanUrl"))
        if scan_url and _norm_url(scan_url) in verified_url_set:
            loc["digitalScanUrl"] = scan_url
        elif scan_url and _norm_url(scan_url) in retrieved_url_set and verified_url_set:
            loc["digitalScanUrl"] = scan_url
        else:
            loc["digitalScanUrl"] = None

    for book in parsed_report.get("recommendedBooks") or []:
        if not isinstance(book, dict):
            continue
        arch_url = _sanitize_http_url(book.get("archiveOrSearchUrl"))
        if arch_url and _norm_url(arch_url) in verified_url_set:
            book["archiveOrSearchUrl"] = arch_url
        else:
            b_title = (book.get("title") or "").strip()
            b_author = (book.get("author") or "").strip()
            book["archiveOrSearchUrl"] = (
                f"https://scholar.google.com/scholar?q={quote_plus(f'{b_title} {b_author}'.strip())}"
            )

    return verified_urls, verified_citations


async def _evaluate_claim_core_async(
    claim_text: str,
    category: str,
    run_rag: bool,
    on_stage: Optional[Callable[[str, str], Awaitable[None]]] = None,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
) -> Dict[str, Any]:
    """Core async 4-pillar epistemic evaluation with SQLite caching, RAG grounding, and strict verification."""

    async def _emit_stage(stage: str, message: str) -> None:
        if on_stage is not None:
            await on_stage(stage, message)

    async def _abort_if_disconnected() -> None:
        if is_disconnected is not None and await is_disconnected():
            raise asyncio.CancelledError("Client disconnected")

    cache_key = _evaluate_cache_key(claim_text, category, run_rag)
    cached = await asyncio.to_thread(storage.cache_get, "evaluate", cache_key)
    if cached is not None:
        await _emit_stage("cache", "Returning cached 4-pillar epistemic dossier...")
        cached_report = cached.get("report") or {}
        cached_report_id = cached_report.get("id")
        if cached_report_id:
            cached_urls, cached_citations = _extract_verified_citations_from_report(
                cached_report
            )
            cached_summary = _assemble_report_summary(cached_report)
            if cached_urls or cached_citations or cached_summary:
                await asyncio.to_thread(
                    register_report_citations,
                    cached_report_id,
                    cached_urls,
                    cached_citations,
                    cached_summary,
                )
        return cached

    if get_genai_client() is None:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY is not configured.")

    await _abort_if_disconnected()
    await _emit_stage(
        "routing", "Analyzing claim intent & generating cross-linguistic vectors..."
    )
    router_response = await asyncio.to_thread(route_intent, claim_text)
    effective_sub_queries = router_response.sub_queries or build_default_sub_queries(
        claim_text
    )
    effective_expansion = (
        router_response.domain_vocabulary_mapping or build_default_expansion(claim_text)
    )

    await _abort_if_disconnected()
    rag_verdict = None
    if run_rag:
        await _emit_stage(
            "rag",
            "Querying primary cuneiform, scriptural corpora & academic databases...",
        )
        try:
            if run_evaluation_pipeline_async is not _DEFAULT_ASYNC_RAG_PIPELINE:
                rag_verdict = await run_evaluation_pipeline_async(
                    claim_text,
                    effective_sub_queries,
                    synthesize_verdict=False,
                )
            elif run_evaluation_pipeline is not _DEFAULT_SYNC_RAG_PIPELINE:
                rag_verdict = await asyncio.to_thread(
                    run_evaluation_pipeline,
                    claim_text,
                    effective_sub_queries,
                    False,
                )
            else:
                rag_verdict = await run_evaluation_pipeline_async(
                    claim_text,
                    effective_sub_queries,
                    synthesize_verdict=False,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Ephemeral RAG stage skipped due to error: %s", exc)

    await _abort_if_disconnected()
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
RETRIEVED GROUNDING CONTEXT (CITE RELEVANT CHUNKS BELOW BY EXACT TITLE, EXACT VERBATIM EXCERPT, & URL; NEVER INVENT OR FABRICATE URLs):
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
   - When citing a retrieved `[CHUNK i]` passage above, use its exact `title`, exact verbatim `primaryExcerpt` substring from the passage, and `URL` in `onlineSourceUrl`. NEVER invent, guess, or fabricate URLs — if a source is not from a retrieved chunk above, set `onlineSourceUrl` and `urlOrArchiveRef` to null.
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

    await _emit_stage(
        "synthesis",
        "Synthesizing 4-pillar cross-evaluation, historical timeline & strict hierarchy audit...",
    )
    parsed_report = await asyncio.to_thread(_synthesize_report_sync, prompt)

    await _abort_if_disconnected()
    await _emit_stage(
        "grounding",
        "Auditing citation provenance, verbatim quotes, manuscript URLs & retrieval telemetry...",
    )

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

    verified_urls, verified_citations = _apply_strict_grounding(
        parsed_report, rag_verdict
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

    report_id = f"eval-{uuid.uuid4().hex}"
    full_report = {
        "id": report_id,
        "query": claim_text,
        "category": category,
        "timestamp": _utc_iso_now(),
        "searchOptimizationTelemetry": telemetry,
        **parsed_report,
    }

    assembled_summary = _assemble_report_summary(full_report)
    if verified_urls or verified_citations or assembled_summary:
        await asyncio.to_thread(
            register_report_citations,
            report_id,
            verified_urls,
            verified_citations,
            assembled_summary,
        )

    result_payload = {
        "report": full_report,
        "router_data": router_response.model_dump(),
        "rag_verdict": rag_verdict.model_dump() if rag_verdict else None,
    }
    await asyncio.to_thread(
        storage.cache_set,
        "evaluate",
        cache_key,
        result_payload,
        _EVALUATE_CACHE_TTL_SECONDS,
    )
    return result_payload


@router.post("/api/v1/evaluate")
@limiter.limit("10/minute")
async def evaluate_claim(request: Request, req: EvaluateRequest):
    """Unified 4-Pillar Epistemic Evaluation combining Intent Routing, Ephemeral RAG, and Honest Telemetry."""
    claim_text = (req.claim or req.query or "").strip()
    category = (req.category or "Occult History").strip()

    if len(claim_text) < 3:
        raise HTTPException(
            status_code=400, detail="Please provide a valid query (minimum 3 characters)."
        )

    return await _evaluate_claim_core_async(claim_text, category, req.run_rag)


@router.post("/api/v1/evaluate/stream")
@limiter.limit("10/minute")
async def evaluate_claim_stream(request: Request, req: EvaluateRequest):
    """Async Server-Sent Events (SSE) stream with 15s keepalive heartbeats and disconnect cancellation."""
    claim_text = (req.claim or req.query or "").strip()
    category = (req.category or "Occult History").strip()

    if len(claim_text) < 3:
        raise HTTPException(
            status_code=400, detail="Please provide a valid query (minimum 3 characters)."
        )

    event_queue: asyncio.Queue[Optional[Tuple[str, Any]]] = asyncio.Queue()

    async def _on_stage(stage: str, message: str) -> None:
        await event_queue.put(("stage", {"stage": stage, "message": message}))

    async def _is_disconnected() -> bool:
        return await request.is_disconnected()

    async def _worker() -> None:
        try:
            payload = await _evaluate_claim_core_async(
                claim_text,
                category,
                req.run_rag,
                on_stage=_on_stage,
                is_disconnected=_is_disconnected,
            )
            await event_queue.put(("result", payload))
        except asyncio.CancelledError:
            logger.info("SSE evaluation task cancelled for query disconnect")
            raise
        except HTTPException as exc:
            await event_queue.put(("error", {"detail": exc.detail}))
        except Exception:
            logger.exception("SSE evaluation stream failed")
            await event_queue.put(
                ("error", {"detail": "Evaluation stream failed due to an internal error."})
            )
        finally:
            await event_queue.put(None)

    worker_task = asyncio.create_task(_worker())

    async def _event_generator() -> AsyncGenerator[str, None]:
        try:
            while True:
                if await request.is_disconnected():
                    worker_task.cancel()
                    break
                try:
                    item = await asyncio.wait_for(
                        event_queue.get(), timeout=_STREAM_HEARTBEAT_SECONDS
                    )
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        worker_task.cancel()
                        break
                    yield ": keepalive\n\n"
                    continue

                if item is None:
                    break
                event_name, payload = item
                yield _format_sse(event_name, payload)
        finally:
            if not worker_task.done():
                worker_task.cancel()
            try:
                await worker_task
            except (asyncio.CancelledError, Exception):
                pass

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
