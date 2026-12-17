import asyncio
import logging
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .schemas import (
    InflatedContextChunk,
    PipelineOptimizationStats,
    RagDocument,
    RagVerdict,
    SubQueries,
)
from .sources.registry import DEFAULT_CROSS_VERIFY_DEADLINE_S, retrieve
from .sources.relevance import (
    DEFAULT_RELEVANCE_FLOOR,
    GRANULARITY_RANK,
    deduplicate_documents,
    extract_content_tokens,
    filter_and_rank_documents,
    passes_relevance_floor,
    score_documents_absolute,
    tokenize_bm25,
)

logger = logging.getLogger(__name__)

RANKER_NAME = "Hybrid Lexical Ranker (BM25 + TF-IDF Cosine)"
DEFAULT_MIN_PER_PILLAR = 3
DEFAULT_MAX_PER_PILLAR = 4
DEFAULT_MAX_TOTAL_CHUNKS = 16


def _tokenize_bm25(text: str) -> List[str]:
    """Unicode-aware lexical tokenizer preserving citations, shelfmarks, and CJK bigrams."""
    return tokenize_bm25(text)


def _deduplicate_documents(
    docs: Sequence[RagDocument],
    *,
    per_pillar: bool = False,
) -> List[RagDocument]:
    """Deduplicate RagDocuments by normalized DOI, URL, and Unicode title."""
    return deduplicate_documents(docs, per_pillar=per_pillar)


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


def compute_bm25_sparse_scores(
    query: str,
    expanded_terms: Sequence[str],
    chunks: Sequence[str],
    k1: float = 1.5,
    b: float = 0.75,
) -> List[float]:
    """
    Unicode-aware BM25 lexical scoring against the ORIGINAL question (with optional
    citation-pattern boosts) using absolute saturation into [0.0, 1.0] (NOT max-normalised).
    """
    _ = expanded_terms  # Score strictly against the original user question, not generic lens filler.
    if not chunks:
        return []

    query_tokens = extract_content_tokens(query)
    if not query_tokens:
        query_tokens = _tokenize_bm25(query)
    if not query_tokens:
        return [0.0 for _ in chunks]

    tokenized_corpus = [_tokenize_bm25(c) for c in chunks]
    n_docs = len(tokenized_corpus)
    avgdl = sum(len(doc) for doc in tokenized_corpus) / max(1, n_docs)

    df: Dict[str, int] = Counter()
    for doc in tokenized_corpus:
        for term in set(doc):
            df[term] += 1

    citation_patterns = re.findall(
        r"\b(?:\d+:\d+|bm\s*\d+|ms\s*\d+|tablet\s+[ivxlcdm]+|[ahf]\d{3,4})\b",
        (query or "").lower(),
    )
    expected_scale = max(2.2, 1.4 * len(set(query_tokens)))

    scores: List[float] = []
    for idx, doc_tokens in enumerate(tokenized_corpus):
        doc_len = len(doc_tokens)
        tf = Counter(doc_tokens)
        raw_score = 0.0
        for q_term in query_tokens:
            if q_term not in tf:
                continue
            term_df = df.get(q_term, 0)
            idf = max(math.log(2.0), math.log(1.0 + (n_docs - term_df + 0.5) / (term_df + 0.5)))
            freq = tf[q_term]
            denom = freq + k1 * (1.0 - b + b * (doc_len / max(1.0, avgdl)))
            raw_score += idf * ((freq * (k1 + 1.0)) / max(1e-9, denom))

        raw_lower = chunks[idx].lower()
        for pat in citation_patterns:
            if pat in raw_lower:
                raw_score += 2.5

        if raw_score <= 0.0:
            scores.append(0.0)
        else:
            saturated = raw_score / (raw_score + expected_scale)
            scores.append(round(min(1.0, max(0.0, saturated)), 4))

    return scores


def compute_dense_vector_scores(
    claim: str,
    chunks: Sequence[str],
    chunk_metadatas: Optional[List[Dict[str, Any]]] = None,
) -> List[float]:
    """
    Pure-NumPy TF-IDF + character 3/4-gram cosine similarity against the ORIGINAL question.
    (Name retained for backwards compatibility; this is honest lexical TF-IDF cosine, not neural.)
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
    bm25_scores: Sequence[float],
    dense_scores: Sequence[float],
    rrf_k: int = 60,
    top_n: int = 20,
) -> List[Tuple[int, float]]:
    """
    Hybrid lexical ranking combining absolute BM25 and TF-IDF cosine scores
    with Reciprocal Rank Fusion (RRF), bounded in [0.0, 1.0].
    Zero-match chunks remain 0.0 instead of getting artificial rank lift.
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
        if bm25_scores[i] <= 0.0 and dense_scores[i] <= 0.0:
            hybrid_list.append((i, 0.0))
            continue
        rrf = (1.0 / (rrf_k + bm25_rank_map[i])) + (1.0 / (rrf_k + dense_rank_map[i]))
        norm_rrf = rrf / max_rrf
        blended = round(
            0.40 * bm25_scores[i] + 0.45 * dense_scores[i] + 0.15 * norm_rrf, 4
        )
        blended = min(1.0, max(0.0, blended))
        hybrid_list.append((i, blended))

    hybrid_list.sort(key=lambda x: x[1], reverse=True)
    return hybrid_list[:top_n]


def _pillar_group_key(meta: Dict[str, Any]) -> str:
    sq = meta.get("sub_query_index")
    if sq is not None and str(sq).strip() != "":
        return f"sq:{sq}"
    return str(meta.get("pillar") or "General").strip() or "General"


def _resolve_granularity(meta: Dict[str, Any]) -> str:
    raw = str(meta.get("contentGranularity") or "").strip().lower()
    if raw in ("full_text", "abstract", "snippet", "metadata"):
        return raw
    return "full_text" if bool(meta.get("is_full_text")) else "abstract"


def hybrid_lexical_rerank_and_prune(
    claim: str,
    candidate_indices: List[Tuple[int, float]],
    all_chunks_meta: List[Dict[str, Any]],
    *,
    discard_ratio: float = 0.5,
    min_per_pillar: int = DEFAULT_MIN_PER_PILLAR,
    max_per_pillar: int = DEFAULT_MAX_PER_PILLAR,
    max_total: int = DEFAULT_MAX_TOTAL_CHUNKS,
    min_chunk_score: float = 0.14,
) -> Tuple[List[Tuple[int, float, float]], str]:
    """
    Honest hybrid lexical ranking & per-pillar quota preservation:
    - Scores each candidate passage + parent title against the ORIGINAL claim.
    - Rejects passages below `min_chunk_score` so empty lenses stay honestly empty.
    - Retains 3-4 balanced passages per pillar (diversifying across documents within
      each pillar) up to `max_total` (default 16) chunks for synthesis.
    """
    _ = discard_ratio
    if not candidate_indices:
        return [], "None (0 candidates)"

    cand_texts = [
        f"{(all_chunks_meta[idx]['doc'].metadata or {}).get('title', '')} {all_chunks_meta[idx]['paragraph_text']}"
        for idx, _ in candidate_indices
    ]
    tfidf_scores = compute_dense_vector_scores(claim, cand_texts)
    claim_tokens = set(extract_content_tokens(claim))

    scored_candidates: List[Tuple[int, float, float]] = []
    for pos, (idx, hybrid_score) in enumerate(candidate_indices):
        meta = all_chunks_meta[idx]
        doc: RagDocument = meta["doc"]
        doc_rel = float((doc.metadata or {}).get("relevance_score", 0.0))
        para = meta["paragraph_text"]
        para_tokens = set(extract_content_tokens(para))
        overlap = (
            len(claim_tokens.intersection(para_tokens)) / max(1, len(claim_tokens))
            if claim_tokens
            else 0.0
        )
        tfidf_sim = tfidf_scores[pos] if pos < len(tfidf_scores) else 0.0
        gran_bonus = 0.03 if _resolve_granularity(doc.metadata or {}) == "full_text" else 0.0

        # Blend paragraph lexical match, hybrid RRF, and parent-document absolute relevance
        lexical_score = min(
            0.99,
            max(
                0.0,
                (0.30 * tfidf_sim)
                + (0.25 * overlap)
                + (0.25 * min(1.0, hybrid_score))
                + (0.20 * min(1.0, doc_rel))
                + gran_bonus,
            ),
        )
        lexical_score = round(lexical_score, 4)

        if lexical_score >= min_chunk_score and (overlap > 0.0 or doc_rel >= DEFAULT_RELEVANCE_FLOOR):
            scored_candidates.append((idx, hybrid_score, lexical_score))

    if not scored_candidates:
        return [], RANKER_NAME

    scored_candidates.sort(key=lambda x: (x[2], x[1]), reverse=True)

    # Group by pillar/sub_query_index and retain 3-4 diverse chunks per pillar
    grouped: Dict[str, List[Tuple[int, float, float]]] = {}
    for item in scored_candidates:
        g_key = _pillar_group_key(all_chunks_meta[item[0]])
        grouped.setdefault(g_key, []).append(item)

    ordered_groups = sorted(grouped.values(), key=lambda g: (g[0][2], g[0][1]), reverse=True)
    per_pillar_kept: List[List[Tuple[int, float, float]]] = []

    for group in ordered_groups:
        quota = min(len(group), max(min_per_pillar, max_per_pillar))
        # Maximize source diversity inside each pillar:
        # - Full-text docs: at most 2 distinct paragraphs per pillar
        # - Abstract/snippet/metadata docs: at most 1 chunk per pillar (context window already includes full abstract)
        chosen: List[Tuple[int, float, float]] = []
        overflow: List[Tuple[int, float, float]] = []
        doc_counts: Dict[int, int] = {}

        for item in group:
            c_meta = all_chunks_meta[item[0]]
            d_idx = c_meta["doc_idx"]
            gran = _resolve_granularity(c_meta["doc"].metadata or {})
            doc_cap = 2 if gran == "full_text" else 1
            if doc_counts.get(d_idx, 0) < doc_cap:
                chosen.append(item)
                doc_counts[d_idx] = doc_counts.get(d_idx, 0) + 1
            elif gran == "full_text":
                overflow.append(item)
            if len(chosen) >= quota:
                break

        # Only backfill from extra paragraphs of full-text docs if fewer distinct docs existed
        for item in overflow:
            if len(chosen) >= quota:
                break
            chosen.append(item)

        per_pillar_kept.append(chosen[:quota])

    # Round-robin interleave across pillars up to max_total (16 chunks)
    surviving: List[Tuple[int, float, float]] = []
    max_len = max((len(g) for g in per_pillar_kept), default=0)
    for rank in range(max_len):
        for group in per_pillar_kept:
            if rank < len(group):
                surviving.append(group[rank])
                if len(surviving) >= max_total:
                    return surviving, RANKER_NAME

    return surviving, RANKER_NAME


def cross_encoder_rerank_and_prune(
    claim: str,
    candidate_indices: List[Tuple[int, float]],
    all_chunks_meta: List[Dict[str, Any]],
    discard_ratio: float = 0.5,
    min_per_pillar: int = DEFAULT_MIN_PER_PILLAR,
    max_per_pillar: int = DEFAULT_MAX_PER_PILLAR,
) -> Tuple[List[Tuple[int, float, float]], str]:
    """Backwards-compatible alias delegating to honest `hybrid_lexical_rerank_and_prune`."""
    return hybrid_lexical_rerank_and_prune(
        claim=claim,
        candidate_indices=candidate_indices,
        all_chunks_meta=all_chunks_meta,
        discard_ratio=discard_ratio,
        min_per_pillar=min_per_pillar,
        max_per_pillar=max_per_pillar,
    )


def inflate_context_window(
    doc: RagDocument,
    matched_para_idx: int,
    window_radius: int = 2,
) -> Tuple[List[str], str, List[str], str]:
    """Attach up to +/- 2 real surrounding paragraphs around the matched paragraph."""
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


async def fetch_all_sources_async(
    sub_queries: SubQueries,
    *,
    query: str = "",
    deadline_s: float = DEFAULT_CROSS_VERIFY_DEADLINE_S,
) -> List[RagDocument]:
    """Async execution of the 4 per-lens queries via `sources.registry.retrieve`."""
    docs, _ = await retrieve(
        mode="cross_verify",
        query=query or sub_queries.academic_literature,
        pillar_queries=sub_queries,
        deadline_s=deadline_s,
    )
    return docs


def _select_balanced_hybrid_candidates(
    ranked_hybrid: List[Tuple[int, float]],
    all_chunks_meta: List[Dict[str, Any]],
    max_per_pillar: int = 12,
    max_per_doc_per_pillar: int = 3,
) -> List[Tuple[int, float]]:
    """Pre-select top hybrid chunks per pillar with per-document capping so multiple docs survive."""
    if not ranked_hybrid:
        return []
    per_pillar_counts: Dict[str, int] = {}
    per_doc_counts: Dict[Tuple[str, int], int] = {}
    selected: List[Tuple[int, float]] = []
    for idx, score in ranked_hybrid:
        c_meta = all_chunks_meta[idx]
        g_key = _pillar_group_key(c_meta)
        d_key = (g_key, int(c_meta["doc_idx"]))
        if per_pillar_counts.get(g_key, 0) >= max_per_pillar:
            continue
        if per_doc_counts.get(d_key, 0) >= max_per_doc_per_pillar:
            continue
        selected.append((idx, score))
        per_pillar_counts[g_key] = per_pillar_counts.get(g_key, 0) + 1
        per_doc_counts[d_key] = per_doc_counts.get(d_key, 0) + 1
    return selected


def execute_ephemeral_rag(
    claim: str,
    docs: Sequence[RagDocument],
    sub_queries: Optional[SubQueries] = None,
    *,
    min_per_pillar: int = DEFAULT_MIN_PER_PILLAR,
    max_per_pillar: int = DEFAULT_MAX_PER_PILLAR,
    max_total_chunks: int = DEFAULT_MAX_TOTAL_CHUNKS,
    relevance_floor: float = DEFAULT_RELEVANCE_FLOOR,
) -> RagVerdict:
    """
    Execute pure-Python Ephemeral RAG ranking & context-window inflation on fetched documents:
    1. Filter documents against the ORIGINAL claim using an absolute relevance floor.
    2. Score paragraphs with Unicode BM25 + TF-IDF cosine + RRF.
    3. Preserve balanced per-pillar quotas (3-4 per pillar, up to 16 total chunks).
    4. Carry `is_full_text`, `contentGranularity`, `source`, `origin`, `sourceType`
       onto every `InflatedContextChunk`.
    """
    _ = sub_queries  # Never pollute scoring with expanded lens filler words.

    # Step 1: Absolute relevance filter against the ORIGINAL claim (per-pillar dedupe preserved)
    relevant_pairs = filter_and_rank_documents(
        claim,
        docs,
        min_score=relevance_floor,
        dedupe=True,
        per_pillar=True,
    )
    relevant_docs = [doc for doc, _ in relevant_pairs]

    all_chunks_meta: List[Dict[str, Any]] = []
    for doc_idx, doc in enumerate(relevant_docs):
        paras = [p for p in (doc.paragraphs or []) if p and p.strip()]
        if not paras and doc.content and doc.content.strip():
            paras = [doc.content.strip()]
        meta = doc.metadata or {}
        for para_idx, para_text in enumerate(paras):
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

    if not relevant_docs or not all_chunks_meta:
        return RagVerdict(
            stance_verdict=(
                "Insufficient Primary Evidence: no relevant external passages cleared the "
                "relevance threshold for this query."
            ),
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
    bm25_scores = compute_bm25_sparse_scores(claim, [], raw_paragraph_texts)
    dense_scores = compute_dense_vector_scores(claim, raw_paragraph_texts)
    all_hybrid_ranked = hybrid_search_rrf(
        bm25_scores,
        dense_scores,
        top_n=len(raw_paragraph_texts),
    )
    top_hybrid_candidates = _select_balanced_hybrid_candidates(
        all_hybrid_ranked,
        all_chunks_meta,
        max_per_pillar=12,
        max_per_doc_per_pillar=3,
    )

    surviving_candidates, ranker_label = hybrid_lexical_rerank_and_prune(
        claim=claim,
        candidate_indices=top_hybrid_candidates,
        all_chunks_meta=all_chunks_meta,
        min_per_pillar=min_per_pillar,
        max_per_pillar=max_per_pillar,
        max_total=max_total_chunks,
    )

    inflated_chunks: List[InflatedContextChunk] = []
    retrieved_contexts: List[str] = []

    for global_chunk_idx, hybrid_score, lexical_score in surviving_candidates:
        meta = all_chunks_meta[global_chunk_idx]
        parent_doc: RagDocument = meta["doc"]
        doc_meta = parent_doc.metadata or {}
        para_idx: int = meta["para_idx"]

        granularity = _resolve_granularity(doc_meta)
        is_full_text = bool(doc_meta.get("is_full_text")) or (granularity == "full_text")

        preceding_2, matched_p, following_2, inflated_text = inflate_context_window(
            doc=parent_doc,
            matched_para_idx=para_idx,
            window_radius=2,
        )

        chunk_obj = InflatedContextChunk(
            chunk_id=f"doc_{meta['doc_idx']}_para_{para_idx}",
            source=parent_doc.source,
            pillar=str(doc_meta.get("pillar", "General")),
            title=str(doc_meta.get("title", "Untitled Source")),
            url=str(doc_meta.get("url") or "") or None,
            is_full_text=is_full_text,
            contentGranularity=granularity,  # type: ignore[arg-type]
            origin=str(doc_meta.get("origin") or "") or None,
            sourceType=str(doc_meta.get("sourceType") or "") or None,
            bm25_sparse_score=bm25_scores[global_chunk_idx],
            dense_vector_score=dense_scores[global_chunk_idx],
            hybrid_rrf_score=hybrid_score,
            cross_encoder_score=lexical_score,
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
        reranker_model=ranker_label,
    )

    telemetry_summary = (
        f"Retrieved Epistemic Telemetry for '{claim}': Evaluated {total_evaluated} hybrid lexical "
        f"candidates across {len(relevant_docs)} relevant sources with {ranker_label}, "
        f"retaining {surviving_count} balanced per-pillar passages ({actual_discard_pct}% pruned)."
    )

    return RagVerdict(
        stance_verdict=telemetry_summary,
        context_used=retrieved_contexts,
        inflated_chunks=inflated_chunks,
        optimization_stats=stats,
    )


async def run_cross_verify_retrieval_async(
    claim: str,
    sub_queries: SubQueries,
    *,
    deadline_s: float = DEFAULT_CROSS_VERIFY_DEADLINE_S,
) -> Tuple[RagVerdict, List[Dict[str, Any]]]:
    """
    Primary async Cross-Verify retrieval + ranking entrypoint:
    1. Retrieves across per-pillar free adapters via `sources.registry.retrieve` (soft deadline ~12s).
    2. Runs absolute-relevance filtering, hybrid lexical ranking, and context window inflation.
    Returns `(RagVerdict, coverage[])`.
    """
    docs, coverage = await retrieve(
        mode="cross_verify",
        query=claim,
        pillar_queries=sub_queries,
        deadline_s=deadline_s,
    )
    verdict = await asyncio.to_thread(execute_ephemeral_rag, claim, docs, sub_queries)
    return verdict, coverage


async def run_evaluation_pipeline_async(
    claim: str,
    sub_queries: SubQueries,
    *,
    deadline_s: float = DEFAULT_CROSS_VERIFY_DEADLINE_S,
) -> RagVerdict:
    """Async entrypoint returning `RagVerdict` for Cross-Verify evaluation."""
    verdict, _ = await run_cross_verify_retrieval_async(
        claim,
        sub_queries,
        deadline_s=deadline_s,
    )
    return verdict


__all__ = [
    "DEFAULT_MAX_PER_PILLAR",
    "DEFAULT_MAX_TOTAL_CHUNKS",
    "DEFAULT_MIN_PER_PILLAR",
    "DEFAULT_RELEVANCE_FLOOR",
    "GRANULARITY_RANK",
    "RANKER_NAME",
    "_deduplicate_documents",
    "_tokenize_bm25",
    "compute_bm25_sparse_scores",
    "compute_dense_vector_scores",
    "cross_encoder_rerank_and_prune",
    "execute_ephemeral_rag",
    "fetch_all_sources_async",
    "filter_and_rank_documents",
    "hybrid_lexical_rerank_and_prune",
    "hybrid_search_rrf",
    "inflate_context_window",
    "passes_relevance_floor",
    "run_cross_verify_retrieval_async",
    "run_evaluation_pipeline_async",
    "score_documents_absolute",
]
