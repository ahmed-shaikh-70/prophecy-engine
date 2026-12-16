import asyncio
import logging
import math
import os
import re
import threading
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from google.genai import types

from .config import get_genai_client, get_model_chain, log_gemini_usage, with_retry
from .schemas import (
    InflatedContextChunk,
    PipelineOptimizationStats,
    RagDocument,
    RagVerdict,
    SubQueries,
)
from .search_adapters import (
    search_all_adapters_async,
    search_crossref,
    search_google_books,
    search_internet_archive,
    search_openalex,
    search_semantic_scholar,
)

logger = logging.getLogger(__name__)

# Optional pre-baked local ONNX reranker (only loaded when explicitly configured & present locally)
_RERANKER_LOCK = threading.Lock()
_ONNX_SESSION = None
_ONNX_TOKENIZER = None
_ONNX_LOAD_ATTEMPTED = False
_RERANKER_NAME = "NumPy TF-IDF + BM25 Hybrid"

_SEMITIC_MARKS_RE = re.compile(
    r"[\u0591-\u05C7\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]"
)
_CJK_SPAN_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+"
)


def _reset_cross_encoder_state() -> None:
    """Reset cached local reranker singleton state (primarily for unit tests)."""
    global _ONNX_SESSION, _ONNX_TOKENIZER, _ONNX_LOAD_ATTEMPTED, _RERANKER_NAME
    with _RERANKER_LOCK:
        _ONNX_SESSION = None
        _ONNX_TOKENIZER = None
        _ONNX_LOAD_ATTEMPTED = False
        _RERANKER_NAME = "NumPy TF-IDF + BM25 Hybrid"


def _tokenize_bm25(text: str) -> List[str]:
    """
    Tokenize text across Latin, Arabic, Hebrew, Greek, Cyrillic, and CJK scripts,
    preserving exact scriptural citations (e.g. 18:60), shelfmarks (BM 38283),
    Strong's Concordance numbers (H1168), and adding character bigrams for non-spaced CJK spans.
    """
    normalized = unicodedata.normalize("NFKC", text or "").lower()
    normalized = _SEMITIC_MARKS_RE.sub("", normalized)
    raw_tokens = re.findall(r"[^\W_]+(?::[0-9]+)?", normalized, re.UNICODE)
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


def _extract_tfidf_features(text: str) -> Dict[Tuple[str, str], float]:
    """Extract weighted word tokens and character 3/4-grams from Unicode text."""
    features: Dict[Tuple[str, str], float] = {}
    tokens = _tokenize_bm25(text)
    for tok in tokens:
        w_key = ("w", tok)
        features[w_key] = features.get(w_key, 0.0) + 1.0
        if len(tok) >= 3:
            for n in (3, 4):
                if len(tok) >= n:
                    for i in range(len(tok) - n + 1):
                        c_key = (f"c{n}", tok[i : i + n])
                        features[c_key] = features.get(c_key, 0.0) + 0.5
    return features


def _normalize_doi(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if not val:
        return ""
    val = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", val)
    val = re.sub(r"^doi:\s*", "", val)
    return val.strip()


def _normalize_url(raw: Any) -> str:
    return str(raw or "").strip().rstrip("/").lower()


def _normalize_title(raw: Any) -> str:
    normalized = unicodedata.normalize("NFKC", str(raw or "")).lower()
    normalized = _SEMITIC_MARKS_RE.sub("", normalized)
    return re.sub(r"[\W_]+", " ", normalized, flags=re.UNICODE).strip()


def _doc_richness(doc: RagDocument) -> Tuple[int, int, int]:
    meta = doc.metadata or {}
    is_ft = 1 if bool(meta.get("is_full_text")) else 0
    n_paras = len(doc.paragraphs or [])
    n_chars = len(doc.content or "")
    return (is_ft, n_paras, n_chars)


def _deduplicate_documents(docs: List[RagDocument]) -> List[RagDocument]:
    """
    Deduplicate RagDocuments across adapters by normalized DOI, normalized URL,
    and normalized Unicode title, always retaining the richer document.
    """
    deduped: List[RagDocument] = []
    doi_map: Dict[str, int] = {}
    url_map: Dict[str, int] = {}
    title_map: Dict[str, int] = {}

    for doc in docs:
        meta = doc.metadata or {}
        norm_doi = _normalize_doi(meta.get("doi"))
        norm_url = _normalize_url(meta.get("url"))
        norm_title = _normalize_title(meta.get("title"))

        match_idx: Optional[int] = None
        if norm_doi and norm_doi in doi_map:
            match_idx = doi_map[norm_doi]
        elif norm_url and norm_url in url_map:
            match_idx = url_map[norm_url]
        elif norm_title and norm_title in title_map:
            match_idx = title_map[norm_title]

        if match_idx is None:
            idx = len(deduped)
            deduped.append(doc)
        else:
            idx = match_idx
            if _doc_richness(doc) > _doc_richness(deduped[idx]):
                deduped[idx] = doc

        if norm_doi:
            doi_map.setdefault(norm_doi, idx)
        if norm_url:
            url_map.setdefault(norm_url, idx)
        if norm_title:
            title_map.setdefault(norm_title, idx)

    return deduped


def compute_bm25_sparse_scores(
    query: str,
    expanded_terms: List[str],
    chunks: List[str],
    k1: float = 1.5,
    b: float = 0.75,
) -> List[float]:
    """
    Optimization 2A: Unicode-aware BM25 (Sparse) Indexer.
    Indexes exact phrases, non-Latin scripts, ancient artifact names, museum shelfmarks
    (e.g. BM 38283), Strong's Concordance numbers, and scriptural citations (e.g. 18:60).
    """
    if not chunks:
        return []

    full_query_str = " ".join([query, *expanded_terms])
    query_tokens = _tokenize_bm25(full_query_str)
    tokenized_corpus = [_tokenize_bm25(c) for c in chunks]

    n_docs = len(tokenized_corpus)
    avgdl = sum(len(doc) for doc in tokenized_corpus) / max(1, n_docs)

    df: Dict[str, int] = Counter()
    for doc in tokenized_corpus:
        for term in set(doc):
            df[term] += 1

    citation_patterns = re.findall(
        r"\b(?:\d+:\d+|bm\s*\d+|ms\s*\d+|tablet\s+[ivxlcdm]+|[ahf]\d{3,4})\b",
        full_query_str.lower(),
    )

    scores: List[float] = []
    for idx, doc_tokens in enumerate(tokenized_corpus):
        doc_len = len(doc_tokens)
        tf = Counter(doc_tokens)
        score = 0.0
        for q_term in query_tokens:
            if q_term not in tf:
                continue
            term_df = df.get(q_term, 0)
            idf = math.log(1.0 + (n_docs - term_df + 0.5) / (term_df + 0.5))
            freq = tf[q_term]
            denom = freq + k1 * (1.0 - b + b * (doc_len / max(1.0, avgdl)))
            score += idf * ((freq * (k1 + 1.0)) / max(1e-9, denom))

        raw_lower = chunks[idx].lower()
        for pat in citation_patterns:
            if pat in raw_lower:
                score += 3.5

        scores.append(score)

    max_s = max(scores) if scores else 1.0
    if max_s <= 0:
        return [0.0 for _ in scores]
    return [round(s / max_s, 4) for s in scores]


def compute_dense_vector_scores(
    claim: str,
    chunks: List[str],
    chunk_metadatas: Optional[List[Dict[str, Any]]] = None,
) -> List[float]:
    """
    Optimization 2B: Lightweight Pure-NumPy TF-IDF + Character N-Gram Cosine Similarity.
    Captures Unicode lexical and morphological similarity with zero heavy runtime dependencies.
    """
    _ = chunk_metadatas
    if not chunks:
        return []

    claim_feats = _extract_tfidf_features(claim)
    if not claim_feats:
        return [0.0] * len(chunks)

    chunk_feats_list = [_extract_tfidf_features(c) for c in chunks]
    all_docs = [claim_feats, *chunk_feats_list]
    n_docs = len(all_docs)

    vocab: Dict[Tuple[str, str], int] = {}
    df_counts: Dict[int, int] = {}
    for feat_map in all_docs:
        for feat_key in feat_map:
            fid = vocab.get(feat_key)
            if fid is None:
                fid = len(vocab)
                vocab[feat_key] = fid
            df_counts[fid] = df_counts.get(fid, 0) + 1

    if not vocab:
        return [0.0] * len(chunks)

    vocab_size = len(vocab)
    df_arr = np.ones(vocab_size, dtype=np.float64)
    for fid, count in df_counts.items():
        df_arr[fid] = float(count)
    idf_arr = np.log((1.0 + n_docs) / (1.0 + df_arr)) + 1.0

    q_vec = np.zeros(vocab_size, dtype=np.float64)
    for feat_key, weight in claim_feats.items():
        fid = vocab[feat_key]
        q_vec[fid] = (1.0 + math.log(max(1e-9, weight))) * idf_arr[fid]
    q_norm = float(np.linalg.norm(q_vec))
    if q_norm <= 0.0:
        return [0.0] * len(chunks)

    sims: List[float] = []
    for feat_map in chunk_feats_list:
        if not feat_map:
            sims.append(0.0)
            continue
        fids = np.fromiter((vocab[k] for k in feat_map), dtype=np.int64, count=len(feat_map))
        weights = np.fromiter(feat_map.values(), dtype=np.float64, count=len(feat_map))
        vals = (1.0 + np.log(np.maximum(1e-9, weights))) * idf_arr[fids]
        row_norm = float(np.linalg.norm(vals))
        if row_norm <= 0.0:
            sims.append(0.0)
            continue
        cosine = float(np.dot(vals, q_vec[fids])) / (row_norm * q_norm)
        cosine = min(1.0, max(0.0, cosine))
        sims.append(round(cosine, 4))

    return sims


def hybrid_search_rrf(
    bm25_scores: List[float],
    dense_scores: List[float],
    rrf_k: int = 60,
    top_n: int = 20,
) -> List[Tuple[int, float]]:
    """
    Optimization 2C: Hybrid Search Pipeline combining BM25 (Sparse) and TF-IDF Cosine scores
    via normalized Reciprocal Rank Fusion (RRF) + bounded weighted linear combination in [0.0, 1.0].
    """
    n = len(bm25_scores)
    if n == 0:
        return []

    bm25_ranked = sorted(range(n), key=lambda i: bm25_scores[i], reverse=True)
    dense_ranked = sorted(range(n), key=lambda i: dense_scores[i], reverse=True)

    bm25_rank_map = {idx: rank + 1 for rank, idx in enumerate(bm25_ranked)}
    dense_rank_map = {idx: rank + 1 for rank, idx in enumerate(dense_ranked)}

    max_rrf = 2.0 / (rrf_k + 1.0)
    hybrid_list: List[Tuple[int, float]] = []
    for i in range(n):
        rrf = (1.0 / (rrf_k + bm25_rank_map[i])) + (1.0 / (rrf_k + dense_rank_map[i]))
        norm_rrf = rrf / max_rrf
        blended = round(
            0.35 * bm25_scores[i] + 0.45 * dense_scores[i] + 0.20 * norm_rrf, 4
        )
        blended = min(1.0, max(0.0, blended))
        hybrid_list.append((i, blended))

    hybrid_list.sort(key=lambda x: x[1], reverse=True)
    return hybrid_list[:top_n]


def _get_local_onnx_reranker() -> Tuple[Any, Any]:
    """
    Lazily load a pre-baked local ONNX reranker ONLY if LOCAL_RERANKER_DIR / ONNX_RERANKER_DIR
    is explicitly configured and points to an existing local directory with model + tokenizer.json.
    Never performs runtime network downloads.
    """
    global _ONNX_SESSION, _ONNX_TOKENIZER, _ONNX_LOAD_ATTEMPTED, _RERANKER_NAME

    if _ONNX_LOAD_ATTEMPTED:
        return _ONNX_SESSION, _ONNX_TOKENIZER

    with _RERANKER_LOCK:
        if _ONNX_LOAD_ATTEMPTED:
            return _ONNX_SESSION, _ONNX_TOKENIZER
        _ONNX_LOAD_ATTEMPTED = True

        raw_dir = (
            os.getenv("LOCAL_RERANKER_DIR")
            or os.getenv("ONNX_RERANKER_DIR")
            or ""
        ).strip()
        if not raw_dir:
            _RERANKER_NAME = "NumPy TF-IDF + BM25 Hybrid"
            return None, None

        model_dir = Path(raw_dir)
        tok_path = model_dir / "tokenizer.json"
        onnx_candidates = [
            model_dir / "model.onnx",
            model_dir / "reranker.onnx",
            model_dir / "onnx" / "model.onnx",
        ]
        onnx_path = next((p for p in onnx_candidates if p.is_file()), None)
        if not model_dir.is_dir() or not tok_path.is_file() or onnx_path is None:
            logger.info(
                "Local ONNX reranker dir '%s' missing model/tokenizer; using NumPy TF-IDF + BM25 Hybrid.",
                raw_dir,
            )
            _RERANKER_NAME = "NumPy TF-IDF + BM25 Hybrid"
            return None, None

        try:
            import onnxruntime as ort  # type: ignore
            from tokenizers import Tokenizer  # type: ignore

            tokenizer = Tokenizer.from_file(str(tok_path))
            session = ort.InferenceSession(
                str(onnx_path),
                providers=["CPUExecutionProvider"],
            )
            _ONNX_TOKENIZER = tokenizer
            _ONNX_SESSION = session
            _RERANKER_NAME = "Local ONNX Reranker"
        except Exception as exc:
            logger.warning(
                "Failed loading local ONNX reranker from '%s' (%s); using NumPy TF-IDF + BM25 Hybrid.",
                raw_dir,
                exc,
            )
            _ONNX_SESSION = None
            _ONNX_TOKENIZER = None
            _RERANKER_NAME = "NumPy TF-IDF + BM25 Hybrid"

    return _ONNX_SESSION, _ONNX_TOKENIZER


def _score_with_local_onnx(
    session: Any,
    tokenizer: Any,
    pairs: List[Tuple[str, str]],
) -> List[float]:
    if not pairs:
        return []
    tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    tokenizer.enable_truncation(max_length=512)
    encodings = tokenizer.encode_batch(pairs)
    input_ids = np.array([enc.ids for enc in encodings], dtype=np.int64)
    attention_mask = np.array([enc.attention_mask for enc in encodings], dtype=np.int64)
    input_names = {inp.name for inp in session.get_inputs()}
    feeds: Dict[str, Any] = {}
    if "input_ids" in input_names:
        feeds["input_ids"] = input_ids
    if "attention_mask" in input_names:
        feeds["attention_mask"] = attention_mask
    if "token_type_ids" in input_names:
        feeds["token_type_ids"] = np.array(
            [enc.type_ids for enc in encodings], dtype=np.int64
        )
    outputs = session.run(None, feeds)
    logits = np.asarray(outputs[0], dtype=np.float64).reshape(-1)
    probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0)))
    return [round(float(p), 4) for p in probs]


def _pillar_group_key(meta: Dict[str, Any]) -> str:
    sq = meta.get("sub_query_index")
    if sq is not None and str(sq).strip() != "":
        return f"sq:{sq}"
    return str(meta.get("pillar") or "General").strip() or "General"


def cross_encoder_rerank_and_prune(
    claim: str,
    candidate_indices: List[Tuple[int, float]],
    all_chunks_meta: List[Dict[str, Any]],
    discard_ratio: float = 0.85,
    min_per_pillar: int = 3,
    max_per_pillar: int = 6,
) -> Tuple[List[Tuple[int, float, float]], str]:
    """
    Optimization 3: Lightweight Reranking & Per-Pillar Quota Preservation.
    Uses a pre-baked local ONNX reranker when explicitly configured locally;
    otherwise uses pure-NumPy TF-IDF + BM25 Hybrid scoring.
    Groups surviving candidates by `sub_query_index` / `pillar` and retains
    top K per pillar (min 3, max 6 when available) so no pillar starves.
    """
    if not candidate_indices:
        return [], "None (0 candidates)"

    pairs = [(claim, all_chunks_meta[idx]["paragraph_text"]) for idx, _ in candidate_indices]
    ce_scores: List[float] = []
    reranker_label = "NumPy TF-IDF + BM25 Hybrid"

    session, tokenizer = _get_local_onnx_reranker()
    if session is not None and tokenizer is not None:
        try:
            ce_scores = _score_with_local_onnx(session, tokenizer, pairs)
            reranker_label = "Local ONNX Reranker"
        except Exception as exc:
            logger.warning("Local ONNX rerank failed (%s); falling back to NumPy hybrid.", exc)
            ce_scores = []

    if not ce_scores:
        reranker_label = "NumPy TF-IDF + BM25 Hybrid"
        cand_texts = [all_chunks_meta[idx]["paragraph_text"] for idx, _ in candidate_indices]
        tfidf_scores = compute_dense_vector_scores(claim, cand_texts)
        claim_tokens = set(_tokenize_bm25(claim))
        for pos, (idx, hybrid_score) in enumerate(candidate_indices):
            para = all_chunks_meta[idx]["paragraph_text"]
            para_tokens = set(_tokenize_bm25(para))
            overlap = len(claim_tokens.intersection(para_tokens)) / max(1, len(claim_tokens))
            tfidf_sim = tfidf_scores[pos] if pos < len(tfidf_scores) else 0.0
            logical_score = min(
                0.99,
                max(0.05, (0.35 * tfidf_sim) + (0.25 * overlap) + (0.40 * min(1.0, hybrid_score))),
            )
            ce_scores.append(round(logical_score, 4))

    scored_candidates: List[Tuple[int, float, float]] = [
        (candidate_indices[i][0], candidate_indices[i][1], ce_scores[i])
        for i in range(len(candidate_indices))
    ]
    scored_candidates.sort(key=lambda x: (x[2], x[1]), reverse=True)

    # Group by sub_query_index / pillar key and preserve per-pillar quotas
    grouped: Dict[str, List[Tuple[int, float, float]]] = {}
    for item in scored_candidates:
        g_key = _pillar_group_key(all_chunks_meta[item[0]])
        grouped.setdefault(g_key, []).append(item)

    per_pillar_kept: List[List[Tuple[int, float, float]]] = []
    # Order pillar groups by their strongest candidate score descending
    ordered_groups = sorted(grouped.values(), key=lambda g: (g[0][2], g[0][1]), reverse=True)
    for group in ordered_groups:
        scaled_k = math.ceil(len(group) * (1.0 - discard_ratio))
        quota = min(len(group), max(min_per_pillar, min(max_per_pillar, scaled_k)))
        per_pillar_kept.append(group[:quota])

    # Round-robin interleave across pillars so top slices always represent every pillar
    surviving: List[Tuple[int, float, float]] = []
    max_len = max((len(g) for g in per_pillar_kept), default=0)
    for rank in range(max_len):
        for group in per_pillar_kept:
            if rank < len(group):
                surviving.append(group[rank])

    return surviving, reranker_label


def inflate_context_window(
    doc: RagDocument,
    matched_para_idx: int,
    window_radius: int = 2,
) -> Tuple[List[str], str, List[str], str]:
    """
    Optimization 4: Context Window Inflation (+/- 2 real surrounding paragraphs).
    """
    paragraphs = doc.paragraphs if doc.paragraphs else [doc.content]
    total_p = len(paragraphs)

    start_idx = max(0, matched_para_idx - window_radius)
    end_idx = min(total_p, matched_para_idx + window_radius + 1)

    preceding_2 = paragraphs[start_idx:matched_para_idx]
    matched_p = paragraphs[matched_para_idx] if 0 <= matched_para_idx < total_p else doc.content
    following_2 = paragraphs[matched_para_idx + 1 : end_idx]

    window_parts: List[str] = []
    if preceding_2:
        window_parts.append("【PRECEDING PARAGRAPHS (CONTEXT BEFORE)】\n" + "\n\n".join(preceding_2))
    window_parts.append("【CORE MATCHED EXCERPT】\n" + matched_p)
    if following_2:
        window_parts.append("【FOLLOWING PARAGRAPHS (CONTEXT AFTER)】\n" + "\n\n".join(following_2))

    inflated_text = "\n\n".join(window_parts)
    return preceding_2, matched_p, following_2, inflated_text


def _tag_sub_query_index(docs: List[RagDocument], sq_idx: int) -> List[RagDocument]:
    for doc in docs:
        if isinstance(doc.metadata, dict):
            doc.metadata.setdefault("sub_query_index", sq_idx)
    return docs


def fetch_all_sources_parallel(sub_queries: SubQueries) -> List[RagDocument]:
    """
    Executes the 4 domain-expanded sub-queries in parallel (single flat executor;
    adapters have no nested executors) and deduplicates documents by DOI, URL, and title.
    """
    all_docs: List[RagDocument] = []

    with ThreadPoolExecutor(max_workers=6) as executor:
        future_plan = [
            (
                0,
                executor.submit(
                    search_semantic_scholar,
                    sub_queries.academic_literature,
                    "Academic Literature",
                ),
            ),
            (
                0,
                executor.submit(
                    search_openalex,
                    sub_queries.academic_literature,
                    "Academic Literature",
                ),
            ),
            (
                1,
                executor.submit(
                    search_internet_archive,
                    sub_queries.historical_manuscripts,
                    "Historical Manuscripts",
                ),
            ),
            (
                1,
                executor.submit(
                    search_google_books,
                    sub_queries.historical_manuscripts,
                    "Historical Manuscripts",
                ),
            ),
            (
                2,
                executor.submit(
                    search_google_books,
                    sub_queries.scriptural_texts,
                    "Scriptural/Classical Texts",
                ),
            ),
            (
                3,
                executor.submit(
                    search_crossref,
                    sub_queries.esoteric_origins,
                    "Esoteric/Folklore Origins",
                ),
            ),
        ]
        for sq_idx, fut in future_plan:
            try:
                all_docs.extend(_tag_sub_query_index(fut.result(), sq_idx))
            except Exception as exc:
                logger.warning("Parallel adapter future failed: %s", exc)
                continue

    return _deduplicate_documents(all_docs)


async def fetch_all_sources_async(sub_queries: SubQueries) -> List[RagDocument]:
    """
    Async execution of the 4 domain-expanded sub-queries via evidence_broker
    (per-host bounded concurrency, zero ThreadPoolExecutor proliferation).
    """
    all_docs = await search_all_adapters_async(sub_queries=sub_queries)
    return _deduplicate_documents(all_docs)


def _select_balanced_hybrid_candidates(
    ranked_hybrid: List[Tuple[int, float]],
    all_chunks_meta: List[Dict[str, Any]],
    max_per_pillar: int = 8,
) -> List[Tuple[int, float]]:
    """Pre-select top hybrid chunks per pillar so no pillar starves before reranking."""
    if not ranked_hybrid:
        return []
    per_pillar_counts: Dict[str, int] = {}
    selected: List[Tuple[int, float]] = []
    for idx, score in ranked_hybrid:
        g_key = _pillar_group_key(all_chunks_meta[idx])
        cnt = per_pillar_counts.get(g_key, 0)
        if cnt < max_per_pillar:
            selected.append((idx, score))
            per_pillar_counts[g_key] = cnt + 1
    return selected


def execute_ephemeral_rag(
    claim: str,
    docs: List[RagDocument],
    sub_queries: SubQueries,
    synthesize_verdict: bool = True,
) -> RagVerdict:
    """
    Executes the 4-Stage Optimized Retrieval & Ephemeral RAG Pipeline on genuine fetched documents.
    """
    all_chunks_meta: List[Dict[str, Any]] = []
    for doc_idx, doc in enumerate(docs):
        paras = [p for p in (doc.paragraphs or []) if p and p.strip()]
        if not paras and doc.content and doc.content.strip():
            paras = [doc.content.strip()]
        for para_idx, para_text in enumerate(paras):
            meta = doc.metadata or {}
            all_chunks_meta.append(
                {
                    "doc_idx": doc_idx,
                    "para_idx": para_idx,
                    "paragraph_text": para_text,
                    "doc": doc,
                    "pillar": str(meta.get("pillar", "General")),
                    "sub_query_index": meta.get("sub_query_index"),
                }
            )

    if not docs or not all_chunks_meta:
        return RagVerdict(
            stance_verdict="Insufficient Primary Evidence: no external documents were retrieved across the live adapters.",
            context_used=[],
            inflated_chunks=[],
            optimization_stats=PipelineOptimizationStats(
                total_paragraphs_fetched=0,
                hybrid_candidates_evaluated=0,
                noise_discard_percentage=0.0,
                discarded_chunk_count=0,
                surviving_precision_chunks=0,
                reranker_model="None (0 candidates)",
            ),
        )

    raw_paragraph_texts = [c["paragraph_text"] for c in all_chunks_meta]
    expanded_query_terms = [
        sub_queries.academic_literature,
        sub_queries.historical_manuscripts,
        sub_queries.scriptural_texts,
        sub_queries.esoteric_origins,
    ]

    bm25_scores = compute_bm25_sparse_scores(claim, expanded_query_terms, raw_paragraph_texts)
    dense_scores = compute_dense_vector_scores(claim, raw_paragraph_texts)
    all_hybrid_ranked = hybrid_search_rrf(
        bm25_scores,
        dense_scores,
        top_n=len(raw_paragraph_texts),
    )
    top_hybrid_candidates = _select_balanced_hybrid_candidates(
        all_hybrid_ranked,
        all_chunks_meta,
        max_per_pillar=8,
    )

    surviving_candidates, reranker_name = cross_encoder_rerank_and_prune(
        claim=claim,
        candidate_indices=top_hybrid_candidates,
        all_chunks_meta=all_chunks_meta,
        discard_ratio=0.85,
        min_per_pillar=3,
        max_per_pillar=6,
    )

    inflated_chunks: List[InflatedContextChunk] = []
    retrieved_contexts: List[str] = []

    for global_chunk_idx, hybrid_score, ce_score in surviving_candidates:
        meta = all_chunks_meta[global_chunk_idx]
        parent_doc: RagDocument = meta["doc"]
        para_idx: int = meta["para_idx"]

        preceding_2, matched_p, following_2, inflated_text = inflate_context_window(
            doc=parent_doc,
            matched_para_idx=para_idx,
            window_radius=2,
        )

        chunk_obj = InflatedContextChunk(
            chunk_id=f"doc_{meta['doc_idx']}_para_{para_idx}",
            source=parent_doc.source,
            pillar=str(parent_doc.metadata.get("pillar", "General")),
            title=str(parent_doc.metadata.get("title", "Untitled Source")),
            url=str(parent_doc.metadata.get("url") or "") or None,
            bm25_sparse_score=bm25_scores[global_chunk_idx],
            dense_vector_score=dense_scores[global_chunk_idx],
            hybrid_rrf_score=hybrid_score,
            cross_encoder_score=ce_score,
            preceding_2_paragraphs=preceding_2,
            matched_paragraph=matched_p,
            following_2_paragraphs=following_2,
            inflated_window_text=inflated_text,
        )
        inflated_chunks.append(chunk_obj)
        retrieved_contexts.append(inflated_text)

    total_evaluated = len(top_hybrid_candidates)
    surviving_count = len(inflated_chunks)
    discarded_count = max(0, total_evaluated - surviving_count)
    actual_discard_pct = round((discarded_count / max(1, total_evaluated)) * 100.0, 1)

    stats = PipelineOptimizationStats(
        total_paragraphs_fetched=len(raw_paragraph_texts),
        hybrid_candidates_evaluated=total_evaluated,
        noise_discard_percentage=actual_discard_pct,
        discarded_chunk_count=discarded_count,
        surviving_precision_chunks=surviving_count,
        reranker_model=reranker_name,
    )

    telemetry_summary = (
        f"Retrieved Epistemic Telemetry for '{claim}': Evaluated {total_evaluated} hybrid "
        f"(BM25 + NumPy TF-IDF) candidates across {len(docs)} deduplicated sources with {reranker_name}, "
        f"retaining {surviving_count} balanced per-pillar precision passages ({actual_discard_pct}% pruned)."
    )

    if not synthesize_verdict:
        return RagVerdict(
            stance_verdict=telemetry_summary,
            context_used=retrieved_contexts,
            inflated_chunks=inflated_chunks,
            optimization_stats=stats,
        )

    context_str = "\n\n====================\n\n".join(retrieved_contexts)
    synthesis_prompt = f"""
    You are an expert epistemic evaluator for the Prophecy Engine.
    Evaluate the user's core claim based ONLY on the re-ranked, context-inflated scholarly and historical passages below.

    CORE CLAIM: {claim}

    INFLATED HERMENEUTIC CONTEXT WINDOWS:
    {context_str}

    INSTRUCTIONS:
    1. Synthesize a rigorous, stance-aware verdict (Supported, Refuted, Syncretic/Nuanced, or Unverifiable Metaphysical Claim).
    2. Explicitly account for the surrounding context (preceding and following paragraphs) so no passage is quoted out of context.
    3. Cite the specific sources, manuscripts, or linguistic roots present in the retrieved windows.
    """

    verdict_text = ""
    client = get_genai_client()
    if client is not None:
        for model_name in get_model_chain(prefer_reasoning=True):
            try:
                response = with_retry(
                    lambda m=model_name: client.models.generate_content(
                        model=m,
                        contents=synthesis_prompt,
                        config=types.GenerateContentConfig(
                            temperature=0.2,
                            max_output_tokens=2048,
                        ),
                    )
                )
                log_gemini_usage("rag_synthesis", model_name, response)
                if response.text:
                    verdict_text = response.text
                    break
            except Exception as exc:
                logger.warning("RAG synthesis (%s) failed: %s", model_name, exc)

    if not verdict_text:
        verdict_text = telemetry_summary

    return RagVerdict(
        stance_verdict=verdict_text,
        context_used=retrieved_contexts,
        inflated_chunks=inflated_chunks,
        optimization_stats=stats,
    )


def run_evaluation_pipeline(
    claim: str,
    sub_queries: SubQueries,
    synthesize_verdict: bool = True,
) -> RagVerdict:
    """
    Main synchronous entry point for Ephemeral RAG:
    1. Fetch real sources across the 4 domain-expanded search vectors.
    2. Execute Hybrid Search (BM25 + NumPy TF-IDF) + Per-Pillar Reranking + Context Window Inflation.
    """
    docs = fetch_all_sources_parallel(sub_queries)
    return execute_ephemeral_rag(
        claim,
        docs,
        sub_queries,
        synthesize_verdict=synthesize_verdict,
    )


async def run_evaluation_pipeline_async(
    claim: str,
    sub_queries: SubQueries,
    synthesize_verdict: bool = True,
) -> RagVerdict:
    """
    Async entry point for Ephemeral RAG using the shared evidence_broker:
    1. Fetch real sources concurrently via evidence_broker (per-host bounded concurrency).
    2. Execute Hybrid Search (BM25 + NumPy TF-IDF) + Per-Pillar Reranking in a worker thread.
    """
    docs = await fetch_all_sources_async(sub_queries)
    return await asyncio.to_thread(
        execute_ephemeral_rag,
        claim,
        docs,
        sub_queries,
        synthesize_verdict,
    )
