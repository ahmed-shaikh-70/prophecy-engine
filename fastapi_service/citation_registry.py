from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlsplit

from . import storage
from .grounding import (
    TIER_UNVERIFIED_LEAD,
    normalize_url,
    sanitize_http_url,
)

DEFAULT_CITATION_TTL_SECONDS = 7 * 86400

_DISALLOWED_GROUNDING_HOSTS = frozenset({"vertexaisearch.cloud.google.com"})
_DISALLOWED_GROUNDING_PATH_SUBSTR = "grounding-api-redirect"
_DISALLOWED_TIERS = frozenset(
    {
        TIER_UNVERIFIED_LEAD.lower(),
        "unverified (model memory)",
        "unverified lead",
    }
)


def _normalize_report_id(report_id: Optional[str]) -> str:
    return (report_id or "").strip().lower()


def _is_google_grounded_url(url: Optional[str]) -> bool:
    cleaned = sanitize_http_url(url)
    if not cleaned:
        return False
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower().rstrip(".")
    path = (parsed.path or "").lower()
    if host in _DISALLOWED_GROUNDING_HOSTS or host.endswith(".vertexaisearch.cloud.google.com"):
        return True
    if _DISALLOWED_GROUNDING_PATH_SUBSTR in path:
        return True
    return False


def _is_google_grounded_dict(raw: Dict[str, Any]) -> bool:
    origin = str(raw.get("origin") or "").strip().lower()
    mode = str(raw.get("groundingMode") or raw.get("mode") or "").strip().lower()
    platform = str(raw.get("sourcePlatform") or "").strip().lower()
    if origin == "google_search" or mode == "google_search":
        return True
    if raw.get("isGoogleGrounded") or raw.get("is_google_grounded"):
        return True
    if "google search grounding" in platform:
        return True
    return False


def _is_disallowed_tier(raw: Dict[str, Any]) -> bool:
    for key in ("groundingTier", "verificationStatus"):
        val = raw.get(key)
        if val is not None and str(val).strip().lower() in _DISALLOWED_TIERS:
            return True
    return False


def _coerce_citation_dict(item: Any) -> Optional[Dict[str, Any]]:
    if item is None:
        return None
    raw = (
        item.model_dump()
        if hasattr(item, "model_dump")
        else (dict(item) if isinstance(item, dict) else None)
    )
    if not raw:
        return None
    if _is_google_grounded_dict(raw) or _is_disallowed_tier(raw):
        return None

    raw_url = raw.get("url") or raw.get("onlineSourceUrl") or raw.get("urlOrArchiveRef")
    safe_url = sanitize_http_url(raw_url)
    if safe_url and _is_google_grounded_url(safe_url):
        return None

    return {
        "id": raw.get("id"),
        "title": str(raw.get("title") or "").strip(),
        "authorOrSource": raw.get("authorOrSource") or raw.get("author"),
        "work": raw.get("work"),
        "yearOrEra": raw.get("yearOrEra") or (str(raw["year"]) if raw.get("year") is not None else None),
        "pillar": raw.get("pillar"),
        "tierLabel": raw.get("tierLabel"),
        "stance": raw.get("stance"),
        "groundingTier": raw.get("groundingTier"),
        "contentGranularity": raw.get("contentGranularity"),
        "excerpt": raw.get("excerpt") or raw.get("primaryExcerpt") or raw.get("snippet"),
        "url": safe_url,
        "sourcePlatform": raw.get("sourcePlatform") or raw.get("origin"),
    }


def register_report_citations(
    report_id: str,
    urls: Iterable[str],
    citations: Optional[Iterable[Any]] = None,
    context_summary: Optional[str] = None,
    ttl_seconds: int = DEFAULT_CITATION_TTL_SECONDS,
) -> None:
    """
    Persist Tier 1 and Tier 2 free-adapter HTTP(S) citation URLs, citation objects, and
    authoritative context_summary owned by `report_id` into SQLite `report_citations`.
    Never registers Google-grounded URLs or Unverified Leads.
    """
    norm_id = _normalize_report_id(report_id)
    if not norm_id:
        return

    new_urls: List[str] = []
    seen_norm_urls: Set[str] = set()
    for u in urls or ():
        safe_u = sanitize_http_url(u)
        if safe_u and not _is_google_grounded_url(safe_u):
            nu = normalize_url(safe_u)
            if nu and nu not in seen_norm_urls:
                seen_norm_urls.add(nu)
                new_urls.append(nu)

    new_citations: List[Dict[str, Any]] = []
    for item in citations or ():
        coerced = _coerce_citation_dict(item)
        if coerced is None:
            continue
        new_citations.append(coerced)
        c_url = coerced.get("url")
        if c_url and not _is_google_grounded_url(c_url):
            nu = normalize_url(c_url)
            if nu and nu not in seen_norm_urls:
                seen_norm_urls.add(nu)
                new_urls.append(nu)

    if not new_urls and not new_citations and context_summary is None:
        return

    existing = storage.report_citations_get(norm_id)
    merged_urls_set: Set[str] = set(existing["urls"] if existing else ())
    merged_urls_set.update(new_urls)

    merged_citations: List[Dict[str, Any]] = list(existing["citations"] if existing else ())
    seen_cit_keys: Set[Tuple[str, str]] = {
        (normalize_url(str(c.get("url") or "")), str(c.get("title") or "").strip().lower())
        for c in merged_citations
    }
    for c in new_citations:
        ckey = (normalize_url(str(c.get("url") or "")), str(c.get("title") or "").strip().lower())
        if ckey not in seen_cit_keys:
            seen_cit_keys.add(ckey)
            merged_citations.append(c)

    if context_summary is not None:
        final_summary = context_summary.strip()
    elif existing and existing.get("context_summary"):
        final_summary = existing["context_summary"]
    else:
        final_summary = ""

    storage.report_citations_upsert(
        norm_id,
        sorted(merged_urls_set),
        merged_citations,
        final_summary,
        ttl_seconds=ttl_seconds,
    )


def is_citation_url_owned(report_id: Optional[str], url: str) -> bool:
    """
    Verify that `url` is a free-adapter HTTP(S) URL owned by `report_id`
    in the persistent SQLite citation registry. Unknown report IDs return False.
    """
    norm_id = _normalize_report_id(report_id)
    safe_url = sanitize_http_url(url)
    if not norm_id or not safe_url or _is_google_grounded_url(safe_url):
        return False
    norm_url = normalize_url(safe_url)
    if not norm_url:
        return False

    record = storage.report_citations_get(norm_id)
    if not record:
        return False
    owned_urls = {normalize_url(u) for u in record.get("urls", []) if u}
    return norm_url in owned_urls


def get_report_verified_citations(report_id: Optional[str]) -> List[Dict[str, Any]]:
    """
    Return authoritative Tier 1 / Tier 2 verified citations for `report_id` from SQLite.
    Unknown report IDs return an empty list.
    """
    norm_id = _normalize_report_id(report_id)
    if not norm_id:
        return []

    record = storage.report_citations_get(norm_id)
    if not record:
        return []

    out: List[Dict[str, Any]] = []
    seen_keys: Set[Tuple[str, str]] = set()
    for c in record.get("citations", []):
        if not isinstance(c, dict):
            continue
        if _is_google_grounded_dict(c) or _is_disallowed_tier(c):
            continue
        if c.get("url") and _is_google_grounded_url(c.get("url")):
            continue
        ckey = (normalize_url(str(c.get("url") or "")), str(c.get("title") or "").strip().lower())
        if ckey not in seen_keys:
            seen_keys.add(ckey)
            out.append(dict(c))
    return out


def get_report_context_summary(report_id: Optional[str]) -> Optional[str]:
    """
    Return server-side authoritative context summary for `report_id` from SQLite,
    or None if the report ID is unknown or has no summary.
    """
    norm_id = _normalize_report_id(report_id)
    if not norm_id:
        return None

    record = storage.report_citations_get(norm_id)
    if record and (record.get("context_summary") or "").strip():
        return str(record["context_summary"]).strip()
    return None


def clear_citation_registry() -> None:
    """Clear all registered report citations in SQLite."""
    storage.report_citations_clear()
