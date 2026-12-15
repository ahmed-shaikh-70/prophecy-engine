import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import List
from urllib.parse import parse_qsl, urlsplit, urlunsplit

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from google.genai import types
from pydantic import BaseModel

from .config import get_fast_model, get_genai_client, with_retry
from .http_retry import (
    get_cached_domain_result,
    get_retry_session,
    normalize_query,
    set_cached_domain_result,
)
from .rate_limit import limiter

logger = logging.getLogger(__name__)

router = APIRouter()


class _ExtractedQueries(BaseModel):
    queries: List[str]


def extract_search_queries(text: str, engine: str) -> List[str]:
    """Distill long text into 1-3 concise search queries using Gemini, with deterministic fallback."""
    raw = text.strip()
    if len(raw) <= 80 and len(raw.split()) <= 10:
        return [raw]
    fallback = [re.sub(r"\s+", " ", raw)[:120]]
    client = get_genai_client()
    if client is None:
        return fallback
    try:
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
        response = with_retry(
            lambda: client.models.generate_content(
                model=get_fast_model(),
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=_ExtractedQueries,
                    temperature=0.1,
                ),
            )
        )
        if response.text:
            parsed = _ExtractedQueries.model_validate_json(response.text)
            queries = [q.strip() for q in parsed.queries if q and q.strip()][:3]
            if queries:
                return queries
    except Exception as exc:
        logger.warning("Query extraction failed, using truncated text: %s", exc)
    return fallback


def _serpapi_search(q: str, engine: str = "google", location: str = "") -> dict:
    """Execute a single SerpApi search request with TTL caching."""
    cache_domain = f"serpapi:{engine}:{normalize_query(location)}"
    cached = get_cached_domain_result(cache_domain, q)
    if cached is not None:
        return cached

    raw = os.getenv("SERPAPI_API_KEY", "").strip()
    if not raw:
        raise HTTPException(status_code=500, detail="SERPAPI_API_KEY is not set.")
    if engine not in ("google", "google_scholar"):
        raise HTTPException(status_code=400, detail="engine must be 'google' or 'google_scholar'.")
    if not q.strip():
        raise HTTPException(status_code=400, detail="Query is empty.")

    # SERPAPI_API_KEY may be a bare key, or a full SerpApi URL (optionally containing &api_key=...)
    if raw.startswith("http"):
        parsed = urlsplit(raw)
        base = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        params = dict(parse_qsl(parsed.query, keep_blank_values=False))
    else:
        base = "https://serpapi.com/search.json"
        params = {"hl": "en", "gl": "us", "google_domain": "google.com", "api_key": raw}
    if not params.get("api_key"):
        raise HTTPException(
            status_code=500,
            detail="No SerpApi key found: add &api_key=YOUR_KEY to SERPAPI_API_KEY.",
        )
    params.update({"engine": engine, "q": q})
    if location.strip() and engine == "google":
        params["location"] = location.strip()
    if engine == "google_scholar":
        params.pop("google_domain", None)
        params.pop("gl", None)

    try:
        http = get_retry_session()
        r = http.get(base, params=params, timeout=20)
        r.raise_for_status()
        data = r.json()
    except requests.exceptions.RequestException as exc:
        # Never echo the request URL or raw exception: it contains the API key
        status = getattr(exc.response, "status_code", None)
        logger.warning("SerpApi request failed with status %s", status)
        hint = " (rate limit / quota exceeded on your SerpApi plan)" if status == 429 else ""
        raise HTTPException(
            status_code=502,
            detail=f"SerpApi request failed with status {status}{hint}",
        )

    results = [
        {
            "title": i.get("title", ""),
            "snippet": i.get("snippet", ""),
            "url": i.get("link", ""),
            "source": i.get("displayed_link") or i.get("publication_info", {}).get("summary", ""),
        }
        for i in data.get("organic_results", [])
    ]
    payload = {"engine": engine, "query": q, "results": results}
    if results:
        set_cached_domain_result(cache_domain, q, payload)
    return payload


def live_search(q: str, engine: str = "google", location: str = "") -> dict:
    """Internal helper for verify_myth.py to run single-query SerpApi search."""
    return _serpapi_search(q=q, engine=engine, location=location)


@router.get("/api/v1/search/web")
@limiter.limit("20/minute")
def search_web(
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
        raise HTTPException(status_code=400, detail="engine must be 'google' or 'google_scholar'.")

    queries = extract_search_queries(cleaned, engine)

    def _run_one(sq: str):
        try:
            return ("ok", _serpapi_search(q=sq, engine=engine, location=location))
        except HTTPException as exc:
            return ("err", exc)

    with ThreadPoolExecutor(max_workers=max(1, len(queries))) as executor:
        outcomes = list(executor.map(_run_one, queries))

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
def search_locations(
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
    try:
        r = get_retry_session().get(
            "https://serpapi.com/locations.json",
            params={"q": cleaned_q, "limit": limit},
            timeout=15,
        )
        r.raise_for_status()
        locations = [
            {"name": loc.get("canonical_name", ""), "country": loc.get("country_code", "")}
            for loc in r.json()
        ]
        if locations:
            set_cached_domain_result("serpapi:locations", loc_key, locations)
        return locations
    except requests.exceptions.RequestException as exc:
        status = getattr(exc.response, "status_code", None)
        logger.warning("SerpApi locations lookup failed: %s", exc)
        raise HTTPException(
            status_code=502,
            detail=f"SerpApi locations lookup failed (status {status or 'network error'}).",
        )
