import logging
import math
import os
import re
import threading
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

import chromadb
from chromadb.utils import embedding_functions
from google.genai import types

from .config import get_genai_client, get_model_chain, with_retry
from .schemas import (
    InflatedContextChunk,
    PipelineOptimizationStats,
    RagDocument,
    RagVerdict,
    SubQueries,
)
from .search_adapters import (
    search_crossref,
    search_google_books,
    search_internet_archive,
    search_openalex,
    search_semantic_scholar,
)

logger = logging.getLogger(__name__)

# Optional local Cross-Encoder model (BAAI/bge-reranker-large) thread-safe lazy loader
_CROSS_ENCODER_LOCK = threading.Lock()
_CROSS_ENCODER_MODEL = None
_CROSS_ENCODER_NAME = "Token-Overlap Heuristic"
_CROSS_ENCODER_LOAD_ATTEMPTED = False


def _reset_cross_encoder_state() -> None:
    """Reset cached cross-encoder singleton state (primarily for unit tests)."""
    global _CROSS_ENCODER_MODEL, _CROSS_ENCODER_NAME, _CROSS_ENCODER_LOAD_ATTEMPTED
    with _CROSS_ENCODER_LOCK:
        _CROSS_ENCODER_MODEL = None
        _CROSS_ENCODER_NAME = "Token-Overlap Heuristic"
        _CROSS_ENCODER_LOAD_ATTEMPTED = False


def _tokenize_bm25(text: str) -> List[str]:
    """Preserves exact scriptural citations (e.g. 18:60), shelfmarks (BM 38283), Strong's (H1168), and words."""
    return re.findall(r"[a-z0-9]+(?::[0-9]+)?", text.lower())


def _sanitize_chroma_metadata(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Coerce metadata dict to ChromaDB-compatible primitive scalar values."""
    clean: Dict[str, Any] = {}
    for k, v in (meta or {}).items():
        if v is None:
            continue
        if isinstance(v, (str, int, float, bool)):
            clean[str(k)] = v
        else:
            clean[str(k)] = str(v)
    return clean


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
    return re.sub(r"[^a-z0-9]+", " ", str(raw or "").lower()).strip()


def _doc_richness(doc: RagDocument) -> Tuple[int, int, int]:
    meta = doc.metadata or {}
    is_ft = 1 if bool(meta.get("is_full_text")) else 0
    n_paras = len(doc.paragraphs or [])
    n_chars = len(doc.content or "")
    return (is_ft, n_paras, n_chars)


def _deduplicate_documents(docs: List[RagDocument]) -> List[RagDocument]:
    """
    Deduplicate RagDocuments across adapters by normalized DOI, normalized URL,
    and normalized title, always retaining the richer document.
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
    Optimization 2A: BM25 (Sparse) Indexer.
    Indexes exact phrases, ancient artifact names, museum shelfmarks (e.g. BM 38283),
    Strong's Concordance numbers, and exact scriptural citations (e.g. Surah 18:60, Tablet XI).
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
    Optimization 2B: Dense Vector Semantic Embeddings via per-request isolated ChromaDB.
    Stores bibliographic metadata in ChromaDB metadatas rather than padding text chunks.
    """
    if not chunks:
        return []

    chroma_client = chromadb.Client()
    collection_name = f"eval_{uuid.uuid4().hex}"
    collection = chroma_client.create_collection(
        name=collection_name,
        embedding_function=embedding_functions.DefaultEmbeddingFunction(),
    )

    try:
        ids = [f"chunk_{i}" for i in range(len(chunks))]
        metadatas_to_store: List[Dict[str, Any]] = []
        for i in range(len(chunks)):
            base_meta = {"idx": str(i)}
            if chunk_metadatas and i < len(chunk_metadatas):
                base_meta.update(_sanitize_chroma_metadata(chunk_metadatas[i]))
            metadatas_to_store.append(base_meta)

        collection.add(
            documents=chunks,
            metadatas=metadatas_to_store,
            ids=ids,
        )

        results = collection.query(
            query_texts=[claim],
            n_results=len(chunks),
        )

        dense_scores = [0.0] * len(chunks)
        if results and results.get("ids") and results.get("distances"):
            ret_ids = results["ids"][0]
            ret_dists = results["distances"][0]
            for cid, dist in zip(ret_ids, ret_dists):
                orig_idx = int(cid.split("_")[1])
                sim = 1.0 / (1.0 + max(0.0, float(dist)))
                dense_scores[orig_idx] = round(sim, 4)

        return dense_scores
    finally:
        try:
            chroma_client.delete_collection(name=collection_name)
        except Exception:
            pass


def hybrid_search_rrf(
    bm25_scores: List[float],
    dense_scores: List[float],
    rrf_k: int = 60,
    top_n: int = 20,
) -> List[Tuple[int, float]]:
    """
    Optimization 2C: Hybrid Search Pipeline combining BM25 (Sparse) and Dense Vector scores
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


def cross_encoder_rerank_and_prune(
    claim: str,
    candidate_indices: List[Tuple[int, float]],
    all_chunks_meta: List[Dict[str, Any]],
    discard_ratio: float = 0.85,
) -> Tuple[List[Tuple[int, float, float]], str]:
    """
    Optimization 3: Cross-Encoder Re-Ranking with thread-safe one-time load and honest fallback.
    Uses local BAAI/bge-reranker-large when cached/available; otherwise permanently uses Token-Overlap Heuristic.
    """
    global _CROSS_ENCODER_MODEL, _CROSS_ENCODER_NAME, _CROSS_ENCODER_LOAD_ATTEMPTED

    if not candidate_indices:
        return [], "None (0 candidates)"

    pairs = [(claim, all_chunks_meta[idx]["paragraph_text"]) for idx, _ in candidate_indices]
    ce_scores: List[float] = []

    model = _CROSS_ENCODER_MODEL
    if model is None and not _CROSS_ENCODER_LOAD_ATTEMPTED:
        with _CROSS_ENCODER_LOCK:
            if _CROSS_ENCODER_MODEL is None and not _CROSS_ENCODER_LOAD_ATTEMPTED:
                _CROSS_ENCODER_LOAD_ATTEMPTED = True
                try:
                    from sentence_transformers import CrossEncoder  # type: ignore

                    local_only = os.getenv("ALLOW_MODEL_DOWNLOAD") != "1"
                    _CROSS_ENCODER_MODEL = CrossEncoder(
                        "BAAI/bge-reranker-large",
                        local_files_only=local_only,
                    )
                    _CROSS_ENCODER_NAME = "BAAI/bge-reranker-large"
                except Exception as exc:
                    logger.info(
                        "Cross-Encoder unavailable (%s); sticking to Token-Overlap Heuristic.",
                        exc,
                    )
                    _CROSS_ENCODER_MODEL = None
                    _CROSS_ENCODER_NAME = "Token-Overlap Heuristic"
        model = _CROSS_ENCODER_MODEL

    reranker_label = "Token-Overlap Heuristic"
    if model is not None:
        try:
            raw_preds = model.predict(pairs)
            reranker_label = "BAAI/bge-reranker-large"
            _CROSS_ENCODER_NAME = reranker_label
            ce_scores = [round(1.0 / (1.0 + math.exp(-float(s))), 4) for s in raw_preds]
        except Exception as exc:
            logger.warning("Cross-Encoder predict failed (%s); falling back to heuristic.", exc)
            ce_scores = []

    if not ce_scores:
        reranker_label = "Token-Overlap Heuristic"
        claim_tokens = set(_tokenize_bm25(claim))
        for idx, hybrid_score in candidate_indices:
            para = all_chunks_meta[idx]["paragraph_text"]
            para_tokens = set(_tokenize_bm25(para))
            overlap = len(claim_tokens.intersection(para_tokens)) / max(1, len(claim_tokens))
            logical_score = min(
                0.99, max(0.05, (0.55 * overlap) + (0.45 * min(1.0, hybrid_score)))
            )
            ce_scores.append(round(logical_score, 4))

    scored_candidates: List[Tuple[int, float, float]] = [
        (candidate_indices[i][0], candidate_indices[i][1], ce_scores[i])
        for i in range(len(candidate_indices))
    ]
    scored_candidates.sort(key=lambda x: x[2], reverse=True)

    keep_count = max(1, math.ceil(len(scored_candidates) * (1.0 - discard_ratio)))
    return scored_candidates[:keep_count], reranker_label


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


def fetch_all_sources_parallel(sub_queries: SubQueries) -> List[RagDocument]:
    """
    Executes the 4 domain-expanded sub-queries in parallel against live scholarly & open-access APIs
    and deduplicates documents by normalized DOI, URL, and title (keeping the richer record).
    """
    all_docs: List[RagDocument] = []

    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = [
            executor.submit(
                search_semantic_scholar,
                sub_queries.academic_literature,
                "Academic Literature",
            ),
            executor.submit(
                search_openalex,
                sub_queries.academic_literature,
                "Academic Literature",
            ),
            executor.submit(
                search_internet_archive,
                sub_queries.historical_manuscripts,
                "Historical Manuscripts",
            ),
            executor.submit(
                search_google_books,
                sub_queries.historical_manuscripts,
                "Historical Manuscripts",
            ),
            executor.submit(
                search_google_books,
                sub_queries.scriptural_texts,
                "Scriptural/Classical Texts",
            ),
            executor.submit(
                search_crossref,
                sub_queries.esoteric_origins,
                "Esoteric/Folklore Origins",
            ),
        ]
        for fut in futures:
            try:
                all_docs.extend(fut.result())
            except Exception as exc:
                logger.warning("Parallel adapter future failed: %s", exc)
                continue

    return _deduplicate_documents(all_docs)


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
            chunk_meta = {
                "title": doc.metadata.get("title", "Untitled Source"),
                "authors": doc.metadata.get("authors", ""),
                "year": doc.metadata.get("year", ""),
                "pillar": doc.metadata.get("pillar", "General"),
                "source": doc.source,
                "url": doc.metadata.get("url", ""),
                "is_full_text": bool(doc.metadata.get("is_full_text", False)),
                "para_idx": para_idx,
            }
            all_chunks_meta.append(
                {
                    "doc_idx": doc_idx,
                    "para_idx": para_idx,
                    "paragraph_text": para_text,
                    "doc": doc,
                    "chroma_meta": chunk_meta,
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
    chroma_metadatas = [c["chroma_meta"] for c in all_chunks_meta]
    expanded_query_terms = [
        sub_queries.academic_literature,
        sub_queries.historical_manuscripts,
        sub_queries.scriptural_texts,
        sub_queries.esoteric_origins,
    ]

    bm25_scores = compute_bm25_sparse_scores(claim, expanded_query_terms, raw_paragraph_texts)
    dense_scores = compute_dense_vector_scores(
        claim,
        raw_paragraph_texts,
        chunk_metadatas=chroma_metadatas,
    )
    top_hybrid_candidates = hybrid_search_rrf(bm25_scores, dense_scores, top_n=20)

    surviving_candidates, reranker_name = cross_encoder_rerank_and_prune(
        claim=claim,
        candidate_indices=top_hybrid_candidates,
        all_chunks_meta=all_chunks_meta,
        discard_ratio=0.85,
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
        f"(BM25 + Dense Vector) candidates across {len(docs)} deduplicated sources with {reranker_name}, "
        f"pruning {actual_discard_pct}% low-relevance chunks across {surviving_count} surviving precision passages."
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
                        config=types.GenerateContentConfig(temperature=0.2),
                    )
                )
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
    Main entry point for Module 2:
    1. Fetch real sources in parallel using the 4 domain-expanded search vectors.
    2. Execute Hybrid Search (BM25 + Dense) + Reranker + Context Window Inflation (+/- 2 paragraphs).
    """
    docs = fetch_all_sources_parallel(sub_queries)
    return execute_ephemeral_rag(
        claim,
        docs,
        sub_queries,
        synthesize_verdict=synthesize_verdict,
    )
