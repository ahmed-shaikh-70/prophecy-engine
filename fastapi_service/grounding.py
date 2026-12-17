import difflib
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Literal, Optional, Sequence, Tuple
from urllib.parse import urlsplit, urlunsplit

MAX_URL_LENGTH = 2000

TIER_VERIFIED_DIRECT_QUOTE: Literal["Verified Direct Quote"] = "Verified Direct Quote"
TIER_GROUNDED_SUMMARY: Literal["Grounded Summary (Abstract/Snippet Only)"] = (
    "Grounded Summary (Abstract/Snippet Only)"
)
TIER_UNVERIFIED_LEAD: Literal["Unverified Lead"] = "Unverified Lead"

EVIDENCE_INSUFFICIENT: Literal["Insufficient Evidence"] = "Insufficient Evidence"
EVIDENCE_NOT_APPLICABLE: Literal["Not Applicable"] = "Not Applicable"

GRANULARITY_FULL_TEXT: Literal["full_text"] = "full_text"
GRANULARITY_ABSTRACT: Literal["abstract"] = "abstract"
GRANULARITY_SNIPPET: Literal["snippet"] = "snippet"
GRANULARITY_METADATA: Literal["metadata"] = "metadata"

GroundingTierLiteral = Literal[
    "Verified Direct Quote",
    "Grounded Summary (Abstract/Snippet Only)",
    "Unverified Lead",
]
ContentGranularityLiteral = Literal["full_text", "abstract", "snippet", "metadata"]

_VALID_GRANULARITIES = frozenset({"full_text", "abstract", "snippet", "metadata"})
_CJK_RANGE_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_WORD_SPAN_RE = re.compile(r"[^\W_]+", re.UNICODE)

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "these",
        "this",
        "those",
        "to",
        "was",
        "were",
        "with",
    }
)


def sanitize_http_url(url: Optional[str], *, max_length: int = MAX_URL_LENGTH) -> Optional[str]:
    """
    Single shared HTTP(S) URL sanitizer.
    Returns the cleaned URL preserving path/query casing, or None if missing/invalid/unsafe.
    Rejects non-http(s) schemes, control/whitespace chars, missing hostnames, embedded credentials,
    and malformed ports.
    """
    if url is None:
        return None
    raw = str(url).strip()
    if not raw or len(raw) > max_length:
        return None
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return None
    try:
        parsed = urlsplit(raw)
        _ = parsed.port
    except ValueError:
        return None
    if (parsed.scheme or "").lower() not in ("http", "https"):
        return None
    if not parsed.netloc or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    return raw


def normalize_url(url: Optional[str]) -> str:
    """
    Single shared URL normalizer for deduplication and ownership checks.
    Returns a canonical lowercase string without fragments, default ports, or trailing slashes,
    or '' if the input is not a valid HTTP(S) URL.
    """
    cleaned = sanitize_http_url(url)
    if not cleaned:
        return ""
    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    if ":" in host and not host.startswith("["):
        netloc = f"[{host}]"
    else:
        netloc = host
    if port is not None:
        netloc = f"{netloc}:{port}"
    path = parsed.path.rstrip("/")
    canonical = urlunsplit((scheme, netloc, path, parsed.query, ""))
    return canonical.lower()


def normalize_granularity(
    content_granularity: Optional[str] = None,
    *,
    is_full_text: Optional[bool] = None,
) -> ContentGranularityLiteral:
    """Normalize arbitrary granularity labels to one of full_text|abstract|snippet|metadata."""
    raw = str(content_granularity or "").strip().lower().replace("-", "_").replace(" ", "_")
    if raw in _VALID_GRANULARITIES:
        if raw == "full_text" and is_full_text is False:
            return GRANULARITY_ABSTRACT
        return raw  # type: ignore[return-value]
    if is_full_text is True:
        return GRANULARITY_FULL_TEXT
    return GRANULARITY_ABSTRACT


def normalize_unicode_text(text: Optional[str]) -> str:
    """
    Normalize arbitrary Unicode text across Latin, Arabic, Hebrew, Greek, Cyrillic, and CJK:
    - NFKD decomposition + removal of combining non-spacing marks (Mn: harakat, niqqud, accents)
    - NFKC recomposition + casefolding + whitespace collapse.
    """
    raw = str(text or "")
    if not raw:
        return ""
    decomposed = unicodedata.normalize("NFKD", raw)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    recomposed = unicodedata.normalize("NFKC", stripped).casefold()
    return re.sub(r"\s+", " ", recomposed).strip()


def tokenize_unicode(text: Optional[str]) -> list[str]:
    """
    Extract meaningful Unicode tokens across Latin, Arabic, Hebrew, Greek, Cyrillic, and CJK.
    Emits character bigrams for non-spaced CJK runs and filters trivial stopwords / single ASCII letters.
    """
    norm = normalize_unicode_text(text)
    if not norm:
        return []

    tokens: list[str] = []
    for span in _WORD_SPAN_RE.findall(norm):
        if _CJK_RANGE_RE.search(span):
            idx = 0
            for m in _CJK_RANGE_RE.finditer(span):
                if m.start() > idx:
                    prefix = span[idx : m.start()]
                    if prefix and prefix not in _STOPWORDS and (len(prefix) >= 2 or prefix.isdigit()):
                        tokens.append(prefix)
                cjk_seg = m.group(0)
                if len(cjk_seg) == 1:
                    tokens.append(cjk_seg)
                else:
                    for i in range(len(cjk_seg) - 1):
                        tokens.append(cjk_seg[i : i + 2])
                idx = m.end()
            if idx < len(span):
                suffix = span[idx:]
                if suffix and suffix not in _STOPWORDS and (len(suffix) >= 2 or suffix.isdigit()):
                    tokens.append(suffix)
            continue

        if span in _STOPWORDS:
            continue
        if len(span) == 1 and span.isascii() and span.isalpha():
            continue
        tokens.append(span)

    return tokens


def _alnum_phrase(norm_text: str) -> str:
    return " ".join(_WORD_SPAN_RE.findall(norm_text))


def titles_match_strict(
    claimed_title: Optional[str],
    retrieved_title: Optional[str],
) -> bool:
    """
    Strictly compare a cited title against a retrieved source title.
    Prevents short generic words (e.g. 'Baal') from falsely matching long disparate titles,
    while allowing minor punctuation/subtitle or article ('The') variations.
    """
    norm_a = normalize_unicode_text(claimed_title)
    norm_b = normalize_unicode_text(retrieved_title)
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True

    alpha_a = _alnum_phrase(norm_a)
    alpha_b = _alnum_phrase(norm_b)
    if alpha_a and alpha_a == alpha_b:
        return True

    toks_a = set(tokenize_unicode(claimed_title))
    toks_b = set(tokenize_unicode(retrieved_title))
    if not toks_a or not toks_b:
        return False

    if toks_a == toks_b:
        return True

    overlap = toks_a & toks_b
    if len(overlap) < 2:
        return False

    union_len = len(toks_a | toks_b)
    jaccard = len(overlap) / union_len
    cov_a = len(overlap) / len(toks_a)
    cov_b = len(overlap) / len(toks_b)

    if jaccard >= 0.60 and min(cov_a, cov_b) >= 0.60:
        return True

    # Subtitle / parenthetical expansion check (requires >= 3 meaningful overlapping tokens)
    if len(overlap) >= 3 and max(cov_a, cov_b) >= 0.85:
        shorter_norm, longer_norm = (
            (norm_a, norm_b) if len(toks_a) <= len(toks_b) else (norm_b, norm_a)
        )
        shorter_alpha = _alnum_phrase(shorter_norm)
        longer_main = re.split(r"[:(\u2014\u2013]| - ", longer_norm, maxsplit=1)[0]
        longer_main_alpha = _alnum_phrase(longer_main)
        if shorter_alpha and longer_main_alpha and shorter_alpha == longer_main_alpha:
            return True

    return False


def verify_verbatim_quote(
    quote: Optional[str],
    source_text: Optional[str],
) -> bool:
    """
    Verify that `quote` appears verbatim or with >= 0.80 contiguous sequence overlap
    (requiring >= 4 non-trivial words) inside `source_text`.
    """
    norm_q = normalize_unicode_text(quote)
    norm_s = normalize_unicode_text(source_text)
    if not norm_q or not norm_s:
        return False

    clean_q = _alnum_phrase(norm_q)
    clean_s = _alnum_phrase(norm_s)
    q_words = tokenize_unicode(quote)
    if not q_words:
        return False

    if len(q_words) < 4:
        return bool(clean_q and clean_q == clean_s and len(q_words) >= 2)

    if norm_q in norm_s or (clean_q and clean_q in clean_s):
        return True

    s_words = tokenize_unicode(source_text)
    if len(s_words) < 4:
        return False

    matcher = difflib.SequenceMatcher(None, q_words, s_words, autojunk=False)
    longest = matcher.find_longest_match(0, len(q_words), 0, len(s_words))
    if longest.size >= 4 and (longest.size / len(q_words)) >= 0.80:
        return True

    # Allow isolated 1-word OCR/inflection gap inside a tight contiguous source window
    blocks = matcher.get_matching_blocks()[:-1]
    max_span = len(q_words) + 2
    for i, start_block in enumerate(blocks):
        matched_count = 0
        for end_block in blocks[i:]:
            if (end_block.b + end_block.size) - start_block.b > max_span:
                break
            matched_count += end_block.size
            if matched_count >= 4 and (matched_count / len(q_words)) >= 0.80:
                return True

    return False


def token_overlap_score(
    claim_text: Optional[str],
    source_text: Optional[str],
) -> Tuple[int, float]:
    """
    Compute meaningful Unicode token overlap between a claim/summary and retrieved source text.
    Returns (overlapping_unique_token_count, overlap_ratio_against_claim_tokens).
    """
    claim_tokens = set(tokenize_unicode(claim_text))
    if not claim_tokens:
        return (0, 0.0)
    source_tokens = set(tokenize_unicode(source_text))
    if not source_tokens:
        return (0, 0.0)
    overlap = claim_tokens & source_tokens
    return (len(overlap), len(overlap) / len(claim_tokens))


@dataclass(frozen=True)
class GroundingClassification:
    grounding_tier: GroundingTierLiteral
    content_granularity: ContentGranularityLiteral
    quote_verified: bool
    verified_url: Optional[str]
    overlap_tokens: int
    overlap_ratio: float
    reason: str


def classify_tier(
    *,
    claimed_quote: Optional[str],
    claimed_summary: Optional[str] = None,
    claimed_title: Optional[str] = None,
    claimed_url: Optional[str] = None,
    source_text: Optional[str] = None,
    source_title: Optional[str] = None,
    source_url: Optional[str] = None,
    content_granularity: Optional[str] = "abstract",
    is_full_text: Optional[bool] = None,
    min_overlap_tokens: int = 3,
    min_overlap_ratio: float = 0.25,
) -> GroundingClassification:
    """
    Classify a model-produced citation against a retrieved source under the 3-level policy:
    1. full_text + strict verbatim quote match -> 'Verified Direct Quote' (quote_verified=True, keeps real URL)
    2. Matching retrieved source (URL or strict title) + token overlap floor on abstract/snippet/metadata
       (or non-verbatim paraphrase of full_text) -> 'Grounded Summary (Abstract/Snippet Only)'
       (quote_verified=False, keeps real URL)
    3. Anything else -> 'Unverified Lead' (quote_verified=False, verified_url=None)
    """
    gran = normalize_granularity(content_granularity, is_full_text=is_full_text)
    safe_source_url = sanitize_http_url(source_url)

    norm_claimed_url = normalize_url(claimed_url)
    norm_source_url = normalize_url(source_url)
    url_matched = bool(norm_claimed_url and norm_source_url and norm_claimed_url == norm_source_url)
    title_matched = titles_match_strict(claimed_title, source_title)

    # If the caller supplied identity fields on both sides, verify identity match before trusting the match.
    has_claimed_identity = bool((claimed_url or "").strip() or (claimed_title or "").strip())
    has_source_identity = bool((source_url or "").strip() or (source_title or "").strip())
    if has_claimed_identity and has_source_identity and not (url_matched or title_matched):
        return GroundingClassification(
            grounding_tier=TIER_UNVERIFIED_LEAD,
            content_granularity=gran,
            quote_verified=False,
            verified_url=None,
            overlap_tokens=0,
            overlap_ratio=0.0,
            reason="source_identity_mismatch",
        )

    # Tier 1: strict verbatim match is ONLY possible for full_text sources.
    if gran == GRANULARITY_FULL_TEXT and verify_verbatim_quote(claimed_quote, source_text):
        ov_cnt, ov_ratio = token_overlap_score(claimed_quote, source_text)
        return GroundingClassification(
            grounding_tier=TIER_VERIFIED_DIRECT_QUOTE,
            content_granularity=GRANULARITY_FULL_TEXT,
            quote_verified=True,
            verified_url=safe_source_url,
            overlap_tokens=ov_cnt,
            overlap_ratio=ov_ratio,
            reason="full_text_verbatim_match",
        )

    # Tier 2: URL/title match + token-overlap floor against retrieved text (keeps real URL, quote_verified=False).
    claim_probe = " ".join(
        part.strip()
        for part in (claimed_quote or "", claimed_summary or "")
        if part and part.strip()
    )
    source_corpus = " ".join(
        part.strip()
        for part in (source_text or "", source_title or "")
        if part and part.strip()
    )

    ov_cnt, ov_ratio = token_overlap_score(claim_probe, source_corpus)
    claim_tok_len = len(set(tokenize_unicode(claim_probe)))
    source_tok_len = len(set(tokenize_unicode(source_text)))

    if gran == GRANULARITY_METADATA:
        # Metadata-only records (e.g. Internet Archive / abstract-less Crossref) have short descriptions.
        required_tokens = min(2, max(1, claim_tok_len)) if claim_tok_len > 0 else 0
        passes_overlap = (
            (url_matched or title_matched)
            and (
                (claim_tok_len == 0 and bool(source_title))
                or (ov_cnt >= required_tokens and (ov_ratio >= 0.20 or ov_cnt >= 3))
                or (source_tok_len < 6 and title_matched)
            )
        )
    else:
        required_tokens = min(min_overlap_tokens, max(2, claim_tok_len)) if claim_tok_len >= 2 else 2
        passes_overlap = (
            claim_tok_len >= 2
            and ov_cnt >= required_tokens
            and (ov_ratio >= min_overlap_ratio or ov_cnt >= 4)
        )

    if passes_overlap:
        return GroundingClassification(
            grounding_tier=TIER_GROUNDED_SUMMARY,
            content_granularity=gran,
            quote_verified=False,
            verified_url=safe_source_url,
            overlap_tokens=ov_cnt,
            overlap_ratio=ov_ratio,
            reason=(
                "full_text_paraphrase_overlap"
                if gran == GRANULARITY_FULL_TEXT
                else f"{gran}_overlap_match"
            ),
        )

    return GroundingClassification(
        grounding_tier=TIER_UNVERIFIED_LEAD,
        content_granularity=gran,
        quote_verified=False,
        verified_url=None,
        overlap_tokens=ov_cnt,
        overlap_ratio=ov_ratio,
        reason="below_overlap_floor",
    )


def find_best_matching_source(
    *,
    claimed_title: Optional[str],
    claimed_url: Optional[str],
    claimed_quote: Optional[str],
    claimed_summary: Optional[str] = None,
    candidates: Sequence[Any],
) -> Tuple[Optional[Any], GroundingClassification]:
    """
    Match a model citation against candidate retrieved sources (dicts or InflatedContextChunk/RagDocument objects)
    and return (best_candidate_or_None, GroundingClassification).
    Prefers Verified Direct Quote > Grounded Summary (higher overlap) > Unverified Lead.
    """
    best_cand: Optional[Any] = None
    best_cls = GroundingClassification(
        grounding_tier=TIER_UNVERIFIED_LEAD,
        content_granularity=GRANULARITY_ABSTRACT,
        quote_verified=False,
        verified_url=None,
        overlap_tokens=0,
        overlap_ratio=0.0,
        reason="no_matching_source",
    )
    tier_rank = {
        TIER_UNVERIFIED_LEAD: 0,
        TIER_GROUNDED_SUMMARY: 1,
        TIER_VERIFIED_DIRECT_QUOTE: 2,
    }

    for cand in candidates:
        if isinstance(cand, dict):
            meta = cand.get("metadata") if isinstance(cand.get("metadata"), dict) else {}
            s_title = cand.get("title") or meta.get("title")
            s_url = cand.get("url") or meta.get("url")
            s_text = (
                cand.get("inflated_window_text")
                or cand.get("matched_paragraph")
                or cand.get("content")
                or cand.get("snippet")
                or ""
            )
            s_gran = cand.get("contentGranularity") or meta.get("contentGranularity")
            s_full = cand.get("is_full_text")
            if s_full is None:
                s_full = meta.get("is_full_text")
        else:
            meta = getattr(cand, "metadata", None) or {}
            s_title = getattr(cand, "title", None) or (meta.get("title") if isinstance(meta, dict) else None)
            s_url = getattr(cand, "url", None) or (meta.get("url") if isinstance(meta, dict) else None)
            s_text = (
                getattr(cand, "inflated_window_text", None)
                or getattr(cand, "matched_paragraph", None)
                or getattr(cand, "content", None)
                or getattr(cand, "snippet", None)
                or ""
            )
            s_gran = getattr(cand, "contentGranularity", None) or (
                meta.get("contentGranularity") if isinstance(meta, dict) else None
            )
            s_full = getattr(cand, "is_full_text", None)
            if s_full is None and isinstance(meta, dict):
                s_full = meta.get("is_full_text")

        res = classify_tier(
            claimed_quote=claimed_quote,
            claimed_summary=claimed_summary,
            claimed_title=claimed_title,
            claimed_url=claimed_url,
            source_text=s_text,
            source_title=s_title,
            source_url=s_url,
            content_granularity=s_gran,
            is_full_text=s_full,
        )
        cur_score = (tier_rank[res.grounding_tier], res.overlap_tokens, res.overlap_ratio)
        best_score = (tier_rank[best_cls.grounding_tier], best_cls.overlap_tokens, best_cls.overlap_ratio)
        if cur_score > best_score and res.grounding_tier != TIER_UNVERIFIED_LEAD:
            best_cand = cand
            best_cls = res

    return (best_cand, best_cls)
