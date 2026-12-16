import logging
import re
import unicodedata
from typing import List

from google.genai import types

from .config import (
    get_fast_model,
    get_genai_client,
    get_model_chain,
    log_gemini_usage,
    with_retry,
)
from .schemas import (
    CrossLinguisticExpansion,
    IntentRouterResponse,
    SubQueries,
)

logger = logging.getLogger(__name__)

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "are",
        "but",
        "not",
        "you",
        "all",
        "can",
        "had",
        "her",
        "was",
        "one",
        "our",
        "out",
        "has",
        "his",
        "how",
        "its",
        "may",
        "now",
        "see",
        "way",
        "who",
        "did",
        "what",
        "when",
        "where",
        "why",
        "with",
        "from",
        "that",
        "this",
        "they",
        "have",
        "been",
        "were",
        "will",
        "would",
        "there",
        "their",
        "about",
        "into",
        "more",
        "some",
        "than",
        "then",
        "them",
        "these",
        "those",
        "tell",
        "true",
        "false",
        "claim",
        "verify",
    }
)


def _iter_unicode_terms(text: str) -> List[str]:
    """
    Extract word/script tokens preserving all Unicode letters, numbers, and combining marks
    (Latin, Arabic, Hebrew, Greek, Cyrillic, CJK, etc.) plus internal apostrophes/hyphens.
    """
    tokens: List[str] = []
    buf: List[str] = []
    n = len(text)
    for i, ch in enumerate(text):
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "N", "M"):
            buf.append(ch)
        elif ch in ("'", "’", "-") and buf and i + 1 < n and unicodedata.category(text[i + 1])[0] in ("L", "N", "M"):
            buf.append(ch)
        else:
            if buf:
                tokens.append("".join(buf))
                buf.clear()
    if buf:
        tokens.append("".join(buf))
    return tokens


def _extract_topic_terms(prompt: str, max_terms: int = 6) -> List[str]:
    cleaned = unicodedata.normalize("NFKC", re.sub(r"\s+", " ", (prompt or "").strip()))
    tokens = _iter_unicode_terms(cleaned)
    seen: set[str] = set()
    terms: List[str] = []
    for tok in tokens:
        if not any(unicodedata.category(c)[0] in ("L", "N") for c in tok):
            continue
        low = tok.lower()
        if tok.isascii() and len(tok) < 3:
            continue
        if low in _STOPWORDS or low in seen:
            continue
        seen.add(low)
        terms.append(tok)
        if len(terms) >= max_terms:
            break
    if not terms and cleaned:
        terms = [cleaned[:80]]
    return terms


def build_default_sub_queries(prompt: str) -> SubQueries:
    """Derive neutral, topic-agnostic 4-pillar search vectors directly from prompt."""
    base = unicodedata.normalize("NFKC", re.sub(r"\s+", " ", (prompt or "").strip()))
    return SubQueries(
        academic_literature=f"{base} peer-reviewed historiography archaeology anthropology",
        historical_manuscripts=f"{base} primary manuscript archive codex inscription",
        scriptural_texts=f"{base} canonical scripture textual commentary philology",
        esoteric_origins=f"{base} comparative folklore mythology motif tradition",
    )


def build_default_expansion(prompt: str) -> CrossLinguisticExpansion:
    """Derive neutral cross-linguistic expansion metadata directly from prompt."""
    base = unicodedata.normalize("NFKC", re.sub(r"\s+", " ", (prompt or "").strip()))
    terms = _extract_topic_terms(base)
    anchor = " ".join(terms[:4]) if terms else base[:80]
    return CrossLinguisticExpansion(
        academic_terminology=(
            [f"{anchor} historiography", f"{anchor} comparative anthropology"]
            if anchor
            else []
        ),
        scriptural_roots_and_concordance=(
            [f"{anchor} lexical etymology", f"{anchor} canonical commentary"]
            if anchor
            else []
        ),
        manuscript_codices_and_artifacts=(
            [f"{anchor} archival witness", f"{anchor} primary manuscript"]
            if anchor
            else []
        ),
        esoteric_folklore_motifs=(
            [f"{anchor} comparative folklore", f"{anchor} symbolic tradition"]
            if anchor
            else []
        ),
    )


def route_intent(prompt: str) -> IntentRouterResponse:
    """
    NLU Zero-Shot Intent Router & Domain-Specific Query Expansion (Cross-Linguistic Vocabulary Mapping).
    1. Routes user prompt into GENERAL_SEARCH or PROPHECY_EVALUATION.
    2. If PROPHECY_EVALUATION, generates 4 specialized cross-linguistic search vectors
       (Academic, Scriptural, Manuscript, Esoteric/Folklore).
    """
    system_instruction = """
    You are an NLU Zero-Shot Intent Router and Cross-Linguistic Domain-Mapping Prompter for the Prophecy Engine.
    Analyze the user prompt and route it to one of two execution paths:
    1. GENERAL_SEARCH: ONLY for simple, factual, or technical queries unrelated to historical, mythological, esoteric, or scriptural subjects (e.g., "What is the capital of France?", "Explain how transformer models work").
    2. PROPHECY_EVALUATION: For any claims, myths, esoteric topics, scriptural questions, or queries about historical, mythological, esoteric, or scriptural figures, entities, artifacts, or controversies that require multi-pillar verification.

    CRITICAL DOMAIN-SPECIFIC QUERY EXPANSION (WHEN PROPHECY_EVALUATION):
    Standard keyword searches fail in academic databases unless mapped to technical scholarly vocabulary.
    Therefore, you MUST populate BOTH `sub_queries` and `domain_vocabulary_mapping` across these 4 specialized vectors:
    - Academic (`academic_literature` & `academic_terminology`): Translate colloquial/mythic terms into peer-reviewed archaeological, anthropological, philological, geological, or physics terminology.
    - Scriptural (`scriptural_texts` & `scriptural_roots_and_concordance`): Generate exact linguistic root words (triliteral roots, Strong's Concordance numbers, Greek/Hebrew/Latin/Arabic lemmas, and exact canonical chapter:verse citations relevant to the prompt).
    - Manuscript (`historical_manuscripts` & `manuscript_codices_and_artifacts`): Generate names of specific documented ancient artifacts, tablets, codices, inscriptions, and museum shelfmarks relevant to the prompt.
    - Esoteric/Folklore (`esoteric_origins` & `esoteric_folklore_motifs`): Generate folkloric motif classifications including Stith Thompson Motif Index codes and classical ritual/grimoire lineages relevant to the prompt.

    Return strict JSON matching the schema provided.
    """

    client = get_genai_client()
    if client is not None:
        models_to_try = get_model_chain(prefer_reasoning=False) or [get_fast_model()]
        for model_name in models_to_try:
            try:
                response = with_retry(
                    lambda m=model_name: client.models.generate_content(
                        model=m,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            response_mime_type="application/json",
                            response_schema=IntentRouterResponse,
                            temperature=0.1,
                            max_output_tokens=1024,
                        ),
                    )
                )
                log_gemini_usage("route_intent", model_name, response)
                if response.text:
                    return IntentRouterResponse.model_validate_json(response.text)
            except Exception as exc:
                logger.warning("Router fallback triggered (%s): %s", model_name, exc)

    # Neutral, topic-agnostic deterministic fallback if API key is missing or failed
    low = (prompt or "").lower()
    is_evaluative = any(
        w in low
        for w in (
            "did ",
            "who ",
            "origin",
            "betray",
            "verify",
            "true",
            "myth",
            "ancient",
            "manuscript",
            "cuneiform",
            "flood",
            "deluge",
            "scripture",
            "scriptural",
            "history",
            "historical",
            "artifact",
            "inscription",
            "ritual",
            "legend",
            "folklore",
            "prophecy",
            "prophet",
            "spirit",
            "deity",
            "religion",
            "occult",
            "esoteric",
            "etymology",
            "archaeology",
        )
    )
    if is_evaluative:
        return IntentRouterResponse(
            execution_path="PROPHECY_EVALUATION",
            sub_queries=build_default_sub_queries(prompt),
            domain_vocabulary_mapping=build_default_expansion(prompt),
        )

    return IntentRouterResponse(
        execution_path="GENERAL_SEARCH",
        general_query=prompt,
    )
