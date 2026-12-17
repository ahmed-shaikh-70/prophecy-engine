"""
Thin async-only compatibility shim over `fastapi_service.sources`.

All live retrieval now lives in `fastapi_service/sources/` (Wikimedia, OpenAlex,
Crossref, arXiv, Europe PMC, Internet Archive metadata, plus optional key-gated
Semantic Scholar and Google Books). Sync adapters, HTML landing-page scraping,
and Internet Archive `_djvu.txt` downloads have been removed.
"""

from typing import List, Optional, Sequence, Tuple

from .schemas import RagDocument, SubQueries
from .sources import (
    ADAPTER_FUNCTIONS,
    AdapterOutcome,
    _clean_doi,
    _escape_arxiv_query,
    _escape_lucene_query,
    _extract_pmc_paragraphs_from_xml,
    _fetch_europe_pmc_fulltext_async,
    _parse_arxiv_atom,
    _parse_crossref_docs,
    _parse_europe_pmc_items,
    _parse_google_books_docs,
    _parse_internet_archive_docs,
    _parse_openalex_docs,
    _parse_semantic_scholar_docs,
    _reconstruct_openalex_abstract,
    build_ordered_paragraphs,
    get_contact_headers,
    retrieve,
    search_arxiv_async,
    search_crossref_async,
    search_europe_pmc_async,
    search_google_books_async,
    search_internet_archive_async,
    search_openalex_async,
    search_semantic_scholar_async,
    search_wikimedia_async,
    search_wikipedia_async,
    search_wikisource_async,
    validate_ia_identifier,
    validate_pmcid,
)

_get_headers = get_contact_headers


async def search_all_adapters_async(
    query: Optional[str] = None,
    *,
    sub_queries: Optional[SubQueries] = None,
    pillar: str = "General",
    tasks: Optional[Sequence[Tuple[str, str, str]]] = None,
    adapters: Optional[Sequence[str]] = None,
    deadline_s: Optional[float] = None,
) -> List[RagDocument]:
    """
    Backwards-compatible async facade delegating to `fastapi_service.sources.retrieve`.
    Prefer calling `fastapi_service.sources.retrieve(...)` directly to also receive `coverage[]`.
    """
    _ = pillar
    if sub_queries is not None:
        docs, _ = await retrieve(
            mode="cross_verify",
            query=query or sub_queries.academic_literature,
            pillar_queries=sub_queries,
            deadline_s=deadline_s,
        )
        return docs

    if tasks is not None:
        selected = [name for name, _, _ in tasks if name in ADAPTER_FUNCTIONS]
        effective_q = query or next((q for _, q, _ in tasks if q), "")
        docs, _ = await retrieve(
            mode="search",
            query=effective_q,
            adapters=selected or None,
            deadline_s=deadline_s,
        )
        return docs

    if query:
        docs, _ = await retrieve(
            mode="search",
            query=query,
            adapters=adapters,
            deadline_s=deadline_s,
        )
        return docs

    return []


__all__ = [
    "AdapterOutcome",
    "_clean_doi",
    "_escape_arxiv_query",
    "_escape_lucene_query",
    "_extract_pmc_paragraphs_from_xml",
    "_fetch_europe_pmc_fulltext_async",
    "_get_headers",
    "_parse_arxiv_atom",
    "_parse_crossref_docs",
    "_parse_europe_pmc_items",
    "_parse_google_books_docs",
    "_parse_internet_archive_docs",
    "_parse_openalex_docs",
    "_parse_semantic_scholar_docs",
    "_reconstruct_openalex_abstract",
    "build_ordered_paragraphs",
    "get_contact_headers",
    "retrieve",
    "search_all_adapters_async",
    "search_arxiv_async",
    "search_crossref_async",
    "search_europe_pmc_async",
    "search_google_books_async",
    "search_internet_archive_async",
    "search_openalex_async",
    "search_semantic_scholar_async",
    "search_wikimedia_async",
    "search_wikipedia_async",
    "search_wikisource_async",
    "validate_ia_identifier",
    "validate_pmcid",
]
