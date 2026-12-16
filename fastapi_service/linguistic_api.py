import asyncio
import logging
from typing import Any, List, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from google.genai import types

from . import storage
from .config import get_genai_client, get_model_chain, log_gemini_usage, with_retry
from .evidence_broker import broker_gather_bounded
from .grounding import normalize_unicode_text
from .rate_limit import limiter
from .schemas import (
    LinguisticEvidenceSource,
    LinguisticRootItem,
    LinguisticRootsLLMOutput,
    LinguisticRootsRequest,
    LinguisticRootsResponse,
    RagDocument,
)
from .search_adapters import (
    search_all_adapters_async,
    search_crossref,
    search_google_books,
    search_internet_archive,
    search_openalex,
)

logger = logging.getLogger(__name__)

router = APIRouter()

VALID_STRATA = ("Ancient", "Historic", "Exoteric", "Archaeological")

_LINGUISTIC_CACHE_TTL_SECONDS = 900
_LINGUISTIC_MAX_OUTPUT_TOKENS = 4096

_DEFAULT_OA = search_openalex
_DEFAULT_CR = search_crossref
_DEFAULT_GB = search_google_books
_DEFAULT_IA = search_internet_archive


def _normalize_stratum(raw: str) -> str:
    low = (raw or "").strip().lower()
    for candidate in VALID_STRATA:
        if low == candidate.lower():
            return candidate
    if "archaeo" in low:
        return "Archaeological"
    if "esot" in low or "exot" in low or "occult" in low:
        return "Exoteric"
    if "histor" in low or "mediev" in low:
        return "Historic"
    return "Ancient"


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


def _norm_title_key(text: str) -> str:
    return normalize_unicode_text(text)


def _norm_url_key(url: Optional[str]) -> str:
    return (url or "").strip().rstrip("/").lower()


def _source_cache_key(query: str, lexeme: Optional[str]) -> str:
    nq = normalize_unicode_text(query) or query.strip().lower()
    nl = normalize_unicode_text(lexeme) if lexeme else ""
    return f"sources:{nq}||{nl}"


def _response_cache_key(
    query: str, lexeme: Optional[str], stratum_key: str, category: str
) -> str:
    nq = normalize_unicode_text(query) or query.strip().lower()
    nl = normalize_unicode_text(lexeme) if lexeme else ""
    ns = normalize_unicode_text(stratum_key) or stratum_key.strip().lower()
    nc = normalize_unicode_text(category) or category.strip().lower()
    return f"roots:{nq}||{nl}||{ns}||{nc}"


async def _fetch_philology_evidence_async(
    query: str, lexeme: Optional[str]
) -> List[LinguisticEvidenceSource]:
    """Query scholarly philology & archival adapters asynchronously via evidence_broker with SQLite cache."""
    cache_key = _source_cache_key(query, lexeme)
    cached = await asyncio.to_thread(storage.cache_get, "linguistic", cache_key)
    if cached is not None:
        return [
            item
            if isinstance(item, LinguisticEvidenceSource)
            else LinguisticEvidenceSource(**item)
            for item in cached
        ]

    norm_lex = normalize_unicode_text(lexeme) if lexeme else ""
    display_lex = lexeme.strip() if lexeme else ""
    search_query = (
        f"{display_lex} {query} etymology philology".strip()
        if norm_lex or display_lex
        else f"{query} etymology philology linguistics".strip()
    )

    adapter_overrides = (
        search_openalex is not _DEFAULT_OA
        or search_crossref is not _DEFAULT_CR
        or search_google_books is not _DEFAULT_GB
        or search_internet_archive is not _DEFAULT_IA
    )

    raw_docs: List[RagDocument] = []
    if not adapter_overrides:
        tasks = [
            ("openalex", search_query, "Philology & Linguistics"),
            ("crossref", search_query, "Philology & Linguistics"),
            ("google_books", search_query, "Philology & Linguistics"),
            ("internet_archive", search_query, "Philology & Linguistics"),
        ]
        try:
            raw_docs = await search_all_adapters_async(tasks=tasks)
        except Exception as exc:
            logger.debug("Philology async adapters failed: %s", exc)
            raw_docs = []
    else:
        async def _safe_sync_adapter(fn, pillar: str) -> List[RagDocument]:
            try:
                return await asyncio.to_thread(fn, search_query, pillar)
            except Exception as exc:
                logger.debug(
                    "Philology adapter %s failed: %s",
                    getattr(fn, "__name__", str(fn)),
                    exc,
                )
                return []

        batches = await broker_gather_bounded(
            [
                _safe_sync_adapter(search_openalex, "Philology & Linguistics"),
                _safe_sync_adapter(search_crossref, "Philology & Linguistics"),
                _safe_sync_adapter(search_google_books, "Philology & Linguistics"),
                _safe_sync_adapter(search_internet_archive, "Philology & Linguistics"),
            ],
            max_concurrency=4,
            return_exceptions=False,
        )
        for batch in batches:
            raw_docs.extend(batch)

    seen_keys: set[str] = set()
    sources: List[LinguisticEvidenceSource] = []
    for doc in raw_docs:
        meta = doc.metadata or {}
        title = str(meta.get("title") or "").strip()
        safe_url = _sanitize_http_url(str(meta.get("url") or ""))
        snippet = (doc.paragraphs[0] if doc.paragraphs else doc.content or "").strip()[
            :360
        ]
        if not title or not snippet:
            continue
        dedupe_key = _norm_url_key(safe_url) or _norm_title_key(title)
        if not dedupe_key or dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        sources.append(
            LinguisticEvidenceSource(
                title=title,
                url=safe_url,
                source=doc.source,
                snippet=snippet,
            )
        )
        if len(sources) >= 8:
            break

    if sources:
        await asyncio.to_thread(
            storage.cache_set,
            "linguistic",
            cache_key,
            [s.model_dump() for s in sources],
            _LINGUISTIC_CACHE_TTL_SECONDS,
        )
    return sources


def _synthesize_linguistic_roots_sync(
    prompt: str,
) -> Optional[List[LinguisticRootItem]]:
    client = get_genai_client()
    if client is None:
        return None

    for model_name in get_model_chain(prefer_reasoning=False):
        try:
            response = with_retry(
                lambda m=model_name: client.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=LinguisticRootsLLMOutput,
                        temperature=0.2,
                        max_output_tokens=_LINGUISTIC_MAX_OUTPUT_TOKENS,
                    ),
                )
            )
            log_gemini_usage("linguistic_roots", model_name, response)
            if getattr(response, "text", None):
                parsed = LinguisticRootsLLMOutput.model_validate_json(response.text)
                if parsed.roots:
                    return [
                        LinguisticRootItem(
                            term=item.term,
                            stratum=_normalize_stratum(item.stratum),
                            period=item.period,
                            rootEtymology=item.rootEtymology,
                            originalMeaning=item.originalMeaning,
                            modernDriftMeaning=item.modernDriftMeaning,
                            driftDelta=item.driftDelta,
                            scholarQuery=item.scholarQuery
                            or f"{item.term} etymology philology",
                        )
                        for item in parsed.roots
                    ]
        except Exception as exc:
            logger.warning("Linguistic roots (%s) failed: %s", model_name, exc)
    return None


@router.post("/api/v1/linguistic-roots", response_model=LinguisticRootsResponse)
@limiter.limit("15/minute")
async def analyze_linguistic_roots(request: Request, req: LinguisticRootsRequest):
    """
    Diachronic Philology & Grounded Root Recovery across 4 strata:
    Ancient, Historic, Exoteric, and Archaeological.
    """
    query = req.query.strip()
    lexeme = req.lexeme.strip() if req.lexeme and req.lexeme.strip() else None
    stratum_key = (req.stratum or "all").strip()
    category = (req.category or "Occult History").strip()

    resp_cache_key = _response_cache_key(query, lexeme, stratum_key, category)
    cached_resp = await asyncio.to_thread(
        storage.cache_get, "linguistic", resp_cache_key
    )
    if cached_resp is not None:
        return (
            cached_resp
            if isinstance(cached_resp, LinguisticRootsResponse)
            else LinguisticRootsResponse(**cached_resp)
        )

    if get_genai_client() is None:
        raise HTTPException(
            status_code=503,
            detail="Linguistic root synthesis unavailable: Gemini API is not configured or failed.",
        )

    evidence_sources = await _fetch_philology_evidence_async(query, lexeme)

    evidence_block = ""
    if evidence_sources:
        lines = [
            f"[{idx}] {ev.title} ({ev.source}): {ev.snippet}"
            for idx, ev in enumerate(evidence_sources, 1)
        ]
        evidence_block = (
            "\nRETRIEVED PHILOLOGICAL & ARCHIVAL EXCERPTS (GROUND YOUR ANALYSIS IN THESE WHERE APPLICABLE):\n"
            + "\n".join(lines)
            + "\n"
        )

    focus_line = (
        f'Focus specifically on the term/lexeme "{lexeme}" within the context of "{query}".'
        if lexeme
        else f'Identify the 4 most foundational root terms and concepts for "{query}"—one for each stratum (Ancient, Historic, Exoteric, Archaeological).'
    )
    prompt = f"""
You are a diachronic philologist and comparative historical linguist for Prophecy Engine.
Investigation topic: "{query}"
Disciplinary domain: "{category}"
{focus_line}
{evidence_block}
Return 4 scholarly linguistic root entries in `roots`, covering the strata:
- "Ancient" (earliest attested Semitic/Greek/Sumerian/Sanskrit/etc. root meaning at that time)
- "Historic" (classical/medieval commentarial or historiographic meaning)
- "Exoteric" (liturgical, folkloric, or grimoire shift)
- "Archaeological" (material epigraphic/inscriptional usage)

For EVERY item provide:
- `term`: the specific word, triliteral root, Strong's ID, or technical lexeme
- `stratum`: EXACTLY one of "Ancient", "Historic", "Exoteric", "Archaeological"
- `period`: historical date range or epoch
- `rootEtymology`: language family, script, or concordance lineage
- `originalMeaning`: what the term actually meant in its contemporaneous period (zero vagueness)
- `modernDriftMeaning`: how later generations, esotericists, or popular summaries distorted or literalized it
- `driftDelta`: concise qualitative semantic-shift label ONLY (e.g., "Lexical Broadening", "Literalization", "Esoteric Reinterpretation", "Contextual Reframing") — NEVER fabricate or invent numeric percentages!
- `scholarQuery`: concise search query for Google Scholar verification
"""

    roots = await asyncio.to_thread(_synthesize_linguistic_roots_sync, prompt)
    if not roots:
        raise HTTPException(
            status_code=503,
            detail="Linguistic root synthesis unavailable: Gemini API is not configured or failed.",
        )

    if stratum_key.lower() != "all":
        target = _normalize_stratum(stratum_key)
        filtered = [r for r in roots if r.stratum.lower() == target.lower()]
        if filtered:
            roots = filtered

    source_label = "gemini-grounded" if evidence_sources else "gemini-ungrounded"
    result = LinguisticRootsResponse(
        query=query,
        lexeme=lexeme,
        source=source_label,
        roots=roots,
        evidenceSources=evidence_sources,
    )
    await asyncio.to_thread(
        storage.cache_set,
        "linguistic",
        resp_cache_key,
        result.model_dump(),
        _LINGUISTIC_CACHE_TTL_SECONDS,
    )
    return result
