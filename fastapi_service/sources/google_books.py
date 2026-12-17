import logging
from typing import Any, Dict, List

from ..config import get_google_books_api_key
from ..evidence_broker import broker_fetch_json
from ..schemas import RagDocument
from .base import (
    ADAPTER_BACKOFF,
    ADAPTER_RETRIES,
    DEFAULT_ADAPTER_TIMEOUT,
    MAX_API_JSON_BYTES,
    AdapterOutcome,
    build_ordered_paragraphs,
    classify_error_status,
    clean_title,
    extract_year,
    get_contact_headers,
    make_rag_document,
    strip_jats_and_html,
)

logger = logging.getLogger(__name__)


def is_google_books_enabled() -> bool:
    """Google Books is optional and enabled only when GOOGLE_BOOKS_API_KEY is set."""
    return bool(get_google_books_api_key())


def _parse_google_books_docs(
    data: Dict[str, Any],
    pillar: str = "Historical Manuscripts",
) -> List[RagDocument]:
    docs: List[RagDocument] = []
    for item in (data or {}).get("items") or []:
        if not isinstance(item, dict):
            continue
        vol = item.get("volumeInfo") or {}
        title = clean_title(vol.get("title") or "")
        if not title:
            continue

        desc = strip_jats_and_html(vol.get("description") or "")
        snippet = strip_jats_and_html((item.get("searchInfo") or {}).get("textSnippet") or "")

        if desc:
            paragraphs = build_ordered_paragraphs(desc)
            granularity = "abstract"
        elif snippet:
            paragraphs = build_ordered_paragraphs(snippet, min_len=15)
            granularity = "snippet"
        else:
            continue

        authors = ", ".join(str(a).strip() for a in (vol.get("authors") or [])[:6] if a)
        publisher = clean_title(vol.get("publisher") or "") or "Google Books"
        year = extract_year(vol.get("publishedDate"))
        info_link = (vol.get("infoLink") or vol.get("canonicalVolumeLink") or "").strip()

        doc = make_rag_document(
            source="Google Books",
            title=title,
            url=info_link,
            paragraphs=paragraphs,
            pillar=pillar,
            content_granularity=granularity,  # type: ignore[arg-type]
            source_type="book",
            origin="google_books",
            authors=authors,
            year=year,
            venue=publisher,
        )
        if doc is not None:
            docs.append(doc)
    return docs


async def search_google_books_async(
    query: str,
    pillar: str = "Historical Manuscripts",
    *,
    limit: int = 5,
    timeout: float = DEFAULT_ADAPTER_TIMEOUT,
) -> AdapterOutcome:
    """Optional Google Books adapter; no-op unless GOOGLE_BOOKS_API_KEY is configured."""
    gb_key = get_google_books_api_key()
    clean_q = (query or "").strip()
    if not gb_key or not clean_q:
        return AdapterOutcome(source="Google Books", adapter="google_books", status="empty")

    try:
        data = await broker_fetch_json(
            "https://www.googleapis.com/books/v1/volumes",
            params={
                "q": clean_q,
                "maxResults": max(1, min(limit, 8)),
                "key": gb_key,
            },
            headers=get_contact_headers(),
            timeout=timeout,
            max_bytes=MAX_API_JSON_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )
        docs = _parse_google_books_docs(data or {}, pillar=pillar)
        return AdapterOutcome(
            source="Google Books",
            adapter="google_books",
            status="ok" if docs else "empty",
            documents=docs,
        )
    except Exception as exc:
        status = classify_error_status(exc)
        logger.warning("Google Books async adapter %s: %s", status, exc)
        return AdapterOutcome(
            source="Google Books",
            adapter="google_books",
            status=status,
            documents=[],
            error=str(exc),
        )
