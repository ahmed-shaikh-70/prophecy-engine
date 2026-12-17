import asyncio
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple, get_args
from urllib.parse import quote_plus

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import llm_gateway, rag, storage
from .citation_registry import register_report_citations
from .config import get_gemini_api_key, get_model_chain
from .grounding import (
    EVIDENCE_INSUFFICIENT,
    EVIDENCE_NOT_APPLICABLE,
    GRANULARITY_FULL_TEXT,
    GRANULARITY_METADATA,
    TIER_GROUNDED_SUMMARY,
    TIER_UNVERIFIED_LEAD,
    TIER_VERIFIED_DIRECT_QUOTE,
    find_best_matching_source,
    normalize_granularity,
    normalize_unicode_text,
    normalize_url,
    sanitize_http_url,
    titles_match_strict,
    tokenize_unicode,
)
from .llm_gateway import LLMGatewayError
from .router import build_default_expansion, expand_pillar_queries
from .schemas import (
    CoverageEntry,
    EntityType,
    EvaluateRequest,
    IntentRouterResponse,
    PillarEvidenceStatus,
    ProphecyReportLLMOutput,
    RagDocument,
    RagVerdict,
    SourceStance,
    VerdictModel,
)
from .sources import registry as sources_registry

logger = logging.getLogger(__name__)

router = APIRouter()

_EVALUATE_CACHE_NAMESPACE = "v3:evaluate"
_EVALUATE_CACHE_TTL_SECONDS = 900
_EVALUATE_RETRIEVAL_DEADLINE_S = 12.0
_STREAM_HEARTBEAT_SECONDS = 15.0
_EVALUATE_MAX_OUTPUT_TOKENS = 16384
_MAX_CHUNKS_PER_PILLAR = 4
_MAX_TOTAL_SYNTHESIS_CHUNKS = 16

_PILLAR_KEYS: Tuple[str, ...] = ("academic", "historical", "scriptural", "esoteric")
_ACCEPTED_GROUNDING_TIERS = frozenset(
    {
        TIER_VERIFIED_DIRECT_QUOTE,
        TIER_GROUNDED_SUMMARY,
        "Verified Retrieved",
    }
)

_VALID_ENTITY_TYPES = tuple(get_args(EntityType))
_VALID_EPISTEMOLOGICAL_STANCES = tuple(
    get_args(VerdictModel.model_fields["epistemologicalStance"].annotation)
)
_VALID_CONFIDENCE_LABELS = tuple(
    get_args(VerdictModel.model_fields["confidenceLabel"].annotation)
)
_VALID_FALSIFIABILITY_STATUSES = tuple(
    get_args(VerdictModel.model_fields["falsifiabilityStatus"].annotation)
)
_VALID_PILLAR_STATUSES = tuple(get_args(PillarEvidenceStatus))
_VALID_SOURCE_STANCES = tuple(get_args(SourceStance))


# Compact, constraint-light wire models for Gemini structured output
# (avoids Gemini 400 "schema produces a constraint that has too many states for serving"
# caused by deep nested enums, duplicate arrays, and numeric min/max bounds).
class _WireSource(BaseModel):
    title: str
    authorOrSource: str = ""
    yearOrEra: str = ""
    work: str = ""
    tier: int = 2
    tierLabel: str = ""
    primaryExcerpt: str = ""
    surroundingContext: str = ""
    stance: str = "Provides Context"
    onlineSourceUrl: Optional[str] = None
    sourcePlatform: Optional[str] = None


class _WirePillar(BaseModel):
    stanceSummary: str
    confidenceScore: Optional[int] = None
    evidenceStatus: str = "Insufficient Evidence"
    keyFindings: List[str] = Field(default_factory=list)
    sources: List[_WireSource] = Field(default_factory=list)


class _WireFourPillars(BaseModel):
    academic: _WirePillar
    historical: _WirePillar
    scriptural: _WirePillar
    esoteric: _WirePillar


class _WireVerdict(BaseModel):
    epistemologicalStance: str
    confidenceScore: Optional[int] = None
    confidenceLabel: str
    executiveSummary: str
    falsifiabilityStatus: str
    strictHierarchyAudit: str = ""
    syncretismRootSummary: Optional[str] = None


class _WireLocation(BaseModel):
    manuscriptName: str
    shelfmark: Optional[str] = None
    institutionName: str
    city: str = ""
    country: str = ""
    digitalScanUrl: Optional[str] = None
    historicalSignificance: str = ""
    associatedPillar: str = "historical"


class _WireBook(BaseModel):
    title: str
    author: str = ""
    era: str = "Modern Academic Scholar"
    centuryOrYear: str = ""
    keyWork: str = ""
    relevanceExplanation: str = ""
    archiveOrSearchUrl: Optional[str] = None


class _WireTimelineNode(BaseModel):
    yearOrEra: str
    eraOrder: int = 0
    title: str
    civilizationOrTradition: str = ""
    description: str = ""
    keyArtifactOrManuscript: str = ""
    evolutionVector: str = ""


class _WireEtymology(BaseModel):
    rootTerm: str
    language: str
    literalMeaning: str
    historicalDrift: str = ""


class _EvaluateSynthesisWire(BaseModel):
    entityType: Optional[str] = None
    quickKnowledgeSummary: str = ""
    verdict: _WireVerdict
    pillars: _WireFourPillars
    physicalManuscriptLocations: List[_WireLocation] = Field(default_factory=list)
    recommendedBooks: List[_WireBook] = Field(default_factory=list)
    timeline: List[_WireTimelineNode] = Field(default_factory=list)
    etymologyAndLinguisticRoots: List[_WireEtymology] = Field(default_factory=list)
    criticalCounterarguments: List[str] = Field(default_factory=list)
    openScholarlyQuestions: List[str] = Field(default_factory=list)


def _match_allowed_literal(
    value: Optional[str],
    allowed: Tuple[str, ...],
    default: Optional[str],
) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return default
    low = raw.lower()
    for opt in allowed:
        if opt.lower() == low:
            return opt
    for opt in allowed:
        if low in opt.lower() or opt.lower() in low:
            return opt
    return default


def _clamp_int(val: Any, lo: int, hi: int, default: Optional[int]) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return default
    try:
        return max(lo, min(hi, int(round(float(val)))))
    except (TypeError, ValueError):
        return default


def _coerce_synthesis_to_report_dict(parsed_model: Any) -> Dict[str, Any]:
    """
    Normalize a compact `_EvaluateSynthesisWire` (or full `ProphecyReportLLMOutput` / dict)
    into a strictly validated `ProphecyReportLLMOutput` dict.
    """
    if isinstance(parsed_model, ProphecyReportLLMOutput):
        return parsed_model.model_dump()

    raw = parsed_model.model_dump() if hasattr(parsed_model, "model_dump") else dict(parsed_model)

    verdict_raw = raw.get("verdict") if isinstance(raw.get("verdict"), dict) else {}
    verdict_clean = {
        "epistemologicalStance": _match_allowed_literal(
            verdict_raw.get("epistemologicalStance"),
            _VALID_EPISTEMOLOGICAL_STANCES,
            "Scholarly Debate",
        ),
        "confidenceScore": _clamp_int(verdict_raw.get("confidenceScore"), 0, 100, None),
        "confidenceLabel": _match_allowed_literal(
            verdict_raw.get("confidenceLabel"),
            _VALID_CONFIDENCE_LABELS,
            "Moderate",
        ),
        "executiveSummary": str(verdict_raw.get("executiveSummary") or "").strip(),
        "falsifiabilityStatus": _match_allowed_literal(
            verdict_raw.get("falsifiabilityStatus"),
            _VALID_FALSIFIABILITY_STATUSES,
            "Historically Testable",
        ),
        "strictHierarchyAudit": str(verdict_raw.get("strictHierarchyAudit") or "").strip(),
        "syncretismRootSummary": (
            str(verdict_raw.get("syncretismRootSummary")).strip()
            if verdict_raw.get("syncretismRootSummary")
            else None
        ),
    }

    pillars_raw = raw.get("pillars") if isinstance(raw.get("pillars"), dict) else {}
    pillars_clean: Dict[str, Any] = {}
    for pk in _PILLAR_KEYS:
        p_raw = pillars_raw.get(pk) if isinstance(pillars_raw.get(pk), dict) else {}
        clean_sources: List[Dict[str, Any]] = []
        for idx, s_raw in enumerate(p_raw.get("sources") or [], 1):
            if not isinstance(s_raw, dict):
                continue
            title = str(s_raw.get("title") or "").strip()
            if not title:
                continue
            safe_u = sanitize_http_url(
                s_raw.get("onlineSourceUrl") or s_raw.get("urlOrArchiveRef")
            )
            clean_sources.append(
                {
                    "id": str(s_raw.get("id") or f"{pk[:4]}-{idx}"),
                    "pillar": pk,
                    "tier": _clamp_int(s_raw.get("tier"), 1, 4, 2) or 2,
                    "tierLabel": str(s_raw.get("tierLabel") or "").strip(),
                    "title": title,
                    "authorOrSource": str(s_raw.get("authorOrSource") or "").strip(),
                    "yearOrEra": str(s_raw.get("yearOrEra") or "").strip(),
                    "work": str(s_raw.get("work") or "").strip(),
                    "primaryExcerpt": str(s_raw.get("primaryExcerpt") or "").strip(),
                    "surroundingContext": str(s_raw.get("surroundingContext") or "").strip(),
                    "extendedContextWindow": str(s_raw.get("extendedContextWindow") or "").strip(),
                    "stance": _match_allowed_literal(
                        s_raw.get("stance"), _VALID_SOURCE_STANCES, "Provides Context"
                    ),
                    "groundingTier": "Unverified Lead",
                    "contentGranularity": "abstract",
                    "onlineSourceUrl": safe_u,
                    "urlOrArchiveRef": safe_u,
                    "sourcePlatform": s_raw.get("sourcePlatform"),
                }
            )
        pillars_clean[pk] = {
            "stanceSummary": str(p_raw.get("stanceSummary") or "").strip(),
            "confidenceScore": _clamp_int(p_raw.get("confidenceScore"), 0, 100, None),
            "evidenceStatus": _match_allowed_literal(
                p_raw.get("evidenceStatus"),
                _VALID_PILLAR_STATUSES,
                EVIDENCE_INSUFFICIENT,
            ),
            "keyFindings": [
                str(f).strip() for f in (p_raw.get("keyFindings") or []) if str(f).strip()
            ],
            "sources": clean_sources,
            "unverifiedLeads": [],
        }

    locations_clean: List[Dict[str, Any]] = []
    for idx, loc in enumerate(raw.get("physicalManuscriptLocations") or [], 1):
        if not isinstance(loc, dict):
            continue
        ms_name = str(loc.get("manuscriptName") or "").strip()
        inst = str(loc.get("institutionName") or "").strip()
        if not ms_name or not inst:
            continue
        assoc = _match_allowed_literal(loc.get("associatedPillar"), _PILLAR_KEYS, "historical")
        locations_clean.append(
            {
                "id": str(loc.get("id") or f"loc-{idx}"),
                "manuscriptName": ms_name,
                "shelfmark": str(loc.get("shelfmark")).strip() if loc.get("shelfmark") else None,
                "institutionName": inst,
                "city": str(loc.get("city") or "").strip(),
                "country": str(loc.get("country") or "").strip(),
                "digitalScanUrl": sanitize_http_url(loc.get("digitalScanUrl")),
                "historicalSignificance": str(loc.get("historicalSignificance") or "").strip(),
                "associatedPillar": assoc,
            }
        )

    books_clean: List[Dict[str, Any]] = []
    for book in raw.get("recommendedBooks") or []:
        if not isinstance(book, dict):
            continue
        title = str(book.get("title") or "").strip()
        if not title:
            continue
        era_val = (
            "Early Classical Scholar"
            if "early" in str(book.get("era") or "").lower()
            or "classical" in str(book.get("era") or "").lower()
            else "Modern Academic Scholar"
        )
        books_clean.append(
            {
                "title": title,
                "author": str(book.get("author") or "").strip(),
                "era": era_val,
                "centuryOrYear": str(book.get("centuryOrYear") or "").strip(),
                "keyWork": str(book.get("keyWork") or title).strip(),
                "relevanceExplanation": str(book.get("relevanceExplanation") or "").strip(),
                "archiveOrSearchUrl": sanitize_http_url(book.get("archiveOrSearchUrl")),
            }
        )

    timeline_clean: List[Dict[str, Any]] = []
    for idx, node in enumerate(raw.get("timeline") or []):
        if not isinstance(node, dict):
            continue
        title = str(node.get("title") or "").strip()
        if not title:
            continue
        timeline_clean.append(
            {
                "yearOrEra": str(node.get("yearOrEra") or "").strip(),
                "eraOrder": _clamp_int(node.get("eraOrder"), -100000, 100000, idx) or idx,
                "title": title,
                "civilizationOrTradition": str(node.get("civilizationOrTradition") or "").strip(),
                "description": str(node.get("description") or "").strip(),
                "keyArtifactOrManuscript": str(node.get("keyArtifactOrManuscript") or "").strip(),
                "evolutionVector": str(node.get("evolutionVector") or "").strip(),
            }
        )

    etymology_clean: List[Dict[str, Any]] = []
    for et in raw.get("etymologyAndLinguisticRoots") or []:
        if not isinstance(et, dict):
            continue
        root = str(et.get("rootTerm") or "").strip()
        lang = str(et.get("language") or "").strip()
        lit = str(et.get("literalMeaning") or "").strip()
        if not root or not lang:
            continue
        etymology_clean.append(
            {
                "rootTerm": root,
                "language": lang,
                "literalMeaning": lit,
                "historicalDrift": str(et.get("historicalDrift") or "").strip(),
            }
        )

    validated = ProphecyReportLLMOutput.model_validate(
        {
            "entityType": _match_allowed_literal(raw.get("entityType"), _VALID_ENTITY_TYPES, None),
            "quickKnowledgeSummary": str(raw.get("quickKnowledgeSummary") or "").strip(),
            "verdict": verdict_clean,
            "pillars": pillars_clean,
            "physicalManuscriptLocations": locations_clean,
            "recommendedBooks": books_clean,
            "timeline": timeline_clean,
            "etymologyAndLinguisticRoots": etymology_clean,
            "criticalCounterarguments": [
                str(c).strip() for c in (raw.get("criticalCounterarguments") or []) if str(c).strip()
            ],
            "openScholarlyQuestions": [
                str(q).strip() for q in (raw.get("openScholarlyQuestions") or []) if str(q).strip()
            ],
        }
    )
    return validated.model_dump()

# Reference sentinels so unit tests that monkeypatch rag or gateway hooks are honored cleanly
_DEFAULT_GENERATE_JSON = llm_gateway.generate_json
_DEFAULT_GET_ASYNC_CLIENT = llm_gateway._get_async_client
_DEFAULT_RETRIEVE = sources_registry.retrieve
run_evaluation_pipeline_async = rag.run_evaluation_pipeline_async
run_cross_verify_retrieval_async = rag.run_cross_verify_retrieval_async
_DEFAULT_ASYNC_RAG_PIPELINE = run_evaluation_pipeline_async
_DEFAULT_CROSS_VERIFY_RETRIEVAL = run_cross_verify_retrieval_async


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _clean_whitespace(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _format_sse(event_name: str, payload: Any) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _evaluate_cache_key(claim_text: str, category: str, run_rag: bool) -> str:
    norm_claim = normalize_unicode_text(claim_text) or claim_text.strip().lower()
    norm_cat = normalize_unicode_text(category) or category.strip().lower()
    return f"{norm_claim}||{norm_cat}||{bool(run_rag)}"


def _map_pillar_label_to_key(pillar_label: Optional[str]) -> Optional[str]:
    low = str(pillar_label or "").strip().lower()
    if not low:
        return None
    if low.startswith("academic"):
        return "academic"
    if low.startswith("historical") or "manuscript" in low:
        return "historical"
    if low.startswith("scriptural") or "classical" in low:
        return "scriptural"
    if low.startswith("esoteric") or "folklore" in low or "myth" in low:
        return "esoteric"
    return None


def _chunk_rank(chunk: Any) -> Tuple[int, float, float, float, float]:
    gran = normalize_granularity(
        getattr(chunk, "contentGranularity", None),
        is_full_text=getattr(chunk, "is_full_text", None),
    )
    ft_rank = 1 if gran == GRANULARITY_FULL_TEXT else 0
    return (
        ft_rank,
        float(getattr(chunk, "cross_encoder_score", 0.0) or 0.0),
        float(getattr(chunk, "hybrid_rrf_score", 0.0) or 0.0),
        float(getattr(chunk, "dense_vector_score", 0.0) or 0.0),
        float(getattr(chunk, "bm25_sparse_score", 0.0) or 0.0),
    )


def _select_balanced_chunks(
    chunks: Sequence[Any],
    *,
    max_per_pillar: int = _MAX_CHUNKS_PER_PILLAR,
    max_total: int = _MAX_TOTAL_SYNTHESIS_CHUNKS,
) -> Tuple[List[Any], Dict[str, int]]:
    """
    Select up to `max_total` (16) chunks balanced across the 4 pillars (<= `max_per_pillar` = 4 each),
    interleaving pillars so no single lens dominates the synthesis prompt budget.
    """
    buckets: Dict[str, List[Any]] = {k: [] for k in _PILLAR_KEYS}
    general: List[Any] = []

    for ch in chunks:
        p_key = _map_pillar_label_to_key(getattr(ch, "pillar", None))
        if p_key is not None:
            buckets[p_key].append(ch)
        else:
            general.append(ch)

    for k in _PILLAR_KEYS:
        buckets[k].sort(key=_chunk_rank, reverse=True)
        buckets[k] = buckets[k][:max_per_pillar]
    general.sort(key=_chunk_rank, reverse=True)

    selected: List[Any] = []
    counts: Dict[str, int] = {k: 0 for k in _PILLAR_KEYS}

    for slot in range(max_per_pillar):
        for k in _PILLAR_KEYS:
            if len(selected) >= max_total:
                break
            if slot < len(buckets[k]):
                selected.append(buckets[k][slot])
                counts[k] += 1

    for ch in general:
        if len(selected) >= max_total:
            break
        selected.append(ch)

    return selected, counts


def _coerce_coverage_dicts(raw_cov: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not isinstance(raw_cov, list):
        return out
    for item in raw_cov:
        if isinstance(item, CoverageEntry):
            out.append(item.model_dump())
            continue
        if not isinstance(item, dict):
            continue
        src = _clean_whitespace(item.get("source"))
        if not src:
            continue
        status = str(item.get("status") or "error").strip().lower()
        if status not in ("ok", "empty", "timeout", "error"):
            status = "error"
        try:
            count = max(0, int(item.get("count") or 0))
        except (TypeError, ValueError):
            count = 0
        out.append({"source": src, "status": status, "count": count})
    return out


def _format_coverage_stage_message(
    coverage: List[Dict[str, Any]],
    chunk_count: int,
) -> str:
    if not coverage:
        return f"Prepared {chunk_count} ranked passage(s) for four-lens audit..."
    parts: List[str] = []
    for entry in coverage:
        src = entry["source"]
        st = entry["status"]
        cnt = entry["count"]
        if st == "ok":
            parts.append(f"{src}: {cnt}")
        else:
            parts.append(f"{src}: {st}")
    return f"Retrieved {chunk_count} relevant passage(s) ({', '.join(parts)})..."


def _build_citation_record_from_source(src: Dict[str, Any]) -> Dict[str, Any]:
    url = sanitize_http_url(src.get("onlineSourceUrl") or src.get("urlOrArchiveRef"))
    return {
        "id": src.get("id"),
        "title": str(src.get("title") or "").strip(),
        "authorOrSource": src.get("authorOrSource"),
        "work": src.get("work"),
        "yearOrEra": src.get("yearOrEra"),
        "pillar": src.get("pillar"),
        "tierLabel": src.get("tierLabel"),
        "stance": src.get("stance"),
        "groundingTier": src.get("groundingTier"),
        "contentGranularity": src.get("contentGranularity"),
        "excerpt": src.get("primaryExcerpt"),
        "url": url,
        "sourcePlatform": src.get("sourcePlatform"),
    }


def _assemble_report_summary(report: Dict[str, Any]) -> str:
    quick = str(report.get("quickKnowledgeSummary") or "").strip()
    exec_sum = str((report.get("verdict") or {}).get("executiveSummary") or "").strip()
    if exec_sum and quick and exec_sum != quick:
        combined = f"{quick}\n\n{exec_sum}"
    else:
        combined = exec_sum or quick
    return combined[:8000]


def _extract_verified_citations_from_report(
    report: Dict[str, Any],
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """
    Collect Tier 1 ('Verified Direct Quote') and Tier 2 ('Grounded Summary (Abstract/Snippet Only)')
    free-adapter URLs and citation dicts from a report (also accepting legacy 'Verified Retrieved').
    Excludes 'Unverified Lead' entries.
    """
    urls: List[str] = []
    citations: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()
    pillars = report.get("pillars") or {}

    for p_key in _PILLAR_KEYS:
        for src in (pillars.get(p_key) or {}).get("sources") or []:
            if not isinstance(src, dict):
                continue
            tier = src.get("groundingTier")
            legacy_status = src.get("verificationStatus")
            if tier == TIER_UNVERIFIED_LEAD or legacy_status in (
                TIER_UNVERIFIED_LEAD,
                "Unverified (Model Memory)",
            ):
                continue

            is_accepted = (
                tier in (TIER_VERIFIED_DIRECT_QUOTE, TIER_GROUNDED_SUMMARY)
                or legacy_status in _ACCEPTED_GROUNDING_TIERS
            )
            if not is_accepted:
                continue

            safe_u = sanitize_http_url(
                src.get("onlineSourceUrl") or src.get("urlOrArchiveRef")
            )
            if not safe_u:
                continue
            nu = normalize_url(safe_u)
            if nu and nu not in seen_urls:
                seen_urls.add(nu)
                urls.append(safe_u)
            citations.append(_build_citation_record_from_source(src))

    return urls, citations


def _has_usable_llm_or_mock() -> bool:
    """
    Fail fast with 503 before spending 12s on retrieval when no API key / model chain is configured,
    while allowing unit tests that monkeypatch `llm_gateway.generate_json` or `_get_async_client`.
    """
    if (
        llm_gateway.generate_json is not _DEFAULT_GENERATE_JSON
        or getattr(llm_gateway, "_get_async_client", None) is not _DEFAULT_GET_ASYNC_CLIENT
    ):
        return True
    return bool(get_gemini_api_key() and get_model_chain("reasoning"))


def _quarantine_unverified_lead(src: Dict[str, Any], pillar_key: str) -> Dict[str, Any]:
    """Strip URLs, quotes, stances, and retrieval scores from any quarantined unverified lead."""
    lead = dict(src)
    lead["pillar"] = pillar_key
    lead["groundingTier"] = TIER_UNVERIFIED_LEAD
    lead["contentGranularity"] = GRANULARITY_METADATA
    lead["verificationStatus"] = TIER_UNVERIFIED_LEAD
    lead["quoteVerified"] = False
    lead["verified"] = False
    lead["sourceBadge"] = TIER_UNVERIFIED_LEAD
    lead["onlineSourceUrl"] = None
    lead["urlOrArchiveRef"] = None
    lead["primaryExcerpt"] = ""
    lead["surroundingContext"] = ""
    lead["extendedContextWindow"] = ""
    lead["stance"] = None
    lead["bm25Score"] = None
    lead["denseVectorScore"] = None
    lead["crossEncoderScore"] = None
    lead["precedingTwoParagraphs"] = None
    lead["followingTwoParagraphs"] = None
    lead["physicalLocationId"] = None
    return lead


def _is_location_backed_by_retrieval(
    loc: Dict[str, Any],
    retrieved_url_set: set[str],
    retrieved_corpus_norm: str,
    retrieved_titles: List[str],
) -> bool:
    if not retrieved_corpus_norm and not retrieved_url_set:
        return False

    scan_url = sanitize_http_url(loc.get("digitalScanUrl"))
    if scan_url and normalize_url(scan_url) in retrieved_url_set:
        return True

    shelfmark = normalize_unicode_text(loc.get("shelfmark"))
    if shelfmark and len(shelfmark) >= 4 and shelfmark in retrieved_corpus_norm:
        return True

    inst_tokens = set(tokenize_unicode(loc.get("institutionName")))
    ms_name = str(loc.get("manuscriptName") or "").strip()
    ms_tokens = set(tokenize_unicode(ms_name))
    corpus_tokens = set(tokenize_unicode(retrieved_corpus_norm))

    inst_matched = bool(inst_tokens) and (
        len(inst_tokens & corpus_tokens) >= min(2, len(inst_tokens))
    )
    ms_matched = any(titles_match_strict(ms_name, rt) for rt in retrieved_titles) or (
        bool(ms_tokens) and len(ms_tokens & corpus_tokens) >= min(2, len(ms_tokens))
    )
    return inst_matched and ms_matched


def _match_book_to_retrieved_work(
    book: Dict[str, Any],
    retrieved_works: List[Tuple[str, Optional[str]]],
    retrieved_url_to_real: Dict[str, str],
) -> Tuple[bool, Optional[str]]:
    arch_url = sanitize_http_url(book.get("archiveOrSearchUrl"))
    if arch_url:
        nu = normalize_url(arch_url)
        if nu in retrieved_url_to_real:
            return True, retrieved_url_to_real[nu]

    b_title = str(book.get("title") or "").strip()
    b_work = str(book.get("keyWork") or "").strip()
    for work_title, work_url in retrieved_works:
        if (b_title and titles_match_strict(b_title, work_title)) or (
            b_work and titles_match_strict(b_work, work_title)
        ):
            return True, work_url
    return False, None


def _apply_grounding(
    parsed_report: Dict[str, Any],
    rag_verdict: Optional[RagVerdict],
    *,
    retrieved_docs: Optional[Sequence[RagDocument]] = None,
    pillar_chunk_counts: Optional[Dict[str, int]] = None,
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """
    Deterministic 3-level grounding audit using `grounding.py`:
    - Tier 1 ('Verified Direct Quote'): full_text chunk + verbatim quote match.
    - Tier 2 ('Grounded Summary (Abstract/Snippet Only)'): matching real URL/title + overlap floor
      (keeps real URL, quoteVerified=False, no fake surrounding-paragraph windows).
    - Tier 3 ('Unverified Lead'): quarantined into `pillar.unverifiedLeads` with url=None,
      empty excerpt, stance=None, and null scores.
    - Pillars with zero Tier 1/2 sources: evidenceStatus='Insufficient Evidence' (or 'Not Applicable'
      when the model marked Not Applicable and no chunks were supplied), confidenceScore=None,
      keyFindings=[].
    - Verdict confidenceScore capped/None according to surviving grounded evidence.
    - physicalManuscriptLocations kept ONLY if backed by retrieved metadata, else [].
    - recommendedBooks kept ONLY from retrieved works, else [].
    Returns `(verified_urls, verified_citations)` for citation_registry (Tier 1 + Tier 2 only).
    """
    chunks_by_url: Dict[str, List[Any]] = {}
    chunks_by_title: Dict[str, List[Any]] = {}
    all_chunks_sorted: List[Any] = []
    retrieved_url_set: set[str] = set()
    retrieved_url_to_real: Dict[str, str] = {}
    retrieved_works: List[Tuple[str, Optional[str]]] = []
    retrieved_titles: List[str] = []
    corpus_fragments: List[str] = []

    if rag_verdict and getattr(rag_verdict, "inflated_chunks", None):
        all_chunks_sorted = sorted(
            list(rag_verdict.inflated_chunks),
            key=_chunk_rank,
            reverse=True,
        )
        for chunk in all_chunks_sorted:
            safe_u = sanitize_http_url(getattr(chunk, "url", None))
            title = str(getattr(chunk, "title", "") or "").strip()
            if safe_u:
                nu = normalize_url(safe_u)
                if nu:
                    retrieved_url_set.add(nu)
                    retrieved_url_to_real.setdefault(nu, safe_u)
                    chunks_by_url.setdefault(nu, []).append(chunk)
            if title:
                nt = normalize_unicode_text(title)
                if nt:
                    chunks_by_title.setdefault(nt, []).append(chunk)
                retrieved_titles.append(title)
                retrieved_works.append((title, safe_u))
            text_piece = (
                getattr(chunk, "inflated_window_text", None)
                or getattr(chunk, "matched_paragraph", None)
                or ""
            )
            if title or text_piece:
                corpus_fragments.append(f"{title} {text_piece}")

    for doc in retrieved_docs or ():
        meta = doc.metadata or {}
        title = str(meta.get("title") or "").strip()
        safe_u = sanitize_http_url(meta.get("url"))
        if safe_u:
            nu = normalize_url(safe_u)
            if nu:
                retrieved_url_set.add(nu)
                retrieved_url_to_real.setdefault(nu, safe_u)
        if title:
            retrieved_titles.append(title)
            retrieved_works.append((title, safe_u))
        if doc.content:
            corpus_fragments.append(f"{title} {doc.content[:1500]}")

    retrieved_corpus_norm = normalize_unicode_text(" ".join(corpus_fragments))

    # Derive per-pillar chunk counts if not provided
    derived_counts: Dict[str, int] = dict(pillar_chunk_counts or {})
    if not derived_counts:
        derived_counts = {k: 0 for k in _PILLAR_KEYS}
        for ch in all_chunks_sorted:
            pk = _map_pillar_label_to_key(getattr(ch, "pillar", None))
            if pk is not None:
                derived_counts[pk] = derived_counts.get(pk, 0) + 1

    verified_urls: List[str] = []
    seen_verified_urls: set[str] = set()
    verified_citations: List[Dict[str, Any]] = []
    verified_url_set: set[str] = set()

    total_t1 = 0
    total_t2 = 0
    tier1_pillar_scores: List[int] = []
    tier2_pillar_scores: List[int] = []

    pillars_dict = parsed_report.get("pillars")
    if not isinstance(pillars_dict, dict):
        pillars_dict = {}
        parsed_report["pillars"] = pillars_dict

    for p_key in _PILLAR_KEYS:
        pillar_obj = pillars_dict.get(p_key)
        if not isinstance(pillar_obj, dict):
            pillar_obj = {
                "stanceSummary": "",
                "confidenceScore": None,
                "evidenceStatus": EVIDENCE_INSUFFICIENT,
                "keyFindings": [],
                "sources": [],
                "unverifiedLeads": [],
            }
            pillars_dict[p_key] = pillar_obj

        model_status = str(pillar_obj.get("evidenceStatus") or "").strip()
        grounded_sources: List[Dict[str, Any]] = []
        unverified_leads: List[Dict[str, Any]] = []
        seen_lead_titles: set[str] = set()

        pillar_t1 = 0
        pillar_t2 = 0

        for src in pillar_obj.get("sources") or []:
            if not isinstance(src, dict):
                continue

            src["pillar"] = p_key
            src["bm25Score"] = None
            src["denseVectorScore"] = None
            src["crossEncoderScore"] = None
            src["precedingTwoParagraphs"] = None
            src["followingTwoParagraphs"] = None

            candidates: List[Any] = []
            seen_chunk_ids: set[int] = set()

            def _add_candidate(ch: Any) -> None:
                obj_id = id(ch)
                if obj_id not in seen_chunk_ids:
                    seen_chunk_ids.add(obj_id)
                    candidates.append(ch)

            claimed_url = sanitize_http_url(src.get("onlineSourceUrl")) or sanitize_http_url(
                src.get("urlOrArchiveRef")
            )
            for field_name in ("onlineSourceUrl", "urlOrArchiveRef"):
                cand_url = sanitize_http_url(src.get(field_name))
                if cand_url:
                    for ch in chunks_by_url.get(normalize_url(cand_url), ()):
                        _add_candidate(ch)

            claimed_title = str(src.get("title") or "").strip()
            if claimed_title:
                norm_claimed = normalize_unicode_text(claimed_title)
                for ch in chunks_by_title.get(norm_claimed, ()):
                    _add_candidate(ch)
                for ch in all_chunks_sorted:
                    if titles_match_strict(claimed_title, getattr(ch, "title", "")):
                        _add_candidate(ch)

            candidates.sort(key=_chunk_rank, reverse=True)

            claimed_excerpt = str(src.get("primaryExcerpt") or "").strip()
            claimed_summary = " ".join(
                part.strip()
                for part in (
                    str(src.get("surroundingContext") or ""),
                    str(src.get("extendedContextWindow") or ""),
                )
                if part and part.strip()
            )

            best_cand, classification = find_best_matching_source(
                claimed_title=claimed_title,
                claimed_url=claimed_url,
                claimed_quote=claimed_excerpt,
                claimed_summary=claimed_summary,
                candidates=candidates,
            )

            if (
                best_cand is not None
                and classification.grounding_tier == TIER_VERIFIED_DIRECT_QUOTE
            ):
                src["bm25Score"] = getattr(best_cand, "bm25_sparse_score", None)
                src["denseVectorScore"] = getattr(best_cand, "dense_vector_score", None)
                src["crossEncoderScore"] = getattr(best_cand, "cross_encoder_score", None)
                src["precedingTwoParagraphs"] = (
                    getattr(best_cand, "preceding_2_paragraphs", None) or None
                )
                src["followingTwoParagraphs"] = (
                    getattr(best_cand, "following_2_paragraphs", None) or None
                )
                src["groundingTier"] = TIER_VERIFIED_DIRECT_QUOTE
                src["contentGranularity"] = GRANULARITY_FULL_TEXT
                src["verificationStatus"] = TIER_VERIFIED_DIRECT_QUOTE
                src["quoteVerified"] = True
                src["verified"] = True
                src["sourceBadge"] = TIER_VERIFIED_DIRECT_QUOTE
                matched_url = classification.verified_url or sanitize_http_url(
                    getattr(best_cand, "url", None)
                )
                src["onlineSourceUrl"] = matched_url
                src["urlOrArchiveRef"] = matched_url
                if not src.get("sourcePlatform"):
                    src["sourcePlatform"] = (
                        getattr(best_cand, "origin", None) or getattr(best_cand, "source", None)
                    )

                if matched_url:
                    nu = normalize_url(matched_url)
                    if nu:
                        verified_url_set.add(nu)
                        if nu not in seen_verified_urls:
                            seen_verified_urls.add(nu)
                            verified_urls.append(matched_url)
                    verified_citations.append(_build_citation_record_from_source(src))

                grounded_sources.append(src)
                pillar_t1 += 1
                total_t1 += 1

            elif (
                best_cand is not None
                and classification.grounding_tier == TIER_GROUNDED_SUMMARY
            ):
                src["bm25Score"] = getattr(best_cand, "bm25_sparse_score", None)
                src["denseVectorScore"] = getattr(best_cand, "dense_vector_score", None)
                src["crossEncoderScore"] = getattr(best_cand, "cross_encoder_score", None)
                src["precedingTwoParagraphs"] = None
                src["followingTwoParagraphs"] = None
                src["groundingTier"] = TIER_GROUNDED_SUMMARY
                src["contentGranularity"] = classification.content_granularity
                src["verificationStatus"] = TIER_GROUNDED_SUMMARY
                src["quoteVerified"] = False
                src["verified"] = True
                src["sourceBadge"] = TIER_GROUNDED_SUMMARY
                matched_url = classification.verified_url or sanitize_http_url(
                    getattr(best_cand, "url", None)
                )
                src["onlineSourceUrl"] = matched_url
                src["urlOrArchiveRef"] = matched_url
                if not src.get("sourcePlatform"):
                    src["sourcePlatform"] = (
                        getattr(best_cand, "origin", None) or getattr(best_cand, "source", None)
                    )

                if matched_url:
                    nu = normalize_url(matched_url)
                    if nu:
                        verified_url_set.add(nu)
                        if nu not in seen_verified_urls:
                            seen_verified_urls.add(nu)
                            verified_urls.append(matched_url)
                    verified_citations.append(_build_citation_record_from_source(src))

                grounded_sources.append(src)
                pillar_t2 += 1
                total_t2 += 1

            else:
                lead = _quarantine_unverified_lead(src, p_key)
                lead_key = normalize_unicode_text(lead.get("title")) or str(lead.get("id") or "")
                if not lead_key or lead_key not in seen_lead_titles:
                    if lead_key:
                        seen_lead_titles.add(lead_key)
                    unverified_leads.append(lead)

        # Also sanitize any pre-populated unverifiedLeads from model output
        for raw_lead in pillar_obj.get("unverifiedLeads") or []:
            if not isinstance(raw_lead, dict):
                continue
            lead = _quarantine_unverified_lead(raw_lead, p_key)
            lead_key = normalize_unicode_text(lead.get("title")) or str(lead.get("id") or "")
            if not lead_key or lead_key not in seen_lead_titles:
                if lead_key:
                    seen_lead_titles.add(lead_key)
                unverified_leads.append(lead)

        pillar_obj["sources"] = grounded_sources
        pillar_obj["unverifiedLeads"] = unverified_leads

        pillar_has_chunks = derived_counts.get(p_key, 0) > 0
        raw_score = pillar_obj.get("confidenceScore")
        parsed_score: Optional[int] = None
        if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
            parsed_score = max(0, min(100, int(round(raw_score))))

        if pillar_t1 == 0 and pillar_t2 == 0:
            if model_status == EVIDENCE_NOT_APPLICABLE and not pillar_has_chunks:
                pillar_obj["evidenceStatus"] = EVIDENCE_NOT_APPLICABLE
                if not _clean_whitespace(pillar_obj.get("stanceSummary")):
                    pillar_obj["stanceSummary"] = (
                        f"The {p_key} lens is not applicable to this question."
                    )
            else:
                pillar_obj["evidenceStatus"] = EVIDENCE_INSUFFICIENT
                lead_note = (
                    f" {len(unverified_leads)} unverified lead(s) were quarantined for manual verification."
                    if unverified_leads
                    else ""
                )
                pillar_obj["stanceSummary"] = (
                    f"Insufficient retrieved evidence: no retrieved sources verified claims for the "
                    f"{p_key} lens on this query.{lead_note}"
                )
            pillar_obj["confidenceScore"] = None
            pillar_obj["keyFindings"] = []
        elif pillar_t1 > 0:
            pillar_obj["evidenceStatus"] = TIER_VERIFIED_DIRECT_QUOTE
            final_score = parsed_score if parsed_score is not None else 70
            pillar_obj["confidenceScore"] = final_score
            tier1_pillar_scores.append(final_score)
        else:
            pillar_obj["evidenceStatus"] = TIER_GROUNDED_SUMMARY
            # Preliminary cap for abstract/snippet-only pillars
            final_score = min(75, parsed_score if parsed_score is not None else 55)
            pillar_obj["confidenceScore"] = final_score
            tier2_pillar_scores.append(final_score)

    # Verdict confidence capping / nulling based on surviving grounded evidence
    verdict = parsed_report.get("verdict")
    if isinstance(verdict, dict):
        raw_v_score = verdict.get("confidenceScore")
        v_score: Optional[int] = None
        if isinstance(raw_v_score, (int, float)) and not isinstance(raw_v_score, bool):
            v_score = max(0, min(100, int(round(raw_v_score))))

        if total_t1 == 0 and total_t2 == 0:
            verdict["confidenceScore"] = None
            verdict["confidenceLabel"] = "Insufficient Evidence"
            if verdict.get("epistemologicalStance") in (
                "Scientifically Proven",
                "Scientifically Supported",
                "Historically Supported",
                "Scholarly Consensus",
                "Scripturally Supported",
            ):
                verdict["epistemologicalStance"] = "Insufficient Evidence"
        elif total_t1 == 0:
            avg_t2 = int(round(sum(tier2_pillar_scores) / max(1, len(tier2_pillar_scores))))
            cap = min(75, max(tier2_pillar_scores) + 5) if tier2_pillar_scores else 65
            capped = min(cap, v_score if v_score is not None else avg_t2)
            verdict["confidenceScore"] = capped
            if verdict.get("confidenceLabel") == "Very High":
                verdict["confidenceLabel"] = "High" if capped >= 65 else "Moderate"
        else:
            all_scores = tier1_pillar_scores + tier2_pillar_scores
            avg_all = int(round(sum(all_scores) / max(1, len(all_scores))))
            cap = min(100, max(all_scores) + 10)
            verdict["confidenceScore"] = min(cap, v_score if v_score is not None else avg_all)

    # Physical manuscript locations: keep ONLY if backed by retrieved metadata, else []
    kept_locations: List[Dict[str, Any]] = []
    for loc in parsed_report.get("physicalManuscriptLocations") or []:
        if not isinstance(loc, dict):
            continue
        if not _is_location_backed_by_retrieval(
            loc, retrieved_url_set, retrieved_corpus_norm, retrieved_titles
        ):
            continue
        inst = _clean_whitespace(loc.get("institutionName"))
        city = _clean_whitespace(loc.get("city"))
        country = _clean_whitespace(loc.get("country"))
        maps_query = f"{inst} {city} {country}".strip()
        loc["googleMapsUrl"] = (
            f"https://www.google.com/maps/search/?api=1&query={quote_plus(maps_query)}"
            if maps_query
            else None
        )
        scan_url = sanitize_http_url(loc.get("digitalScanUrl"))
        if scan_url and (
            normalize_url(scan_url) in verified_url_set
            or normalize_url(scan_url) in retrieved_url_set
        ):
            loc["digitalScanUrl"] = scan_url
        else:
            loc["digitalScanUrl"] = None
        kept_locations.append(loc)
    parsed_report["physicalManuscriptLocations"] = kept_locations

    # Recommended books: keep ONLY works actually present in retrieved results, else []
    kept_books: List[Dict[str, Any]] = []
    seen_books: set[str] = set()
    for book in parsed_report.get("recommendedBooks") or []:
        if not isinstance(book, dict):
            continue
        matched, matched_url = _match_book_to_retrieved_work(
            book, retrieved_works, retrieved_url_to_real
        )
        if not matched:
            continue
        bkey = normalize_unicode_text(book.get("title")) or normalize_url(matched_url or "")
        if bkey and bkey in seen_books:
            continue
        if bkey:
            seen_books.add(bkey)
        book["archiveOrSearchUrl"] = sanitize_http_url(matched_url)
        kept_books.append(book)
    parsed_report["recommendedBooks"] = kept_books

    return verified_urls, verified_citations


# Backward-compatible alias for any callers/tests importing _apply_strict_grounding
_apply_strict_grounding = _apply_grounding


def _build_evaluate_prompt(
    claim_text: str,
    category: str,
    selected_chunks: List[Any],
    pillar_chunk_counts: Dict[str, int],
    rag_telemetry_note: str,
) -> str:
    chunk_blocks: List[str] = []
    for idx, chunk in enumerate(selected_chunks, 1):
        gran = normalize_granularity(
            getattr(chunk, "contentGranularity", None),
            is_full_text=getattr(chunk, "is_full_text", None),
        )
        gran_tag = "[FULL TEXT]" if gran == GRANULARITY_FULL_TEXT else "[ABSTRACT/SNIPPET ONLY]"
        if gran == GRANULARITY_METADATA:
            gran_tag = "[ABSTRACT/SNIPPET ONLY - METADATA]"
        chunk_url = sanitize_http_url(getattr(chunk, "url", None)) or "N/A"
        origin = getattr(chunk, "origin", None) or getattr(chunk, "source", "Unknown")
        pillar = getattr(chunk, "pillar", "General")
        body = (
            getattr(chunk, "inflated_window_text", None)
            or getattr(chunk, "matched_paragraph", None)
            or ""
        ).strip()
        chunk_blocks.append(
            f"[CHUNK {idx}] {gran_tag}\n"
            f"Title: {chunk.title}\n"
            f"Source: {origin} | Pillar: {pillar} | Granularity: {gran} | URL: {chunk_url}\n"
            f"{body}"
        )

    pillar_summary_line = ", ".join(
        f"{k}: {pillar_chunk_counts.get(k, 0)} chunk(s)" for k in _PILLAR_KEYS
    )

    if chunk_blocks:
        joined = "\n\n---\n\n".join(chunk_blocks)
        evidence_section = (
            f"RETRIEVED EVIDENCE PACKET ({len(chunk_blocks)} balanced chunks; {pillar_summary_line}):\n"
            f"{joined}\n\n"
            f"RETRIEVAL NOTE: {rag_telemetry_note}\n"
        )
    else:
        evidence_section = (
            "RETRIEVED EVIDENCE PACKET: NONE (0 chunks passed relevance filtering across all lenses).\n"
            "Because zero sources were retrieved, set all applicable pillars to 'Insufficient Evidence' "
            "(or 'Not Applicable' if a lens does not apply), confidenceScore to null, sources to [], "
            "keyFindings to [], physicalManuscriptLocations to [], and recommendedBooks to [].\n"
        )

    return f"""You are a rigorous, neutral, multi-disciplinary research auditor for Prophecy Engine.
Your task is to answer and cross-verify the user's EXACT question across four lenses:
1. `academic` (peer-reviewed science, scholarship, archaeology, philology, or relevant academic consensus)
2. `historical` (primary historical records, historiography, archival/manuscript evidence, documented chronology)
3. `scriptural` (canonical scriptures, classical religious texts, commentaries — ONLY where relevant to the question)
4. `esoteric` (mythology, folklore, comparative symbolism, or esoteric/hermetic traditions — ONLY where relevant to the question)

USER QUESTION: "{claim_text}"
CATEGORY: "{category}"

{evidence_section}

MANDATORY GROUNDING & HONESTY RULES:
1. ANSWER THE EXACT QUESTION:
   - Address the user's exact question directly in `quickKnowledgeSummary`, `verdict.executiveSummary`, and each relevant lens.
   - Choose the most accurate `entityType` from the allowed schema values (e.g. "General Topic", "Scientific Claim", "Historical Event", "Historical Figure", "Religious Concept", "Text / Manuscript", etc.) or null. NEVER force occult terminology onto general, historical, or scientific queries.

2. STRICT CITATION GROUNDING (CHECK THE TAG ON EACH CHUNK):
   - Cite ONLY relevant `[CHUNK i]` passages provided above in `pillars.*.sources`.
   - For `[FULL TEXT]` chunks: copy the exact `Title`, exact `URL` into `onlineSourceUrl`, and copy an EXACT verbatim substring (at least 4 consecutive words) from that chunk into `primaryExcerpt`. Set `groundingTier` to "Verified Direct Quote" and `contentGranularity` to "full_text".
   - For `[ABSTRACT/SNIPPET ONLY]` chunks: copy the exact `Title` and exact `URL` into `onlineSourceUrl`, and write a faithful summary of what that abstract/snippet actually states in `primaryExcerpt` and `surroundingContext` (NEVER fabricate direct quotes or details not in the snippet). Set `groundingTier` to "Grounded Summary (Abstract/Snippet Only)" and `contentGranularity` to the chunk's granularity.
   - NEVER invent, guess, or fabricate URLs, DOIs, retrieval scores (`bm25Score`, `denseVectorScore`, `crossEncoderScore`), shelfmarks, manuscript locations, or geographic coordinates. Leave retrieval score fields and `precedingTwoParagraphs`/`followingTwoParagraphs` as null.

3. EMPTY OR IRRELEVANT LENSES (BE HONEST, NEVER PAD):
   - If a lens does NOT apply to the user's question (for example, `esoteric` or `scriptural` on a modern molecular-biology or engineering question) and has no relevant chunks, set `evidenceStatus` to "Not Applicable", `confidenceScore` to null, `sources` to [], and `keyFindings` to [].
   - If a lens IS relevant to the question but has NO relevant chunks supplied (or supplied chunks are off-topic), set `evidenceStatus` to "Insufficient Evidence", `confidenceScore` to null, `sources` to [], and `keyFindings` to []. Do NOT invent facts, dates, or citations to fill an empty lens.

4. VERDICT & ENUM CONVENTIONS:
   - `verdict.epistemologicalStance`: one of "Scientifically Supported", "Scientifically Proven", "Historically Supported", "Historically Debunked", "Scholarly Consensus", "Scholarly Debate", "Scripturally Supported", "Allegorical / Symbolic", "Syncretic Origin", "Archaeological Ambiguity", "Unverifiable Metaphysical Claim", "Insufficient Evidence".
   - `verdict.confidenceLabel`: one of "Very High", "High", "Moderate", "Low", "Inconclusive", "Insufficient Evidence", "Metaphysical Boundary".
   - `verdict.falsifiabilityStatus`: one of "Empirically Falsifiable", "Historically Testable", "Unverifiable Metaphysical", "Partially Testable Archeological", "Textual / Interpretive".
   - `sources[].stance`: one of "Supports", "Refutes", "Provides Context", "Debunked".
   - `pillars.*.evidenceStatus`: one of "Verified Direct Quote", "Grounded Summary (Abstract/Snippet Only)", "Insufficient Evidence", "Not Applicable".

5. OPTIONAL SECTIONS (NEVER FABRICATE):
   - `physicalManuscriptLocations`: ONLY include repositories/manuscripts whose details are explicitly backed by the retrieved chunks above; otherwise return [].
   - `recommendedBooks`: ONLY include works that actually appear in the retrieved chunks above (with exact title and URL); otherwise return [].
   - `timeline` and `etymologyAndLinguisticRoots`: include ONLY when relevant and grounded in the retrieved passages; otherwise return [].
   - `verdict.syncretismRootSummary`: leave null unless historical/religious syncretism is genuinely central to the question.
   - `criticalCounterarguments` and `openScholarlyQuestions`: list genuine methodological caveats, scholarly debates, or evidence gaps relevant to the question.
"""


async def _evaluate_claim_core_async(
    claim_text: str,
    category: str,
    run_rag: bool,
    on_stage: Optional[Callable[[str, str], Awaitable[None]]] = None,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
) -> Dict[str, Any]:
    """Core async 4-pillar cross-verify evaluation with v3 SQLite caching, registry retrieval, and tiered grounding."""

    async def _emit_stage(stage: str, message: str) -> None:
        if on_stage is not None:
            await on_stage(stage, message)

    async def _abort_if_disconnected() -> None:
        if is_disconnected is not None and await is_disconnected():
            raise asyncio.CancelledError("Client disconnected")

    cache_key = _evaluate_cache_key(claim_text, category, run_rag)
    cached = await asyncio.to_thread(storage.cache_get, _EVALUATE_CACHE_NAMESPACE, cache_key)
    if isinstance(cached, dict) and isinstance(cached.get("report"), dict):
        await _emit_stage("cache", "Returning cached 4-pillar cross-verify dossier...")
        cached_report = cached["report"]
        cached_report_id = cached_report.get("id")
        if cached_report_id:
            cached_urls, cached_citations = _extract_verified_citations_from_report(cached_report)
            cached_summary = _assemble_report_summary(cached_report)
            if cached_urls or cached_citations or cached_summary:
                await asyncio.to_thread(
                    register_report_citations,
                    cached_report_id,
                    cached_urls,
                    cached_citations,
                    cached_summary,
                )
        return cached

    if not _has_usable_llm_or_mock():
        raise HTTPException(
            status_code=503,
            detail="AI synthesis is not configured on this server.",
        )

    await _abort_if_disconnected()
    await _emit_stage(
        "routing",
        "Preparing neutral four-lens queries (Academic, Historical, Scriptural, Esoteric)...",
    )
    effective_sub_queries = expand_pillar_queries(claim_text)
    effective_expansion = build_default_expansion(claim_text)
    router_response = IntentRouterResponse(
        execution_path="PROPHECY_EVALUATION",
        sub_queries=effective_sub_queries,
        domain_vocabulary_mapping=effective_expansion,
        general_query=claim_text,
    )

    await _abort_if_disconnected()
    rag_verdict: Optional[RagVerdict] = None
    coverage_dicts: List[Dict[str, Any]] = []
    retrieved_docs: List[RagDocument] = []

    if run_rag:
        await _emit_stage(
            "rag",
            "Querying open scholarly and archival sources across all four lenses...",
        )
        try:
            if run_cross_verify_retrieval_async is not _DEFAULT_CROSS_VERIFY_RETRIEVAL:
                rag_verdict, raw_cov = await run_cross_verify_retrieval_async(
                    claim_text,
                    effective_sub_queries,
                    deadline_s=_EVALUATE_RETRIEVAL_DEADLINE_S,
                )
                coverage_dicts = _coerce_coverage_dicts(raw_cov)
            elif run_evaluation_pipeline_async is not _DEFAULT_ASYNC_RAG_PIPELINE:
                rag_verdict = await run_evaluation_pipeline_async(
                    claim_text,
                    effective_sub_queries,
                    deadline_s=_EVALUATE_RETRIEVAL_DEADLINE_S,
                )
            else:
                retrieved_docs, raw_cov = await sources_registry.retrieve(
                    mode="cross_verify",
                    query=claim_text,
                    pillar_queries=effective_sub_queries,
                    deadline_s=_EVALUATE_RETRIEVAL_DEADLINE_S,
                )
                coverage_dicts = _coerce_coverage_dicts(raw_cov)
                rag_verdict = await asyncio.to_thread(
                    rag.execute_ephemeral_rag,
                    claim_text,
                    retrieved_docs,
                    effective_sub_queries,
                    min_per_pillar=3,
                    max_per_pillar=_MAX_CHUNKS_PER_PILLAR,
                    max_total_chunks=_MAX_TOTAL_SYNTHESIS_CHUNKS,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Cross-verify retrieval failed; proceeding honestly with 0 chunks: %s", exc)
            rag_verdict = None

    await _abort_if_disconnected()
    raw_chunks = list(rag_verdict.inflated_chunks) if (rag_verdict and rag_verdict.inflated_chunks) else []
    selected_chunks, pillar_chunk_counts = _select_balanced_chunks(
        raw_chunks,
        max_per_pillar=_MAX_CHUNKS_PER_PILLAR,
        max_total=_MAX_TOTAL_SYNTHESIS_CHUNKS,
    )

    if run_rag:
        await _emit_stage(
            "coverage",
            _format_coverage_stage_message(coverage_dicts, len(selected_chunks)),
        )

    prompt = _build_evaluate_prompt(
        claim_text=claim_text,
        category=category,
        selected_chunks=selected_chunks,
        pillar_chunk_counts=pillar_chunk_counts,
        rag_telemetry_note=(rag_verdict.stance_verdict if rag_verdict else ""),
    )

    await _emit_stage(
        "synthesis",
        f"Synthesizing four-lens audit from {len(selected_chunks)} retrieved passage(s)...",
    )
    try:
        parsed_model = await llm_gateway.generate_json(
            role="reasoning",
            prompt=prompt,
            schema=_EvaluateSynthesisWire,
            max_output_tokens=_EVALUATE_MAX_OUTPUT_TOKENS,
            endpoint="evaluate_synthesis",
            timeout_s=35.0,
        )
        parsed_report = _coerce_synthesis_to_report_dict(parsed_model)
    except LLMGatewayError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.public_message,
        ) from None
    except Exception as exc:
        logger.warning("4-pillar synthesis failed unexpectedly: %s", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="The AI synthesis service could not complete this evaluation. Please try again.",
        ) from None

    await _abort_if_disconnected()
    await _emit_stage(
        "grounding",
        "Auditing direct quotes, abstract summaries, provenance links, and lens scores...",
    )

    if not parsed_report.get("domainExpansion"):
        parsed_report["domainExpansion"] = {
            "academicVector": effective_sub_queries.academic_literature,
            "scripturalVector": effective_sub_queries.scriptural_texts,
            "manuscriptVector": effective_sub_queries.historical_manuscripts,
            "esotericVector": effective_sub_queries.esoteric_origins,
            "academicTerms": effective_expansion.academic_terminology,
            "scripturalRootsAndStrongNumbers": effective_expansion.scriptural_roots_and_concordance,
            "manuscriptArtifactsAndShelfmarks": effective_expansion.manuscript_codices_and_artifacts,
            "esotericMotifIndexCodes": effective_expansion.esoteric_folklore_motifs,
        }

    verified_urls, verified_citations = _apply_grounding(
        parsed_report,
        rag_verdict,
        retrieved_docs=retrieved_docs,
        pillar_chunk_counts=pillar_chunk_counts,
    )

    if (
        rag_verdict is not None
        and rag_verdict.optimization_stats is not None
        and rag_verdict.optimization_stats.total_paragraphs_fetched > 0
    ):
        stats = rag_verdict.optimization_stats
        has_real_window = any(
            c.preceding_2_paragraphs or c.following_2_paragraphs
            for c in (rag_verdict.inflated_chunks or [])
        )
        telemetry = {
            "hybridCandidatesFetched": stats.hybrid_candidates_evaluated,
            "bm25SparseWeight": 0.45,
            "denseVectorWeight": 0.55,
            "crossEncoderModel": stats.reranker_model,
            "noiseDiscardPercentage": stats.noise_discard_percentage,
            "survivingPrecisionChunks": stats.surviving_precision_chunks,
            "contextWindowRadiusParagraphs": 2 if has_real_window else 0,
        }
    else:
        telemetry = {
            "hybridCandidatesFetched": 0,
            "bm25SparseWeight": 0.45,
            "denseVectorWeight": 0.55,
            "crossEncoderModel": None,
            "noiseDiscardPercentage": None,
            "survivingPrecisionChunks": 0,
            "contextWindowRadiusParagraphs": 0,
        }

    report_id = f"eval-{uuid.uuid4().hex}"
    full_report = {
        "id": report_id,
        "query": claim_text,
        "category": category,
        "timestamp": _utc_iso_now(),
        "coverage": coverage_dicts,
        "searchOptimizationTelemetry": telemetry,
        **parsed_report,
    }

    assembled_summary = _assemble_report_summary(full_report)
    if verified_urls or verified_citations or assembled_summary:
        await asyncio.to_thread(
            register_report_citations,
            report_id,
            verified_urls,
            verified_citations,
            assembled_summary,
        )

    result_payload = {
        "report": full_report,
        "coverage": coverage_dicts,
        "router_data": router_response.model_dump(),
        "rag_verdict": rag_verdict.model_dump() if rag_verdict else None,
    }

    # Cache completed evaluations when retrieval was not completely offline/failed
    retrieval_had_response = (not run_rag) or bool(verified_urls) or any(
        c.get("status") in ("ok", "empty") for c in coverage_dicts
    )
    if retrieval_had_response:
        await asyncio.to_thread(
            storage.cache_set,
            _EVALUATE_CACHE_NAMESPACE,
            cache_key,
            result_payload,
            _EVALUATE_CACHE_TTL_SECONDS,
        )

    return result_payload


@router.post("/api/v1/evaluate")
async def evaluate_claim(request: Request, req: EvaluateRequest):
    """Unified 4-Pillar Cross-Verify Evaluation with per-lens open-corpus retrieval and tiered grounding."""
    _ = request
    claim_text = _clean_whitespace(req.claim or req.query)
    category = _clean_whitespace(req.category) or "All Categories"

    if len(claim_text) < 3:
        raise HTTPException(
            status_code=400, detail="Please provide a valid query (minimum 3 characters)."
        )

    return await _evaluate_claim_core_async(claim_text, category, req.run_rag)


@router.post("/api/v1/evaluate/stream")
async def evaluate_claim_stream(request: Request, req: EvaluateRequest):
    """Async Server-Sent Events (SSE) stream with 15s keepalive heartbeats and disconnect cancellation."""
    claim_text = _clean_whitespace(req.claim or req.query)
    category = _clean_whitespace(req.category) or "All Categories"

    if len(claim_text) < 3:
        raise HTTPException(
            status_code=400, detail="Please provide a valid query (minimum 3 characters)."
        )

    # Pre-check cache / LLM availability so missing API key fails cleanly with HTTP 503
    cache_key = _evaluate_cache_key(claim_text, category, req.run_rag)
    cached_check = await asyncio.to_thread(storage.cache_get, _EVALUATE_CACHE_NAMESPACE, cache_key)
    if cached_check is None and not _has_usable_llm_or_mock():
        raise HTTPException(
            status_code=503,
            detail="AI synthesis is not configured on this server.",
        )

    event_queue: asyncio.Queue[Optional[Tuple[str, Any]]] = asyncio.Queue()

    async def _on_stage(stage: str, message: str) -> None:
        await event_queue.put(("stage", {"stage": stage, "message": message}))

    async def _is_disconnected() -> bool:
        return await request.is_disconnected()

    async def _worker() -> None:
        try:
            payload = await _evaluate_claim_core_async(
                claim_text,
                category,
                req.run_rag,
                on_stage=_on_stage,
                is_disconnected=_is_disconnected,
            )
            await event_queue.put(("result", payload))
        except asyncio.CancelledError:
            logger.info("SSE evaluation task cancelled due to client disconnect")
            raise
        except HTTPException as exc:
            await event_queue.put(
                ("error", {"detail": str(exc.detail), "statusCode": exc.status_code})
            )
        except Exception:
            logger.exception("SSE evaluation stream failed")
            await event_queue.put(
                (
                    "error",
                    {
                        "detail": "Evaluation stream failed due to an internal error.",
                        "statusCode": 502,
                    },
                )
            )
        finally:
            await event_queue.put(None)

    worker_task = asyncio.create_task(_worker())

    async def _event_generator() -> AsyncGenerator[str, None]:
        try:
            while True:
                if await request.is_disconnected():
                    worker_task.cancel()
                    break
                try:
                    item = await asyncio.wait_for(
                        event_queue.get(), timeout=_STREAM_HEARTBEAT_SECONDS
                    )
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        worker_task.cancel()
                        break
                    yield ": keepalive\n\n"
                    continue

                if item is None:
                    break
                event_name, payload = item
                yield _format_sse(event_name, payload)
        finally:
            if not worker_task.done():
                worker_task.cancel()
            try:
                await worker_task
            except (asyncio.CancelledError, Exception):
                pass

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
