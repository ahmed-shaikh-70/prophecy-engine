import logging
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Literal, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..schemas import RagDocument

logger = logging.getLogger(__name__)

RetrievalStatus = Literal["Verified", "Limited Evidence", "Insufficient Evidence"]

DEFAULT_RELEVANCE_FLOOR = 0.28
GRANULARITY_RANK: Dict[str, int] = {
    "full_text": 3,
    "abstract": 2,
    "snippet": 1,
    "metadata": 0,
}

_SEMITIC_MARKS_RE = re.compile(
    r"[\u0591-\u05C7\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]"
)
_CJK_SPAN_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+"
)
# Glottal / transliteration apostrophes stripped during lexical matching so Qur'an == Quran, Ba'al == Baal
_TRANSLIT_APOSTROPHE_RE = re.compile(r"['’`ʾʿʻʼ]")
_TRACKING_PARAMS = frozenset(
    {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid"}
)

_QUESTION_AND_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "actually",
        "after",
        "again",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "between",
        "both",
        "but",
        "by",
        "can",
        "claim",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "during",
        "each",
        "explain",
        "false",
        "few",
        "for",
        "from",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "like",
        "may",
        "me",
        "might",
        "more",
        "most",
        "my",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "on",
        "once",
        "one",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "people",
        "please",
        "real",
        "really",
        "said",
        "same",
        "say",
        "says",
        "scholar",
        "scholars",
        "see",
        "she",
        "should",
        "so",
        "some",
        "such",
        "tell",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "think",
        "this",
        "those",
        "through",
        "to",
        "too",
        "true",
        "under",
        "until",
        "up",
        "us",
        "verify",
        "very",
        "was",
        "way",
        "we",
        "were",
        "what",
        "when",
        "where",
        "whether",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    }
)

# Soft filler verbs stripped during entity-only rescue pass (and overly conversational queries)
_RESCUE_FILLER_WORDS = frozenset(
    {
        "author",
        "authored",
        "believe",
        "believed",
        "create",
        "created",
        "debunk",
        "debunked",
        "evidence",
        "exist",
        "existed",
        "fact",
        "happen",
        "happened",
        "historical",
        "history",
        "invent",
        "invented",
        "made",
        "make",
        "mean",
        "meaning",
        "means",
        "mention",
        "mentioned",
        "myth",
        "origin",
        "origins",
        "prove",
        "proven",
        "research",
        "study",
        "teach",
        "teaches",
        "tradition",
        "write",
        "written",
        "wrote",
    }
)


@dataclass
class RelevanceGateResult:
    """Result of relevance filtering and optional single-shot rescue pass."""

    documents: List[RagDocument]
    coverage: List[Dict[str, Any]] = field(default_factory=list)
    retrieval_status: RetrievalStatus = "Insufficient Evidence"
    scores: List[float] = field(default_factory=list)
    rescue_attempted: bool = False
    rescue_query: Optional[str] = None


def normalize_for_matching(text: Optional[str]) -> str:
    """
    Unicode-safe normalization for lexical matching:
    - NFKD decomposition + stripping combining non-spacing marks (accents, harakat, niqqud)
    - Strips internal transliteration apostrophes/glottal marks so Qur'an == Quran, Baʿal == Baal
    - NFKC + casefold
    """
    raw = str(text or "")
    if not raw:
        return ""
    decomposed = unicodedata.normalize("NFKD", raw)
    no_marks = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    no_marks = _SEMITIC_MARKS_RE.sub("", no_marks)
    no_marks = _TRANSLIT_APOSTROPHE_RE.sub("", no_marks)
    return unicodedata.normalize("NFKC", no_marks).casefold()


def tokenize_bm25(text: Optional[str]) -> List[str]:
    """
    Tokenize text across Latin, Arabic, Hebrew, Greek, Cyrillic, and CJK scripts,
    preserving exact textual citations (e.g. 18:60, 27:17), catalog shelfmarks (BM 38283),
    alphanumeric reference codes (H1168), and emitting character bigrams for non-spaced CJK runs.
    """
    raw = unicodedata.normalize("NFKC", str(text or "")).lower()
    raw = _SEMITIC_MARKS_RE.sub("", raw)
    # Collapse transliteration apostrophes inside words so Qur'an -> quran
    raw = re.sub(r"(?<=\w)['’`ʾʿʻʼ](?=\w)", "", raw)
    raw_tokens = re.findall(r"[^\W_]+(?::[0-9]+)?", raw, re.UNICODE)
    tokens: List[str] = []
    for tok in raw_tokens:
        tokens.append(tok)
        for cjk_span in _CJK_SPAN_RE.findall(tok):
            if len(cjk_span) >= 2:
                for i in range(len(cjk_span) - 1):
                    bigram = cjk_span[i : i + 2]
                    if bigram != tok:
                        tokens.append(bigram)
    return tokens


def _normalize_match_token(token: str) -> str:
    """Fold accents/diacritics and simple English plurals for overlap matching."""
    norm = normalize_for_matching(token)
    norm = re.sub(r"[^\w:]", "", norm, flags=re.UNICODE)
    if norm.isascii() and len(norm) >= 5:
        if norm.endswith("ies") and len(norm) > 5:
            return norm[:-3] + "y"
        if norm.endswith("es") and norm[-3] in ("s", "x", "z", "h"):
            return norm[:-2]
        if norm.endswith("s") and not norm.endswith(("ss", "us", "is")):
            return norm[:-1]
    return norm


def _iter_surface_tokens(text: str) -> List[str]:
    """Extract Unicode surface tokens preserving original casing and internal hyphens/apostrophes."""
    cleaned = unicodedata.normalize("NFKC", text or "")
    tokens: List[str] = []
    buf: List[str] = []
    n = len(cleaned)
    for i, ch in enumerate(cleaned):
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "N", "M"):
            buf.append(ch)
        elif (
            ch in (":", "-", "'", "’", "ʾ", "ʿ")
            and buf
            and i + 1 < n
            and unicodedata.category(cleaned[i + 1])[0] in ("L", "N", "M")
        ):
            buf.append(ch)
        else:
            if buf:
                tokens.append("".join(buf))
                buf.clear()
    if buf:
        tokens.append("".join(buf))
    return tokens


def extract_content_tokens(text: str) -> List[str]:
    """Extract deduplicated meaningful normalized tokens from a query (Unicode-safe)."""
    raw_tokens = tokenize_bm25(normalize_for_matching(text))
    seen: set[str] = set()
    content: List[str] = []
    for tok in raw_tokens:
        if tok in _QUESTION_AND_STOPWORDS:
            continue
        if tok.isascii() and len(tok) < 2 and not tok.isdigit():
            continue
        if tok not in seen:
            seen.add(tok)
            content.append(tok)
    if not content and raw_tokens:
        for tok in raw_tokens:
            if tok not in seen:
                seen.add(tok)
                content.append(tok)
    return content


def distill_query(query: str, max_terms: int = 8) -> str:
    """
    Deterministic, Unicode-safe query distillation: removes question words and stopwords
    while preserving proper-noun casing, acronyms, non-Latin scripts, and verse citations.
    """
    cleaned = unicodedata.normalize("NFKC", re.sub(r"\s+", " ", (query or "").strip()))
    if not cleaned:
        return ""
    surface = _iter_surface_tokens(cleaned)
    seen: set[str] = set()
    kept: List[str] = []
    for tok in surface:
        if not any(unicodedata.category(c)[0] in ("L", "N") for c in tok):
            continue
        key = normalize_for_matching(tok)
        if not key or key in _QUESTION_AND_STOPWORDS:
            continue
        if tok.isascii() and len(key) < 2 and not key.isdigit():
            continue
        if key in seen:
            continue
        seen.add(key)
        kept.append(tok)
        if len(kept) >= max_terms:
            break

    if not kept:
        return cleaned[:120]
    return " ".join(kept)


def extract_entity_keywords(query: str, max_terms: int = 5) -> str:
    """
    Extract concise entity-only keywords for the rescue pass by dropping conversational
    verbs and generic research words while preserving core entities and scripts.
    """
    cleaned = unicodedata.normalize("NFKC", re.sub(r"\s+", " ", (query or "").strip()))
    if not cleaned:
        return ""
    surface = _iter_surface_tokens(cleaned)

    # First pass: keep non-stopword, non-filler tokens (preferring proper nouns / non-ASCII / long words)
    candidates: List[Tuple[int, int, str]] = []
    seen: set[str] = set()
    for idx, tok in enumerate(surface):
        if not any(unicodedata.category(c)[0] in ("L", "N") for c in tok):
            continue
        key = normalize_for_matching(tok)
        if not key or key in _QUESTION_AND_STOPWORDS or key in _RESCUE_FILLER_WORDS:
            continue
        if tok.isascii() and len(key) < 2 and not key.isdigit():
            continue
        if key in seen:
            continue
        seen.add(key)

        priority = 1
        if not tok.isascii():
            priority = 3
        elif tok.isupper() and len(tok) >= 2:
            priority = 3
        elif idx > 0 and tok[0].isupper():
            priority = 3
        elif len(key) >= 6:
            priority = 2
        candidates.append((priority, idx, tok))

    if not candidates:
        return distill_query(cleaned, max_terms=max_terms)

    # Select top-priority terms, then restore original query word order
    top = sorted(candidates, key=lambda x: (-x[0], x[1]))[:max_terms]
    top_ordered = sorted(top, key=lambda x: x[1])
    return " ".join(tok for _, _, tok in top_ordered)


async def distill_query_async(
    query: str,
    *,
    use_llm_for_long: bool = True,
    long_word_threshold: int = 14,
) -> str:
    """
    Distill a user query for retrieval.
    Always uses fast deterministic distillation for normal queries; optionally calls
    `llm_gateway.generate_text(role="lite")` ONCE for long multi-clause queries (>=14 words).
    """
    deterministic = distill_query(query)
    raw = (query or "").strip()
    if not use_llm_for_long or len(raw.split()) < long_word_threshold:
        return deterministic

    try:
        from .. import llm_gateway  # type: ignore

        gen_text = getattr(llm_gateway, "generate_text", None)
        if not callable(gen_text):
            return deterministic

        prompt = (
            "Extract 3 to 6 concise search keywords (entities, concepts, or terms only; "
            "no punctuation, no quotes, no explanation) that best search academic and "
            f"reference databases for this question:\n\n{raw[:400]}"
        )
        res = await gen_text(
            role="lite",
            prompt=prompt,
            max_output_tokens=48,
            endpoint="query_distill",
            timeout_s=6.0,
        )
        text = res if isinstance(res, str) else getattr(res, "text", "") or ""
        candidate = distill_query(text.splitlines()[0] if text else "", max_terms=6)
        if candidate and len(candidate.split()) >= 2:
            return candidate
    except Exception as exc:
        logger.debug("Optional lite-LLM query distillation skipped: %s", exc)

    return deterministic


def _normalize_doi(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if not val:
        return ""
    val = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", val)
    val = re.sub(r"^doi:\s*", "", val)
    return val.strip()


def _normalize_url(raw: Any) -> str:
    val = str(raw or "").strip()
    if not val:
        return ""
    try:
        parts = urlsplit(val)
        host = (parts.netloc or "").lower()
        path = (parts.path or "").rstrip("/")
        filtered_q = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=False)
            if k.lower() not in _TRACKING_PARAMS
        ]
        query = urlencode(sorted(filtered_q))
        # Normalize http/https to same canonical key for dedup
        return urlunsplit(("https", host, path, query, "")).lower()
    except Exception:
        return val.rstrip("/").lower()


def _normalize_title(raw: Any) -> str:
    normalized = normalize_for_matching(str(raw or ""))
    return re.sub(r"[\W_]+", " ", normalized, flags=re.UNICODE).strip()


def _doc_richness(doc: RagDocument) -> Tuple[int, int, int, int]:
    meta = doc.metadata or {}
    gran = str(meta.get("contentGranularity") or "").strip().lower()
    gran_rank = GRANULARITY_RANK.get(gran, 3 if meta.get("is_full_text") else 1)
    is_ft = 1 if bool(meta.get("is_full_text")) else 0
    n_paras = len(doc.paragraphs or [])
    n_chars = len(doc.content or "")
    return (gran_rank, is_ft, n_paras, n_chars)


def deduplicate_documents(
    docs: Sequence[RagDocument],
    *,
    per_pillar: bool = False,
) -> List[RagDocument]:
    """
    Deduplicate RagDocuments by normalized DOI, normalized URL, and normalized Unicode title,
    always retaining the richer document (full_text > abstract > snippet > metadata).
    """
    deduped: List[RagDocument] = []
    doi_map: Dict[Tuple[str, str], int] = {}
    url_map: Dict[Tuple[str, str], int] = {}
    title_map: Dict[Tuple[str, str], int] = {}

    for doc in docs:
        meta = doc.metadata or {}
        scope = str(meta.get("pillar") or "General") if per_pillar else ""
        norm_doi = _normalize_doi(meta.get("doi"))
        norm_url = _normalize_url(meta.get("url"))
        norm_title = _normalize_title(meta.get("title"))

        match_idx: Optional[int] = None
        if norm_doi and (scope, norm_doi) in doi_map:
            match_idx = doi_map[(scope, norm_doi)]
        elif norm_url and (scope, norm_url) in url_map:
            match_idx = url_map[(scope, norm_url)]
        elif norm_title and (scope, norm_title) in title_map:
            match_idx = title_map[(scope, norm_title)]

        if match_idx is None:
            idx = len(deduped)
            deduped.append(doc)
        else:
            idx = match_idx
            if _doc_richness(doc) > _doc_richness(deduped[idx]):
                deduped[idx] = doc

        if norm_doi:
            doi_map.setdefault((scope, norm_doi), idx)
        if norm_url:
            url_map.setdefault((scope, norm_url), idx)
        if norm_title:
            title_map.setdefault((scope, norm_title), idx)

    return deduped


def score_documents_absolute(
    original_query: str,
    docs: Sequence[RagDocument],
    *,
    k1: float = 1.5,
    b: float = 0.75,
) -> List[Tuple[float, int, int]]:
    """
    Compute absolute relevance scores in [0.0, 1.0] for each document against the
    ORIGINAL user question (NOT max-normalised).

    Returns list of `(score, matched_unique_terms, total_query_terms)` tuples aligned with `docs`.
    """
    if not docs:
        return []

    raw_q_terms = extract_content_tokens(original_query)
    if not raw_q_terms:
        return [(0.0, 0, 0) for _ in docs]

    q_stems: List[str] = []
    seen_stems: set[str] = set()
    for t in raw_q_terms:
        st = _normalize_match_token(t)
        if st and st not in seen_stems:
            seen_stems.add(st)
            q_stems.append(st)

    total_q = len(q_stems)
    q_bigrams = [f"{q_stems[i]} {q_stems[i + 1]}" for i in range(total_q - 1)]

    # Prepare tokenized titles and bodies (bounded to first 5000 chars for fast scoring)
    doc_title_tokens: List[List[str]] = []
    doc_body_tokens: List[List[str]] = []
    doc_combined_tokens: List[List[str]] = []

    for doc in docs:
        meta = doc.metadata or {}
        t_toks = [_normalize_match_token(t) for t in tokenize_bm25(str(meta.get("title") or ""))]
        b_toks = [_normalize_match_token(t) for t in tokenize_bm25((doc.content or "")[:5000])]
        doc_title_tokens.append([t for t in t_toks if t])
        doc_body_tokens.append([t for t in b_toks if t])
        # Title terms weighted into combined document representation
        doc_combined_tokens.append([t for t in t_toks if t] * 2 + [t for t in b_toks if t])

    n_docs = len(docs)
    avgdl = sum(len(toks) for toks in doc_combined_tokens) / max(1, n_docs)

    df: Counter[str] = Counter()
    for toks in doc_combined_tokens:
        for term in set(toks):
            df[term] += 1

    results: List[Tuple[float, int, int]] = []
    for idx, doc in enumerate(docs):
        t_toks = doc_title_tokens[idx]
        b_toks = doc_body_tokens[idx]
        c_toks = doc_combined_tokens[idx]

        t_set = set(t_toks)
        all_set = t_set | set(b_toks)
        tf = Counter(c_toks)
        doc_len = max(1, len(c_toks))

        matched_title = sum(1 for qt in q_stems if qt in t_set)
        matched_all = sum(1 for qt in q_stems if qt in all_set)

        if matched_all == 0:
            results.append((0.0, 0, total_q))
            continue

        title_cov = matched_title / total_q
        body_cov = matched_all / total_q

        # True absolute BM25 (smooth IDF with floor >= ln(2) so single-doc corpora score fairly)
        bm25_raw = 0.0
        for qt in q_stems:
            freq = tf.get(qt, 0)
            if freq <= 0:
                continue
            term_df = df.get(qt, 0)
            idf = max(math.log(2.0), math.log(1.0 + (n_docs - term_df + 0.5) / (term_df + 0.5)))
            denom = freq + k1 * (1.0 - b + b * (doc_len / max(1.0, avgdl)))
            bm25_raw += idf * ((freq * (k1 + 1.0)) / max(1e-9, denom))

        # Absolute saturation per query term (no max-normalization across docs!)
        expected_scale = max(2.2, 1.4 * total_q)
        bm25_sat = bm25_raw / (bm25_raw + expected_scale)

        # Phrase/bigram bonus for contiguous query terms appearing in title or body
        phrase_bonus = 0.0
        if q_bigrams:
            title_joined = " ".join(t_toks)
            body_joined = " ".join(b_toks[:800])
            title_bg_hits = sum(1 for bg in q_bigrams if bg in title_joined)
            body_bg_hits = sum(1 for bg in q_bigrams if bg in body_joined)
            if title_bg_hits > 0:
                phrase_bonus = min(0.18, 0.12 + 0.06 * (title_bg_hits / len(q_bigrams)))
            elif body_bg_hits > 0:
                phrase_bonus = min(0.12, 0.07 + 0.05 * (body_bg_hits / len(q_bigrams)))

        base_score = round(min(1.0, max(0.0, (0.42 * body_cov) + (0.28 * title_cov) + (0.22 * bm25_sat) + phrase_bonus)), 4)
        results.append((base_score, matched_all, total_q))

    return results


def passes_relevance_floor(
    score: float,
    matched_terms: int,
    total_query_terms: int,
    *,
    min_score: float = DEFAULT_RELEVANCE_FLOOR,
) -> bool:
    """
    Absolute relevance gate preventing off-topic padding:
    - Score must clear absolute floor (slightly softer for long 4+ term queries).
    - Multi-term queries (>= 2 content terms) must match at least 2 terms OR have strong
      single-term coverage when the query is very short and score >= 0.42.
    """
    if total_query_terms <= 0 or matched_terms <= 0:
        return False

    effective_floor = min_score if total_query_terms <= 3 else max(0.22, min_score - 0.05)
    if score < effective_floor:
        return False

    if total_query_terms == 1:
        return matched_terms >= 1
    if total_query_terms == 2:
        # Require both terms OR strong title/BM25 match on one core term
        return matched_terms >= 2 or score >= 0.42
    # 3+ terms: require at least 2 matching query terms (or >= 45% coverage)
    return matched_terms >= 2 or (matched_terms / total_query_terms) >= 0.45


def filter_and_rank_documents(
    original_query: str,
    docs: Sequence[RagDocument],
    *,
    min_score: float = DEFAULT_RELEVANCE_FLOOR,
    dedupe: bool = True,
    per_pillar: bool = False,
) -> List[Tuple[RagDocument, float]]:
    """
    Deduplicate, score against the ORIGINAL query with an absolute relevance floor,
    and return surviving `(doc, score)` pairs sorted by relevance descending.
    """
    pool = deduplicate_documents(docs, per_pillar=per_pillar) if dedupe else list(docs)
    if not pool:
        return []

    scored = score_documents_absolute(original_query, pool)
    surviving: List[Tuple[RagDocument, float]] = []
    for doc, (score, matched, total_q) in zip(pool, scored):
        if passes_relevance_floor(score, matched, total_q, min_score=min_score):
            if isinstance(doc.metadata, dict):
                doc.metadata["relevance_score"] = score
            surviving.append((doc, score))

    gran_sort_boost = {"full_text": 0.09, "abstract": 0.05, "snippet": 0.01, "metadata": 0.0}
    surviving.sort(
        key=lambda pair: (
            pair[1]
            + gran_sort_boost.get(
                str((pair[0].metadata or {}).get("contentGranularity") or "").lower(), 0.0
            ),
            GRANULARITY_RANK.get(
                str((pair[0].metadata or {}).get("contentGranularity") or "").lower(), 0
            ),
            pair[1],
        ),
        reverse=True,
    )
    return surviving


def merge_coverage_entries(
    *coverage_lists: Iterable[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Merge multiple coverage lists by `source` name, preserving first-seen order.
    Status precedence: ok > empty > timeout > error.
    """
    status_rank = {"ok": 3, "empty": 2, "timeout": 1, "error": 0}
    merged: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []

    for cov_list in coverage_lists:
        if not cov_list:
            continue
        for entry in cov_list:
            if not isinstance(entry, dict):
                continue
            src = str(entry.get("source") or "").strip()
            if not src:
                continue
            st = str(entry.get("status") or "error").strip().lower()
            if st not in status_rank:
                st = "error"
            cnt = int(entry.get("count") or 0)

            if src not in merged:
                order.append(src)
                merged[src] = {"source": src, "status": st, "count": cnt}
            else:
                prev = merged[src]
                total_cnt = max(prev["count"], cnt) if prev["count"] and cnt else (prev["count"] + cnt)
                if total_cnt > 0:
                    best_st = "ok"
                elif status_rank[st] > status_rank[prev["status"]]:
                    best_st = st
                else:
                    best_st = prev["status"]
                merged[src] = {"source": src, "status": best_st, "count": total_cnt}

    return [merged[s] for s in order]


async def ensure_min_sources(
    query: str,
    documents: Sequence[RagDocument],
    coverage: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    min_sources: int = 2,
    min_score: float = DEFAULT_RELEVANCE_FLOOR,
    deadline_s: float = 5.0,
    rescue_fn: Optional[
        Callable[[str, float], Awaitable[Tuple[List[RagDocument], List[Dict[str, Any]]]]]
    ] = None,
) -> RelevanceGateResult:
    """
    Apply absolute relevance filtering against the ORIGINAL query.
    If fewer than `min_sources` (default 2) pass, run ONE rescue pass using entity-only
    keywords across broader free adapters, re-score against the ORIGINAL query, and
    report honest `Verified` | `Limited Evidence` | `Insufficient Evidence` status.
    Never pads with irrelevant documents.
    """
    base_coverage = list(coverage or [])
    pool = deduplicate_documents(documents, per_pillar=False)
    ranked = filter_and_rank_documents(
        query,
        pool,
        min_score=min_score,
        dedupe=False,
    )

    rescue_attempted = False
    rescue_query: Optional[str] = None
    merged_cov = merge_coverage_entries(base_coverage)

    if len(ranked) < min_sources and (query or "").strip():
        rescue_attempted = True
        rescue_query = extract_entity_keywords(query) or distill_query(query)
        try:
            if rescue_fn is not None:
                rescue_docs, rescue_cov = await rescue_fn(rescue_query, deadline_s)
            else:
                from .registry import retrieve

                rescue_docs, rescue_cov = await retrieve(
                    mode="rescue",
                    query=rescue_query,
                    deadline_s=deadline_s,
                )
            merged_cov = merge_coverage_entries(base_coverage, rescue_cov)
            combined_pool = deduplicate_documents([*pool, *(rescue_docs or [])], per_pillar=False)
            ranked = filter_and_rank_documents(
                query,
                combined_pool,
                min_score=min_score,
                dedupe=False,
            )
        except Exception as exc:
            logger.warning("Relevance rescue pass failed: %s", exc)

    passing_docs = [doc for doc, _ in ranked]
    passing_scores = [score for _, score in ranked]

    if len(passing_docs) >= min_sources:
        status: RetrievalStatus = "Verified"
    elif len(passing_docs) > 0:
        status = "Limited Evidence"
    else:
        status = "Insufficient Evidence"

    return RelevanceGateResult(
        documents=passing_docs,
        coverage=merged_cov,
        retrieval_status=status,
        scores=passing_scores,
        rescue_attempted=rescue_attempted,
        rescue_query=rescue_query,
    )
