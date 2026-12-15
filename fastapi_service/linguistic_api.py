import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from google.genai import types

from .config import get_genai_client, get_model_chain, with_retry
from .http_retry import get_cached_domain_result, set_cached_domain_result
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
    search_crossref,
    search_google_books,
    search_internet_archive,
    search_openalex,
)

logger = logging.getLogger(__name__)

router = APIRouter()

VALID_STRATA = ("Ancient", "Historic", "Exoteric", "Archaeological")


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
    parsed = urlsplit(raw)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return raw
    return None


def _norm_title_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _norm_url_key(url: Optional[str]) -> str:
    return (url or "").strip().rstrip("/").lower()


def _fetch_philology_evidence(
    query: str, lexeme: Optional[str]
) -> List[LinguisticEvidenceSource]:
    """Query scholarly philology & archival adapters in parallel with TTL caching."""
    cache_key = f"{query}||{lexeme or ''}"
    cached = get_cached_domain_result("linguistic_sources", cache_key)
    if cached is not None:
        return [
            item if isinstance(item, LinguisticEvidenceSource) else LinguisticEvidenceSource(**item)
            for item in cached
        ]

    search_query = (
        f"{lexeme} {query} etymology philology".strip()
        if lexeme
        else f"{query} etymology philology linguistics".strip()
    )

    def _safe_adapter(fn, pillar: str) -> List[RagDocument]:
        try:
            return fn(search_query, pillar)
        except Exception as exc:
            logger.debug(
                "Philology adapter %s failed: %s",
                getattr(fn, "__name__", str(fn)),
                exc,
            )
            return []

    raw_docs: List[RagDocument] = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(_safe_adapter, search_openalex, "Philology & Linguistics"),
            executor.submit(_safe_adapter, search_crossref, "Philology & Linguistics"),
            executor.submit(_safe_adapter, search_google_books, "Philology & Linguistics"),
            executor.submit(_safe_adapter, search_internet_archive, "Philology & Linguistics"),
        ]
        for fut in futures:
            raw_docs.extend(fut.result())

    seen_keys: set[str] = set()
    sources: List[LinguisticEvidenceSource] = []
    for doc in raw_docs:
        meta = doc.metadata or {}
        title = str(meta.get("title") or "").strip()
        safe_url = _sanitize_http_url(str(meta.get("url") or ""))
        snippet = (doc.paragraphs[0] if doc.paragraphs else doc.content or "").strip()[:360]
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
        set_cached_domain_result(
            "linguistic_sources",
            cache_key,
            [s.model_dump() for s in sources],
        )
    return sources


@router.post("/api/v1/linguistic-roots", response_model=LinguisticRootsResponse)
@limiter.limit("15/minute")
def analyze_linguistic_roots(request: Request, req: LinguisticRootsRequest):
    """
    Diachronic Philology & Grounded Root Recovery across 4 strata:
    Ancient, Historic, Exoteric, and Archaeological.
    """
    query = req.query.strip()
    lexeme = req.lexeme.strip() if req.lexeme and req.lexeme.strip() else None
    stratum_key = (req.stratum or "all").strip()
    category = (req.category or "Occult History").strip()

    resp_cache_key = f"{query}||{lexeme or ''}||{stratum_key}||{category}"
    cached_resp = get_cached_domain_result("linguistic_roots", resp_cache_key)
    if cached_resp is not None:
        return (
            cached_resp
            if isinstance(cached_resp, LinguisticRootsResponse)
            else LinguisticRootsResponse(**cached_resp)
        )

    client = get_genai_client()
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="Linguistic root synthesis unavailable: Gemini API is not configured or failed.",
        )

    evidence_sources = _fetch_philology_evidence(query, lexeme)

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

    roots: Optional[List[LinguisticRootItem]] = None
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
                    ),
                )
            )
            if response.text:
                parsed = LinguisticRootsLLMOutput.model_validate_json(response.text)
                if parsed.roots:
                    roots = [
                        LinguisticRootItem(
                            term=item.term,
                            stratum=_normalize_stratum(item.stratum),
                            period=item.period,
                            rootEtymology=item.rootEtymology,
                            originalMeaning=item.originalMeaning,
                            modernDriftMeaning=item.modernDriftMeaning,
                            driftDelta=item.driftDelta,
                            scholarQuery=item.scholarQuery or f"{item.term} etymology philology",
                        )
                        for item in parsed.roots
                    ]
                    break
        except Exception as exc:
            logger.warning("Linguistic roots (%s) failed: %s", model_name, exc)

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
    set_cached_domain_result("linguistic_roots", resp_cache_key, result.model_dump())
    return result
