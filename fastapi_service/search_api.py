import asyncio
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlsplit, urlunsplit

import httpx
import requests
from fastapi import APIRouter, HTTPException, Query, Request
from google.genai import types
from pydantic import BaseModel

from .config import (
    get_genai_client,
    get_model_chain,
    log_gemini_usage,
    settings,
    with_retry,
)
from .evidence_broker import broker_fetch_json, broker_gather_bounded
from .http_retry import (
    SSRFBlockedError,
    get_cached_domain_result,
    normalize_query,
    safe_get,
    set_cached_domain_result,
)
from .rate_limit import limiter

logger = logging.getLogger(__name__)

router = APIRouter()

_SERPAPI_MAX_BYTES = 524288
_EXTRACT_MAX_OUTPUT_TOKENS = 256


class _ExtractedQueries(BaseModel):
    queries: List[str]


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


def _get_serpapi_raw_key() -> str:
    env_val = os.getenv("SERPAPI_API_KEY")
    if env_val is not None:
        return env_val.strip()
    return (getattr(settings, "serpapi_api_key", "") or "").strip()


def _build_serpapi_request(
    q: str, engine: str, location: str
) -> Tuple[str, Dict[str, Any]]:
    raw = _get_serpapi_raw_key()
    if not raw:
        raise HTTPException(status_code=500, detail="SERPAPI_API_KEY is not set.")
    if engine not in ("google", "google_scholar"):
        raise HTTPException(
            status_code=400, detail="engine must be 'google' or 'google_scholar'."
        )
    cleaned_q = (q or "").strip()
    if not cleaned_q:
        raise HTTPException(status_code=400, detail="Query is empty.")

    low_raw = raw.lower()
    if low_raw.startswith(("http://", "https://")):
        try:
            parsed = urlsplit(raw)
        except ValueError as exc:
            raise HTTPException(
                status_code=500, detail="SERPAPI_API_KEY URL is malformed."
            ) from exc
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise HTTPException(
                status_code=500, detail="SERPAPI_API_KEY URL is invalid."
            )
        base = urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path or "/search.json", "", "")
        )
        params: Dict[str, Any] = dict(
            parse_qsl(parsed.query, keep_blank_values=False)
        )
    elif "://" in raw:
        raise HTTPException(
            status_code=500, detail="SERPAPI_API_KEY URL scheme is invalid."
        )
    else:
        base = "https://serpapi.com/search.json"
        params = {
            "hl": "en",
            "gl": "us",
            "google_domain": "google.com",
            "api_key": raw,
        }

    if not params.get("api_key"):
        raise HTTPException(
            status_code=500,
            detail="No SerpApi key found: add &api_key=YOUR_KEY to SERPAPI_API_KEY.",
        )

    params.update({"engine": engine, "q": cleaned_q})
    if location.strip() and engine == "google":
        params["location"] = location.strip()
    if engine == "google_scholar":
        params.pop("google_domain", None)
        params.pop("gl", None)
    return base, params


def _parse_serpapi_payload(data: Any, engine: str, q: str) -> dict:
    if not isinstance(data, dict):
        data = {}
    results: List[Dict[str, str]] = []
    for item in data.get("organic_results") or []:
        if not isinstance(item, dict):
            continue
        pub_info = item.get("publication_info")
        pub_summary = (
            pub_info.get("summary", "") if isinstance(pub_info, dict) else ""
        )
        results.append(
            {
                "title": str(item.get("title") or "").strip(),
                "snippet": str(item.get("snippet") or "").strip(),
                "url": _sanitize_http_url(item.get("link")),
                "source": str(item.get("displayed_link") or pub_summary or "").strip(),
            }
        )
    return {"engine": engine, "query": q, "results": results}


def extract_search_queries(text: str, engine: str) -> List[str]:
    """Distill long text into 1-3 concise search queries using Gemini, with deterministic fallback."""
    raw = (text or "").strip()
    if not raw:
        return []
    if len(raw) <= 80 and len(raw.split()) <= 10:
        return [raw]
    fallback = [re.sub(r"\s+", " ", raw)[:120]]
    client = get_genai_client()
    if client is None:
        return fallback

    style_hint = (
        "Use academic/scholarly terminology suited to Google Scholar."
        if engine == "google_scholar"
        else "Make them suited to standard Google Search."
    )
    prompt = (
        f"Extract 1 to 3 highly targeted, concise web search queries (max ~10 words each) "
        f"from the user's text below. {style_hint} "
        f'Cover different key aspects of the text; no duplicates; no quotes or operators unless essential.\n\nUser text:\n"""{raw[:6000]}"""'
    )
    for model_name in get_model_chain(prefer_reasoning=False):
        try:
            response = with_retry(
                lambda m=model_name: client.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=_ExtractedQueries,
                        temperature=0.1,
                        max_output_tokens=_EXTRACT_MAX_OUTPUT_TOKENS,
                    ),
                )
            )
            log_gemini_usage("search_extract_queries", model_name, response)
            if getattr(response, "text", None):
                parsed = _ExtractedQueries.model_validate_json(response.text)
                queries = [q.strip() for q in parsed.queries if q and q.strip()][:3]
                if queries:
                    return queries
        except Exception as exc:
            logger.warning(
                "Query extraction (%s) failed, using truncated text: %s",
                model_name,
                type(exc).__name__,
            )
    return fallback


def _serpapi_search(q: str, engine: str = "google", location: str = "") -> dict:
    """Execute a single SerpApi search request with SQLite TTL caching and SSRF protection."""
    cache_domain = f"serpapi:{engine}:{normalize_query(location)}"
    cached = get_cached_domain_result(cache_domain, q)
    if cached is not None:
        return cached

    base, params = _build_serpapi_request(q=q, engine=engine, location=location)

    try:
        r = safe_get(
            base,
            params=params,
            timeout=20,
            max_bytes=_SERPAPI_MAX_BYTES,
        )
        r.raise_for_status()
        data = r.json()
    except SSRFBlockedError:
        logger.warning("SerpApi blocked unsafe URL target")
        raise HTTPException(
            status_code=400, detail="Blocked unsafe external search endpoint."
        )
    except requests.exceptions.RequestException as exc:
        # Never echo the request URL or raw exception: it may contain the API key
        status = getattr(getattr(exc, "response", None), "status_code", None)
        logger.warning("SerpApi request failed with status %s", status)
        hint = (
            " (rate limit / quota exceeded on your SerpApi plan)"
            if status == 429
            else ""
        )
        raise HTTPException(
            status_code=502,
            detail=f"SerpApi request failed with status {status}{hint}",
        )
    except ValueError:
        logger.warning("SerpApi returned invalid or oversized JSON payload")
        raise HTTPException(
            status_code=502, detail="SerpApi returned an invalid response payload."
        )

    payload = _parse_serpapi_payload(data, engine=engine, q=q)
    if payload["results"]:
        set_cached_domain_result(cache_domain, q, payload)
    return payload


async def live_search_async(
    q: str, engine: str = "google", location: str = ""
) -> dict:
    """Async SerpApi search routed through the shared evidence broker with SQLite TTL cache."""
    cache_domain = f"serpapi:{engine}:{normalize_query(location)}"
    cached = get_cached_domain_result(cache_domain, q)
    if cached is not None:
        return cached

    base, params = _build_serpapi_request(q=q, engine=engine, location=location)

    try:
        data = await broker_fetch_json(
            base,
            params=params,
            timeout=20.0,
            max_bytes=_SERPAPI_MAX_BYTES,
        )
    except SSRFBlockedError:
        logger.warning("Async SerpApi blocked unsafe URL target")
        raise HTTPException(
            status_code=400, detail="Blocked unsafe external search endpoint."
        )
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code if exc.response is not None else None
        logger.warning("Async SerpApi request failed with status %s", status)
        hint = (
            " (rate limit / quota exceeded on your SerpApi plan)"
            if status == 429
            else ""
        )
        raise HTTPException(
            status_code=502,
            detail=f"SerpApi request failed with status {status}{hint}",
        )
    except httpx.HTTPError:
        logger.warning("Async SerpApi transport error")
        raise HTTPException(
            status_code=502, detail="SerpApi request failed with status None"
        )
    except (ValueError, json.JSONDecodeError):
        logger.warning("Async SerpApi returned invalid or oversized JSON payload")
        raise HTTPException(
            status_code=502, detail="SerpApi returned an invalid response payload."
        )

    payload = _parse_serpapi_payload(data, engine=engine, q=q)
    if payload["results"]:
        set_cached_domain_result(cache_domain, q, payload)
    return payload


def live_search(q: str, engine: str = "google", location: str = "") -> dict:
    """Internal helper for synchronous callers to run single-query SerpApi search."""
    return _serpapi_search(q=q, engine=engine, location=location)


@router.get("/api/v1/search/web")
@limiter.limit("20/minute")
async def search_web(
    request: Request,
    q: str = Query(default="", max_length=2000),
    engine: str = "google",
    location: str = Query(default="", max_length=200),
):
    """Live web search via SerpApi with LLM query distillation for long inputs."""
    cleaned = q.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Query is empty.")
    if engine not in ("google", "google_scholar"):
        raise HTTPException(
            status_code=400, detail="engine must be 'google' or 'google_scholar'."
        )

    queries = await asyncio.to_thread(extract_search_queries, cleaned, engine)

    async def _run_one(sq: str) -> Tuple[str, Any]:
        try:
            res = await asyncio.to_thread(
                _serpapi_search, q=sq, engine=engine, location=location
            )
            return ("ok", res)
        except HTTPException as exc:
            return ("err", exc)

    outcomes = await broker_gather_bounded(
        [_run_one(sq) for sq in queries], max_concurrency=3
    )

    ok_bodies = [payload for kind, payload in outcomes if kind == "ok"]
    if not ok_bodies:
        first_err = next((payload for kind, payload in outcomes if kind == "err"), None)
        if isinstance(first_err, HTTPException):
            raise first_err
        raise HTTPException(status_code=502, detail="SerpApi search failed.")

    seen_urls: set[str] = set()
    merged_results = []
    for body in ok_bodies:
        for item in body.get("results", []):
            url = item.get("url")
            if url and url not in seen_urls:
                seen_urls.add(url)
                merged_results.append(item)

    return {
        "engine": engine,
        "query": cleaned,
        "queries": queries,
        "results": merged_results,
    }


@router.get("/api/v1/locations")
@limiter.limit("30/minute")
async def search_locations(
    request: Request,
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=8, ge=1, le=25),
):
    """Look up SerpApi-supported locations (for the `location` search parameter)."""
    cleaned_q = q.strip()
    if not cleaned_q:
        return []
    loc_key = f"{normalize_query(cleaned_q)}:{limit}"
    cached = get_cached_domain_result("serpapi:locations", loc_key)
    if cached is not None:
        return cached

    def _fetch_locations() -> List[Dict[str, str]]:
        r = safe_get(
            "https://serpapi.com/locations.json",
            params={"q": cleaned_q, "limit": limit},
            timeout=15,
            max_bytes=_SERPAPI_MAX_BYTES,
        )
        r.raise_for_status()
        raw_locs = r.json()
        if not isinstance(raw_locs, list):
            return []
        return [
            {
                "name": str(loc.get("canonical_name", "")),
                "country": str(loc.get("country_code", "")),
            }
            for loc in raw_locs
            if isinstance(loc, dict)
        ]

    try:
        locations = await asyncio.to_thread(_fetch_locations)
        if locations:
            set_cached_domain_result("serpapi:locations", loc_key, locations)
        return locations
    except SSRFBlockedError:
        logger.warning("SerpApi locations lookup blocked unsafe URL")
        raise HTTPException(
            status_code=400, detail="Blocked unsafe external locations endpoint."
        )
    except requests.exceptions.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        logger.warning("SerpApi locations lookup failed with status %s", status)
        raise HTTPException(
            status_code=502,
            detail=f"SerpApi locations lookup failed (status {status or 'network error'}).",
        )
    except ValueError:
        logger.warning("SerpApi locations lookup returned invalid JSON payload")
        raise HTTPException(
            status_code=502,
            detail="SerpApi locations lookup returned an invalid response payload.",
        )
