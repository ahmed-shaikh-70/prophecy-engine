import logging
import re
import unicodedata
from typing import Any, Dict, List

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
    validate_ia_identifier,
)

logger = logging.getLogger(__name__)

# Lucene reserved syntax characters on archive.org advancedsearch
_LUCENE_SPECIAL_RE = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')
_LUCENE_BOOL_RE = re.compile(r"\b(AND|OR|NOT)\b")


def _escape_lucene_query(query: str) -> str:
    """
    Escape Lucene syntax characters and neutralize boolean operators so arbitrary
    user prompts never cause query parse errors on Internet Archive advancedsearch.
    """
    cleaned = unicodedata.normalize("NFKC", query or "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    escaped = _LUCENE_SPECIAL_RE.sub(r"\\\1", cleaned)
    escaped = _LUCENE_BOOL_RE.sub(lambda m: m.group(1).lower(), escaped)
    return escaped.strip()


def _flatten_field(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, list):
        return ", ".join(str(x).strip() for x in val if x is not None and str(x).strip())
    return str(val).strip()


def _parse_internet_archive_docs(
    data: Dict[str, Any],
    pillar: str = "Historical Manuscripts",
) -> List[RagDocument]:
    """
    Parse Internet Archive advancedsearch JSON metadata into metadata-granularity RagDocuments.
    Never downloads _djvu.txt full texts.
    """
    items = ((data or {}).get("response") or {}).get("docs") or []
    docs: List[RagDocument] = []

    for item in items:
        if not isinstance(item, dict):
            continue
        identifier = validate_ia_identifier(item.get("identifier"))
        raw_title = item.get("title")
        title = clean_title(
            raw_title[0] if isinstance(raw_title, list) and raw_title else str(raw_title or "")
        )
        if not identifier or not title:
            continue

        authors = _flatten_field(item.get("creator"))
        year = extract_year(item.get("year"))
        publisher = _flatten_field(item.get("publisher"))
        subjects = _flatten_field(item.get("subject"))
        raw_desc = item.get("description")
        if isinstance(raw_desc, list):
            desc_str = "\n\n".join(str(d) for d in raw_desc if d)
        else:
            desc_str = str(raw_desc or "")
        clean_desc = strip_jats_and_html(desc_str)

        paragraphs = build_ordered_paragraphs(clean_desc) if clean_desc else []
        if not paragraphs:
            meta_parts = [title]
            if authors:
                meta_parts.append(f"Creator: {authors}")
            if year:
                meta_parts.append(f"Year: {year}")
            if publisher:
                meta_parts.append(f"Publisher: {publisher}")
            if subjects:
                meta_parts.append(f"Subjects: {subjects[:220]}")
            paragraphs = [". ".join(meta_parts).strip() + "."]
        elif subjects:
            # Keep subject metadata available as a short trailing line when useful
            subj_clean = subjects[:220].strip()
            if subj_clean and subj_clean.lower() not in paragraphs[0].lower():
                paragraphs = paragraphs[:6] + [f"Archive subjects: {subj_clean}."]

        doc = make_rag_document(
            source="Internet Archive",
            title=title,
            url=f"https://archive.org/details/{identifier}",
            paragraphs=paragraphs[:8],
            pillar=pillar,
            content_granularity="metadata",
            source_type="archive_metadata",
            origin="internet_archive",
            authors=authors,
            year=year,
            venue=publisher or "Internet Archive",
            extra_meta={"identifier": identifier},
        )
        if doc is not None:
            docs.append(doc)

    return docs


async def search_internet_archive_async(
    query: str,
    pillar: str = "Historical Manuscripts",
    *,
    limit: int = 5,
    timeout: float = DEFAULT_ADAPTER_TIMEOUT,
) -> AdapterOutcome:
    """
    Async Internet Archive metadata-only search via advancedsearch.php.
    Escapes Lucene syntax; never fetches _djvu.txt OCR blobs.
    """
    escaped = _escape_lucene_query(query)
    if not escaped:
        return AdapterOutcome(source="Internet Archive", adapter="internet_archive", status="empty")

    try:
        params = [
            ("q", f"({escaped}) AND mediatype:texts"),
            ("fl[]", "identifier"),
            ("fl[]", "title"),
            ("fl[]", "creator"),
            ("fl[]", "year"),
            ("fl[]", "description"),
            ("fl[]", "subject"),
            ("fl[]", "publisher"),
            ("rows", str(max(1, min(limit, 8)))),
            ("page", "1"),
            ("output", "json"),
        ]
        data = await broker_fetch_json(
            "https://archive.org/advancedsearch.php",
            params=params,
            headers=get_contact_headers(),
            timeout=timeout,
            max_bytes=MAX_API_JSON_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )
        docs = _parse_internet_archive_docs(data or {}, pillar=pillar)
        return AdapterOutcome(
            source="Internet Archive",
            adapter="internet_archive",
            status="ok" if docs else "empty",
            documents=docs,
        )
    except Exception as exc:
        status = classify_error_status(exc)
        logger.warning("Internet Archive async adapter %s: %s", status, exc)
        return AdapterOutcome(
            source="Internet Archive",
            adapter="internet_archive",
            status=status,
            documents=[],
            error=str(exc),
        )
