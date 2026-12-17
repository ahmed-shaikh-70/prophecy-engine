import asyncio
import datetime
import json
import logging
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple, Type, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

from .config import (
    get_fast_model,
    get_gemini_api_key,
    get_max_daily_grounded_queries,
    get_model_chain,
    is_google_grounding_enabled,
    log_gemini_usage,
)
from .grounding import normalize_url, sanitize_http_url

logger = logging.getLogger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)

DEFAULT_LITE_TIMEOUT_SECONDS = 20.0
DEFAULT_SYNTH_TIMEOUT_SECONDS = 45.0
DEFAULT_GROUNDING_TIMEOUT_SECONDS = 30.0
DEFAULT_STREAM_TIMEOUT_SECONDS = 45.0

MODEL_COOLDOWN_SECONDS = 30.0
MODEL_COOLDOWN_503_THRESHOLD = 2
GROUNDING_CIRCUIT_COOLDOWN_SECONDS = 900.0

_UNSUPPORTED_GROUNDING_MODELS = frozenset({"gemini-3.1-flash-lite"})
_KEY_REDACT_RE = re.compile(r"(AIza[0-9A-Za-z_\-]{10,}|key=[^&\s]+)", re.IGNORECASE)
_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


class LLMGatewayError(RuntimeError):
    """Sanitized gateway error safe to surface via HTTP responses."""

    def __init__(
        self,
        public_message: str,
        *,
        status_code: int = 502,
        reason: str = "gateway_error",
    ) -> None:
        super().__init__(public_message)
        self.public_message = public_message
        self.status_code = status_code
        self.reason = reason


class LLMUnavailableError(LLMGatewayError):
    """Raised when no configured Gemini model is available or all failover models fail."""

    def __init__(
        self,
        public_message: str = "The AI synthesis service is temporarily unavailable. Please try again shortly.",
        *,
        reason: str = "service_unavailable",
    ) -> None:
        super().__init__(public_message, status_code=503, reason=reason)


class GroundingUnavailableError(LLMGatewayError):
    """Raised when Google Search grounding is disabled, budget-exhausted, or circuit-broken."""

    def __init__(
        self,
        public_message: str = "Google Search grounding is currently unavailable.",
        *,
        reason: str = "grounding_disabled",
    ) -> None:
        super().__init__(public_message, status_code=503, reason=reason)


@dataclass(frozen=True)
class GroundedUrlCitation:
    title: str
    url: str
    domain: Optional[str] = None


@dataclass(frozen=True)
class GroundedTextResult:
    text: str
    citations: List[GroundedUrlCitation] = field(default_factory=list)
    search_suggestions_html: Optional[str] = None
    query_count: int = 0
    web_search_queries: List[str] = field(default_factory=list)
    model: str = ""


# Per-event-loop async client cache: (loop_id, api_key) -> (loop, genai.Client)
_ASYNC_CLIENT_CACHE: Dict[Tuple[int, str], Tuple[asyncio.AbstractEventLoop, genai.Client]] = {}

# Failover cooldown and grounding circuit-breaker state
_STATE_LOCK = threading.Lock()
_MODEL_CONSECUTIVE_503: Dict[str, int] = {}
_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}
_GROUNDING_CIRCUIT_UNTIL: float = 0.0
_GROUNDING_CIRCUIT_REASON: Optional[str] = None
_GROUNDING_DAILY_COUNTS: Dict[str, int] = {}


def reset_gateway_state() -> None:
    """Clear per-model cooldowns, grounding circuit breaker, and daily counters (for tests)."""
    global _GROUNDING_CIRCUIT_UNTIL, _GROUNDING_CIRCUIT_REASON
    with _STATE_LOCK:
        _MODEL_CONSECUTIVE_503.clear()
        _MODEL_COOLDOWN_UNTIL.clear()
        _GROUNDING_CIRCUIT_UNTIL = 0.0
        _GROUNDING_CIRCUIT_REASON = None
        _GROUNDING_DAILY_COUNTS.clear()


def _redact_error(exc: BaseException) -> str:
    return _KEY_REDACT_RE.sub("[REDACTED]", f"{type(exc).__name__}: {exc}")


def _utc_today() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def _default_timeout_for_role(role: str) -> float:
    return DEFAULT_LITE_TIMEOUT_SECONDS if str(role).strip().lower() == "lite" else DEFAULT_SYNTH_TIMEOUT_SECONDS


def _get_async_client() -> genai.Client:
    api_key = get_gemini_api_key()
    if not api_key:
        raise LLMUnavailableError(
            "AI synthesis is not configured on this server.",
            reason="missing_api_key",
        )

    loop = asyncio.get_running_loop()
    loop_id = id(loop)

    # Prune entries belonging to closed event loops
    for key in [k for k, (lp, _) in list(_ASYNC_CLIENT_CACHE.items()) if lp.is_closed()]:
        _ASYNC_CLIENT_CACHE.pop(key, None)

    cache_key = (loop_id, api_key)
    entry = _ASYNC_CLIENT_CACHE.get(cache_key)
    if entry is not None and entry[0] is loop:
        return entry[1]

    client = genai.Client(api_key=api_key)
    _ASYNC_CLIENT_CACHE[cache_key] = (loop, client)
    return client


async def close_llm_clients() -> None:
    """Close cached async and sync Gemini SDK clients cleanly on shutdown."""
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    to_close: List[Tuple[asyncio.AbstractEventLoop, genai.Client]] = []
    for key in list(_ASYNC_CLIENT_CACHE.keys()):
        loop, client = _ASYNC_CLIENT_CACHE[key]
        if loop.is_closed() or current_loop is None or loop is current_loop:
            _ASYNC_CLIENT_CACHE.pop(key, None)
            to_close.append((loop, client))

    for loop, client in to_close:
        if not loop.is_closed():
            try:
                await client.aio.aclose()
            except Exception as exc:
                logger.debug("Error closing async genai client: %s", exc)
        try:
            client.close()
        except Exception as exc:
            logger.debug("Error closing sync side of genai client: %s", exc)


def _extract_status_code(exc: BaseException) -> Optional[int]:
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        if isinstance(code, int):
            return code
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int) and 100 <= val <= 599:
            return val
    msg = str(exc)
    match = re.search(r"\b(400|401|403|404|429|500|502|503|504)\b", msg)
    if match:
        return int(match.group(1))
    return None


def _is_timeout_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return True
    msg = str(exc).upper()
    return "DEADLINE_EXCEEDED" in msg or "TIMED OUT" in msg or "TIMEOUT" in msg


def _is_503_or_unavailable(exc: BaseException, status_code: Optional[int]) -> bool:
    if status_code in (502, 503, 504):
        return True
    msg = str(exc).upper()
    return "UNAVAILABLE" in msg or "OVERLOADED" in msg


def _is_quota_429(exc: BaseException, status_code: Optional[int]) -> bool:
    if status_code == 429:
        return True
    msg = str(exc).upper()
    return "RESOURCE_EXHAUSTED" in msg or "QUOTA" in msg


def _is_thinking_rejection(exc: BaseException, status_code: Optional[int]) -> bool:
    if status_code != 400:
        return False
    msg = str(exc).lower()
    return "thinking" in msg


def _is_grounding_billing_or_policy_error(exc: BaseException, status_code: Optional[int]) -> bool:
    if status_code in (400, 403, 429):
        return True
    msg = str(exc).upper()
    return any(
        token in msg
        for token in (
            "PERMISSION_DENIED",
            "RESOURCE_EXHAUSTED",
            "QUOTA",
            "BILLING",
            "GROUNDING",
            "GOOGLE_SEARCH",
            "INVALID_ARGUMENT",
        )
    )


def _record_model_success(model: str) -> None:
    with _STATE_LOCK:
        _MODEL_CONSECUTIVE_503.pop(model, None)
        _MODEL_COOLDOWN_UNTIL.pop(model, None)


def _record_model_503(model: str, *, weight: int = 1) -> bool:
    """Increment consecutive 503/timeout failure count; returns True if the model entered cooldown."""
    now = time.monotonic()
    with _STATE_LOCK:
        count = _MODEL_CONSECUTIVE_503.get(model, 0) + max(1, int(weight))
        _MODEL_CONSECUTIVE_503[model] = count
        if count >= MODEL_COOLDOWN_503_THRESHOLD:
            _MODEL_COOLDOWN_UNTIL[model] = now + MODEL_COOLDOWN_SECONDS
            logger.warning(
                "llm_gateway model=%s entered %.0fs cooldown after %d consecutive 503/timeout errors",
                model,
                MODEL_COOLDOWN_SECONDS,
                count,
            )
            return True
        return False


def _select_models_respecting_cooldown(chain: List[str]) -> List[str]:
    """
    Skip models currently in cooldown when healthy failover models exist.
    If every model in the chain is in cooldown, try them sorted by soonest expiry.
    """
    now = time.monotonic()
    healthy: List[str] = []
    cooled: List[Tuple[float, str]] = []
    with _STATE_LOCK:
        for model in chain:
            until = _MODEL_COOLDOWN_UNTIL.get(model, 0.0)
            if until > now:
                cooled.append((until, model))
            else:
                if until:
                    _MODEL_COOLDOWN_UNTIL.pop(model, None)
                healthy.append(model)
    if healthy:
        return healthy
    cooled.sort(key=lambda item: item[0])
    return [m for _, m in cooled]


def _build_thinking_config() -> Optional[types.ThinkingConfig]:
    """Construct ThinkingConfig(thinking_level=LOW) — never MINIMAL for gemini-3.8-flash."""
    try:
        return types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    except Exception as exc:
        logger.debug("Skipping ThinkingConfig because SDK rejected it: %s", exc)
        return None


def _build_generate_config(
    *,
    max_output_tokens: int,
    timeout_s: float,
    system_instruction: Optional[str] = None,
    response_schema: Optional[Type[BaseModel]] = None,
    tools: Optional[List[types.Tool]] = None,
    include_thinking: bool = True,
) -> types.GenerateContentConfig:
    """
    Build GenerateContentConfig compliant with Gemini 3+ requirements:
    - No temperature / top_p / top_k
    - thinking_level=LOW (omitted cleanly if rejected)
    - Explicit HttpOptions timeout in milliseconds
    """
    timeout_ms = max(1000, int(round(float(timeout_s) * 1000.0)))
    kwargs: Dict[str, Any] = {
        "max_output_tokens": max(1, int(max_output_tokens)),
        "http_options": types.HttpOptions(timeout=timeout_ms),
    }
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    if response_schema is not None:
        kwargs["response_mime_type"] = "application/json"
        kwargs["response_schema"] = response_schema
    if tools:
        kwargs["tools"] = tools
    if include_thinking:
        tc = _build_thinking_config()
        if tc is not None:
            kwargs["thinking_config"] = tc
    return types.GenerateContentConfig(**kwargs)


def _jitter_delay() -> float:
    return random.uniform(0.35, 1.0)


def _extract_response_text(response: Any) -> str:
    text = getattr(response, "text", None)
    if isinstance(text, str):
        return text
    return ""


def _parse_json_response(response: Any, schema: Type[TModel]) -> TModel:
    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        if isinstance(parsed, schema):
            return parsed
        if isinstance(parsed, BaseModel):
            return schema.model_validate(parsed.model_dump())
        if isinstance(parsed, dict):
            return schema.model_validate(parsed)

    raw_text = _extract_response_text(response).strip()
    if not raw_text:
        raise ValueError("Empty JSON response from Gemini model.")
    fenced = _JSON_FENCE_RE.match(raw_text)
    if fenced:
        raw_text = fenced.group(1).strip()
    try:
        return schema.model_validate_json(raw_text)
    except Exception:
        data = json.loads(raw_text)
        return schema.model_validate(data)


async def _call_generate_with_failover(
    *,
    role: str,
    prompt: Any,
    max_output_tokens: int,
    endpoint: str,
    timeout_s: float,
    system_instruction: Optional[str] = None,
    response_schema: Optional[Type[BaseModel]] = None,
    model_chain_override: Optional[List[str]] = None,
    tools: Optional[List[types.Tool]] = None,
    parse_schema: Optional[Type[TModel]] = None,
) -> Tuple[Any, str, Any]:
    """
    Core async call loop with <=1 jittered retry on 503/timeout, 30s cooldown on consecutive 503s,
    no retries on 404/400/429-quota, and automatic failover across the role's model chain.
    Returns (parsed_or_text, model_name, raw_response).
    """
    client = _get_async_client()
    chain = list(model_chain_override) if model_chain_override else get_model_chain(role)
    ordered_models = _select_models_respecting_cooldown(chain)
    if not ordered_models:
        raise LLMUnavailableError(reason="empty_model_chain")

    last_status = 503
    last_reason = "all_models_failed"

    for idx, model in enumerate(ordered_models):
        has_fallback = idx < len(ordered_models) - 1
        include_thinking = True
        retried_transient = False
        retried_no_thinking = False

        while True:
            config = _build_generate_config(
                max_output_tokens=max_output_tokens,
                timeout_s=timeout_s,
                system_instruction=system_instruction,
                response_schema=response_schema,
                tools=tools,
                include_thinking=include_thinking,
            )
            attempt_started = time.monotonic()
            try:
                response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=config,
                    ),
                    timeout=float(timeout_s) + 2.0,
                )
                log_gemini_usage(endpoint, model, response)
                if parse_schema is not None:
                    result: Any = _parse_json_response(response, parse_schema)
                else:
                    result = _extract_response_text(response)
                _record_model_success(model)
                return (result, model, response)

            except Exception as exc:
                elapsed = time.monotonic() - attempt_started
                status_code = _extract_status_code(exc)
                logger.warning(
                    "llm_gateway call failed endpoint=%s role=%s model=%s status=%s elapsed=%.1fs err=%s",
                    endpoint,
                    role,
                    model,
                    status_code,
                    elapsed,
                    _redact_error(exc),
                )

                # If SDK/API rejected thinking_config on this model, retry once without thinking_config.
                if include_thinking and not retried_no_thinking and _is_thinking_rejection(exc, status_code):
                    include_thinking = False
                    retried_no_thinking = True
                    continue

                # Never retry 404 or 429-quota on the same model; immediately fail over.
                if status_code == 404:
                    last_status = 503
                    last_reason = "model_not_found"
                    break

                if _is_quota_429(exc, status_code):
                    last_status = 503
                    last_reason = "quota_exhausted"
                    break

                if status_code in (400, 401, 403):
                    last_status = 502 if status_code == 400 else 503
                    last_reason = f"http_{status_code}"
                    break

                # Transient 503 / timeout: <= 1 jittered retry on fast 503/timeout, then fail over.
                # If a timeout/504 already burned >= 10s and a fallback model exists, fail over immediately
                # instead of burning a second full timeout on the same stalled model.
                is_503 = _is_503_or_unavailable(exc, status_code)
                is_to = _is_timeout_error(exc) or status_code == 504
                if is_503 or is_to:
                    slow_timeout = is_to and elapsed >= 10.0
                    entered_cooldown = _record_model_503(
                        model,
                        weight=MODEL_COOLDOWN_503_THRESHOLD if slow_timeout else 1,
                    )
                    last_status = 503
                    last_reason = "timeout" if is_to else "model_unavailable"
                    if not retried_transient and not entered_cooldown and not (slow_timeout and has_fallback):
                        retried_transient = True
                        await asyncio.sleep(_jitter_delay())
                        continue
                    break

                # Parse / schema validation / unknown error: do not loop, fail over to next model.
                last_status = 502
                last_reason = "invalid_model_output"
                break

    if last_status == 503:
        raise LLMUnavailableError(reason=last_reason)
    raise LLMGatewayError(
        "The AI synthesis service could not produce a valid response.",
        status_code=last_status,
        reason=last_reason,
    )


async def generate_json(
    role: str,
    prompt: Any,
    schema: Type[TModel],
    max_output_tokens: int = 8192,
    endpoint: str = "unknown",
    *,
    system_instruction: Optional[str] = None,
    timeout_s: Optional[float] = None,
) -> TModel:
    """
    Generate structured JSON validated against `schema` using the role's failover chain.
    Never blocks the event loop; logs token usage including thoughts tokens.
    """
    effective_timeout = timeout_s if timeout_s is not None else _default_timeout_for_role(role)
    parsed, _, _ = await _call_generate_with_failover(
        role=role,
        prompt=prompt,
        max_output_tokens=max_output_tokens,
        endpoint=endpoint,
        timeout_s=effective_timeout,
        system_instruction=system_instruction,
        response_schema=schema,
        parse_schema=schema,
    )
    return parsed


async def generate_text(
    role: str,
    prompt: Any,
    max_output_tokens: int = 4096,
    endpoint: str = "unknown",
    *,
    system_instruction: Optional[str] = None,
    timeout_s: Optional[float] = None,
) -> str:
    """Generate plain text using the role's failover chain without blocking the event loop."""
    effective_timeout = timeout_s if timeout_s is not None else _default_timeout_for_role(role)
    text, _, _ = await _call_generate_with_failover(
        role=role,
        prompt=prompt,
        max_output_tokens=max_output_tokens,
        endpoint=endpoint,
        timeout_s=effective_timeout,
        system_instruction=system_instruction,
    )
    return str(text or "")


async def stream_text(
    role: str,
    prompt: Any,
    max_output_tokens: int = 4096,
    endpoint: str = "chat",
    *,
    system_instruction: Optional[str] = None,
    timeout_s: Optional[float] = None,
) -> AsyncIterator[str]:
    """
    Stream text chunks for chat using `client.aio.models.generate_content_stream` with failover.
    If an error occurs before any chunk is emitted, retries once on 503/timeout then fails over.
    """
    client = _get_async_client()
    effective_timeout = (
        timeout_s
        if timeout_s is not None
        else (DEFAULT_LITE_TIMEOUT_SECONDS if str(role).strip().lower() == "lite" else DEFAULT_STREAM_TIMEOUT_SECONDS)
    )
    ordered_models = _select_models_respecting_cooldown(get_model_chain(role))
    if not ordered_models:
        raise LLMUnavailableError(reason="empty_model_chain")

    last_reason = "all_models_failed"

    for idx, model in enumerate(ordered_models):
        has_fallback = idx < len(ordered_models) - 1
        include_thinking = True
        retried_transient = False
        retried_no_thinking = False

        while True:
            config = _build_generate_config(
                max_output_tokens=max_output_tokens,
                timeout_s=effective_timeout,
                system_instruction=system_instruction,
                include_thinking=include_thinking,
            )
            emitted_any = False
            last_chunk_with_usage: Any = None
            attempt_started = time.monotonic()
            try:
                stream = await asyncio.wait_for(
                    client.aio.models.generate_content_stream(
                        model=model,
                        contents=prompt,
                        config=config,
                    ),
                    timeout=float(effective_timeout) + 2.0,
                )
                async for chunk in stream:
                    if getattr(chunk, "usage_metadata", None) is not None:
                        last_chunk_with_usage = chunk
                    piece = getattr(chunk, "text", None)
                    if piece:
                        emitted_any = True
                        yield piece

                if last_chunk_with_usage is not None:
                    log_gemini_usage(endpoint, model, last_chunk_with_usage)
                _record_model_success(model)
                return

            except Exception as exc:
                elapsed = time.monotonic() - attempt_started
                status_code = _extract_status_code(exc)
                logger.warning(
                    "llm_gateway stream failed endpoint=%s role=%s model=%s emitted=%s status=%s elapsed=%.1fs err=%s",
                    endpoint,
                    role,
                    model,
                    emitted_any,
                    status_code,
                    elapsed,
                    _redact_error(exc),
                )
                if emitted_any:
                    # Stream already started delivering tokens; do not duplicate/restart mid-answer.
                    if last_chunk_with_usage is not None:
                        log_gemini_usage(endpoint, model, last_chunk_with_usage)
                    raise LLMUnavailableError(
                        "The response stream was interrupted. Please try again.",
                        reason="stream_interrupted",
                    ) from None

                if include_thinking and not retried_no_thinking and _is_thinking_rejection(exc, status_code):
                    include_thinking = False
                    retried_no_thinking = True
                    continue

                if status_code == 404:
                    last_reason = "model_not_found"
                    break

                if _is_quota_429(exc, status_code):
                    last_reason = "quota_exhausted"
                    break

                if status_code in (400, 401, 403):
                    last_reason = f"http_{status_code}"
                    break

                is_503 = _is_503_or_unavailable(exc, status_code)
                is_to = _is_timeout_error(exc) or status_code == 504
                if is_503 or is_to:
                    slow_timeout = is_to and elapsed >= 10.0
                    entered_cooldown = _record_model_503(
                        model,
                        weight=MODEL_COOLDOWN_503_THRESHOLD if slow_timeout else 1,
                    )
                    last_reason = "timeout" if is_to else "model_unavailable"
                    if not retried_transient and not entered_cooldown and not (slow_timeout and has_fallback):
                        retried_transient = True
                        await asyncio.sleep(_jitter_delay())
                        continue
                    break

                last_reason = "stream_error"
                break

    raise LLMUnavailableError(reason=last_reason)


def get_grounding_status() -> Dict[str, Any]:
    """Return non-secret Google Search grounding flag, circuit-breaker, and daily budget state."""
    enabled = is_google_grounding_enabled()
    cap = get_max_daily_grounded_queries()
    today = _utc_today()
    now = time.monotonic()

    with _STATE_LOCK:
        used = _GROUNDING_DAILY_COUNTS.get(today, 0)
        circuit_open = _GROUNDING_CIRCUIT_UNTIL > now
        circuit_reason = _GROUNDING_CIRCUIT_REASON if circuit_open else None

    remaining = max(0, cap - used)
    if not enabled:
        reason: Optional[str] = "disabled"
        available = False
    elif not get_gemini_api_key():
        reason = "missing_api_key"
        available = False
    elif circuit_open:
        reason = circuit_reason or "circuit_open"
        available = False
    elif remaining <= 0:
        reason = "daily_budget_exceeded"
        available = False
    else:
        reason = None
        available = True

    return {
        "enabled": enabled,
        "available": available,
        "circuit_open": circuit_open,
        "daily_used": used,
        "daily_cap": cap,
        "remaining_daily_queries": remaining,
        "reason": reason,
    }


def _trip_grounding_circuit(reason: str) -> None:
    global _GROUNDING_CIRCUIT_UNTIL, _GROUNDING_CIRCUIT_REASON
    with _STATE_LOCK:
        _GROUNDING_CIRCUIT_UNTIL = time.monotonic() + GROUNDING_CIRCUIT_COOLDOWN_SECONDS
        _GROUNDING_CIRCUIT_REASON = reason
    logger.warning(
        "Google Search grounding circuit breaker tripped for %.0fs (reason=%s)",
        GROUNDING_CIRCUIT_COOLDOWN_SECONDS,
        reason,
    )


def _extract_grounding_payload(response: Any) -> Tuple[List[GroundedUrlCitation], Optional[str], List[str]]:
    citations: List[GroundedUrlCitation] = []
    seen_urls: set[str] = set()
    suggestions_html: Optional[str] = None
    web_queries: List[str] = []

    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return (citations, suggestions_html, web_queries)

    gm = getattr(candidates[0], "grounding_metadata", None)
    if gm is None:
        return (citations, suggestions_html, web_queries)

    raw_queries = getattr(gm, "web_search_queries", None) or []
    web_queries = [str(q).strip() for q in raw_queries if str(q).strip()]

    entry_point = getattr(gm, "search_entry_point", None)
    if entry_point is not None:
        rendered = getattr(entry_point, "rendered_content", None)
        if isinstance(rendered, str) and rendered.strip():
            # Pass through unmodified per Google Search grounding ToS
            suggestions_html = rendered

    chunks = getattr(gm, "grounding_chunks", None) or []
    for chunk in chunks:
        web = getattr(chunk, "web", None)
        if web is None:
            continue
        raw_uri = getattr(web, "uri", None)
        safe_url = sanitize_http_url(raw_uri)
        if not safe_url:
            continue
        norm = normalize_url(safe_url)
        if norm in seen_urls:
            continue
        seen_urls.add(norm)
        title = str(getattr(web, "title", None) or getattr(web, "domain", None) or safe_url).strip()
        domain = getattr(web, "domain", None)
        citations.append(
            GroundedUrlCitation(
                title=title,
                url=safe_url,
                domain=str(domain).strip() if domain else None,
            )
        )

    return (citations, suggestions_html, web_queries)


async def grounded_text(
    prompt: Any,
    max_output_tokens: int = 4096,
    endpoint: str = "search_grounding",
    *,
    system_instruction: Optional[str] = None,
    timeout_s: Optional[float] = None,
    role: str = "fast",
) -> GroundedTextResult:
    """
    Plane B ephemeral Google Search grounding using classic generate_content + GoogleSearch tool.
    - Plain text ONLY (no JSON response schema)
    - Refuses when ENABLE_GOOGLE_SEARCH_GROUNDING is off, budget is exhausted, or circuit is open
    - Trips a cooldown circuit breaker on 400 / 403 / quota / free-tier rejections
    - Callers MUST NOT cache, scrape, or register returned URLs in citation_registry.
    """
    status = get_grounding_status()
    if not status["available"]:
        reason = str(status["reason"] or "grounding_disabled")
        raise GroundingUnavailableError(
            "Google Search grounding is currently disabled or unavailable.",
            reason=reason,
        )

    client = _get_async_client()
    effective_timeout = timeout_s if timeout_s is not None else DEFAULT_GROUNDING_TIMEOUT_SECONDS
    raw_chain = get_model_chain(role)
    # Exclude models that do not support Google Search grounding (e.g. gemini-3.1-flash-lite)
    grounding_models = [m for m in raw_chain if m.lower() not in _UNSUPPORTED_GROUNDING_MODELS]
    if not grounding_models:
        grounding_models = [get_fast_model()]
    ordered_models = _select_models_respecting_cooldown(grounding_models)

    tools = [types.Tool(google_search=types.GoogleSearch())]
    last_reason = "grounding_failed"

    for idx, model in enumerate(ordered_models):
        has_fallback = idx < len(ordered_models) - 1
        include_thinking = True
        retried_transient = False
        retried_no_thinking = False

        while True:
            config = _build_generate_config(
                max_output_tokens=max_output_tokens,
                timeout_s=effective_timeout,
                system_instruction=system_instruction,
                tools=tools,
                include_thinking=include_thinking,
            )
            attempt_started = time.monotonic()
            try:
                response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=config,
                    ),
                    timeout=float(effective_timeout) + 2.0,
                )
                log_gemini_usage(endpoint, model, response)
                text = _extract_response_text(response)
                citations, suggestions_html, web_queries = _extract_grounding_payload(response)
                query_count = len(web_queries) if web_queries else (1 if citations else 0)
                if query_count > 0:
                    today = _utc_today()
                    with _STATE_LOCK:
                        _GROUNDING_DAILY_COUNTS[today] = _GROUNDING_DAILY_COUNTS.get(today, 0) + query_count
                _record_model_success(model)
                return GroundedTextResult(
                    text=text,
                    citations=citations,
                    search_suggestions_html=suggestions_html,
                    query_count=query_count,
                    web_search_queries=web_queries,
                    model=model,
                )

            except Exception as exc:
                elapsed = time.monotonic() - attempt_started
                status_code = _extract_status_code(exc)
                logger.warning(
                    "llm_gateway grounded_text failed endpoint=%s model=%s status=%s elapsed=%.1fs err=%s",
                    endpoint,
                    model,
                    status_code,
                    elapsed,
                    _redact_error(exc),
                )

                if include_thinking and not retried_no_thinking and _is_thinking_rejection(exc, status_code):
                    include_thinking = False
                    retried_no_thinking = True
                    continue

                if _is_grounding_billing_or_policy_error(exc, status_code):
                    trip_reason = (
                        "quota_or_free_tier"
                        if status_code in (403, 429) or _is_quota_429(exc, status_code)
                        else "grounding_rejected_400"
                    )
                    _trip_grounding_circuit(trip_reason)
                    raise GroundingUnavailableError(
                        "Google Search grounding is not available on this API tier.",
                        reason=trip_reason,
                    ) from None

                if status_code == 404:
                    last_reason = "model_not_found"
                    break

                is_503 = _is_503_or_unavailable(exc, status_code)
                is_to = _is_timeout_error(exc) or status_code == 504
                if is_503 or is_to:
                    slow_timeout = is_to and elapsed >= 10.0
                    entered_cooldown = _record_model_503(
                        model,
                        weight=MODEL_COOLDOWN_503_THRESHOLD if slow_timeout else 1,
                    )
                    last_reason = "timeout" if is_to else "model_unavailable"
                    if not retried_transient and not entered_cooldown and not (slow_timeout and has_fallback):
                        retried_transient = True
                        await asyncio.sleep(_jitter_delay())
                        continue
                    break

                last_reason = "grounding_error"
                break

    raise GroundingUnavailableError(
        "Google Search grounding is temporarily unavailable.",
        reason=last_reason,
    )
