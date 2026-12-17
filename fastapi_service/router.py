import re
import unicodedata
from typing import Dict, List

from .schemas import (
    CrossLinguisticExpansion,
    IntentRouterResponse,
    SubQueries,
)
from .sources.relevance import distill_query

# Light, topic-neutral lens suffixes appended to the user's own distilled terms.
LENS_KEYWORDS: Dict[str, str] = {
    "academic": "study research",
    "historical": "history historical evidence",
    "scriptural": "scripture text tradition",
    "esoteric": "mythology folklore esoteric tradition",
}


def _clean_anchor(prompt: str, max_terms: int = 8) -> str:
    """Distill the user's prompt into clean, Unicode-safe topic terms without bias injection."""
    distilled = distill_query(prompt, max_terms=max_terms)
    if distilled:
        return distilled
    return unicodedata.normalize("NFKC", re.sub(r"\s+", " ", (prompt or "").strip()))[:120]


def expand_pillar_queries(prompt: str) -> SubQueries:
    """
    Deterministically build neutral per-lens sub-queries from the user's own terms
    plus light lens keywords (no extra LLM round trip, no domain bias injection).
    """
    anchor = _clean_anchor(prompt)
    if not anchor:
        return SubQueries(
            academic_literature=LENS_KEYWORDS["academic"],
            historical_manuscripts=LENS_KEYWORDS["historical"],
            scriptural_texts=LENS_KEYWORDS["scriptural"],
            esoteric_origins=LENS_KEYWORDS["esoteric"],
        )
    return SubQueries(
        academic_literature=f"{anchor} {LENS_KEYWORDS['academic']}",
        historical_manuscripts=f"{anchor} {LENS_KEYWORDS['historical']}",
        scriptural_texts=f"{anchor} {LENS_KEYWORDS['scriptural']}",
        esoteric_origins=f"{anchor} {LENS_KEYWORDS['esoteric']}",
    )


def build_default_sub_queries(prompt: str) -> SubQueries:
    """Alias for `expand_pillar_queries` returning neutral 4-pillar sub-queries."""
    return expand_pillar_queries(prompt)


def build_default_expansion(prompt: str) -> CrossLinguisticExpansion:
    """Build neutral per-lens keyword metadata directly from the user's own terms."""
    anchor = _clean_anchor(prompt, max_terms=5)
    if not anchor:
        return CrossLinguisticExpansion()
    return CrossLinguisticExpansion(
        academic_terminology=[f"{anchor} {LENS_KEYWORDS['academic']}"],
        scriptural_roots_and_concordance=[f"{anchor} {LENS_KEYWORDS['scriptural']}"],
        manuscript_codices_and_artifacts=[f"{anchor} {LENS_KEYWORDS['historical']}"],
        esoteric_folklore_motifs=[f"{anchor} {LENS_KEYWORDS['esoteric']}"],
    )


def extract_topic_terms(prompt: str, max_terms: int = 6) -> List[str]:
    """Return clean Unicode topic tokens extracted from the prompt."""
    anchor = _clean_anchor(prompt, max_terms=max_terms)
    return anchor.split() if anchor else []


def route_intent(prompt: str) -> IntentRouterResponse:
    """
    Fast deterministic query expander returning neutral 4-lens sub-queries
    with zero LLM round trips.
    """
    anchor = _clean_anchor(prompt)
    return IntentRouterResponse(
        execution_path="PROPHECY_EVALUATION",
        sub_queries=expand_pillar_queries(prompt),
        domain_vocabulary_mapping=build_default_expansion(prompt),
        general_query=anchor or (prompt or "").strip(),
    )
