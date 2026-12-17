import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Request

from . import llm_gateway, storage
from .citation_registry import register_report_citations
from .config import is_google_grounding_enabled
from .grounding import (
    normalize_granularity,
    normalize_unicode_text,
    normalize_url,
    sanitize_http_url,
)
from .llm_gateway import GroundingUnavailableError, LLMGatewayError
from .schemas import (
    BriefingRequest,
    CoverageEntry,
    GroundedBriefingLLMOutput,
    GroundedSourceLink,
    GroundingMetadata,
    RagDocument,
    RetrievalStatus,
    SearchBriefingEnvelope,
    SearchSource,
    UniversalSearchResponse,
)
from .sources import registry as sources_registry
from .sources.relevance import distill_query_async, ensure_min_sources

logger = logging.getLogger(__name__)

router = APIRouter()

_BRIEFING_CACHE_NAMESPACE = "v3:briefing"
_BRIEFING_CACHE_TTL_SECONDS = 600
_BRIEFING_SEARCH_DEADLINE_S = 6.0
_BRIEFING_RESCUE_DEADLINE_S = 5.0
_BRIEFING_MAX_OUTPUT_TOKENS = 8192
_MAX_SEARCH_SOURCES = 10

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_CITATION_CHIP_RE = re.compile(r"\[(\d+)\]")


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _clean_whitespace(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _briefing_cache_key(query: str) -> str:
    norm = normalize_unicode_text(query)
    return f"search:{norm or query.strip().lower()}"


def _infer_source_type(source_name: str, origin: str = "") -> str:
    low = f"{source_name} {origin}".lower()
    if "wikipedia" in low:
        return "Wikipedia"
    if "wikisource" in low:
        return "Primary text"
    if "archive" in low:
        return "Archive"
    if "book" in low:
        return "Book"
    if any(k in low for k in ("openalex", "crossref", "arxiv", "europe pmc", "semantic scholar")):
        return "Paper"
    return "Web"


def _extract_snippet_and_evidence(doc: RagDocument, granularity: str) -> Tuple[str, str]:
    """Return (ui_snippet, synthesis_evidence_text) from a retrieved RagDocument."""
    meta = doc.metadata or {}
    paragraphs = [p.strip() for p in (doc.paragraphs or []) if p and p.strip()]
    raw_content = (doc.content or "").strip()
    meta_snippet = _clean_whitespace(meta.get("snippet"))

    if paragraphs:
        ui_base = meta_snippet if len(meta_snippet) >= 120 else " ".join(paragraphs[:2])
        if granularity == "full_text":
            ev_base = "\n\n".join(paragraphs[:6])[:1800]
        elif granularity in ("abstract", "snippet"):
            ev_base = "\n\n".join(paragraphs[:3])[:1100]
        else:
            ev_base = "\n\n".join(paragraphs[:2])[:600]
    else:
        ui_base = meta_snippet or raw_content
        cap = 1800 if granularity == "full_text" else (1100 if granularity != "metadata" else 600)
        ev_base = raw_content[:cap]

    ui_snippet = _clean_whitespace(ui_base)
    if len(ui_snippet) > 560:
        ui_snippet = ui_snippet[:557].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."

    ev_text = (ev_base or ui_snippet).strip()
    return ui_snippet, ev_text


def _serialize_doc_record(doc: RagDocument) -> Optional[Dict[str, Any]]:
    meta = doc.metadata or {}
    title = _clean_whitespace(meta.get("title"))
    safe_url = sanitize_http_url(meta.get("url"))
    if not title or not safe_url:
        return None

    granularity = normalize_granularity(
        meta.get("contentGranularity"),
        is_full_text=meta.get("is_full_text"),
    )
    author_raw = meta.get("authors") or meta.get("author")
    if isinstance(author_raw, list):
        author = _clean_whitespace(", ".join(str(a) for a in author_raw if a)) or None
    else:
        author = _clean_whitespace(author_raw) or None

    raw_year = meta.get("year")
    year: Optional[Any] = None
    if isinstance(raw_year, int):
        year = raw_year
    elif raw_year is not None and str(raw_year).strip():
        year = str(raw_year).strip()

    origin = _clean_whitespace(meta.get("origin") or doc.source) or doc.source
    source_type = _clean_whitespace(meta.get("sourceType")) or _infer_source_type(doc.source, origin)
    snippet, evidence_text = _extract_snippet_and_evidence(doc, granularity)

    return {
        "title": title,
        "url": safe_url,
        "author": author,
        "year": year,
        "sourceType": source_type,
        "origin": origin,
        "contentGranularity": granularity,
        "snippet": snippet,
        "evidenceText": evidence_text,
    }


def _coerce_coverage(raw_cov: Any) -> List[CoverageEntry]:
    entries: List[CoverageEntry] = []
    if not isinstance(raw_cov, list):
        return entries
    for item in raw_cov:
        if isinstance(item, CoverageEntry):
            entries.append(item)
            continue
        if not isinstance(item, dict):
            continue
        src = _clean_whitespace(item.get("source"))
        if not src:
            continue
        status = str(item.get("status") or "error").strip().lower()
        if status not in ("ok", "empty", "timeout", "error"):
            status = "error"
        try:
            count = max(0, int(item.get("count") or 0))
        except (TypeError, ValueError):
            count = 0
        entries.append(CoverageEntry(source=src, status=status, count=count))  # type: ignore[arg-type]
    return entries


async def _retrieve_free_briefing_packet(query: str) -> Dict[str, Any]:
    """
    Plane A free-adapter retrieval with relevance gate, rescue pass, and SQLite v3 caching.
    NEVER includes or caches Google Search grounding output.
    """
    cache_key = _briefing_cache_key(query)
    cached = await asyncio.to_thread(storage.cache_get, _BRIEFING_CACHE_NAMESPACE, cache_key)
    if isinstance(cached, dict) and isinstance(cached.get("records"), list):
        return cached

    distilled = await distill_query_async(query, use_llm_for_long=True)
    search_query = distilled or query

    raw_docs, raw_coverage = await sources_registry.retrieve(
        mode="search",
        query=search_query,
        deadline_s=_BRIEFING_SEARCH_DEADLINE_S,
    )

    async def _rescue_call(rescue_query: str, deadline_s: float):
        return await sources_registry.retrieve(
            mode="rescue",
            query=rescue_query,
            deadline_s=deadline_s,
        )

    gate = await ensure_min_sources(
        query,
        raw_docs,
        raw_coverage,
        min_sources=2,
        deadline_s=_BRIEFING_RESCUE_DEADLINE_S,
        rescue_fn=_rescue_call,
    )

    records: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()
    for doc in gate.documents:
        rec = _serialize_doc_record(doc)
        if rec is None:
            continue
        nu = normalize_url(rec["url"])
        if not nu or nu in seen_urls:
            continue
        seen_urls.add(nu)
        records.append(rec)
        if len(records) >= _MAX_SEARCH_SOURCES:
            break

    if len(records) >= 2:
        retrieval_status: RetrievalStatus = "Verified"
    elif len(records) == 1:
        retrieval_status = "Limited Evidence"
    else:
        retrieval_status = "Insufficient Evidence"

    packet = {
        "records": records,
        "coverage": gate.coverage,
        "retrievalStatus": retrieval_status,
    }

    # Only cache when free adapters actually returned relevant records.
    if records:
        await asyncio.to_thread(
            storage.cache_set,
            _BRIEFING_CACHE_NAMESPACE,
            cache_key,
            packet,
            _BRIEFING_CACHE_TTL_SECONDS,
        )

    return packet


def _strip_out_of_range_chips(markdown_text: str, max_index: int) -> str:
    """Remove any fabricated [n] citation chip referencing a source index outside 1..max_index."""
    if not markdown_text:
        return ""

    def _replace(match: re.Match[str]) -> str:
        num = int(match.group(1))
        if 1 <= num <= max_index:
            return match.group(0)
        return ""

    cleaned = _CITATION_CHIP_RE.sub(_replace, markdown_text)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


def _first_sentences(text: str, max_sentences: int = 3, max_chars: int = 520) -> str:
    cleaned = _clean_whitespace(text)
    if not cleaned:
        return ""
    sentences = _SENTENCE_SPLIT_RE.split(cleaned)
    chosen: List[str] = []
    total = 0
    for sent in sentences:
        s = sent.strip()
        if not s:
            continue
        if chosen and (total + len(s) + 1 > max_chars):
            break
        chosen.append(s)
        total += len(s) + 1
        if len(chosen) >= max_sentences:
            break
    joined = " ".join(chosen) if chosen else cleaned[:max_chars]
    if len(joined) > max_chars:
        joined = joined[: max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."
    return joined


def _build_extractive_fallback(
    query: str,
    records: List[Dict[str, Any]],
) -> Tuple[str, List[str], List[str]]:
    """
    Build a genuinely useful Markdown extractive briefing directly from retrieved extracts/abstracts
    whenever Gemini synthesis fails after its failover chain. Never returns a canned count string.
    """
    sections: List[str] = [
        (
            f"> *Live AI synthesis is temporarily unavailable; this briefing for **{query}** is "
            "compiled directly from the retrieved source extracts and abstracts below.*"
        )
    ]
    takeaways: List[str] = []
    related_topics: List[str] = []
    norm_q = normalize_unicode_text(query)

    for idx, rec in enumerate(records[:5], 1):
        title = rec.get("title") or f"Source {idx}"
        origin = rec.get("origin") or rec.get("sourceType") or "Open Corpus"
        gran = rec.get("contentGranularity") or "abstract"
        gran_note = "full text extract" if gran == "full_text" else (
            "abstract" if gran == "abstract" else (
                "snippet" if gran == "snippet" else "bibliographic record"
            )
        )
        body_source = rec.get("evidenceText") or rec.get("snippet") or ""
        excerpt = _first_sentences(body_source, max_sentences=3, max_chars=520)

        meta_bits: List[str] = [origin]
        if rec.get("author"):
            meta_bits.append(str(rec["author"]))
        if rec.get("year"):
            meta_bits.append(str(rec["year"]))
        meta_line = " · ".join(meta_bits)

        if excerpt:
            sections.append(
                f"### {title} [{idx}]\n"
                f"*{meta_line} ({gran_note})*\n\n"
                f"{excerpt} [{idx}]"
            )
            lead_sentence = _first_sentences(body_source, max_sentences=1, max_chars=220)
            if lead_sentence and len(takeaways) < 4:
                takeaways.append(f"{lead_sentence} [{idx}]")
        else:
            sections.append(
                f"### {title} [{idx}]\n"
                f"*{meta_line} ({gran_note})*\n\n"
                f"Bibliographic record indexed by {origin} for \"{title}\". [{idx}]"
            )

        if (
            len(related_topics) < 4
            and normalize_unicode_text(title) != norm_q
            and len(title) <= 80
        ):
            related_topics.append(title)

    if not takeaways:
        for idx, rec in enumerate(records[:3], 1):
            title = rec.get("title") or f"Source {idx}"
            origin = rec.get("origin") or "Source"
            takeaways.append(f"Consult \"{title}\" via {origin} [{idx}] for primary details.")

    return "\n\n".join(sections), takeaways, related_topics


def _build_insufficient_summary(query: str, coverage: List[CoverageEntry]) -> str:
    checked = [c.source for c in coverage] if coverage else []
    checked_str = ", ".join(checked) if checked else "open scholarly and reference sources"
    timed_out = [c.source for c in coverage if c.status == "timeout"]
    timeout_note = (
        f" Note: {', '.join(timed_out)} timed out before responding."
        if timed_out
        else ""
    )
    return (
        f"### Insufficient Open-Corpus Evidence\n\n"
        f"No sufficiently relevant documents cleared the relevance threshold for **\"{query}\"** "
        f"across {checked_str}.{timeout_note}\n\n"
        f"No ungrounded claims or off-topic citations were padded into this briefing. "
        f"Try refining your query with specific names, historical terms, or core concepts."
    )


def _granularity_prompt_tag(granularity: str) -> str:
    if granularity == "full_text":
        return "FULL TEXT"
    if granularity == "abstract":
        return "ABSTRACT ONLY"
    if granularity == "snippet":
        return "SNIPPET ONLY"
    return "METADATA ONLY"


def _build_briefing_prompt(
    query: str,
    category: str,
    records: List[Dict[str, Any]],
    retrieval_status: RetrievalStatus,
) -> str:
    evidence_blocks: List[str] = []
    for idx, rec in enumerate(records, 1):
        gran = rec.get("contentGranularity") or "abstract"
        tag = _granularity_prompt_tag(gran)
        header_parts = [f"[{idx}] [{tag}] Title: {rec['title']}"]
        if rec.get("author"):
            header_parts.append(f"Author: {rec['author']}")
        if rec.get("year"):
            header_parts.append(f"Year: {rec['year']}")
        header_parts.append(f"Origin: {rec.get('origin') or rec.get('sourceType') or 'Open Corpus'}")
        header_parts.append(f"URL: {rec['url']}")
        body = (rec.get("evidenceText") or rec.get("snippet") or "").strip()
        evidence_blocks.append(f"{' | '.join(header_parts)}\n{body}")

    joined_evidence = "\n\n---\n\n".join(evidence_blocks)
    limited_note = (
        "\nNOTE: Only 1 relevant source passed the relevance gate (Limited Evidence). "
        "State clearly what that source covers and acknowledge the narrow evidence base.\n"
        if retrieval_status == "Limited Evidence"
        else ""
    )

    return f"""You are a rigorous, strictly grounded research briefing synthesizer.
Answer the user's question directly and thoroughly using ONLY the retrieved evidence packet below.

USER QUESTION: "{query}"
CATEGORY: "{category}"
SOURCE COUNT: {len(records)} (numbered [1] through [{len(records)}])
{limited_note}
MANDATORY RULES:
1. `summary`: Write a thorough, clear, well-structured Markdown briefing (3 to 6 short paragraphs, using concise `###` subheadings where helpful) that directly answers the user's question.
2. INLINE CITATIONS: Bind claims to the numbered sources below using inline numeric chips like `[1]`, `[2]`, `[1][3]`. ONLY cite numbers from 1 to {len(records)}. Do NOT invent URLs, DOIs, or extra source numbers.
3. STRICT EVIDENCE BOUNDARY: Every specific claim, date, mechanism, or scholarly finding MUST be supported by the retrieved text below.
   - If a source is tagged `[ABSTRACT ONLY]`, `[SNIPPET ONLY]`, or `[METADATA ONLY]`, state only what is actually present in that abstract/metadata and do NOT pretend you read the full paper.
   - If a brief piece of general context is needed to define a basic term not spelled out in the packet, explicitly mark it as "(general background)" and do NOT attach a `[n]` chip to it.
   - If the packet leaves part of the user's question unanswered, state that gap honestly.
4. `keyTakeaways`: Provide 3 to 5 crisp, factual bullet points supported by the packet (each may end with `[n]`).
5. `relatedTopics`: Provide 3 to 5 concise, relevant follow-up search topics (short phrases, 2-6 words each).

RETRIEVED EVIDENCE PACKET:
{joined_evidence}
"""


async def _maybe_run_google_grounding(
    query: str,
    has_free_sources: bool,
) -> GroundingMetadata:
    """
    Plane B optional ephemeral Google Search grounding.
    - Off by default (`ENABLE_GOOGLE_SEARCH_GROUNDING=false`).
    - When enabled and successful, returns unmodified `searchSuggestionsHtml` + display-only grounded URLs.
    - Output is NEVER cached in SQLite, NEVER registered in citation_registry, and NEVER fetched/scraped.
    """
    default_mode = "open_corpus" if has_free_sources else "none"
    if not is_google_grounding_enabled():
        return GroundingMetadata(mode=default_mode)  # type: ignore[arg-type]

    grounding_prompt = (
        f'Provide a concise, factual web-grounded supplement answering: "{query}". '
        "Summarize key established points clearly in plain prose without fabricating links."
    )
    try:
        res = await llm_gateway.grounded_text(
            prompt=grounding_prompt,
            max_output_tokens=2048,
            endpoint="search_grounding",
            role="fast",
        )
        grounded_links: List[GroundedSourceLink] = []
        for cit in res.citations:
            safe_u = sanitize_http_url(cit.url)
            if safe_u:
                grounded_links.append(GroundedSourceLink(title=cit.title, url=safe_u))

        return GroundingMetadata(
            mode="google_search",
            searchSuggestionsHtml=res.search_suggestions_html,
            fallbackReason=None,
            groundedSummary=(res.text or "").strip() or None,
            groundedSources=grounded_links,
            webSearchQueries=list(res.web_search_queries or []),
        )
    except GroundingUnavailableError as exc:
        logger.info("Google Search grounding unavailable (%s); using open corpus only.", exc.reason)
        return GroundingMetadata(
            mode=default_mode,  # type: ignore[arg-type]
            searchSuggestionsHtml=None,
            fallbackReason=exc.reason or exc.public_message,
        )
    except LLMGatewayError as exc:
        logger.warning("Google Search grounding failed (%s); using open corpus only.", exc.reason)
        return GroundingMetadata(
            mode=default_mode,  # type: ignore[arg-type]
            searchSuggestionsHtml=None,
            fallbackReason=exc.reason or exc.public_message,
        )
    except Exception as exc:
        logger.warning("Unexpected Google Search grounding error: %s", type(exc).__name__)
        return GroundingMetadata(
            mode=default_mode,  # type: ignore[arg-type]
            searchSuggestionsHtml=None,
            fallbackReason="grounding_error",
        )


@router.post("/api/v1/search/briefing", response_model=SearchBriefingEnvelope)
async def fast_search_briefing(request: Request, req: BriefingRequest) -> Dict[str, Any]:
    """
    Universal Search Briefing:
    1. Distills query and retrieves from free open-corpus adapters (`sources.registry.retrieve`).
    2. Applies absolute relevance gate + single rescue pass (`ensure_min_sources`).
    3. Synthesizes a structured Markdown briefing with inline `[n]` chips via `llm_gateway.generate_json(role='fast')`
       with extractive fallback from real abstracts/extracts if Gemini fails.
    4. Optionally attaches ephemeral Plane B Google Search grounding (never cached or registered).
    5. Registers ONLY free-adapter Tier 1/2 URLs + briefing summary in `citation_registry` for chat.
    """
    _ = request
    query = _clean_whitespace(req.query)
    category = _clean_whitespace(req.category) or "All Categories"
    if len(query) < 2:
        raise HTTPException(
            status_code=400,
            detail="Please enter a valid search term (minimum 2 characters).",
        )

    briefing_id = f"briefing-{uuid.uuid4().hex}"
    packet = await _retrieve_free_briefing_packet(query)

    raw_records: List[Dict[str, Any]] = list(packet.get("records") or [])
    coverage = _coerce_coverage(packet.get("coverage"))

    # Re-sanitize URLs defensively (including on cache reads)
    clean_records: List[Dict[str, Any]] = []
    sources: List[SearchSource] = []
    for rec in raw_records:
        safe_url = sanitize_http_url(rec.get("url"))
        title = _clean_whitespace(rec.get("title"))
        if not safe_url or not title:
            continue
        gran = normalize_granularity(rec.get("contentGranularity"))
        clean_rec = {**rec, "url": safe_url, "title": title, "contentGranularity": gran}
        clean_records.append(clean_rec)
        sources.append(
            SearchSource(
                title=title,
                url=safe_url,
                author=rec.get("author"),
                year=rec.get("year"),
                sourceType=rec.get("sourceType") or "Paper",
                origin=rec.get("origin") or "",
                contentGranularity=gran,
                snippet=rec.get("snippet") or "",
                groundingTier=None,
            )
        )

    if len(sources) >= 2:
        retrieval_status: RetrievalStatus = "Verified"
    elif len(sources) == 1:
        retrieval_status = "Limited Evidence"
    else:
        retrieval_status = "Insufficient Evidence"

    # Optional Plane B Google grounding (ephemeral; off by default)
    grounding_task = asyncio.create_task(
        _maybe_run_google_grounding(query, has_free_sources=bool(sources))
    )

    if not clean_records:
        grounding_metadata = await grounding_task
        summary = _build_insufficient_summary(query, coverage)
        response_obj = UniversalSearchResponse(
            reportId=briefing_id,
            query=query,
            category=category,
            timestamp=_utc_iso_now(),
            retrievalStatus="Insufficient Evidence",
            summary=summary,
            keyTakeaways=[],
            sources=[],
            relatedTopics=[],
            coverage=coverage,
            groundingMetadata=grounding_metadata,
        )
        return SearchBriefingEnvelope(searchResult=response_obj).model_dump()

    prompt = _build_briefing_prompt(query, category, clean_records, retrieval_status)

    summary = ""
    key_takeaways: List[str] = []
    related_topics: List[str] = []
    try:
        parsed = await llm_gateway.generate_json(
            role="fast",
            prompt=prompt,
            schema=GroundedBriefingLLMOutput,
            max_output_tokens=_BRIEFING_MAX_OUTPUT_TOKENS,
            endpoint="search_briefing",
            timeout_s=22.0,
        )
        summary = _strip_out_of_range_chips(parsed.summary or "", len(sources))
        key_takeaways = [
            _strip_out_of_range_chips(item, len(sources))
            for item in (parsed.keyTakeaways or [])
            if _clean_whitespace(item)
        ][:6]
        related_topics = [
            _clean_whitespace(topic)
            for topic in (parsed.relatedTopics or [])
            if _clean_whitespace(topic)
        ][:6]
    except LLMGatewayError as exc:
        logger.warning("Universal Search synthesis failed (%s); building extractive briefing.", exc.reason)
    except Exception as exc:
        logger.warning("Universal Search synthesis error (%s); building extractive briefing.", type(exc).__name__)

    if not summary:
        summary, key_takeaways, related_topics = _build_extractive_fallback(query, clean_records)

    grounding_metadata = await grounding_task

    # Register ONLY Plane A free-adapter URLs + summary in citation_registry (NEVER grounded URLs).
    briefing_urls: List[str] = []
    briefing_citations: List[Dict[str, Any]] = []
    for idx, src in enumerate(sources, 1):
        if not src.url:
            continue
        briefing_urls.append(src.url)
        briefing_citations.append(
            {
                "id": f"src-{idx}",
                "title": src.title,
                "authorOrSource": src.author,
                "yearOrEra": str(src.year) if src.year is not None else None,
                "sourcePlatform": src.origin or src.sourceType,
                "contentGranularity": src.contentGranularity,
                "excerpt": src.snippet,
                "url": src.url,
                "pillar": "search",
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

    response_obj = UniversalSearchResponse(
        reportId=briefing_id,
        query=query,
        category=category,
        timestamp=_utc_iso_now(),
        retrievalStatus=retrieval_status,
        summary=summary,
        keyTakeaways=key_takeaways,
        sources=sources,
        relatedTopics=related_topics,
        coverage=coverage,
        groundingMetadata=grounding_metadata,
    )
    return SearchBriefingEnvelope(searchResult=response_obj).model_dump()
