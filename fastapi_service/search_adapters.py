import html
import json
import logging
import re
import unicodedata
from typing import Any, Awaitable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote_plus, urlsplit

from .config import (
    get_contact_email,
    get_crossref_mailto,
    get_google_books_api_key,
    get_openalex_api_key,
    get_openalex_email,
    get_semantic_scholar_api_key,
)
from .evidence_broker import (
    broker_fetch_json,
    broker_fetch_text,
    broker_gather_bounded,
)
from .http_retry import (
    SSRFBlockedError,
    read_bounded_text,
    safe_get,
    validate_public_url,
)
from .schemas import RagDocument, SubQueries

logger = logging.getLogger(__name__)

_ADAPTER_RETRIES = 3
_ADAPTER_BACKOFF = 0.5
_MAX_OA_BYTES = 150 * 1024
_MAX_IA_BYTES = 131072
_MAX_XML_BYTES = 262144
_MAX_API_JSON_BYTES = 1048576
_DOT_SENTINEL = "\uE000"

PMCID_RE = re.compile(r"^PMC\d{1,12}$", re.IGNORECASE)
IA_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SEMITIC_MARKS_RE = re.compile(
    r"[\u0591-\u05C7\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]"
)

# Scholarly, title, biblical, and era abbreviations protected from sentence splitting.
# Ordered longest-first inside alternations where prefixes overlap (e.g. B.C.E. before B.C.).
_ABBREV_PATTERN = re.compile(
    r"(?<!\w)("
    r"B\.C\.E\.|C\.E\.|B\.C\.|A\.D\.|A\.H\.|"
    r"et\s+al\.|op\.\s*cit\.|loc\.\s*cit\.|e\.g\.|i\.e\.|cf\.|ca\.|ibid\.|viz\.|"
    r"Prof\.|Mrs\.|Dr\.|St\.|Fr\.|Mr\.|Ms\.|"
    r"Vols\.|Vol\.|Nos\.|No\.|Ch\.|Fig\.|Eq\.|fols\.|fol\.|cols\.|col\.|trans\.|"
    r"pp\.|p\.|eds\.|ed\.|MSS\.|MS\.|vs\.|v\.|c\.|ff\.|"
    r"Exod\.|Deut\.|Matt\.|Ezek\.|Rev\.|Gen\.|Cor\.|Isa\.|Jer\.|Dan\.|Rom\.|Heb\.|Ps\."
    r")",
    flags=re.IGNORECASE | re.UNICODE,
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

_ALLOWED_OA_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "text/xml",
    "application/xml",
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


def validate_pmcid(pmcid: Optional[str]) -> Optional[str]:
    """
    Strictly validate a PubMed Central ID matching ^PMC\\d{1,12}$ (case-insensitive),
    rejecting path traversal, slashes, query strings, and fragments.
    """
    raw = (pmcid or "").strip()
    if not raw:
        return None
    if any(bad in raw for bad in ("..", "/", "\\", "?", "#")) or any(c.isspace() for c in raw):
        return None
    if not PMCID_RE.fullmatch(raw):
        return None
    return f"PMC{raw[3:]}"


def validate_ia_identifier(identifier: Optional[str]) -> Optional[str]:
    """
    Strictly validate an Internet Archive item identifier matching ^[A-Za-z0-9._-]{1,128}$,
    rejecting '..', '/', '\\', '?', '#', and whitespace.
    """
    raw = (identifier or "").strip()
    if not raw or raw in (".", ".."):
        return None
    if any(bad in raw for bad in ("..", "/", "\\", "?", "#")) or any(c.isspace() for c in raw):
        return None
    if not IA_IDENTIFIER_RE.fullmatch(raw):
        return None
    return raw


def _extract_pmcid_from_s2(raw: Any) -> Optional[str]:
    val = str(raw or "").strip()
    if not val:
        return None
    if re.fullmatch(r"\d{1,12}", val):
        return validate_pmcid(f"PMC{val}")
    return validate_pmcid(val)


def _extract_pmcid_from_openalex(raw: Any) -> Optional[str]:
    val = str(raw or "").strip()
    if not val:
        return None
    m = re.fullmatch(
        r"https?://www\.ncbi\.nlm\.nih\.gov/pmc/articles/([^/?#]+)/?",
        val,
        flags=re.IGNORECASE,
    )
    if m:
        return validate_pmcid(m.group(1))
    return validate_pmcid(val)


def _read_json_bounded(resp: Any, max_bytes: int = _MAX_API_JSON_BYTES) -> Dict[str, Any]:
    """Parse JSON safely from a bounded streaming Response or lightweight mock."""
    if (
        not hasattr(resp, "iter_content")
        and not getattr(resp, "content", None)
        and not getattr(resp, "text", None)
        and hasattr(resp, "json")
    ):
        data = resp.json()
        return data if isinstance(data, dict) else {}
    raw_text = read_bounded_text(resp, max_bytes=max_bytes)
    if not raw_text:
        return {}
    parsed = json.loads(raw_text)
    return parsed if isinstance(parsed, dict) else {}


def _protect_abbreviations(text: str) -> str:
    return _ABBREV_PATTERN.sub(
        lambda m: m.group(0).replace(".", _DOT_SENTINEL), text
    )


def build_ordered_paragraphs(raw_body: str) -> List[str]:
    """
    Segments real fetched document text into an ordered list of genuine paragraphs
    for +/- 2 paragraph context window inflation, with zero synthetic boilerplate.
    Preserves scholarly abbreviations (Dr., St., Vol., B.C., A.D., cf., ed., etc.)
    and supports all Unicode scripts (Latin, Arabic, Hebrew, Greek, Cyrillic, CJK).
    """
    cleaned = html.unescape(raw_body or "").replace(_DOT_SENTINEL, "")
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = unicodedata.normalize("NFKC", cleaned)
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

        # Protect scholarly/era abbreviations before Unicode-aware sentence boundary splitting
        protected = _protect_abbreviations(block_text)
        sentences = [
            s.replace(_DOT_SENTINEL, ".").strip()
            for s in re.split(r"(?<=[.!?؟])\s+(?=[^\s])|(?<=[。！？])\s*", protected)
            if s and s.strip()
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


def _extract_pmc_paragraphs_from_xml(xml_text: str) -> str:
    if not xml_text:
        return ""
    raw_paras = re.findall(r"<p[^>]*>(.*?)</p>", xml_text, flags=re.DOTALL | re.IGNORECASE)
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


def _fetch_europe_pmc_fulltext(pmcid: str) -> str:
    """Retrieve open-access full-text <p> paragraphs from Europe PMC XML when PMCID is valid."""
    norm_id = validate_pmcid(pmcid)
    if not norm_id:
        return ""
    try:
        url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{norm_id}/fullTextXML"
        res = safe_get(
            url,
            headers=_get_headers(),
            timeout=5,
            stream=True,
            max_bytes=_MAX_XML_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        if res.status_code != 200:
            if hasattr(res, "close"):
                res.close()
            return ""
        xml_text = read_bounded_text(res, max_bytes=_MAX_XML_BYTES)
        return _extract_pmc_paragraphs_from_xml(xml_text)
    except Exception:
        return ""


async def _fetch_europe_pmc_fulltext_async(pmcid: str) -> str:
    """Async retrieve open-access full-text <p> paragraphs from Europe PMC XML."""
    norm_id = validate_pmcid(pmcid)
    if not norm_id:
        return ""
    try:
        url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{norm_id}/fullTextXML"
        xml_text = await broker_fetch_text(
            url,
            headers=_get_headers(),
            timeout=5.0,
            max_bytes=_MAX_XML_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        return _extract_pmc_paragraphs_from_xml(xml_text)
    except Exception:
        return ""


def _extract_paragraphs_from_oa_body(body: str) -> str:
    if not body or not body.strip():
        return ""
    if body.lstrip().startswith("%PDF-") or "\x00" in body[:512]:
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


def _fetch_open_access_text(url: str) -> str:
    """
    Fetch open-access HTML or plain-text full text with SSRF validation,
    hop-by-hop redirect validation, 5s timeout, and a hard 150KB byte cap.
    """
    clean_url = (url or "").strip()
    if not clean_url:
        return ""
    try:
        clean_url = validate_public_url(clean_url)
    except SSRFBlockedError:
        return ""
    parsed = urlsplit(clean_url)
    if not parsed.netloc or parsed.path.lower().endswith(".pdf"):
        return ""

    try:
        res = safe_get(
            clean_url,
            headers=_get_headers(),
            timeout=5,
            stream=True,
            max_bytes=_MAX_OA_BYTES,
            max_redirects=5,
            retries=1,
            backoff_factor=0.3,
        )
        if res.status_code != 200:
            if hasattr(res, "close"):
                res.close()
            return ""
        content_type = (res.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type:
            if "pdf" in content_type or not any(
                content_type.startswith(a) for a in _ALLOWED_OA_CONTENT_TYPES
            ):
                if hasattr(res, "close"):
                    res.close()
                return ""
        body = read_bounded_text(res, max_bytes=_MAX_OA_BYTES)
    except Exception:
        return ""

    return _extract_paragraphs_from_oa_body(body)


async def _fetch_open_access_text_async(url: str) -> str:
    """Async fetch open-access HTML/text with SSRF validation and hard byte cap."""
    clean_url = (url or "").strip()
    if not clean_url:
        return ""
    try:
        clean_url = validate_public_url(clean_url)
    except SSRFBlockedError:
        return ""
    parsed = urlsplit(clean_url)
    if not parsed.netloc or parsed.path.lower().endswith(".pdf"):
        return ""

    try:
        body = await broker_fetch_text(
            clean_url,
            headers=_get_headers(),
            timeout=5.0,
            max_bytes=_MAX_OA_BYTES,
            max_redirects=5,
            retries=1,
            backoff_factor=0.3,
        )
    except Exception:
        return ""

    return _extract_paragraphs_from_oa_body(body)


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


def _build_semantic_scholar_doc(
    item: dict,
    query: str,
    pillar: str,
    raw_text: str,
    is_full_text: bool,
) -> Optional[RagDocument]:
    title = (item.get("title") or "").strip()
    if not title:
        return None
    paragraphs = build_ordered_paragraphs(raw_text)
    if not paragraphs:
        return None

    ext_ids = item.get("externalIds") or {}
    doi = _clean_doi(ext_ids.get("DOI"))
    oa_pdf = (item.get("openAccessPdf") or {}).get("url") or ""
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


def search_semantic_scholar(query: str, pillar: str = "Academic Literature") -> List[RagDocument]:
    """Fetch academic papers using Semantic Scholar API with SSRF-protected enrichment."""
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
        res = safe_get(
            url,
            params=params,
            headers=headers,
            timeout=6,
            stream=True,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        if res.status_code != 200:
            if hasattr(res, "close"):
                res.close()
            return docs

        items = _read_json_bounded(res).get("data", []) or []
        for item in items:
            title = (item.get("title") or "").strip()
            if not title:
                continue
            abstract = (item.get("abstract") or "").strip()
            ext_ids = item.get("externalIds") or {}
            pmc_id = _extract_pmcid_from_s2(ext_ids.get("PubMedCentral"))
            oa_pdf = (item.get("openAccessPdf") or {}).get("url") or ""

            raw_text = ""
            is_full_text = False
            if pmc_id:
                full_xml_text = _fetch_europe_pmc_fulltext(pmc_id)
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

            doc = _build_semantic_scholar_doc(item, query, pillar, raw_text, is_full_text)
            if doc is not None:
                docs.append(doc)
    except Exception as exc:
        logger.warning("Semantic Scholar adapter error: %s", exc)
    return docs


async def search_semantic_scholar_async(
    query: str, pillar: str = "Academic Literature"
) -> List[RagDocument]:
    """Async fetch academic papers using Semantic Scholar API via shared evidence broker."""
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
        data = await broker_fetch_json(
            url,
            params=params,
            headers=headers,
            timeout=6.0,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        items = (data or {}).get("data", []) or []

        async def _enrich(item: dict) -> Optional[RagDocument]:
            title = (item.get("title") or "").strip()
            if not title:
                return None
            abstract = (item.get("abstract") or "").strip()
            ext_ids = item.get("externalIds") or {}
            pmc_id = _extract_pmcid_from_s2(ext_ids.get("PubMedCentral"))
            oa_pdf = (item.get("openAccessPdf") or {}).get("url") or ""

            raw_text = ""
            is_full_text = False
            if pmc_id:
                full_xml_text = await _fetch_europe_pmc_fulltext_async(pmc_id)
                if full_xml_text:
                    raw_text = full_xml_text
                    is_full_text = True
            if not raw_text and oa_pdf:
                oa_text = await _fetch_open_access_text_async(str(oa_pdf))
                if oa_text:
                    raw_text = oa_text
                    is_full_text = True
            if not raw_text:
                raw_text = abstract

            return _build_semantic_scholar_doc(item, query, pillar, raw_text, is_full_text)

        results = await broker_gather_bounded(
            [_enrich(it) for it in items],
            max_concurrency=4,
            return_exceptions=True,
        )
        for doc in results:
            if isinstance(doc, RagDocument):
                docs.append(doc)
    except Exception as exc:
        logger.warning("Semantic Scholar async adapter error: %s", exc)
    return docs


def _build_openalex_doc(
    item: dict,
    pillar: str,
    raw_text: str,
    is_full_text: bool,
) -> Optional[RagDocument]:
    title = (item.get("title") or "").strip()
    if not title:
        return None
    paragraphs = build_ordered_paragraphs(raw_text)
    if not paragraphs:
        return None

    ids = item.get("ids") or {}
    doi = _clean_doi(item.get("doi") or ids.get("doi"))
    primary_loc = item.get("primary_location") or {}
    best_oa = item.get("best_oa_location") or {}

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


def search_openalex(query: str, pillar: str = "Academic Literature") -> List[RagDocument]:
    """
    Fetch open-access scholarly works via OpenAlex.
    Always reconstructs OpenAlex abstract_inverted_index BEFORE falling back to HTML landing-page scraping
    so cookie/consent banners never overwrite real abstracts.
    """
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

        res = safe_get(
            url,
            params=params,
            headers=_get_headers(),
            timeout=6,
            stream=True,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        if res.status_code != 200:
            if hasattr(res, "close"):
                res.close()
            return docs

        items = _read_json_bounded(res).get("results", []) or []
        for item in items:
            title = (item.get("title") or "").strip()
            if not title:
                continue
            ids = item.get("ids") or {}
            pmcid = _extract_pmcid_from_openalex(ids.get("pmcid"))
            primary_loc = item.get("primary_location") or {}
            best_oa = item.get("best_oa_location") or {}

            reconstructed_abstract = _reconstruct_openalex_abstract(
                item.get("abstract_inverted_index")
            )
            raw_text = ""
            is_full_text = False
            if pmcid:
                full_xml = _fetch_europe_pmc_fulltext(pmcid)
                if full_xml:
                    raw_text = full_xml
                    is_full_text = True
            if not raw_text and reconstructed_abstract:
                raw_text = reconstructed_abstract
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

            doc = _build_openalex_doc(item, pillar, raw_text, is_full_text)
            if doc is not None:
                docs.append(doc)
    except Exception as exc:
        logger.warning("OpenAlex adapter error: %s", exc)
    return docs


async def search_openalex_async(
    query: str, pillar: str = "Academic Literature"
) -> List[RagDocument]:
    """
    Async fetch open-access scholarly works via OpenAlex using shared evidence broker.
    Reconstructs abstract_inverted_index BEFORE falling back to HTML landing-page scraping.
    """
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

        data = await broker_fetch_json(
            url,
            params=params,
            headers=_get_headers(),
            timeout=6.0,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        items = (data or {}).get("results", []) or []

        async def _enrich(item: dict) -> Optional[RagDocument]:
            title = (item.get("title") or "").strip()
            if not title:
                return None
            ids = item.get("ids") or {}
            pmcid = _extract_pmcid_from_openalex(ids.get("pmcid"))
            primary_loc = item.get("primary_location") or {}
            best_oa = item.get("best_oa_location") or {}

            reconstructed_abstract = _reconstruct_openalex_abstract(
                item.get("abstract_inverted_index")
            )
            raw_text = ""
            is_full_text = False
            if pmcid:
                full_xml = await _fetch_europe_pmc_fulltext_async(pmcid)
                if full_xml:
                    raw_text = full_xml
                    is_full_text = True
            if not raw_text and reconstructed_abstract:
                raw_text = reconstructed_abstract
            if not raw_text:
                for candidate_url in (
                    best_oa.get("landing_page_url"),
                    best_oa.get("pdf_url"),
                    primary_loc.get("landing_page_url"),
                ):
                    if candidate_url:
                        oa_text = await _fetch_open_access_text_async(str(candidate_url))
                        if oa_text:
                            raw_text = oa_text
                            is_full_text = True
                            break

            return _build_openalex_doc(item, pillar, raw_text, is_full_text)

        results = await broker_gather_bounded(
            [_enrich(it) for it in items],
            max_concurrency=4,
            return_exceptions=True,
        )
        for doc in results:
            if isinstance(doc, RagDocument):
                docs.append(doc)
    except Exception as exc:
        logger.warning("OpenAlex async adapter error: %s", exc)
    return docs


def _tokenize_ia_overlap(text: str) -> set[str]:
    norm = _SEMITIC_MARKS_RE.sub("", unicodedata.normalize("NFKC", text or "").lower())
    return set(re.findall(r"[^\W_]{2,}", norm, re.UNICODE))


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

    raw_q_tokens = _tokenize_ia_overlap(query)
    q_tokens = raw_q_tokens - _IA_STOPWORDS
    if not q_tokens:
        q_tokens = raw_q_tokens

    if q_tokens:
        best_idx = 0
        best_score = -1
        for idx, p in enumerate(body_paras):
            p_tokens = _tokenize_ia_overlap(p)
            overlap = len(q_tokens.intersection(p_tokens))
            if overlap > best_score:
                best_score = overlap
                best_idx = idx
        if best_score > 0:
            start = max(0, best_idx - window_radius)
            end = min(len(body_paras), best_idx + window_radius + 1)
            return body_paras[start:end]

    return body_paras[: (window_radius * 2) + 1]


def _extract_ia_item_fields(item: dict) -> Optional[Tuple[str, str, str, str, Any]]:
    identifier = validate_ia_identifier(item.get("identifier"))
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
    return identifier, title, authors, desc, year


def _build_ia_doc(
    identifier: str,
    title: str,
    authors: str,
    desc: str,
    year: Any,
    raw_text: str,
    is_full_text: bool,
    query: str,
    pillar: str,
) -> Optional[RagDocument]:
    if not raw_text:
        raw_text = desc
        is_full_text = False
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


def search_internet_archive(query: str, pillar: str = "Historical Manuscripts") -> List[RagDocument]:
    """Fetch public-domain books, manuscripts, and bounded OCR full-text excerpts from Internet Archive."""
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
        res = safe_get(
            search_url,
            params=params,
            headers=_get_headers(),
            timeout=6,
            stream=True,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        if res.status_code != 200:
            if hasattr(res, "close"):
                res.close()
            return docs

        items = (_read_json_bounded(res).get("response") or {}).get("docs", []) or []
        for item in items:
            fields = _extract_ia_item_fields(item)
            if fields is None:
                continue
            identifier, title, authors, desc, year = fields
            raw_text = ""
            is_full_text = False
            try:
                djvu_url = f"https://archive.org/download/{identifier}/{identifier}_djvu.txt"
                txt_res = safe_get(
                    djvu_url,
                    headers={**_get_headers(), "Range": "bytes=0-131072"},
                    timeout=5,
                    stream=True,
                    max_bytes=_MAX_IA_BYTES,
                    retries=_ADAPTER_RETRIES,
                    backoff_factor=_ADAPTER_BACKOFF,
                )
                if txt_res.status_code in (200, 206):
                    bounded_body = read_bounded_text(txt_res, max_bytes=_MAX_IA_BYTES)
                    snippet = bounded_body.lstrip()
                    if (
                        bounded_body
                        and not snippet.lower().startswith("<!doctype")
                        and not snippet.lower().startswith("<html")
                    ):
                        raw_text = bounded_body
                        is_full_text = True
                elif hasattr(txt_res, "close"):
                    txt_res.close()
            except Exception:
                pass

            doc = _build_ia_doc(
                identifier, title, authors, desc, year, raw_text, is_full_text, query, pillar
            )
            if doc is not None:
                docs.append(doc)
    except Exception as exc:
        logger.warning("Internet Archive adapter error: %s", exc)
    return docs


async def search_internet_archive_async(
    query: str, pillar: str = "Historical Manuscripts"
) -> List[RagDocument]:
    """Async fetch public-domain books and bounded OCR excerpts from Internet Archive."""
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
        data = await broker_fetch_json(
            search_url,
            params=params,
            headers=_get_headers(),
            timeout=6.0,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        items = ((data or {}).get("response") or {}).get("docs", []) or []

        async def _enrich(item: dict) -> Optional[RagDocument]:
            fields = _extract_ia_item_fields(item)
            if fields is None:
                return None
            identifier, title, authors, desc, year = fields
            raw_text = ""
            is_full_text = False
            try:
                djvu_url = f"https://archive.org/download/{identifier}/{identifier}_djvu.txt"
                bounded_body = await broker_fetch_text(
                    djvu_url,
                    headers={**_get_headers(), "Range": "bytes=0-131072"},
                    timeout=5.0,
                    max_bytes=_MAX_IA_BYTES,
                    retries=1,
                    backoff_factor=_ADAPTER_BACKOFF,
                )
                snippet = (bounded_body or "").lstrip()
                if (
                    bounded_body
                    and not snippet.lower().startswith("<!doctype")
                    and not snippet.lower().startswith("<html")
                ):
                    raw_text = bounded_body
                    is_full_text = True
            except Exception:
                pass

            return _build_ia_doc(
                identifier, title, authors, desc, year, raw_text, is_full_text, query, pillar
            )

        results = await broker_gather_bounded(
            [_enrich(it) for it in items],
            max_concurrency=4,
            return_exceptions=True,
        )
        for doc in results:
            if isinstance(doc, RagDocument):
                docs.append(doc)
    except Exception as exc:
        logger.warning("Internet Archive async adapter error: %s", exc)
    return docs


def _parse_google_books_docs(data: Dict[str, Any], query: str, pillar: str) -> List[RagDocument]:
    docs: List[RagDocument] = []
    for item in (data or {}).get("items", []) or []:
        vol = item.get("volumeInfo", {}) or {}
        title = (vol.get("title") or "").strip()
        desc = (vol.get("description") or "").strip()
        paragraphs = build_ordered_paragraphs(desc)
        if not title or not paragraphs:
            continue

        authors = ", ".join(vol.get("authors", []))
        publisher = vol.get("publisher", "Classical / Academic Edition")
        published_date = vol.get("publishedDate", "N/A")
        info_link = (
            vol.get("infoLink")
            or f"https://www.google.com/search?tbm=bks&q={quote_plus(query)}"
        )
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
    return docs


def search_google_books(query: str, pillar: str) -> List[RagDocument]:
    """Fetch books, manuscripts, and scriptural commentaries using Google Books API."""
    try:
        url = "https://www.googleapis.com/books/v1/volumes"
        params: Dict[str, object] = {"q": query, "maxResults": 6}
        gb_key = get_google_books_api_key()
        if gb_key:
            params["key"] = gb_key
        res = safe_get(
            url,
            params=params,
            headers=_get_headers(),
            timeout=6,
            stream=True,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        if res.status_code != 200:
            if hasattr(res, "close"):
                res.close()
            return []
        return _parse_google_books_docs(_read_json_bounded(res), query, pillar)
    except Exception as exc:
        logger.warning("Google Books adapter error: %s", exc)
    return []


async def search_google_books_async(query: str, pillar: str) -> List[RagDocument]:
    """Async fetch books, manuscripts, and scriptural commentaries using Google Books API."""
    try:
        url = "https://www.googleapis.com/books/v1/volumes"
        params: Dict[str, object] = {"q": query, "maxResults": 6}
        gb_key = get_google_books_api_key()
        if gb_key:
            params["key"] = gb_key
        data = await broker_fetch_json(
            url,
            params=params,
            headers=_get_headers(),
            timeout=6.0,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        return _parse_google_books_docs(data or {}, query, pillar)
    except Exception as exc:
        logger.warning("Google Books async adapter error: %s", exc)
    return []


def _parse_crossref_docs(data: Dict[str, Any], pillar: str) -> List[RagDocument]:
    docs: List[RagDocument] = []
    for item in ((data or {}).get("message", {}) or {}).get("items", []) or []:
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
    return docs


def search_crossref(query: str, pillar: str = "Esoteric/Folklore Origins") -> List[RagDocument]:
    """Fetch scholarly research, folklore indices, and philological articles via CrossRef API."""
    try:
        url = "https://api.crossref.org/works"
        params: Dict[str, object] = {"query": query, "rows": 6}
        cr_mailto = get_crossref_mailto() or get_contact_email()
        if cr_mailto:
            params["mailto"] = cr_mailto
        res = safe_get(
            url,
            params=params,
            headers=_get_headers(),
            timeout=6,
            stream=True,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        if res.status_code != 200:
            if hasattr(res, "close"):
                res.close()
            return []
        return _parse_crossref_docs(_read_json_bounded(res), pillar)
    except Exception as exc:
        logger.warning("Crossref adapter error: %s", exc)
    return []


async def search_crossref_async(
    query: str, pillar: str = "Esoteric/Folklore Origins"
) -> List[RagDocument]:
    """Async fetch scholarly research, folklore indices, and philological articles via CrossRef API."""
    try:
        url = "https://api.crossref.org/works"
        params: Dict[str, object] = {"query": query, "rows": 6}
        cr_mailto = get_crossref_mailto() or get_contact_email()
        if cr_mailto:
            params["mailto"] = cr_mailto
        data = await broker_fetch_json(
            url,
            params=params,
            headers=_get_headers(),
            timeout=6.0,
            max_bytes=_MAX_API_JSON_BYTES,
            retries=_ADAPTER_RETRIES,
            backoff_factor=_ADAPTER_BACKOFF,
        )
        return _parse_crossref_docs(data or {}, pillar)
    except Exception as exc:
        logger.warning("Crossref async adapter error: %s", exc)
    return []


_ASYNC_ADAPTER_NAMES = {
    "semantic_scholar": "search_semantic_scholar_async",
    "openalex": "search_openalex_async",
    "internet_archive": "search_internet_archive_async",
    "google_books": "search_google_books_async",
    "crossref": "search_crossref_async",
}


async def search_all_adapters_async(
    query: Optional[str] = None,
    *,
    sub_queries: Optional[SubQueries] = None,
    pillar: str = "General",
    tasks: Optional[Sequence[Tuple[str, str, str]]] = None,
    adapters: Optional[Sequence[str]] = None,
) -> List[RagDocument]:
    """
    Execute scholarly/archival adapters concurrently via the shared evidence_broker
    (single shared httpx.AsyncClient, per-host Semaphore(4), bounded concurrency).

    Supports three invocation modes:
    1. `sub_queries=SubQueries(...)`: fans out the 4 domain vectors across the 6 canonical adapters
       and tags each document with `sub_query_index` (0..3).
    2. `tasks=[(adapter_name, query_str, pillar_str), ...]`: runs explicit adapter/query/pillar tuples.
    3. `query="..."` (+ optional `adapters=[...]`): queries all or selected adapters for a single query.
    """
    coros: List[Awaitable[List[RagDocument]]] = []
    task_sq_indices: List[Optional[int]] = []

    def _resolve_adapter(name: str):
        fn_name = _ASYNC_ADAPTER_NAMES.get(name)
        return globals().get(fn_name) if fn_name else None

    if tasks is not None:
        for adapter_name, q_str, p_str in tasks:
            fn = _resolve_adapter(adapter_name)
            if fn is not None and q_str:
                coros.append(fn(q_str, p_str))
                task_sq_indices.append(None)
    elif sub_queries is not None:
        canonical_plan: List[Tuple[str, str, str, int]] = [
            ("semantic_scholar", sub_queries.academic_literature, "Academic Literature", 0),
            ("openalex", sub_queries.academic_literature, "Academic Literature", 0),
            ("internet_archive", sub_queries.historical_manuscripts, "Historical Manuscripts", 1),
            ("google_books", sub_queries.historical_manuscripts, "Historical Manuscripts", 1),
            ("google_books", sub_queries.scriptural_texts, "Scriptural/Classical Texts", 2),
            ("crossref", sub_queries.esoteric_origins, "Esoteric/Folklore Origins", 3),
        ]
        for adapter_name, q_str, p_str, sq_idx in canonical_plan:
            fn = _resolve_adapter(adapter_name)
            if fn is not None:
                coros.append(fn(q_str, p_str))
                task_sq_indices.append(sq_idx)
    elif query:
        selected = list(adapters) if adapters is not None else list(_ASYNC_ADAPTER_NAMES.keys())
        for adapter_name in selected:
            fn = _resolve_adapter(adapter_name)
            if fn is not None:
                coros.append(fn(query, pillar))
                task_sq_indices.append(None)

    if not coros:
        return []

    outcomes = await broker_gather_bounded(coros, max_concurrency=8, return_exceptions=True)
    all_docs: List[RagDocument] = []
    for sq_idx, outcome in zip(task_sq_indices, outcomes):
        if isinstance(outcome, Exception):
            logger.warning("Async search adapter task failed: %s", outcome)
            continue
        if isinstance(outcome, list):
            for doc in outcome:
                if sq_idx is not None and isinstance(doc.metadata, dict):
                    doc.metadata.setdefault("sub_query_index", sq_idx)
                all_docs.append(doc)
    return all_docs
