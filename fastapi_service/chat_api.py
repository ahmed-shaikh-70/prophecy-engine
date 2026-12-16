import asyncio
import json
import logging
import re
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from google.genai import types

from .citation_registry import (
    get_report_context_summary,
    get_report_verified_citations,
    is_citation_url_owned,
)
from .config import get_genai_client, get_model_chain, log_gemini_usage, with_retry
from .grounding import tokenize_unicode
from .rate_limit import limiter
from .schemas import (
    MAX_CATEGORY_LEN,
    MAX_CHAT_QUESTION_LEN,
    MAX_CHAT_TURN_LEN,
    MAX_CONTEXT_SUMMARY_LEN,
    MAX_QUERY_LEN,
    MAX_VERIFIED_CITATIONS,
    FollowUpChatRequest,
    FollowUpChatTurn,
    VerifiedChatCitation,
)

logger = logging.getLogger(__name__)

router = APIRouter()

_CHAT_MAX_OUTPUT_TOKENS = 2048
_STREAM_DONE_SENTINEL = object()


def _is_safe_http_url(url: Optional[str]) -> bool:
    raw = (url or "").strip()
    if not raw:
        return False
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


def _normalize_url(url: Optional[str]) -> str:
    return (url or "").strip().rstrip("/").lower()


def _sanitize_inline_text(value: Optional[str], max_len: int) -> str:
    cleaned = re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", str(value or ""))
    return re.sub(r"\s+", " ", cleaned).strip()[:max_len]


def _format_ui_sse(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _extract_turn_text(turn: FollowUpChatTurn) -> str:
    if turn.parts:
        part_texts = [
            str(p.text)
            for p in turn.parts
            if (p.type or "text") == "text" and isinstance(p.text, str) and p.text
        ]
        combined = "".join(part_texts).strip()
        if combined:
            return combined[:MAX_CHAT_TURN_LEN]
    raw = turn.content if turn.content else (turn.text or "")
    return str(raw).strip()[:MAX_CHAT_TURN_LEN]


def _normalize_turns(
    turns: List[dict],
    fallback_question: str = "",
) -> List[dict]:
    """
    Normalize a Gemini conversation turn list:
    1. Drop leading 'model' turns until the first turn is 'user'.
    2. Merge consecutive same-role turns by joining text with '\\n\\n'.
    3. Guarantee a non-empty alternating sequence starting with 'user'.
    """
    normalized: List[dict] = []
    for turn in turns:
        role = "model" if turn.get("role") == "model" else "user"
        text = str(turn.get("text") or "").strip()[:MAX_CHAT_TURN_LEN]
        if not text:
            continue
        if not normalized:
            if role == "model":
                continue
            normalized.append({"role": role, "text": text})
        elif normalized[-1]["role"] == role:
            merged = f"{normalized[-1]['text']}\n\n{text}"
            normalized[-1]["text"] = merged[:MAX_CHAT_TURN_LEN]
        else:
            normalized.append({"role": role, "text": text})

    if not normalized and fallback_question.strip():
        normalized.append(
            {"role": "user", "text": fallback_question.strip()[:MAX_CHAT_TURN_LEN]}
        )
    return normalized


def _resolve_authoritative_citations(
    report_id: Optional[str],
    client_citations: List[VerifiedChatCitation],
) -> List[VerifiedChatCitation]:
    """
    Resolve strictly owned verified citations for `report_id`:
    - Load server-side verified citations from `citation_registry.get_report_verified_citations`.
    - For client-supplied citations, verify `is_citation_url_owned(report_id, url)`.
      If a client citation fails ownership (or report_id is unregistered), DROP THE ENTIRE CITATION!
    - Prefer server-side metadata for any URL already present server-side so client tampering cannot alter excerpts/titles.
    """
    if not report_id:
        return []

    resolved: List[VerifiedChatCitation] = []
    seen_urls: set[str] = set()

    for raw_cit in get_report_verified_citations(report_id):
        try:
            cit = VerifiedChatCitation.model_validate(raw_cit)
        except Exception:
            continue
        url = (cit.url or "").strip()
        if not _is_safe_http_url(url) or not is_citation_url_owned(report_id, url):
            continue
        nu = _normalize_url(url)
        if nu in seen_urls:
            continue
        seen_urls.add(nu)
        resolved.append(cit.model_copy(update={"url": url}))
        if len(resolved) >= MAX_VERIFIED_CITATIONS:
            return resolved

    for cit in client_citations[:MAX_VERIFIED_CITATIONS]:
        cit_url = (cit.url or "").strip()
        if (
            not cit_url
            or not _is_safe_http_url(cit_url)
            or not is_citation_url_owned(report_id, cit_url)
        ):
            continue
        nu = _normalize_url(cit_url)
        if nu in seen_urls:
            continue
        seen_urls.add(nu)
        resolved.append(cit.model_copy(update={"url": cit_url}))
        if len(resolved) >= MAX_VERIFIED_CITATIONS:
            break

    return resolved


def _format_citation_block(citations: List[VerifiedChatCitation]) -> str:
    lines: List[str] = []
    for idx, c in enumerate(citations):
        title = _sanitize_inline_text(c.title or "Untitled Source", 300)
        parts = [f"[{idx}] {title}"]
        if c.authorOrSource:
            parts.append(f"Author: {_sanitize_inline_text(c.authorOrSource, 200)}")
        if c.work:
            parts.append(f"Work: {_sanitize_inline_text(c.work, 200)}")
        if c.yearOrEra:
            parts.append(f"Era: {_sanitize_inline_text(c.yearOrEra, 100)}")
        if c.excerpt:
            parts.append(f"Excerpt: {_sanitize_inline_text(c.excerpt, 260)}")
        if c.url:
            parts.append(f"URL: {c.url.strip()}")
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def _select_relevant_source_citations(
    answer_text: str,
    citations: List[VerifiedChatCitation],
    report_id: Optional[str],
    limit: int = 3,
) -> List[VerifiedChatCitation]:
    if not report_id or not citations:
        return []
    answer_tokens = set(tokenize_unicode(answer_text))
    scored: List[Tuple[int, int, VerifiedChatCitation]] = []
    for idx, cit in enumerate(citations):
        url = (cit.url or "").strip()
        if not _is_safe_http_url(url) or not is_citation_url_owned(report_id, url):
            continue
        cit_tokens = set(
            tokenize_unicode(
                f"{cit.title or ''} {cit.authorOrSource or ''} {cit.work or ''} {cit.excerpt or ''}"
            )
        )
        overlap = len(answer_tokens & cit_tokens) if answer_tokens else 0
        scored.append((overlap, -idx, cit))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored[:limit]]


def _build_stream_iterator(
    client: Any,
    model_name: str,
    contents: List[types.Content],
    config: types.GenerateContentConfig,
):
    if hasattr(client.models, "generate_content_stream"):
        return (
            True,
            with_retry(
                lambda: client.models.generate_content_stream(
                    model=model_name,
                    contents=contents,
                    config=config,
                ),
                attempts=2,
                base_delay=0.5,
            ),
        )
    resp = with_retry(
        lambda: client.models.generate_content(
            model=model_name,
            contents=contents,
            config=config,
        ),
        attempts=2,
        base_delay=0.5,
    )
    return False, resp


@router.post("/api/v1/chat")
@limiter.limit("20/minute")
async def followup_chat_endpoint(request: Request, req: FollowUpChatRequest):
    """
    AI SDK UI Message Stream v1 SSE Follow-Up Chat endpoint.
    - Enforces server-side prompt-injection protection via citation_registry.
    - Streams plain markdown prose tokens (text-start/text-delta/text-end) + owned source-url frames.
    - Uses get_model_chain(prefer_reasoning=False) (Flash only, no Pro fallback) with token usage logging.
    """
    client = get_genai_client()
    if client is None:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY is not set.")

    topic = (
        _sanitize_inline_text(
            req.activeTopic or req.topicOrClaim or req.topic_or_claim,
            MAX_QUERY_LEN,
        )
        or "General Historical Inquiry"
    )
    category = (
        _sanitize_inline_text(req.category, MAX_CATEGORY_LEN) or "Occult History"
    )
    raw_turns = req.messages or req.turns or req.history
    user_question = (req.question or "").strip()[:MAX_CHAT_QUESTION_LEN]

    turns: List[dict] = []
    for t in raw_turns or ():
        raw_role = str(t.role or "user").strip().lower()
        if raw_role == "system":
            continue
        role = "model" if raw_role in ("assistant", "model") else "user"
        text = _extract_turn_text(t)
        if text:
            turns.append({"role": role, "text": text})

    if not user_question and turns:
        for t in reversed(turns):
            if t["role"] == "user":
                user_question = t["text"]
                break

    if not user_question:
        raise HTTPException(
            status_code=400, detail="Please enter a valid follow-up question."
        )

    if not turns or turns[-1]["role"] != "user" or turns[-1]["text"] != user_question:
        turns.append({"role": "user", "text": user_question})

    turns = _normalize_turns(turns[-10:], fallback_question=user_question)
    contents = [
        types.Content(role=t["role"], parts=[types.Part.from_text(text=t["text"])])
        for t in turns
    ]

    report_id = (req.reportId or req.report_id or "").strip() or None
    server_summary = (
        await asyncio.to_thread(get_report_context_summary, report_id)
        if report_id
        else None
    )
    # Never trust unvalidated raw client contextSummary when reportId is unregistered server-side
    authoritative_context = (
        _sanitize_inline_text(server_summary, MAX_CONTEXT_SUMMARY_LEN)
        if server_summary
        else ""
    )

    client_citations = list(req.verifiedCitations or req.verified_citations or [])
    citations = await asyncio.to_thread(
        _resolve_authoritative_citations, report_id, client_citations
    )

    instruction_parts = [
        f'You are a knowledgeable, conversational research assistant helping the user explore "{topic}" ({category}).',
        (
            f"Authoritative background context from the verified investigation: {authoritative_context}"
            if authoritative_context
            else ""
        ),
        "Answer the user's follow-up question directly, naturally, and conversationally in clean markdown prose based on the ongoing conversation history.",
        'Do NOT wrap your answer in JSON. Do NOT use rigid templates, pre-defined synthesis breakdowns, "4-Domain & Provenance Synthesis" headers, or "Linguistic Root Recovery" templates.',
    ]
    if citations:
        instruction_parts.extend(
            [
                "VERIFIED CITATIONS FROM THE ACTIVE INVESTIGATION:",
                _format_citation_block(citations),
                "Ground your answer in the verified citations above where relevant. NEVER invent URLs or cite unverified external sources.",
            ]
        )

    system_instruction = "\n".join(filter(None, instruction_parts))
    model_name = get_model_chain(prefer_reasoning=False)[0]
    gen_config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=0.5,
        max_output_tokens=_CHAT_MAX_OUTPUT_TOKENS,
    )

    async def _sse_generator() -> AsyncGenerator[str, None]:
        message_id = f"msg-{uuid.uuid4().hex}"
        text_part_id = f"text-{uuid.uuid4().hex}"
        yield _format_ui_sse({"type": "start", "messageId": message_id})
        yield _format_ui_sse({"type": "text-start", "id": text_part_id})

        collected_chunks: List[str] = []
        last_chunk_obj: Any = None
        had_error = False

        try:
            is_stream, stream_or_resp = await asyncio.to_thread(
                _build_stream_iterator, client, model_name, contents, gen_config
            )
            if is_stream:
                iterator = iter(stream_or_resp)
                while True:
                    if await request.is_disconnected():
                        break
                    chunk = await asyncio.to_thread(next, iterator, _STREAM_DONE_SENTINEL)
                    if chunk is _STREAM_DONE_SENTINEL:
                        break
                    last_chunk_obj = chunk
                    try:
                        delta = getattr(chunk, "text", None) or ""
                    except Exception:
                        delta = ""
                    if delta:
                        collected_chunks.append(delta)
                        yield _format_ui_sse(
                            {"type": "text-delta", "id": text_part_id, "delta": delta}
                        )
            else:
                last_chunk_obj = stream_or_resp
                full_text = (getattr(stream_or_resp, "text", None) or "").strip()
                if full_text:
                    collected_chunks.append(full_text)
                    yield _format_ui_sse(
                        {"type": "text-delta", "id": text_part_id, "delta": full_text}
                    )

            log_gemini_usage("chat", model_name, last_chunk_obj)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            had_error = True
            logger.warning("Follow-up chat stream (%s) failed: %s", model_name, exc)
            yield _format_ui_sse({"type": "text-end", "id": text_part_id})
            yield _format_ui_sse(
                {
                    "type": "error",
                    "errorText": "Failed to generate follow-up response. Please try again.",
                }
            )
            yield _format_ui_sse({"type": "finish", "finishReason": "error"})
            yield "data: [DONE]\n\n"
            return

        yield _format_ui_sse({"type": "text-end", "id": text_part_id})

        if not had_error:
            full_answer = "".join(collected_chunks)
            if full_answer.strip() and citations and report_id:
                selected = await asyncio.to_thread(
                    _select_relevant_source_citations,
                    full_answer,
                    citations,
                    report_id,
                    3,
                )
                for idx, cit in enumerate(selected):
                    if cit.url:
                        yield _format_ui_sse(
                            {
                                "type": "source-url",
                                "sourceId": cit.id or f"src-{idx}",
                                "url": cit.url,
                                "title": cit.title or cit.sourcePlatform or "Verified Source",
                            }
                        )

            yield _format_ui_sse({"type": "finish", "finishReason": "stop"})
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "x-vercel-ai-ui-message-stream": "v1",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
