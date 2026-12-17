import logging
from typing import Any, Dict, List, Optional, Tuple

from ..evidence_broker import broker_fetch_json, broker_fetch_text, broker_gather_bounded
from ..schemas import RagDocument
from .base import (
    ADAPTER_BACKOFF,
    ADAPTER_RETRIES,
    DEFAULT_ADAPTER_TIMEOUT,
    MAX_API_JSON_BYTES,
    MAX_XML_BYTES,
    AdapterOutcome,
    _clean_doi,
    _extract_pmc_paragraphs_from_xml,
    build_ordered_paragraphs,
    classify_error_status,
    clean_title,
    extract_year,
    get_contact_headers,
    make_rag_document,
    strip_jats_and_html,
    validate_pmcid,
)

logger = logging.getLogger(__name__)

MAX_FULLTEXT_FETCHES = 2


async def _fetch_europe_pmc_fulltext_async(
    pmcid: str,
    *,
    timeout: float = 4.5,
) -> str:
    """Async retrieve open-access full-text <p> paragraphs from Europe PMC XML."""
    norm_id = validate_pmcid(pmcid)
    if not norm_id:
        return ""
    try:
        url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{norm_id}/fullTextXML"
        xml_text = await broker_fetch_text(
            url,
            headers=get_contact_headers(),
            timeout=timeout,
            max_bytes=MAX_XML_BYTES,
            retries=0,
            backoff_factor=ADAPTER_BACKOFF,
        )
        return _extract_pmc_paragraphs_from_xml(xml_text)
    except Exception:
        return ""


def _resolve_europe_pmc_url(item: Dict[str, Any], pmcid: Optional[str], doi: str) -> str:
    if pmcid:
        return f"https://europepmc.org/article/PMC/{pmcid}"
    if doi:
        return f"https://doi.org/{doi}"
    pmid = str(item.get("pmid") or "").strip()
    if pmid.isdigit():
        return f"https://europepmc.org/article/MED/{pmid}"
    src = str(item.get("source") or "").strip()
    ext_id = str(item.get("id") or "").strip()
    if src and ext_id:
        return f"https://europepmc.org/article/{src}/{ext_id}"
    ft_urls = ((item.get("fullTextUrlList") or {}).get("fullTextUrl") or [])
    for entry in ft_urls:
        url = str((entry or {}).get("url") or "").strip()
        if url.startswith(("http://", "https://")):
            return url
    return ""


def _parse_europe_pmc_items(
    data: Dict[str, Any],
    pillar: str = "Academic Literature",
    fulltext_by_pmcid: Optional[Dict[str, str]] = None,
) -> List[RagDocument]:
    """Parse Europe PMC core search JSON (+ optional PMCID full-text map) into RagDocuments."""
    results = ((data or {}).get("resultList") or {}).get("result") or []
    ft_map = fulltext_by_pmcid or {}
    docs: List[RagDocument] = []

    for item in results:
        if not isinstance(item, dict):
            continue
        title = clean_title(item.get("title") or "")
        if not title:
            continue

        pmcid = validate_pmcid(item.get("pmcid"))
        doi = _clean_doi(item.get("doi"))
        authors = str(item.get("authorString") or "").strip().rstrip(".")
        journal_info = item.get("journalInfo") or {}
        journal = journal_info.get("journal") or {}
        venue = clean_title(
            journal.get("title") or item.get("journalTitle") or ""
        ) or "Europe PMC"
        year = extract_year(item.get("pubYear") or journal_info.get("yearOfPublication"))
        doc_url = _resolve_europe_pmc_url(item, pmcid, doi)

        full_text = ft_map.get(pmcid, "") if pmcid else ""
        if full_text:
            paragraphs = build_ordered_paragraphs(full_text)
            granularity = "full_text"
        else:
            raw_abstract = strip_jats_and_html(item.get("abstractText") or "")
            paragraphs = build_ordered_paragraphs(raw_abstract)
            if paragraphs:
                granularity = "abstract"
            else:
                meta_parts = [title]
                if authors:
                    meta_parts.append(f"Authors: {authors}")
                if year:
                    meta_parts.append(f"({year})")
                if venue:
                    meta_parts.append(f"Published in {venue}")
                paragraphs = [" ".join(meta_parts).strip() + "."]
                granularity = "metadata"

        doc = make_rag_document(
            source="Europe PMC",
            title=title,
            url=doc_url,
            paragraphs=paragraphs,
            pillar=pillar,
            content_granularity=granularity,  # type: ignore[arg-type]
            source_type="biomedical_paper",
            origin="europe_pmc",
            authors=authors,
            year=year,
            doi=doi,
            venue=venue,
            extra_meta={"pmcid": pmcid} if pmcid else None,
        )
        if doc is not None:
            docs.append(doc)

    return docs


async def search_europe_pmc_async(
    query: str,
    pillar: str = "Academic Literature",
    *,
    limit: int = 5,
    timeout: float = DEFAULT_ADAPTER_TIMEOUT,
) -> AdapterOutcome:
    """
    Async Europe PMC search (`resultType=core`), upgrading up to 2 hits with valid
    PMCIDs to full-text XML via `_fetch_europe_pmc_fulltext_async`.
    """
    clean_q = (query or "").strip()
    if not clean_q:
        return AdapterOutcome(source="Europe PMC", adapter="europe_pmc", status="empty")

    try:
        data = await broker_fetch_json(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={
                "query": clean_q,
                "resultType": "core",
                "pageSize": max(1, min(limit, 8)),
                "format": "json",
            },
            headers=get_contact_headers(),
            timeout=timeout,
            max_bytes=MAX_API_JSON_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )
        items = ((data or {}).get("resultList") or {}).get("result") or []
        if not items:
            return AdapterOutcome(source="Europe PMC", adapter="europe_pmc", status="empty")

        # Select at most 2 open-access PMCIDs for full-text XML retrieval
        oa_pmcids: List[str] = []
        fallback_pmcids: List[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            pmcid = validate_pmcid(item.get("pmcid"))
            if not pmcid:
                continue
            if str(item.get("isOpenAccess") or "").upper() == "Y":
                if pmcid not in oa_pmcids:
                    oa_pmcids.append(pmcid)
            elif pmcid not in fallback_pmcids:
                fallback_pmcids.append(pmcid)

        target_pmcids = (oa_pmcids + fallback_pmcids)[:MAX_FULLTEXT_FETCHES]
        fulltext_map: Dict[str, str] = {}

        if target_pmcids:
            async def _fetch_one(pid: str) -> Tuple[str, str]:
                return pid, await _fetch_europe_pmc_fulltext_async(pid, timeout=min(4.5, timeout))

            ft_results = await broker_gather_bounded(
                [_fetch_one(pid) for pid in target_pmcids],
                max_concurrency=MAX_FULLTEXT_FETCHES,
                return_exceptions=True,
            )
            for res in ft_results:
                if isinstance(res, tuple):
                    pid, text = res
                    if text:
                        fulltext_map[pid] = text

        docs = _parse_europe_pmc_items(data or {}, pillar=pillar, fulltext_by_pmcid=fulltext_map)
        return AdapterOutcome(
            source="Europe PMC",
            adapter="europe_pmc",
            status="ok" if docs else "empty",
            documents=docs,
        )
    except Exception as exc:
        status = classify_error_status(exc)
        logger.warning("Europe PMC async adapter %s: %s", status, exc)
        return AdapterOutcome(
            source="Europe PMC",
            adapter="europe_pmc",
            status=status,
            documents=[],
            error=str(exc),
        )
