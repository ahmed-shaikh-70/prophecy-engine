import html
import re
from typing import Dict, List, Optional
from urllib.parse import quote_plus

from .http_retry import get_retry_session
from .schemas import RagDocument

_HEADERS = {
    "User-Agent": "ProphecyEngine/2.0 (academic-research-evaluator; mailto:research@example.org)"
}

_ADAPTER_RETRIES = 3
_ADAPTER_BACKOFF = 0.5


def build_ordered_paragraphs(raw_body: str) -> List[str]:
    """
    Segments real fetched document text into an ordered list of genuine paragraphs
    for +/- 2 paragraph context window inflation, with zero synthetic boilerplate.
    Returns [] if no substantive text is present.
    """
    cleaned = html.unescape(raw_body or "")
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")

    raw_blocks = [
        re.sub(r"[ \t]+", " ", blk).strip()
        for blk in re.split(r"\n\s*\n+", cleaned)
        if blk and blk.strip()
    ]

    paragraphs: List[str] = []
    for block in raw_blocks:
        # Collapse single line breaks inside OCR/XML blocks
        block_text = re.sub(r"\s+", " ", block).strip()
        if not block_text:
            continue
        if len(block_text) <= 380:
            paragraphs.append(block_text)
            continue

        # Split long single-block abstracts/sections into natural paragraph-sized segments
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])", block_text)
            if s.strip()
        ]
        if len(sentences) <= 1:
            paragraphs.append(block_text)
            continue

        buf: List[str] = []
        for sent in sentences:
            buf.append(sent)
            if len(" ".join(buf)) >= 220:
                paragraphs.append(" ".join(buf))
                buf = []
        if buf:
            paragraphs.append(" ".join(buf))

    return [p for p in paragraphs if len(p) >= 20]


def _fetch_europe_pmc_fulltext(pmcid: str) -> str:
    """Retrieve open-access full-text <p> paragraphs from Europe PMC XML when PMCID is available."""
    raw_id = (pmcid or "").strip().split("/")[-1]
    if not raw_id:
        return ""
    norm_id = raw_id if raw_id.upper().startswith("PMC") else f"PMC{raw_id}"
    try:
        url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{norm_id}/fullTextXML"
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, headers=_HEADERS, timeout=5
        )
        if res.status_code != 200 or not res.text:
            return ""
        raw_paras = re.findall(r"<p[^>]*>(.*?)</p>", res.text, flags=re.DOTALL | re.IGNORECASE)
        clean_paras: List[str] = []
        total_chars = 0
        for p_xml in raw_paras:
            txt = re.sub(r"<[^>]+>", " ", html.unescape(p_xml))
            txt = re.sub(r"\s+", " ", txt).strip()
            if len(txt) < 40:
                continue
            clean_paras.append(txt)
            total_chars += len(txt)
            if len(clean_paras) >= 30 or total_chars >= 25000:
                break
        return "\n\n".join(clean_paras)
    except Exception:
        return ""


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


def search_semantic_scholar(query: str, pillar: str = "Academic Literature") -> List[RagDocument]:
    """Fetch academic papers using Semantic Scholar API (+ Europe PMC full text when available)."""
    docs: List[RagDocument] = []
    try:
        url = "https://api.semanticscholar.org/graph/v1/paper/search"
        params = {
            "query": query,
            "limit": 6,
            "fields": "title,abstract,authors,year,venue,url,externalIds,openAccessPdf",
        }
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, params=params, headers=_HEADERS, timeout=6
        )
        if res.status_code == 200:
            data = res.json()
            for item in data.get("data", []):
                title = (item.get("title") or "").strip()
                abstract = (item.get("abstract") or "").strip()
                ext_ids = item.get("externalIds") or {}
                pmc_id = ext_ids.get("PubMedCentral") or ""

                raw_text = ""
                is_full_text = False
                if pmc_id:
                    full_xml_text = _fetch_europe_pmc_fulltext(str(pmc_id))
                    if full_xml_text:
                        raw_text = full_xml_text
                        is_full_text = True
                if not raw_text:
                    raw_text = abstract

                paragraphs = build_ordered_paragraphs(raw_text)
                if not title or not paragraphs:
                    continue

                authors = ", ".join(
                    [a.get("name", "") for a in (item.get("authors") or []) if a.get("name")]
                )
                venue = item.get("venue") or "Peer-Reviewed Academic Venue"
                year = item.get("year") or "N/A"
                oa_pdf = (item.get("openAccessPdf") or {}).get("url")
                doc_url = (
                    item.get("url")
                    or oa_pdf
                    or f"https://www.semanticscholar.org/search?q={quote_plus(query)}"
                )
                docs.append(
                    RagDocument(
                        source="Semantic Scholar",
                        content="\n\n".join(paragraphs),
                        paragraphs=paragraphs,
                        metadata={
                            "title": title,
                            "authors": authors,
                            "year": year,
                            "venue": venue,
                            "pillar": pillar,
                            "url": doc_url,
                            "is_full_text": is_full_text,
                        },
                    )
                )
    except Exception as exc:
        print(f"Semantic Scholar adapter error: {exc}")
    return docs


def search_openalex(query: str, pillar: str = "Academic Literature") -> List[RagDocument]:
    """Fetch open-access scholarly works via OpenAlex (+ Europe PMC full text when PMCID exists)."""
    docs: List[RagDocument] = []
    try:
        url = "https://api.openalex.org/works"
        params = {
            "search": query,
            "per-page": 5,
            "filter": "is_oa:true",
        }
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, params=params, headers=_HEADERS, timeout=6
        )
        if res.status_code == 200:
            data = res.json()
            for item in data.get("results", []):
                title = (item.get("title") or "").strip()
                if not title:
                    continue

                ids = item.get("ids") or {}
                pmcid = ids.get("pmcid") or ""
                raw_text = ""
                is_full_text = False
                if pmcid:
                    full_xml = _fetch_europe_pmc_fulltext(str(pmcid))
                    if full_xml:
                        raw_text = full_xml
                        is_full_text = True
                if not raw_text:
                    raw_text = _reconstruct_openalex_abstract(item.get("abstract_inverted_index"))

                paragraphs = build_ordered_paragraphs(raw_text)
                if not paragraphs:
                    continue

                authors = ", ".join(
                    [
                        (au.get("author") or {}).get("display_name", "")
                        for au in (item.get("authorships") or [])[:6]
                        if (au.get("author") or {}).get("display_name")
                    ]
                )
                primary_loc = item.get("primary_location") or {}
                source_obj = primary_loc.get("source") or {}
                venue = source_obj.get("display_name") or "OpenAlex Open-Access Corpus"
                year = item.get("publication_year") or "N/A"
                doc_url = (
                    primary_loc.get("landing_page_url")
                    or item.get("doi")
                    or item.get("id")
                    or ""
                )
                docs.append(
                    RagDocument(
                        source="OpenAlex",
                        content="\n\n".join(paragraphs),
                        paragraphs=paragraphs,
                        metadata={
                            "title": title,
                            "authors": authors,
                            "year": year,
                            "venue": venue,
                            "pillar": pillar,
                            "url": doc_url,
                            "is_full_text": is_full_text,
                        },
                    )
                )
    except Exception as exc:
        print(f"OpenAlex adapter error: {exc}")
    return docs


def search_internet_archive(query: str, pillar: str = "Historical Manuscripts") -> List[RagDocument]:
    """Fetch public-domain books, manuscripts, and OCR full-text excerpts from Internet Archive."""
    docs: List[RagDocument] = []
    try:
        search_url = "https://archive.org/advancedsearch.php"
        params = [
            ("q", f"{query} AND mediatype:texts"),
            ("fl[]", "identifier"),
            ("fl[]", "title"),
            ("fl[]", "creator"),
            ("fl[]", "year"),
            ("fl[]", "description"),
            ("rows", "4"),
            ("output", "json"),
        ]
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            search_url, params=params, headers=_HEADERS, timeout=6
        )
        if res.status_code == 200:
            items = (res.json().get("response") or {}).get("docs", [])
            for item in items:
                identifier = (item.get("identifier") or "").strip()
                raw_title = item.get("title")
                title = (
                    raw_title[0] if isinstance(raw_title, list) and raw_title else str(raw_title or "")
                ).strip()
                if not identifier or not title:
                    continue

                raw_creator = item.get("creator")
                if isinstance(raw_creator, list):
                    authors = ", ".join(str(c) for c in raw_creator if c)
                else:
                    authors = str(raw_creator or "")

                raw_desc = item.get("description")
                if isinstance(raw_desc, list):
                    desc = " ".join(str(d) for d in raw_desc if d)
                else:
                    desc = str(raw_desc or "")

                year = item.get("year") or "N/A"
                raw_text = ""
                is_full_text = False
                try:
                    djvu_url = f"https://archive.org/download/{identifier}/{identifier}_djvu.txt"
                    txt_res = get_retry_session(
                        retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF
                    ).get(
                        djvu_url,
                        headers={**_HEADERS, "Range": "bytes=0-24576"},
                        timeout=5,
                    )
                    if txt_res.status_code in (200, 206) and txt_res.text:
                        snippet = txt_res.text.lstrip()
                        if not snippet.lower().startswith("<!doctype") and not snippet.lower().startswith("<html"):
                            raw_text = txt_res.text
                            is_full_text = True
                except Exception:
                    pass

                if not raw_text:
                    raw_text = desc

                paragraphs = build_ordered_paragraphs(raw_text)
                if not paragraphs:
                    continue

                docs.append(
                    RagDocument(
                        source="Internet Archive",
                        content="\n\n".join(paragraphs),
                        paragraphs=paragraphs,
                        metadata={
                            "title": title,
                            "authors": authors,
                            "year": year,
                            "identifier": identifier,
                            "pillar": pillar,
                            "url": f"https://archive.org/details/{identifier}",
                            "is_full_text": is_full_text,
                        },
                    )
                )
    except Exception as exc:
        print(f"Internet Archive adapter error: {exc}")
    return docs


def search_google_books(query: str, pillar: str) -> List[RagDocument]:
    """Fetch books, manuscripts, and scriptural commentaries using Google Books API."""
    docs: List[RagDocument] = []
    try:
        url = "https://www.googleapis.com/books/v1/volumes"
        params = {"q": query, "maxResults": 6}
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, params=params, headers=_HEADERS, timeout=6
        )
        if res.status_code == 200:
            data = res.json()
            for item in data.get("items", []):
                vol = item.get("volumeInfo", {})
                title = (vol.get("title") or "").strip()
                desc = (vol.get("description") or "").strip()
                paragraphs = build_ordered_paragraphs(desc)
                if not title or not paragraphs:
                    continue

                authors = ", ".join(vol.get("authors", []))
                publisher = vol.get("publisher", "Classical / Academic Edition")
                published_date = vol.get("publishedDate", "N/A")
                info_link = vol.get("infoLink") or f"https://www.google.com/search?tbm=bks&q={quote_plus(query)}"
                docs.append(
                    RagDocument(
                        source="Google Books",
                        content="\n\n".join(paragraphs),
                        paragraphs=paragraphs,
                        metadata={
                            "title": title,
                            "authors": authors,
                            "year": published_date,
                            "publisher": publisher,
                            "pillar": pillar,
                            "url": info_link,
                            "is_full_text": False,
                        },
                    )
                )
    except Exception as exc:
        print(f"Google Books adapter error: {exc}")
    return docs


def search_crossref(query: str, pillar: str = "Esoteric/Folklore Origins") -> List[RagDocument]:
    """Fetch scholarly research, folklore indices, and philological articles via CrossRef API."""
    docs: List[RagDocument] = []
    try:
        url = "https://api.crossref.org/works"
        params = {"query": query, "rows": 6}
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, params=params, headers=_HEADERS, timeout=6
        )
        if res.status_code == 200:
            data = res.json()
            for item in data.get("message", {}).get("items", []):
                title = ((item.get("title") or [""])[0] or "").strip()
                abstract = (item.get("abstract") or "").strip()
                paragraphs = build_ordered_paragraphs(abstract)
                if not title or not paragraphs:
                    continue

                authors = ", ".join(
                    [
                        f"{a.get('given', '')} {a.get('family', '')}".strip()
                        for a in item.get("author", [])
                    ]
                )
                doi_url = item.get("URL") or ""
                venue = (item.get("container-title") or ["Crossref Journal"])[0]
                docs.append(
                    RagDocument(
                        source="Crossref",
                        content="\n\n".join(paragraphs),
                        paragraphs=paragraphs,
                        metadata={
                            "title": title,
                            "authors": authors,
                            "venue": venue,
                            "pillar": pillar,
                            "url": doi_url,
                            "is_full_text": False,
                        },
                    )
                )
    except Exception as exc:
        print(f"Crossref adapter error: {exc}")
    return docs
