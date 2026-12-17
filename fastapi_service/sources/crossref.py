import logging
from typing import Any, Dict, List

from ..config import get_contact_email, get_crossref_mailto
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
    strip_jats_and_html,
)

logger = logging.getLogger(__name__)


def _extract_crossref_year(item: Dict[str, Any]) -> str:
    for key in ("issued", "published-print", "published-online", "created"):
        part_obj = item.get(key)
        if isinstance(part_obj, dict):
            date_parts = part_obj.get("date-parts")
            if isinstance(date_parts, list) and date_parts and isinstance(date_parts[0], list) and date_parts[0]:
                yr = extract_year(date_parts[0][0])
                if yr:
                    return yr
    return ""


def _parse_crossref_docs(data: Dict[str, Any], pillar: str = "Historical Manuscripts") -> List[RagDocument]:
    """
    Parse Crossref works JSON into RagDocuments.
    - Strips JATS tags from abstracts -> contentGranularity='abstract'.
    - Keeps abstract-less works as contentGranularity='metadata' instead of dropping.
    """
    docs: List[RagDocument] = []
    items = ((data or {}).get("message") or {}).get("items") or []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_titles = item.get("title") or []
        title = clean_title(raw_titles[0] if isinstance(raw_titles, list) and raw_titles else str(raw_titles))
        if not title:
            continue

        authors = ", ".join(
            [
                f"{a.get('given', '')} {a.get('family', '')}".strip()
                for a in (item.get("author") or [])[:6]
                if isinstance(a, dict) and (a.get("given") or a.get("family"))
            ]
        )
        doi = _clean_doi(item.get("DOI"))
        doi_url = (item.get("URL") or "").strip() or (f"https://doi.org/{doi}" if doi else "")
        containers = item.get("container-title") or []
        venue = clean_title(containers[0] if isinstance(containers, list) and containers else "") or "Crossref Indexed Work"
        year = _extract_crossref_year(item)
        subjects = [str(s).strip() for s in (item.get("subject") or [])[:5] if s]

        raw_abstract = (item.get("abstract") or "").strip()
        cleaned_abstract = strip_jats_and_html(raw_abstract)
        paragraphs = build_ordered_paragraphs(cleaned_abstract)

        if paragraphs:
            granularity = "abstract"
        else:
            meta_parts = [title]
            if authors:
                meta_parts.append(f"By {authors}")
            if year:
                meta_parts.append(f"({year})")
            if venue:
                meta_parts.append(f"Published in {venue}")
            if subjects:
                meta_parts.append(f"Subjects: {', '.join(subjects)}")
            paragraphs = [" ".join(meta_parts).strip() + "."]
            granularity = "metadata"

        doc = make_rag_document(
            source="Crossref",
            title=title,
            url=doi_url,
            paragraphs=paragraphs,
            pillar=pillar,
            content_granularity=granularity,  # type: ignore[arg-type]
            source_type="academic_paper",
            origin="crossref",
            authors=authors,
            year=year,
            doi=doi,
            venue=venue,
        )
        if doc is not None:
            docs.append(doc)
    return docs


async def search_crossref_async(
    query: str,
    pillar: str = "Historical Manuscripts",
    *,
    limit: int = 6,
    timeout: float = DEFAULT_ADAPTER_TIMEOUT,
) -> AdapterOutcome:
    """Async Crossref works search retaining abstract-less works as metadata granularity."""
    clean_q = (query or "").strip()
    if not clean_q:
        return AdapterOutcome(source="Crossref", adapter="crossref", status="empty")

    try:
        params: Dict[str, Any] = {
            "query": clean_q,
            "rows": max(1, min(limit, 10)),
        }
        cr_mailto = get_crossref_mailto() or get_contact_email()
        if cr_mailto:
            params["mailto"] = cr_mailto

        data = await broker_fetch_json(
            "https://api.crossref.org/works",
            params=params,
            headers=get_contact_headers(),
            timeout=timeout,
            max_bytes=MAX_API_JSON_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )
        docs = _parse_crossref_docs(data or {}, pillar=pillar)
        return AdapterOutcome(
            source="Crossref",
            adapter="crossref",
            status="ok" if docs else "empty",
            documents=docs,
        )
    except Exception as exc:
        status = classify_error_status(exc)
        logger.warning("Crossref async adapter %s: %s", status, exc)
        return AdapterOutcome(
            source="Crossref",
            adapter="crossref",
            status=status,
            documents=[],
            error=str(exc),
        )
