import logging
import re
import unicodedata
import xml.etree.ElementTree as ET
from typing import List

from ..evidence_broker import broker_fetch_text
from ..schemas import RagDocument
from .base import (
    ADAPTER_BACKOFF,
    ADAPTER_RETRIES,
    DEFAULT_ADAPTER_TIMEOUT,
    MAX_XML_BYTES,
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

_ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}
_ARXIV_OPERATORS = frozenset({"and", "or", "andnot", "not"})
_ARXIV_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "are",
        "was",
        "were",
        "what",
        "does",
        "did",
        "how",
        "why",
        "who",
        "when",
        "where",
        "about",
        "with",
        "from",
        "that",
        "this",
        "into",
        "is",
        "in",
        "of",
        "on",
        "to",
        "a",
        "an",
        "say",
    }
)
_UNSAFE_XML_DECL_RE = re.compile(r"<!(?:DOCTYPE|ENTITY)\b", flags=re.IGNORECASE)


def _escape_arxiv_query(query: str, max_terms: int = 6) -> str:
    """
    Safely escape a free-text query into an arXiv API `search_query` expression.
    Strips Lucene/arXiv operators and special syntax characters so user punctuation
    can never break the Atom endpoint.
    """
    normalized = unicodedata.normalize("NFKC", query or "").strip()
    raw_tokens = re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)?", normalized)
    seen: set[str] = set()
    terms: List[str] = []

    for tok in raw_tokens:
        low = tok.lower()
        if low in _ARXIV_OPERATORS or low in _ARXIV_STOPWORDS:
            continue
        if len(tok) < 2:
            continue
        if low in seen:
            continue
        seen.add(low)
        # Quote hyphenated tokens so arXiv treats them as a phrase rather than minus operator
        safe_tok = f'"{tok}"' if "-" in tok else tok
        terms.append(f"all:{safe_tok}")
        if len(terms) >= max_terms:
            break

    if not terms and raw_tokens:
        fallback = [t for t in raw_tokens if t.lower() not in _ARXIV_OPERATORS][:max_terms]
        terms = [f"all:{t}" for t in fallback if t]

    return " AND ".join(terms)


def _parse_arxiv_atom(xml_text: str, pillar: str = "Academic Literature") -> List[RagDocument]:
    """Parse arXiv Atom XML into abstract-granularity RagDocuments via stdlib ElementTree."""
    if not xml_text or not xml_text.strip():
        return []
    if _UNSAFE_XML_DECL_RE.search(xml_text[:4096]):
        logger.warning("Rejected arXiv XML containing DOCTYPE/ENTITY declaration")
        return []

    root = ET.fromstring(xml_text)
    docs: List[RagDocument] = []

    for entry in root.findall("atom:entry", _ATOM_NS):
        raw_id = (entry.findtext("atom:id", default="", namespaces=_ATOM_NS) or "").strip()
        raw_title = (entry.findtext("atom:title", default="", namespaces=_ATOM_NS) or "").strip()
        raw_summary = (entry.findtext("atom:summary", default="", namespaces=_ATOM_NS) or "").strip()
        published = (entry.findtext("atom:published", default="", namespaces=_ATOM_NS) or "").strip()
        doi = _clean_doi(entry.findtext("arxiv:doi", default="", namespaces=_ATOM_NS))

        title = clean_title(raw_title)
        if not title or title.lower() == "error":
            continue

        # Prefer canonical https://arxiv.org/abs/... link
        doc_url = ""
        if raw_id.startswith(("http://", "https://")):
            doc_url = re.sub(r"^http://arxiv\.org/", "https://arxiv.org/", raw_id)
        if not doc_url:
            for link in entry.findall("atom:link", _ATOM_NS):
                href = (link.attrib.get("href") or "").strip()
                if link.attrib.get("rel") == "alternate" and href.startswith(("http://", "https://")):
                    doc_url = re.sub(r"^http://arxiv\.org/", "https://arxiv.org/", href)
                    break

        authors = ", ".join(
            [
                (au.findtext("atom:name", default="", namespaces=_ATOM_NS) or "").strip()
                for au in entry.findall("atom:author", _ATOM_NS)[:6]
                if (au.findtext("atom:name", default="", namespaces=_ATOM_NS) or "").strip()
            ]
        )
        year = extract_year(published)
        summary_clean = re.sub(r"\s+", " ", raw_summary).strip()
        paragraphs = build_ordered_paragraphs(summary_clean)

        doc = make_rag_document(
            source="arXiv",
            title=title,
            url=doc_url,
            paragraphs=paragraphs,
            pillar=pillar,
            content_granularity="abstract",
            source_type="preprint",
            origin="arxiv",
            authors=authors,
            year=year,
            doi=doi,
            venue="arXiv",
        )
        if doc is not None:
            docs.append(doc)

    return docs


async def search_arxiv_async(
    query: str,
    pillar: str = "Academic Literature",
    *,
    limit: int = 5,
    timeout: float = DEFAULT_ADAPTER_TIMEOUT,
) -> AdapterOutcome:
    """
    Async arXiv Atom XML search (one request per user query, bounded XML bytes,
    escaped query, abstract granularity).
    """
    search_query = _escape_arxiv_query(query)
    if not search_query:
        return AdapterOutcome(source="arXiv", adapter="arxiv", status="empty")

    try:
        xml_text = await broker_fetch_text(
            "https://export.arxiv.org/api/query",
            params={
                "search_query": search_query,
                "start": 0,
                "max_results": max(1, min(limit, 8)),
                "sortBy": "relevance",
                "sortOrder": "descending",
            },
            headers=get_contact_headers({"Accept": "application/atom+xml, application/xml"}),
            timeout=timeout,
            max_bytes=MAX_XML_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )
        docs = _parse_arxiv_atom(xml_text, pillar=pillar)
        return AdapterOutcome(
            source="arXiv",
            adapter="arxiv",
            status="ok" if docs else "empty",
            documents=docs,
        )
    except Exception as exc:
        status = classify_error_status(exc)
        logger.warning("arXiv async adapter %s: %s", status, exc)
        return AdapterOutcome(
            source="arXiv",
            adapter="arxiv",
            status=status,
            documents=[],
            error=str(exc),
        )
