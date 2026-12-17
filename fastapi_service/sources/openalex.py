import logging
from typing import Any, Dict, List, Optional

from ..config import get_contact_email, get_openalex_api_key, get_openalex_email
from ..evidence_broker import broker_fetch_json
from ..schemas import RagDocument
from .base import (
    ADAPTER_BACKOFF,
    ADAPTER_RETRIES,
    DEFAULT_ADAPTER_TIMEOUT,
    MAX_API_JSON_BYTES,
    AdapterOutcome,
    _clean_doi,
    build_ordered_paragraphs,
    classify_error_status,
    clean_title,
    extract_year,
    get_contact_headers,
    make_rag_document,
)

logger = logging.getLogger(__name__)

_OPENALEX_SELECT = (
    "id,doi,title,publication_year,authorships,primary_location,"
    "best_oa_location,open_access,abstract_inverted_index,ids"
)


def _reconstruct_openalex_abstract(inv_index: Optional[Dict[str, List[int]]]) -> str:
    """Reconstruct readable abstract prose from OpenAlex abstract_inverted_index."""
    if not isinstance(inv_index, dict) or not inv_index:
        return ""
    positioned: Dict[int, str] = {}
    for word, positions in inv_index.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            if isinstance(pos, int):
                positioned[pos] = str(word)
    if not positioned:
        return ""
    return " ".join(positioned[idx] for idx in sorted(positioned.keys()))


def _preferred_openalex_url(item: Dict[str, Any], doi: str) -> str:
    """Prefer an open-access HTTPS URL, falling back to HTTPS landing page, DOI, or HTTP URL."""
    best_oa = item.get("best_oa_location") or {}
    open_access = item.get("open_access") or {}
    primary_loc = item.get("primary_location") or {}

    oa_candidates = [
        best_oa.get("landing_page_url"),
        open_access.get("oa_url"),
        best_oa.get("pdf_url"),
    ]
    general_candidates = [
        primary_loc.get("landing_page_url"),
        f"https://doi.org/{doi}" if doi else "",
        item.get("id"),
    ]

    # 1. Prefer HTTPS open-access URLs
    for cand in oa_candidates:
        url = str(cand or "").strip()
        if url.startswith("https://"):
            return url
    # 2. Prefer HTTPS primary landing page or DOI
    for cand in general_candidates:
        url = str(cand or "").strip()
        if url.startswith("https://"):
            return url
    # 3. Fallback to any HTTP OA or primary URL
    for cand in (*oa_candidates, *general_candidates):
        url = str(cand or "").strip()
        if url.startswith("http://"):
            return url
    return ""


def _parse_openalex_docs(data: Dict[str, Any], pillar: str = "Academic Literature") -> List[RagDocument]:
    """Parse OpenAlex works JSON into RagDocuments (never scrapes landing pages)."""
    items = (data or {}).get("results") or []
    abstract_docs: List[RagDocument] = []
    metadata_docs: List[RagDocument] = []

    for item in items:
        if not isinstance(item, dict):
            continue
        title = clean_title(item.get("title") or "")
        if not title:
            continue

        ids = item.get("ids") or {}
        doi = _clean_doi(item.get("doi") or ids.get("doi"))
        primary_loc = item.get("primary_location") or {}
        source_obj = primary_loc.get("source") or {}
        venue = clean_title(source_obj.get("display_name") or "") or "OpenAlex Scholarly Index"
        year = extract_year(item.get("publication_year"))
        authors = ", ".join(
            [
                (au.get("author") or {}).get("display_name", "").strip()
                for au in (item.get("authorships") or [])[:6]
                if (au.get("author") or {}).get("display_name")
            ]
        )
        doc_url = _preferred_openalex_url(item, doi)

        abstract_text = _reconstruct_openalex_abstract(item.get("abstract_inverted_index"))
        paragraphs = build_ordered_paragraphs(abstract_text)

        if paragraphs:
            doc = make_rag_document(
                source="OpenAlex",
                title=title,
                url=doc_url,
                paragraphs=paragraphs,
                pillar=pillar,
                content_granularity="abstract",
                source_type="academic_paper",
                origin="openalex",
                authors=authors,
                year=year,
                doi=doi,
                venue=venue,
            )
            if doc is not None:
                abstract_docs.append(doc)
        else:
            parts = [title]
            if authors:
                parts.append(f"Authors: {authors}")
            if year:
                parts.append(f"Published: {year}")
            if venue:
                parts.append(f"Venue: {venue}")
            meta_line = ". ".join(parts) + "."
            doc = make_rag_document(
                source="OpenAlex",
                title=title,
                url=doc_url,
                paragraphs=[meta_line],
                pillar=pillar,
                content_granularity="metadata",
                source_type="academic_paper",
                origin="openalex",
                authors=authors,
                year=year,
                doi=doi,
                venue=venue,
            )
            if doc is not None:
                metadata_docs.append(doc)

    # Prefer abstract-bearing works; only backfill with metadata-only records if < 2 abstracts found.
    if len(abstract_docs) >= 2:
        return abstract_docs
    needed = max(0, 4 - len(abstract_docs))
    return abstract_docs + metadata_docs[:needed]


async def search_openalex_async(
    query: str,
    pillar: str = "Academic Literature",
    *,
    limit: int = 6,
    timeout: float = DEFAULT_ADAPTER_TIMEOUT,
) -> AdapterOutcome:
    """
    Async OpenAlex search (no is_oa filter, reconstructs abstract_inverted_index,
    prefers OA URL, never scrapes HTML landing pages).
    """
    clean_q = (query or "").strip()
    if not clean_q:
        return AdapterOutcome(source="OpenAlex", adapter="openalex", status="empty")

    try:
        params: Dict[str, Any] = {
            "search": clean_q,
            "per-page": max(1, min(limit, 10)),
            "select": _OPENALEX_SELECT,
        }
        oa_key = get_openalex_api_key()
        oa_email = get_openalex_email() or get_contact_email()
        if oa_key:
            params["api_key"] = oa_key
        if oa_email:
            params["mailto"] = oa_email

        data = await broker_fetch_json(
            "https://api.openalex.org/works",
            params=params,
            headers=get_contact_headers(),
            timeout=timeout,
            max_bytes=MAX_API_JSON_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )
        docs = _parse_openalex_docs(data or {}, pillar=pillar)
        return AdapterOutcome(
            source="OpenAlex",
            adapter="openalex",
            status="ok" if docs else "empty",
            documents=docs,
        )
    except Exception as exc:
        status = classify_error_status(exc)
        logger.warning("OpenAlex async adapter %s: %s", status, exc)
        return AdapterOutcome(
            source="OpenAlex",
            adapter="openalex",
            status=status,
            documents=[],
            error=str(exc),
        )
