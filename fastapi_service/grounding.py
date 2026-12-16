import difflib
import re
import unicodedata
from typing import List, Optional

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


def tokenize_unicode(text: Optional[str]) -> List[str]:
    """
    Extract meaningful Unicode tokens across Latin, Arabic, Hebrew, Greek, Cyrillic, and CJK.
    Emits character bigrams for non-spaced CJK runs and filters trivial stopwords / single ASCII letters.
    """
    norm = normalize_unicode_text(text)
    if not norm:
        return []

    tokens: List[str] = []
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
