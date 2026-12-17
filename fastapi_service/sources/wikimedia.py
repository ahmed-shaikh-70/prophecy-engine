import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from ..evidence_broker import broker_fetch_json, broker_gather_bounded
from ..schemas import RagDocument
from .base import (
    ADAPTER_BACKOFF,
    ADAPTER_RETRIES,
    MAX_API_JSON_BYTES,
    AdapterOutcome,
    build_ordered_paragraphs,
    classify_error_status,
    get_contact_headers,
    make_rag_document,
    strip_jats_and_html,
)

logger = logging.getLogger(__name__)

# Stop Wikipedia extracts before trailing boilerplate sections.
_WIKI_TRAILING_SECTION_RE = re.compile(
    r"\n==+\s*(?:See also|References|External links|Further reading|Notes|Bibliography|Citations|Sources)\s*==+.*",
    flags=re.IGNORECASE | re.DOTALL,
)
_WIKI_SECTION_HEADER_RE = re.compile(r"^\s*==+\s*(.+?)\s*==+\s*$", flags=re.MULTILINE)
_WIKISOURCE_NOISE_RE = re.compile(
    r"<(?:div|table|span)[^>]*class=[\"'][^\"']*(?:ws-noexport|headertemplate|noprint|mw-editsection|toc|navbox|sisterproject)[^\"']*[\"'][^>]*>.*?</(?:div|table|span)>",
    flags=re.IGNORECASE | re.DOTALL,
)
_REF_SUP_RE = re.compile(
    r"<sup[^>]*class=[\"'][^\"']*reference[^\"']*[\"'][^>]*>.*?</sup>",
    flags=re.IGNORECASE | re.DOTALL,
)


def _clean_wikipedia_extract(text: str, max_chars: int = 18000) -> str:
    """Trim trailing References/See Also sections and clean MediaWiki section headers."""
    if not text:
        return ""
    trimmed = _WIKI_TRAILING_SECTION_RE.sub("", text)
    trimmed = _WIKI_SECTION_HEADER_RE.sub(r"\n\n\1:\n", trimmed)
    return trimmed[:max_chars].strip()


def _extract_wikisource_parse_text(parse_data: Dict[str, Any], max_chars: int = 18000) -> str:
    """Extract clean readable text from MediaWiki action=parse prop=text HTML output."""
    parse_obj = (parse_data or {}).get("parse") or {}
    raw_html = parse_obj.get("text")
    if isinstance(raw_html, dict):
        raw_html = raw_html.get("*") or ""
    if not raw_html or not isinstance(raw_html, str):
        return ""
    cleaned = _WIKISOURCE_NOISE_RE.sub(" ", raw_html)
    cleaned = _REF_SUP_RE.sub("", cleaned)
    plain = strip_jats_and_html(cleaned)
    return plain[:max_chars].strip()


_WIKI_DISAMBIG_TITLE_RE = re.compile(r"\(disambiguation\)\s*$", flags=re.IGNORECASE)
_WIKI_DISAMBIG_BODY_RE = re.compile(r"\b(?:may|can)\s+refer\s+to\s*:", flags=re.IGNORECASE)


def _is_disambiguation(title: str, extract: str = "") -> bool:
    if _WIKI_DISAMBIG_TITLE_RE.search(title or ""):
        return True
    if extract and _WIKI_DISAMBIG_BODY_RE.search(extract[:260]):
        return True
    return False


def _parse_wikimedia_search_hits(data: Dict[str, Any], *, limit: int = 4) -> List[Dict[str, Any]]:
    """Parse action=query list=search hits preserving relevance order and skipping disambiguation stubs."""
    hits = ((data or {}).get("query") or {}).get("search") or []
    out: List[Dict[str, Any]] = []
    for item in hits:
        if not isinstance(item, dict):
            continue
        pageid = item.get("pageid")
        title = (item.get("title") or "").strip()
        if pageid is None or not title:
            continue
        snippet = strip_jats_and_html(item.get("snippet") or "")
        if _is_disambiguation(title, snippet):
            continue
        out.append(
            {
                "pageid": int(pageid),
                "title": title,
                "snippet": snippet,
            }
        )
        if len(out) >= limit:
            break
    return out


def _build_wikimedia_url(host: str, title: str, fullurl: Optional[str] = None) -> str:
    if fullurl and str(fullurl).startswith(("http://", "https://")):
        return str(fullurl).strip()
    slug = quote(title.replace(" ", "_"), safe="/():,-._~")
    return f"https://{host}/wiki/{slug}"


def _parse_wikimedia_extracts(
    extracts_data: Dict[str, Any],
    *,
    host: str,
) -> Dict[int, Tuple[str, str, str]]:
    """Return mapping pageid -> (title, fullurl, extract_text) from batched extracts response."""
    pages = ((extracts_data or {}).get("query") or {}).get("pages") or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    parsed: Dict[int, Tuple[str, str, str]] = {}
    for pg in pages:
        if not isinstance(pg, dict) or pg.get("missing"):
            continue
        pid = pg.get("pageid")
        if pid is None:
            continue
        title = (pg.get("title") or "").strip()
        fullurl = _build_wikimedia_url(host, title, pg.get("fullurl"))
        extract = (pg.get("extract") or "").strip()
        parsed[int(pid)] = (title, fullurl, extract)
    return parsed


async def search_wikimedia_async(
    query: str,
    pillar: str = "General",
    *,
    host: str = "en.wikipedia.org",
    source_name: Optional[str] = None,
    origin: Optional[str] = None,
    source_type: Optional[str] = None,
    limit: int = 4,
    timeout: float = 5.0,
) -> AdapterOutcome:
    """
    Parameterised MediaWiki adapter supporting both Wikipedia and Wikisource.
    1. action=query list=search to get top pageids
    2. Batched action=query prop=extracts|info explaintext=1 exintro=1 (+ full article extract for top Wikipedia hit)
    3. For Wikisource pages with empty extract, fall back to action=parse prop=text
    Never raises; returns AdapterOutcome with honest contentGranularity.
    """
    is_wikisource = "wikisource" in host.lower()
    display_source = source_name or ("Wikisource" if is_wikisource else "Wikipedia")
    adapter_origin = origin or ("wikisource" if is_wikisource else "wikipedia")
    doc_source_type = source_type or ("primary_text" if is_wikisource else "encyclopedia")

    clean_q = (query or "").strip()
    if not clean_q:
        return AdapterOutcome(source=display_source, adapter=adapter_origin, status="empty")

    api_url = f"https://{host}/w/api.php"
    headers = get_contact_headers()

    try:
        req_limit = max(1, min(limit, 8))
        search_data = await broker_fetch_json(
            api_url,
            params={
                "action": "query",
                "list": "search",
                "srsearch": clean_q,
                "srlimit": min(req_limit + 2, 10),
                "srnamespace": 0,
                "format": "json",
                "formatversion": 2,
            },
            headers=headers,
            timeout=timeout,
            max_bytes=MAX_API_JSON_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )
        hits = _parse_wikimedia_search_hits(search_data or {}, limit=req_limit)
        if not hits:
            return AdapterOutcome(source=display_source, adapter=adapter_origin, status="empty")

        page_ids = [str(h["pageid"]) for h in hits]

        # Batched intro extracts for all hits + full-article extract for the #1 hit on Wikipedia
        batch_coro = broker_fetch_json(
            api_url,
            params={
                "action": "query",
                "prop": "extracts|info",
                "inprop": "url",
                "explaintext": 1,
                "exintro": 1,
                "exlimit": len(page_ids),
                "pageids": "|".join(page_ids),
                "format": "json",
                "formatversion": 2,
            },
            headers=headers,
            timeout=timeout,
            max_bytes=MAX_API_JSON_BYTES,
            retries=ADAPTER_RETRIES,
            backoff_factor=ADAPTER_BACKOFF,
        )

        if not is_wikisource and page_ids:
            top_full_coro = broker_fetch_json(
                api_url,
                params={
                    "action": "query",
                    "prop": "extracts|info",
                    "inprop": "url",
                    "explaintext": 1,
                    "pageids": page_ids[0],
                    "format": "json",
                    "formatversion": 2,
                },
                headers=headers,
                timeout=timeout,
                max_bytes=MAX_API_JSON_BYTES,
                retries=0,
                backoff_factor=ADAPTER_BACKOFF,
            )
            batch_res, top_full_res = await broker_gather_bounded(
                [batch_coro, top_full_coro],
                max_concurrency=2,
                return_exceptions=True,
            )
            if isinstance(batch_res, BaseException):
                raise batch_res
            extract_map = _parse_wikimedia_extracts(batch_res or {}, host=host)
            if not isinstance(top_full_res, BaseException) and isinstance(top_full_res, dict):
                full_map = _parse_wikimedia_extracts(top_full_res, host=host)
                for pid, (t, u, ext) in full_map.items():
                    if ext and len(ext) > len(extract_map.get(pid, ("", "", ""))[2]):
                        extract_map[pid] = (t, u, ext)
        else:
            batch_res = await batch_coro
            extract_map = _parse_wikimedia_extracts(batch_res or {}, host=host)

        # Wikisource fallback: pages with empty extracts use action=parse prop=text
        if is_wikisource:
            empty_pids = [
                h["pageid"]
                for h in hits
                if len((extract_map.get(h["pageid"]) or ("", "", ""))[2].strip()) < 60
            ][:3]
            if empty_pids:
                async def _parse_one(pid: int) -> Tuple[int, str]:
                    pdata = await broker_fetch_json(
                        api_url,
                        params={
                            "action": "parse",
                            "pageid": pid,
                            "prop": "text",
                            "disableeditsection": 1,
                            "disabletoc": 1,
                            "format": "json",
                            "formatversion": 2,
                        },
                        headers=headers,
                        timeout=timeout,
                        max_bytes=MAX_API_JSON_BYTES,
                        retries=0,
                        backoff_factor=ADAPTER_BACKOFF,
                    )
                    return pid, _extract_wikisource_parse_text(pdata or {})

                parsed_outcomes = await broker_gather_bounded(
                    [_parse_one(pid) for pid in empty_pids],
                    max_concurrency=3,
                    return_exceptions=True,
                )
                for outcome in parsed_outcomes:
                    if isinstance(outcome, tuple):
                        pid, parsed_text = outcome
                        if parsed_text:
                            prev_t, prev_u, _ = extract_map.get(pid, ("", "", ""))
                            extract_map[pid] = (prev_t, prev_u, parsed_text)

        docs: List[RagDocument] = []
        for hit in hits:
            pid = hit["pageid"]
            title, fullurl, raw_extract = extract_map.get(
                pid, (hit["title"], _build_wikimedia_url(host, hit["title"]), "")
            )
            title = title or hit["title"]
            fullurl = fullurl or _build_wikimedia_url(host, title)
            if not is_wikisource and _is_disambiguation(title, raw_extract):
                continue

            cleaned_body = (
                raw_extract if is_wikisource else _clean_wikipedia_extract(raw_extract)
            )
            paragraphs = build_ordered_paragraphs(cleaned_body)[:30]
            granularity = "full_text"

            if not paragraphs and hit["snippet"]:
                paragraphs = build_ordered_paragraphs(hit["snippet"], min_len=15)
                granularity = "snippet"

            doc = make_rag_document(
                source=display_source,
                title=title,
                url=fullurl,
                paragraphs=paragraphs,
                pillar=pillar,
                content_granularity=granularity,  # type: ignore[arg-type]
                source_type=doc_source_type,
                origin=adapter_origin,
                authors=f"{display_source} contributors",
                venue=display_source,
                extra_meta={"pageid": pid},
            )
            if doc is not None:
                docs.append(doc)

        status = "ok" if docs else "empty"
        return AdapterOutcome(
            source=display_source,
            adapter=adapter_origin,
            status=status,  # type: ignore[arg-type]
            documents=docs,
        )
    except Exception as exc:
        status = classify_error_status(exc)
        logger.warning("%s async adapter %s: %s", display_source, status, exc)
        return AdapterOutcome(
            source=display_source,
            adapter=adapter_origin,
            status=status,
            documents=[],
            error=str(exc),
        )


async def search_wikipedia_async(
    query: str,
    pillar: str = "General",
    *,
    limit: int = 4,
    timeout: float = 5.0,
) -> AdapterOutcome:
    """Search English Wikipedia via the parameterised MediaWiki adapter."""
    return await search_wikimedia_async(
        query,
        pillar=pillar,
        host="en.wikipedia.org",
        source_name="Wikipedia",
        origin="wikipedia",
        source_type="encyclopedia",
        limit=limit,
        timeout=timeout,
    )


async def search_wikisource_async(
    query: str,
    pillar: str = "Scriptural/Classical Texts",
    *,
    limit: int = 4,
    timeout: float = 5.5,
) -> AdapterOutcome:
    """Search English Wikisource via the parameterised MediaWiki adapter (with parse fallback)."""
    return await search_wikimedia_async(
        query,
        pillar=pillar,
        host="en.wikisource.org",
        source_name="Wikisource",
        origin="wikisource",
        source_type="primary_text",
        limit=limit,
        timeout=timeout,
    )
