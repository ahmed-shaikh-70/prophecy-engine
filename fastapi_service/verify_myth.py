import asyncio
import logging
import math
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import storage
from .config import get_genai_client, get_model_chain, log_gemini_usage, with_retry
from .evidence_broker import broker_gather_bounded
from .grounding import normalize_unicode_text, verify_verbatim_quote
from .rate_limit import limiter
from .schemas import MAX_QUERY_LEN, NLIStanceBatchResponse, NLIStanceItem
from .search_adapters import (
    search_all_adapters_async,
    search_crossref,
    search_google_books,
    search_internet_archive,
    search_openalex,
    search_semantic_scholar,
)
from .search_api import live_search, live_search_async

logger = logging.getLogger(__name__)

router = APIRouter()

ENGINE_VERSION = "prophecy-engine-v2.0-nli"

_VERIFY_MYTH_CACHE_TTL_SECONDS = 600
_NLI_MAX_OUTPUT_TOKENS = 2048

_DEFAULT_LIVE_SEARCH = live_search
_DEFAULT_S2 = search_semantic_scholar
_DEFAULT_OA = search_openalex
_DEFAULT_GB = search_google_books
_DEFAULT_CR = search_crossref
_DEFAULT_IA = search_internet_archive
_DEFAULT_ALL_ADAPTERS_ASYNC = search_all_adapters_async
_DEFAULT_LIVE_SEARCH_ASYNC = live_search_async

DOMAINS: Dict[str, Dict[str, Any]] = {
    "occult_history": {
        "expansion": "esoteric occult tradition history folklore legend",
    },
    "scriptural_concept": {
        "expansion": "scripture sacred text canon verse tradition religious literature",
    },
    "ancient_archaeology": {
        "expansion": "archaeology excavation artifact inscription site evidence",
    },
    "scientific_myth": {
        "expansion": "geology oceanography sea level scientific study hypothesis",
    },
}

# Provenance types and their evidential weighting factor applied during aggregation.
PROVENANCE_FACTOR = {
    "primary_source": 1.0,
    "scholarly": 1.0,
    "secondary_source": 0.95,
    "generational_unsourced": 0.95,
    "unknown": 0.9,
}


class VerifyMythRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    myth_prompt: str = Field(min_length=3, max_length=MAX_QUERY_LEN)
    provenance_type: Literal[
        "primary_source",
        "scholarly",
        "secondary_source",
        "generational_unsourced",
        "unknown",
    ] = "unknown"
    matching_preferences: Dict[str, float] = Field(default_factory=dict)

    @field_validator("myth_prompt")
    @classmethod
    def validate_myth_prompt(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if len(cleaned) < 3:
            raise ValueError(
                "myth_prompt must contain at least 3 non-whitespace characters."
            )
        return cleaned

    @field_validator("matching_preferences")
    @classmethod
    def validate_matching_preferences(cls, prefs: Dict[str, float]) -> Dict[str, float]:
        for domain_key, val in prefs.items():
            if (
                not isinstance(val, (int, float))
                or isinstance(val, bool)
                or not math.isfinite(val)
            ):
                raise ValueError(
                    f"Preference weight for '{domain_key}' must be a finite number."
                )
            if val < 0.0 or val > 1.0:
                raise ValueError(
                    f"Preference weight for '{domain_key}' must be between 0.0 and 1.0."
                )
        return prefs


def _sanitize_http_url(url: Optional[str]) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return raw
    return ""


def _verify_verbatim_quote(quote: str, source_blob: str) -> bool:
    """Reject any NLI evidence_quote that is not grounded verbatim in the source text."""
    return verify_verbatim_quote(quote, source_blob)


def _docs_to_items(docs: List[Any]) -> List[dict]:
    items: List[dict] = []
    for d in docs or ():
        body = (
            " ".join(d.paragraphs[:4])[:1600]
            if getattr(d, "paragraphs", None)
            else (getattr(d, "content", "") or "")[:1600]
        )
        meta = getattr(d, "metadata", None) or {}
        items.append(
            {
                "title": str(meta.get("title") or "").strip(),
                "text": body.strip(),
                "url": _sanitize_http_url(str(meta.get("url") or "")),
                "kind": getattr(d, "source", "Scholarly"),
            }
        )
    return items


async def _gather_async(domain: str, myth: str) -> List[dict]:
    """Collect live web + scholarly + open-access evidence for one domain via evidence_broker."""
    norm_myth = normalize_unicode_text(myth) or myth.strip().lower()
    cache_ns = f"verify_myth:{domain}"
    cached = await asyncio.to_thread(storage.cache_get, cache_ns, norm_myth)
    if cached is not None:
        return cached

    cfg = DOMAINS[domain]
    query = f"{myth} {cfg['expansion']}"

    async def _fetch_web_async() -> List[dict]:
        try:
            if live_search_async is not _DEFAULT_LIVE_SEARCH_ASYNC:
                res = await live_search_async(q=query)
            elif live_search is not _DEFAULT_LIVE_SEARCH:
                res = await asyncio.to_thread(live_search, q=query)
            else:
                res = await live_search_async(q=query)
            return [
                {
                    "title": (r.get("title") or "").strip(),
                    "text": (r.get("snippet") or "").strip(),
                    "url": _sanitize_http_url(r.get("url")),
                    "kind": "web",
                }
                for r in (res or {}).get("results", [])[:6]
                if isinstance(r, dict)
            ]
        except HTTPException:
            return []
        except Exception as exc:
            logger.debug("live_search failed for domain %s: %s", domain, exc)
            return []

    async def _fetch_scholarly_async() -> List[dict]:
        adapter_overrides = (
            search_semantic_scholar is not _DEFAULT_S2
            or search_openalex is not _DEFAULT_OA
            or search_google_books is not _DEFAULT_GB
            or search_crossref is not _DEFAULT_CR
            or search_internet_archive is not _DEFAULT_IA
        )
        if not adapter_overrides:
            tasks = [
                ("semantic_scholar", query, "Academic Literature"),
                ("openalex", query, "Academic Literature"),
                ("google_books", query, "Books"),
                ("crossref", query, "Scholarly Articles"),
                ("internet_archive", query, "Historical Archives"),
            ]
            try:
                docs = await search_all_adapters_async(tasks=tasks)
                return _docs_to_items(docs)
            except Exception as exc:
                logger.debug("Async scholarly adapters failed for %s: %s", domain, exc)
                return []

        sync_plan = [
            (search_semantic_scholar, "Academic Literature"),
            (search_openalex, "Academic Literature"),
            (search_google_books, "Books"),
            (search_crossref, "Scholarly Articles"),
            (search_internet_archive, "Historical Archives"),
        ]

        async def _run_sync(fn, pillar_name: str) -> List[dict]:
            try:
                docs = await asyncio.to_thread(fn, query, pillar_name)
                return _docs_to_items(docs)
            except Exception as exc:
                logger.debug(
                    "Adapter %s failed for domain %s: %s",
                    getattr(fn, "__name__", str(fn)),
                    domain,
                    exc,
                )
                return []

        batches = await broker_gather_bounded(
            [_run_sync(fn, pillar) for fn, pillar in sync_plan],
            max_concurrency=5,
            return_exceptions=False,
        )
        merged: List[dict] = []
        for batch in batches:
            merged.extend(batch)
        return merged

    web_items, schol_items = await broker_gather_bounded(
        [_fetch_web_async(), _fetch_scholarly_async()],
        max_concurrency=2,
        return_exceptions=False,
    )
    raw_items = list(web_items or []) + list(schol_items or [])

    seen: set[str] = set()
    deduped: List[dict] = []
    for it in raw_items:
        if not it.get("title") or not it.get("text"):
            continue
        key = (
            it["url"].strip().rstrip("/").lower()
            if it.get("url")
            else normalize_unicode_text(it["title"])
        )
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(it)
        if len(deduped) >= 8:
            break

    if deduped:
        await asyncio.to_thread(
            storage.cache_set,
            cache_ns,
            norm_myth,
            deduped,
            _VERIFY_MYTH_CACHE_TTL_SECONDS,
        )
    return deduped


def _classify_nli_stance(
    domain: str,
    myth: str,
    items: List[dict],
) -> Optional[List[NLIStanceItem]]:
    """
    Run structured Gemini NLI classification over fetched abstracts/snippets.
    Uses Flash model chain only (`prefer_reasoning=False`) with bounded `max_output_tokens`
    and logs usage telemetry.
    """
    client = get_genai_client()
    if client is None or not items:
        return None

    formatted_items = "\n\n".join(
        f"[{idx}] Title: {it['title']}\nText: {it['text'][:1200]}"
        for idx, it in enumerate(items)
    )

    prompt = f"""
You are a strict Natural Language Inference (NLI) epistemic classifier for Prophecy Engine.
Evaluate whether each retrieved source below SUPPORTS, REFUTES, provides NUANCED context for, or is UNRELATED to the claim/myth within the "{domain}" domain.

CLAIM / MYTH: "{myth}"

RULES:
1. Return one entry in `classifications` for EVERY source index `0` through `{len(items) - 1}`.
2. `stance` MUST be one of:
   - "SUPPORTS": the source text provides empirical, historical, or textual evidence confirming the literal claim.
   - "REFUTES": the source text debunks, disproves, or contradicts the literal claim (e.g. shows it is modern fiction, debunked hypothesis, or forged).
   - "NUANCED": the source text examines the topic's metaphorical, syncretic, or folkloric evolution without confirming literal truth.
   - "UNRELATED": the source text is off-topic or does not substantively address the claim.
3. `stance_confidence`: float from 0.0 to 1.0 reflecting how explicitly the snippet supports that classification.
4. `evidence_quote`: copy an EXACT, CHARACTER-FOR-CHARACTER VERBATIM SUBSTRING from that item's Title or Text justifying your classification (minimum 10 characters; empty string "" if UNRELATED). Do NOT paraphrase or alter words.

SOURCES TO CLASSIFY:
{formatted_items}
"""

    for model_name in get_model_chain(prefer_reasoning=False):
        try:
            response = with_retry(
                lambda m=model_name: client.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=NLIStanceBatchResponse,
                        temperature=0.0,
                        max_output_tokens=_NLI_MAX_OUTPUT_TOKENS,
                    ),
                )
            )
            log_gemini_usage("verify_myth_nli", model_name, response)
            if getattr(response, "text", None):
                parsed = NLIStanceBatchResponse.model_validate_json(response.text)
                return parsed.classifications
        except Exception as exc:
            logger.warning("NLI stance classification (%s) failed: %s", model_name, exc)

    return None


def _score_domain_sync(
    domain: str,
    myth: str,
    items: List[dict],
) -> Dict[str, Any]:
    """
    True NLI stance-aware domain scoring (0-100) with verbatim quote enforcement.
    Explicitly returns 'Insufficient Primary Evidence' (score=None) when no verified evidence exists.
    """
    empty_breakdown = {"SUPPORTS": 0, "REFUTES": 0, "NUANCED": 0, "UNRELATED": 0}
    if not items:
        return {
            "score": None,
            "status": "Insufficient Primary Evidence",
            "sources_found": 0,
            "top_sources": [],
            "stance_breakdown": dict(empty_breakdown),
        }

    classifications = _classify_nli_stance(domain, myth, items)
    if classifications is None:
        return {
            "score": None,
            "status": "Insufficient Primary Evidence (NLI Classifier Unavailable)",
            "sources_found": len(items),
            "top_sources": [
                {
                    "title": it["title"],
                    "url": it["url"],
                    "origin": it["kind"],
                    "stance": "UNVERIFIED",
                    "stance_confidence": None,
                    "evidence_quote": "",
                    "quote_verified": False,
                    "relevance": None,
                }
                for it in items[:5]
            ],
            "stance_breakdown": dict(empty_breakdown),
        }

    cls_map: Dict[int, NLIStanceItem] = {}
    for c in classifications:
        if 0 <= c.item_index < len(items) and c.item_index not in cls_map:
            cls_map[c.item_index] = c

    stance_weights = {"SUPPORTS": 100.0, "NUANCED": 50.0, "REFUTES": 0.0}
    breakdown = dict(empty_breakdown)
    weighted_support = 0.0
    total_conf = 0.0
    evaluated_sources: List[Dict[str, Any]] = []

    for idx, it in enumerate(items):
        cls = cls_map.get(idx)
        if cls is None:
            evaluated_sources.append(
                {
                    "title": it["title"],
                    "url": it["url"],
                    "origin": it["kind"],
                    "stance": "UNRELATED",
                    "stance_confidence": 0.0,
                    "evidence_quote": "",
                    "quote_verified": False,
                    "relevance": 0.0,
                }
            )
            breakdown["UNRELATED"] += 1
            continue

        source_blob = f"{it['title']} {it['text']}"
        if cls.stance == "UNRELATED":
            breakdown["UNRELATED"] += 1
            evaluated_sources.append(
                {
                    "title": it["title"],
                    "url": it["url"],
                    "origin": it["kind"],
                    "stance": "UNRELATED",
                    "stance_confidence": round(float(cls.stance_confidence), 3),
                    "evidence_quote": "",
                    "quote_verified": False,
                    "relevance": round(float(cls.stance_confidence), 2),
                }
            )
            continue

        quote_ok = _verify_verbatim_quote(cls.evidence_quote, source_blob)
        if not quote_ok:
            evaluated_sources.append(
                {
                    "title": it["title"],
                    "url": it["url"],
                    "origin": it["kind"],
                    "stance": "UNVERIFIED",
                    "stance_confidence": None,
                    "evidence_quote": "",
                    "quote_verified": False,
                    "relevance": None,
                }
            )
            continue

        conf = max(0.0, min(1.0, float(cls.stance_confidence)))
        breakdown[cls.stance] += 1
        if conf > 0.0:
            weighted_support += stance_weights[cls.stance] * conf
            total_conf += conf

        evaluated_sources.append(
            {
                "title": it["title"],
                "url": it["url"],
                "origin": it["kind"],
                "stance": cls.stance,
                "stance_confidence": round(conf, 3),
                "evidence_quote": cls.evidence_quote.strip(),
                "quote_verified": True,
                "relevance": round(conf, 2),
            }
        )

    evaluated_sources.sort(
        key=lambda s: (bool(s["quote_verified"]), float(s["stance_confidence"] or 0.0)),
        reverse=True,
    )

    if total_conf <= 0.0:
        return {
            "score": None,
            "status": "Insufficient Primary Evidence",
            "sources_found": len(items),
            "top_sources": evaluated_sources[:5],
            "stance_breakdown": breakdown,
        }

    domain_score = max(0, min(100, round(weighted_support / total_conf)))
    return {
        "score": domain_score,
        "status": "Verified",
        "sources_found": len(items),
        "top_sources": evaluated_sources[:5],
        "stance_breakdown": breakdown,
    }


async def _score_domain_async(
    domain: str,
    myth: str,
    items: List[dict],
) -> Dict[str, Any]:
    return await asyncio.to_thread(_score_domain_sync, domain, myth, items)


def _preference_match(
    prefs: Dict[str, float],
    scores: Dict[str, Optional[int]],
    provenance_type: str = "unknown",
) -> Optional[int]:
    """Weighted composite preference match score across verified domains (0-100) scaled by PROVENANCE_FACTOR."""
    valid = {d: s for d, s in scores.items() if s is not None}
    if not valid:
        return None
    prov_factor = PROVENANCE_FACTOR.get(provenance_type, PROVENANCE_FACTOR["unknown"])
    weights = {d: max(0.0, min(1.0, prefs.get(d, 0.75))) for d in valid}
    total_w = sum(weights.values())
    if total_w <= 0.0:
        return round((sum(valid.values()) / len(valid)) * prov_factor)
    weighted_sum = sum(valid[d] * weights[d] for d in valid)
    return round((weighted_sum / total_w) * prov_factor)


@router.post("/api/v1/verify-myth")
@limiter.limit("10/minute")
async def verify_myth(request: Request, req: VerifyMythRequest) -> dict:
    unknown = [k for k in req.matching_preferences if k not in DOMAINS]
    if unknown:
        raise HTTPException(
            status_code=422, detail=f"Unknown matching_preferences domains: {unknown}"
        )

    myth = req.myth_prompt.strip()
    domain_keys = list(DOMAINS.keys())

    gathered = await broker_gather_bounded(
        [_gather_async(d, myth) for d in domain_keys],
        max_concurrency=len(domain_keys),
        return_exceptions=False,
    )
    evidence = dict(zip(domain_keys, gathered))

    scored = await broker_gather_bounded(
        [_score_domain_async(d, myth, evidence[d]) for d in domain_keys],
        max_concurrency=len(domain_keys),
        return_exceptions=False,
    )
    details = dict(zip(domain_keys, scored))

    domain_scores: Dict[str, Optional[int]] = {
        d: details[d]["score"] for d in domain_keys
    }
    prov_factor = PROVENANCE_FACTOR.get(
        req.provenance_type, PROVENANCE_FACTOR["unknown"]
    )
    composite_score = _preference_match(
        req.matching_preferences, domain_scores, req.provenance_type
    )
    overall_status = (
        "Verified" if composite_score is not None else "Insufficient Primary Evidence"
    )

    return {
        "engine": ENGINE_VERSION,
        "endpoint": request.url.path,
        "query": {
            "myth_prompt": myth,
            "provenance_type": req.provenance_type,
            "matching_preferences": req.matching_preferences,
        },
        "evaluation": {
            "status": overall_status,
            "preference_match_score": composite_score,
            "provenance_factor": prov_factor,
            "domain_scores": domain_scores,
        },
        "evidence": {
            d: {
                "status": v["status"],
                "sources_found": v["sources_found"],
                "stance_breakdown": v["stance_breakdown"],
                "top_sources": v["top_sources"],
            }
            for d, v in details.items()
        },
    }
