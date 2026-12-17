import asyncio
import html
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Awaitable, Dict, Iterable, List, Literal, Optional, Sequence, Tuple, TypeVar

import httpx

from .. import evidence_broker
from ..config import (
    get_contact_email,
    get_crossref_mailto,
    get_openalex_email,
)
from ..schemas import RagDocument

logger = logging.getLogger(__name__)

T = TypeVar("T")

ContentGranularity = Literal["full_text", "abstract", "snippet", "metadata"]
CoverageStatus = Literal["ok", "empty", "timeout", "error"]

MAX_API_JSON_BYTES = 1048576
MAX_XML_BYTES = 262144
DEFAULT_ADAPTER_TIMEOUT = 6.0
ADAPTER_RETRIES = 1
ADAPTER_BACKOFF = 0.4

_DOT_SENTINEL = "\uE000"
PMCID_RE = re.compile(r"^PMC\d{1,12}$", re.IGNORECASE)
IA_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

# Scholarly, title, biblical, and era abbreviations protected from sentence splitting.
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

_YEAR_RE = re.compile(r"\b(1\d{3}|20\d{2})\b")
_NON_CONTENT_TAG_RE = re.compile(
    r"<(script|style|noscript|template)[^>]*>.*?</\1>",
    flags=re.DOTALL | re.IGNORECASE,
)
_BLOCK_END_RE = re.compile(
    r"</?(?:p|div|br|li|tr|h[1-6]|blockquote|section|article|jats:p|jats:sec|jats:title)[^>]*>",
    flags=re.IGNORECASE,
)


@dataclass
class AdapterOutcome:
    """Structured return object from every retrieval adapter (never raises)."""

    source: str
    adapter: str
    status: CoverageStatus
    documents: List[RagDocument] = field(default_factory=list)
    error: Optional[str] = None

    def to_coverage(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "status": self.status,
            "count": len(self.documents),
        }


def get_contact_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Build polite Wikimedia/OpenAlex/Crossref-compliant HTTP headers using CONTACT_EMAIL."""
    email = get_contact_email() or get_openalex_email() or get_crossref_mailto()
    if email:
        ua = f"ProphecyEngine/3.0 (https://github.com/prophecy-engine; mailto:{email})"
    else:
        ua = "ProphecyEngine/3.0 (https://github.com/prophecy-engine; academic-research-evaluator)"
    headers: Dict[str, str] = {"User-Agent": ua}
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


def _protect_abbreviations(text: str) -> str:
    return _ABBREV_PATTERN.sub(lambda m: m.group(0).replace(".", _DOT_SENTINEL), text)


def strip_jats_and_html(raw_text: Optional[str]) -> str:
    """Strip JATS XML tags, HTML tags, scripts/styles, and decode entities cleanly."""
    if not raw_text:
        return ""
    cleaned = _NON_CONTENT_TAG_RE.sub(" ", str(raw_text))
    # Drop JATS Abstract heading boilerplate like <jats:title>Abstract</jats:title>
    cleaned = re.sub(
        r"<jats:title[^>]*>\s*abstract\s*</jats:title>",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = _BLOCK_END_RE.sub("\n\n", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = unicodedata.normalize("NFKC", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def clean_title(raw_title: Optional[str]) -> str:
    """Clean markup, entities, and embedded newlines/tabs from titles."""
    if not raw_title:
        return ""
    text = re.sub(r"<[^>]+>", " ", str(raw_title))
    text = html.unescape(text)
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_year(raw: Any) -> str:
    """Extract a 4-digit publication year string when available, else empty string."""
    if raw is None:
        return ""
    if isinstance(raw, int):
        return str(raw) if 1000 <= raw <= 2100 else ""
    if isinstance(raw, list) and raw:
        return extract_year(raw[0])
    s = str(raw).strip()
    if not s or s.upper() == "N/A":
        return ""
    if re.fullmatch(r"\d{4}", s):
        return s
    m = _YEAR_RE.search(s)
    return m.group(1) if m else s[:12]


def build_ordered_paragraphs(raw_body: str, min_len: int = 20) -> List[str]:
    """
    Segment real fetched document text into an ordered list of genuine paragraphs
    for +/- 2 paragraph context window inflation, with zero synthetic boilerplate.
    Preserves scholarly abbreviations and supports all Unicode scripts.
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
        block_text = re.sub(r"\s+", " ", block).strip()
        if not block_text:
            continue
        if len(block_text) <= 380:
            paragraphs.append(block_text)
            continue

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

    return [p for p in paragraphs if len(p) >= min_len]


def _extract_pmc_paragraphs_from_xml(xml_text: str) -> str:
    """Extract clean body <p> paragraphs from Europe PMC fullTextXML."""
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


def classify_error_status(exc: BaseException) -> CoverageStatus:
    """Classify an adapter exception into 'timeout' or 'error'."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
        return "timeout"
    return "error"


def make_rag_document(
    *,
    source: str,
    title: str,
    url: str,
    paragraphs: Sequence[str],
    pillar: str,
    content_granularity: ContentGranularity,
    source_type: str,
    origin: str,
    authors: str = "",
    year: Any = "",
    doi: str = "",
    venue: str = "",
    extra_meta: Optional[Dict[str, Any]] = None,
) -> Optional[RagDocument]:
    """Construct a standardized RagDocument with honest granularity metadata."""
    clean_t = clean_title(title)
    clean_paras = [p.strip() for p in paragraphs if p and p.strip()]
    if not clean_t or not clean_paras:
        return None
    year_str = extract_year(year)
    snippet = clean_paras[0][:360]
    is_full_text = content_granularity == "full_text"
    meta: Dict[str, Any] = {
        "title": clean_t,
        "authors": authors.strip(),
        "author": authors.strip(),
        "year": year_str,
        "venue": venue.strip(),
        "pillar": pillar,
        "url": (url or "").strip(),
        "doi": _clean_doi(doi),
        "is_full_text": is_full_text,
        "contentGranularity": content_granularity,
        "sourceType": source_type,
        "origin": origin,
        "snippet": snippet,
    }
    if extra_meta:
        meta.update(extra_meta)
    return RagDocument(
        source=source,
        content="\n\n".join(clean_paras),
        paragraphs=clean_paras,
        metadata=meta,
    )


async def gather_with_soft_deadline(
    coros: Iterable[Awaitable[T]],
    deadline_s: float,
    *,
    max_concurrency: int = 8,
) -> List[Tuple[bool, Any]]:
    """
    Run awaitables concurrently up to a soft wall-clock deadline via
    `evidence_broker.broker_gather_with_deadline`, returning `(completed, value_or_exc)`
    tuples in original positional order.
    """
    coro_list = list(coros)
    if not coro_list:
        return []

    raw_results = await evidence_broker.broker_gather_with_deadline(
        coro_list,
        deadline_s=max(0.1, float(deadline_s)),
        max_concurrency=max_concurrency,
        return_exceptions=True,
    )
    normalized: List[Tuple[bool, Any]] = []
    for item in raw_results:
        if isinstance(item, (asyncio.TimeoutError, TimeoutError)):
            normalized.append((False, item))
        else:
            normalized.append((True, item))
    return normalized
