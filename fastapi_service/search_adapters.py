import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional
from urllib.parse import quote_plus, urlsplit

from .config import (
    get_contact_email,
    get_crossref_mailto,
    get_google_books_api_key,
    get_openalex_api_key,
    get_openalex_email,
    get_semantic_scholar_api_key,
)
from .http_retry import get_retry_session
from .schemas import RagDocument

logger = logging.getLogger(__name__)

_ADAPTER_RETRIES = 3
_ADAPTER_BACKOFF = 0.5
_MAX_OA_BYTES = 150 * 1024
_DOT_SENTINEL = "\uE000"

# Scholarly, title, biblical, and era abbreviations protected from sentence splitting.
# Ordered longest-first inside alternations where prefixes overlap (e.g. B.C.E. before B.C.).
_ABBREV_PATTERN = re.compile(
    r"(?<!\w)("
    r"B\.C\.E\.|C\.E\.|B\.C\.|A\.D\.|"
    r"et\s+al\.|e\.g\.|i\.e\.|cf\.|ca\.|"
    r"Prof\.|Mrs\.|Dr\.|St\.|Mr\.|Ms\.|"
    r"Vol\.|No\.|Ch\.|Fig\.|Eq\.|"
    r"pp\.|eds\.|ed\.|MSS\.|MS\.|vs\.|v\.|c\.|"
    r"Exod\.|Deut\.|Matt\.|Rev\.|Gen\.|Cor\.|Ps\."
    r")",
    flags=re.IGNORECASE,
)

_IA_BOILERPLATE_RE = re.compile(
    r"(digitized by\s+(?:google|the internet archive|microsoft)"
    r"|this is a digital copy of a book"
    r"|google\s*(?:books|book search)"
    r"|archive\.org/details/"
    r"|generated\s+(?:at|on|for)\s+\d{4}"
    r"|original from\s+(?:university|harvard|oxford|stanford|michigan|california|library)"
    r"|all rights reserved"
    r"|\.{5,}\s*\d+\s*$)",
    flags=re.IGNORECASE,
)

_IA_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "about",
        "were",
        "was",
        "are",
        "his",
        "her",
        "their",
        "did",
        "who",
        "what",
        "when",
        "where",
        "how",
        "ancient",
        "historical",
        "manuscript",
        "archive",
        "codex",
        "inscription",
        "primary",
    }
)


def _get_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Build dynamic HTTP request headers using configured contact email if present."""
    email = get_contact_email() or get_openalex_email()
    ua = (
        f"ProphecyEngine/2.0 (academic-research-evaluator; mailto:{email})"
        if email
        else "ProphecyEngine/2.0 (academic-research-evaluator)"
    )
    headers = {"User-Agent": ua}
    if extra:
        headers.update(extra)
    return headers


def _clean_doi(raw_doi: Optional[str]) -> str:
    """Normalize DOI identifiers by stripping URL prefixes such as https://doi.org/."""
    val = (raw_doi or "").strip()
    if not val:
        return ""
    val = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", val, flags=re.IGNORECASE)
    val = re.sub(r"^doi:\s*", "", val, flags=re.IGNORECASE)
    return val.strip()


def _protect_abbreviations(text: str) -> str:
    return _ABBREV_PATTERN.sub(
        lambda m: m.group(0).replace(".", _DOT_SENTINEL), text
    )


def build_ordered_paragraphs(raw_body: str) -> List[str]:
    """
    Segments real fetched document text into an ordered list of genuine paragraphs
    for +/- 2 paragraph context window inflation, with zero synthetic boilerplate.
    Returns [] if no substantive text is present.
    """
    cleaned = html.unescape(raw_body or "").replace(_DOT_SENTINEL, "")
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

        # Protect scholarly/era abbreviations before sentence boundary splitting
        protected = _protect_abbreviations(block_text)
        sentences = [
            s.replace(_DOT_SENTINEL, ".").strip()
            for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])", protected)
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
            url, headers=_get_headers(), timeout=5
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


def _fetch_open_access_text(url: str) -> str:
    """
    Fetch open-access HTML or plain-text full text (5s timeout, 150KB cap),
    skipping PDFs and non-HTML/non-text payloads.
    """
    clean_url = (url or "").strip()
    if not (clean_url.lower().startswith("http://") or clean_url.lower().startswith("https://")):
        return ""
    parsed = urlsplit(clean_url)
    if not parsed.netloc or parsed.path.lower().endswith(".pdf"):
        return ""

    try:
        session = get_retry_session(retries=1, backoff_factor=0.3)
        with session.get(clean_url, headers=_get_headers(), timeout=5, stream=True) as res:
            if res.status_code != 200:
                return ""
            content_type = (res.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if content_type:
                allowed = (
                    "text/html",
                    "application/xhtml+xml",
                    "text/plain",
                    "text/xml",
                    "application/xml",
                )
                if "pdf" in content_type or not any(content_type.startswith(a) for a in allowed):
                    return ""

            chunks: List[bytes] = []
            total = 0
            for chunk in res.iter_content(chunk_size=16384):
                if not chunk:
                    continue
                remaining = _MAX_OA_BYTES - total
                if remaining <= 0:
                    break
                chunks.append(chunk[:remaining])
                total += min(len(chunk), remaining)
                if total >= _MAX_OA_BYTES:
                    break

            raw_bytes = b"".join(chunks)
            if raw_bytes:
                encoding = res.encoding or "utf-8"
                body = raw_bytes.decode(encoding, errors="replace")
            else:
                body = (getattr(res, "text", "") or "")[:_MAX_OA_BYTES]
    except Exception:
        return ""

    if not body or not body.strip():
        return ""

    # Strip non-content scripts/styles before extracting paragraphs
    stripped = re.sub(
        r"<(script|style|noscript)[^>]*>.*?</\1>",
        " ",
        body,
        flags=re.DOTALL | re.IGNORECASE,
    )

    clean_paras: List[str] = []
    total_chars = 0
    raw_paras = re.findall(r"<p[^>]*>(.*?)</p>", stripped, flags=re.DOTALL | re.IGNORECASE)
    for p_html in raw_paras:
        txt = re.sub(r"<[^>]+>", " ", html.unescape(p_html))
        txt = re.sub(r"\s+", " ", txt).strip()
        if len(txt) < 40:
            continue
        clean_paras.append(txt)
        total_chars += len(txt)
        if len(clean_paras) >= 30 or total_chars >= 25000:
            break

    if not clean_paras:
        # Fallback for plain-text or tag-light open-access responses
        plain = re.sub(r"<[^>]+>", "\n", html.unescape(stripped))
        for line in plain.splitlines():
            txt = re.sub(r"\s+", " ", line).strip()
            if len(txt) < 40:
                continue
            clean_paras.append(txt)
            total_chars += len(txt)
            if len(clean_paras) >= 30 or total_chars >= 25000:
                break

    return "\n\n".join(clean_paras)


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
    """Fetch academic papers using Semantic Scholar API (+ parallel full-text enrichment)."""
    docs: List[RagDocument] = []
    try:
        url = "https://api.semanticscholar.org/graph/v1/paper/search"
        params = {
            "query": query,
            "limit": 6,
            "fields": "title,abstract,authors,year,venue,url,externalIds,openAccessPdf",
        }
        s2_key = get_semantic_scholar_api_key()
        headers = _get_headers({"x-api-key": s2_key} if s2_key else None)
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, params=params, headers=headers, timeout=6
        )
        if res.status_code != 200:
            return docs

        items = res.json().get("data", []) or []

        def _enrich_item(item: dict) -> Optional[RagDocument]:
            title = (item.get("title") or "").strip()
            if not title:
                return None
            abstract = (item.get("abstract") or "").strip()
            ext_ids = item.get("externalIds") or {}
            pmc_id = ext_ids.get("PubMedCentral") or ""
            doi = _clean_doi(ext_ids.get("DOI"))
            oa_pdf = (item.get("openAccessPdf") or {}).get("url") or ""

            raw_text = ""
            is_full_text = False
            if pmc_id:
                full_xml_text = _fetch_europe_pmc_fulltext(str(pmc_id))
                if full_xml_text:
                    raw_text = full_xml_text
                    is_full_text = True
            if not raw_text and oa_pdf:
                oa_text = _fetch_open_access_text(str(oa_pdf))
                if oa_text:
                    raw_text = oa_text
                    is_full_text = True
            if not raw_text:
                raw_text = abstract

            paragraphs = build_ordered_paragraphs(raw_text)
            if not paragraphs:
                return None

            authors = ", ".join(
                [a.get("name", "") for a in (item.get("authors") or []) if a.get("name")]
            )
            venue = item.get("venue") or "Peer-Reviewed Academic Venue"
            year = item.get("year") or "N/A"
            doc_url = (
                item.get("url")
                or oa_pdf
                or (f"https://doi.org/{doi}" if doi else "")
                or f"https://www.semanticscholar.org/search?q={quote_plus(query)}"
            )
            return RagDocument(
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
                    "doi": doi,
                    "is_full_text": is_full_text,
                },
            )

        with ThreadPoolExecutor(max_workers=4) as executor:
            for doc in executor.map(_enrich_item, items):
                if doc is not None:
                    docs.append(doc)
    except Exception as exc:
        logger.warning("Semantic Scholar adapter error: %s", exc)
    return docs


def search_openalex(query: str, pillar: str = "Academic Literature") -> List[RagDocument]:
    """Fetch open-access scholarly works via OpenAlex (+ parallel full-text enrichment)."""
    docs: List[RagDocument] = []
    try:
        url = "https://api.openalex.org/works"
        params: Dict[str, object] = {
            "search": query,
            "per-page": 5,
            "filter": "is_oa:true",
        }
        oa_key = get_openalex_api_key()
        oa_email = get_openalex_email()
        if oa_key:
            params["api_key"] = oa_key
        if oa_email:
            params["mailto"] = oa_email

        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, params=params, headers=_get_headers(), timeout=6
        )
        if res.status_code != 200:
            return docs

        items = res.json().get("results", []) or []

        def _enrich_item(item: dict) -> Optional[RagDocument]:
            title = (item.get("title") or "").strip()
            if not title:
                return None

            ids = item.get("ids") or {}
            pmcid = ids.get("pmcid") or ""
            doi = _clean_doi(item.get("doi") or ids.get("doi"))
            primary_loc = item.get("primary_location") or {}
            best_oa = item.get("best_oa_location") or {}

            raw_text = ""
            is_full_text = False
            if pmcid:
                full_xml = _fetch_europe_pmc_fulltext(str(pmcid))
                if full_xml:
                    raw_text = full_xml
                    is_full_text = True
            if not raw_text:
                for candidate_url in (
                    best_oa.get("landing_page_url"),
                    best_oa.get("pdf_url"),
                    primary_loc.get("landing_page_url"),
                ):
                    if candidate_url:
                        oa_text = _fetch_open_access_text(str(candidate_url))
                        if oa_text:
                            raw_text = oa_text
                            is_full_text = True
                            break
            if not raw_text:
                raw_text = _reconstruct_openalex_abstract(item.get("abstract_inverted_index"))

            paragraphs = build_ordered_paragraphs(raw_text)
            if not paragraphs:
                return None

            authors = ", ".join(
                [
                    (au.get("author") or {}).get("display_name", "")
                    for au in (item.get("authorships") or [])[:6]
                    if (au.get("author") or {}).get("display_name")
                ]
            )
            source_obj = primary_loc.get("source") or {}
            venue = source_obj.get("display_name") or "OpenAlex Open-Access Corpus"
            year = item.get("publication_year") or "N/A"
            doc_url = (
                primary_loc.get("landing_page_url")
                or best_oa.get("landing_page_url")
                or item.get("doi")
                or item.get("id")
                or ""
            )
            return RagDocument(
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
                    "doi": doi,
                    "is_full_text": is_full_text,
                },
            )

        with ThreadPoolExecutor(max_workers=4) as executor:
            for doc in executor.map(_enrich_item, items):
                if doc is not None:
                    docs.append(doc)
    except Exception as exc:
        logger.warning("OpenAlex adapter error: %s", exc)
    return docs


def _strip_ia_boilerplate_and_select_window(
    paragraphs: List[str],
    query: str,
    window_radius: int = 10,
) -> List[str]:
    """
    Strip Internet Archive digitization/cover boilerplate paragraphs and select
    a contiguous body window centered around the highest query-token-matching paragraph.
    """
    filtered = [
        p
        for p in paragraphs
        if not _IA_BOILERPLATE_RE.search(p) and sum(c.isalpha() for c in p) >= max(10, int(len(p) * 0.4))
    ]
    body_paras = filtered if filtered else paragraphs
    if not body_paras:
        return []

    raw_q_tokens = set(re.findall(r"[a-z0-9]{3,}", (query or "").lower()))
    q_tokens = raw_q_tokens - _IA_STOPWORDS
    if not q_tokens:
        q_tokens = raw_q_tokens

    if q_tokens:
        best_idx = 0
        best_score = -1
        for idx, p in enumerate(body_paras):
            p_tokens = set(re.findall(r"[a-z0-9]{3,}", p.lower()))
            overlap = len(q_tokens.intersection(p_tokens))
            if overlap > best_score:
                best_score = overlap
                best_idx = idx
        if best_score > 0:
            start = max(0, best_idx - window_radius)
            end = min(len(body_paras), best_idx + window_radius + 1)
            return body_paras[start:end]

    return body_paras[: (window_radius * 2) + 1]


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
            search_url, params=params, headers=_get_headers(), timeout=6
        )
        if res.status_code != 200:
            return docs

        items = (res.json().get("response") or {}).get("docs", []) or []

        def _enrich_item(item: dict) -> Optional[RagDocument]:
            identifier = (item.get("identifier") or "").strip()
            raw_title = item.get("title")
            title = (
                raw_title[0] if isinstance(raw_title, list) and raw_title else str(raw_title or "")
            ).strip()
            if not identifier or not title:
                return None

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
                    headers={**_get_headers(), "Range": "bytes=0-131072"},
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
            if is_full_text and paragraphs:
                paragraphs = _strip_ia_boilerplate_and_select_window(paragraphs, query)
            if not paragraphs:
                return None

            return RagDocument(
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

        with ThreadPoolExecutor(max_workers=4) as executor:
            for doc in executor.map(_enrich_item, items):
                if doc is not None:
                    docs.append(doc)
    except Exception as exc:
        logger.warning("Internet Archive adapter error: %s", exc)
    return docs


def search_google_books(query: str, pillar: str) -> List[RagDocument]:
    """Fetch books, manuscripts, and scriptural commentaries using Google Books API."""
    docs: List[RagDocument] = []
    try:
        url = "https://www.googleapis.com/books/v1/volumes"
        params: Dict[str, object] = {"q": query, "maxResults": 6}
        gb_key = get_google_books_api_key()
        if gb_key:
            params["key"] = gb_key
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, params=params, headers=_get_headers(), timeout=6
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
        logger.warning("Google Books adapter error: %s", exc)
    return docs


def search_crossref(query: str, pillar: str = "Esoteric/Folklore Origins") -> List[RagDocument]:
    """Fetch scholarly research, folklore indices, and philological articles via CrossRef API."""
    docs: List[RagDocument] = []
    try:
        url = "https://api.crossref.org/works"
        params: Dict[str, object] = {"query": query, "rows": 6}
        cr_mailto = get_crossref_mailto() or get_contact_email()
        if cr_mailto:
            params["mailto"] = cr_mailto
        res = get_retry_session(retries=_ADAPTER_RETRIES, backoff_factor=_ADAPTER_BACKOFF).get(
            url, params=params, headers=_get_headers(), timeout=6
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
                doi = _clean_doi(item.get("DOI"))
                doi_url = item.get("URL") or (f"https://doi.org/{doi}" if doi else "")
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
                            "doi": doi,
                            "is_full_text": False,
                        },
                    )
                )
    except Exception as exc:
        logger.warning("Crossref adapter error: %s", exc)
    return docs
