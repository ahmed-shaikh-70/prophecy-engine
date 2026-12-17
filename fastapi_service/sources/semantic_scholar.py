import logging
from typing import Any, Dict, List

from ..config import get_semantic_scholar_api_key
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


def is_semantic_scholar_enabled() -> bool:
    """Semantic Scholar is optional and enabled only when SEMANTIC_SCHOLAR_API_KEY is set."""
    return bool(get_semantic_scholar_api_key())


def _parse_semantic_scholar_docs(
    data: Dict[str, Any],
    pillar: str = "Academic Literature",
) -> List[RagDocument]:
    docs: List[RagDocument] = []
    for item in (data or {}).get("data") or []:
        if not isinstance(item, dict):
            continue
        title = clean_title(item.get("title") or "")
        if not title:
            continue
        abstract = (item.get("abstract") or "").strip()
        paragraphs = build_ordered_paragraphs(abstract)
        if not paragraphs:
            continue

        ext_ids = item.get("externalIds") or {}
        doi = _clean_doi(ext_ids.get("DOI"))
        oa_pdf = (item.get("openAccessPdf") or {}).get("url") or ""
        authors = ", ".join(
            [a.get("name", "").strip() for a in (item.get("authors") or [])[:6] if a.get("name")]
        )
        venue = clean_title(item.get("venue") or "") or "Semantic Scholar"
        year = extract_year(item.get("year"))
        doc_url = (
            (item.get("url") or "").strip()
            or str(oa_pdf).strip()
            or (f"https://doi.org/{doi}" if doi else "")
        )

        doc = make_rag_document(
            source="Semantic Scholar",
            title=title,
            url=doc_url,
            paragraphs=paragraphs,
            pillar=pillar,
            content_granularity="abstract",
            source_type="academic_paper",
            origin="semantic_scholar",
            authors=authors,
            year=year,
            doi=doi,
            venue=venue,
        )
        if doc is not None:
            docs.append(doc)
    return docs


async def search_semantic_scholar_async(
    query: str,
    pillar: str = "Academic Literature",
    *,
    limit: int = 5,
    timeout: float = DEFAULT_ADAPTER_TIMEOUT,
) -> AdapterOutcome:
    """Optional Semantic Scholar adapter; no-op unless SEMANTIC_SCHOLAR_API_KEY is configured."""
    s2_key = get_semantic_scholar_api_key()
    clean_q = (query or "").strip()
    if not s2_key or not clean_q:
        return AdapterOutcome(source="Semantic Scholar", adapter="semantic_scholar", status="empty")

    try:
        data = await broker_fetch_json(
            "https://api.semanticscholar.org/graph/v1/paper/search",
            params={
                "query": clean_q,
                "limit": max(1, min(limit, 8)),
                "fields": "title,abstract,authors,year,venue,url,externalIds,openAccessPdf",
            },
            headers=get_contact_headers({"x-api-key": s2_key}),
            timeout=timeout,
            max_bytes=MAX_API_JSON_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )
        docs = _parse_semantic_scholar_docs(data or {}, pillar=pillar)
        return AdapterOutcome(
            source="Semantic Scholar",
            adapter="semantic_scholar",
            status="ok" if docs else "empty",
            documents=docs,
        )
    except Exception as exc:
        status = classify_error_status(exc)
        logger.warning("Semantic Scholar async adapter %s: %s", status, exc)
        return AdapterOutcome(
            source="Semantic Scholar",
            adapter="semantic_scholar",
            status=status,
            documents=[],
            error=str(exc),
        )
