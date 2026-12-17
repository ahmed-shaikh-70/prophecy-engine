import asyncio
import json
import logging
import re
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from google.genai import types

from . import llm_gateway
from .citation_registry import (
    get_report_context_summary,
    get_report_verified_citations,
    is_citation_url_owned,
)
from .grounding import (
    TIER_UNVERIFIED_LEAD,
    normalize_url,
    sanitize_http_url,
    tokenize_unicode,
)
from .llm_gateway import LLMGatewayError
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

_CHAT_MAX_OUTPUT_TOKENS = 4096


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


def _is_acceptable_chat_citation(cit: VerifiedChatCitation) -> bool:
    """Accept Tier 1, Tier 2, and registered free-adapter citations; exclude Unverified Leads."""
    if cit.groundingTier == TIER_UNVERIFIED_LEAD:
        return False
    return True


def _resolve_authoritative_citations(
    report_id: Optional[str],
    client_citations: List[VerifiedChatCitation],
) -> List[VerifiedChatCitation]:
    """
    Resolve strictly owned Tier 1 / Tier 2 citations for `report_id`:
    - Load server-side registered citations from `citation_registry.get_report_verified_citations`.
    - For client-supplied citations, verify `is_citation_url_owned(report_id, url)`.
      If a client citation fails ownership (or `report_id` is unregistered), drop the entire citation.
    - Prefer server-side metadata for any URL already present server-side so client tampering
      cannot inject prompt instructions via titles or excerpts.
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
        if not _is_acceptable_chat_citation(cit):
            continue
        safe_url = sanitize_http_url(cit.url)
        if not safe_url or not is_citation_url_owned(report_id, safe_url):
            continue
        nu = normalize_url(safe_url)
        if not nu or nu in seen_urls:
            continue
        seen_urls.add(nu)
        resolved.append(cit.model_copy(update={"url": safe_url}))
        if len(resolved) >= MAX_VERIFIED_CITATIONS:
            return resolved

    for cit in client_citations[:MAX_VERIFIED_CITATIONS]:
        if not _is_acceptable_chat_citation(cit):
            continue
        safe_url = sanitize_http_url(cit.url)
        if not safe_url or not is_citation_url_owned(report_id, safe_url):
            continue
        nu = normalize_url(safe_url)
        if not nu or nu in seen_urls:
            continue
        seen_urls.add(nu)
        resolved.append(cit.model_copy(update={"url": safe_url}))
        if len(resolved) >= MAX_VERIFIED_CITATIONS:
            break

    return resolved


def _format_citation_block(citations: List[VerifiedChatCitation]) -> str:
    lines: List[str] = []
    for idx, c in enumerate(citations, 1):
        title = _sanitize_inline_text(c.title or "Untitled Source", 300)
        parts = [f"[{idx}] {title}"]
        if c.authorOrSource:
            parts.append(f"Author: {_sanitize_inline_text(c.authorOrSource, 200)}")
        if c.work:
            parts.append(f"Work: {_sanitize_inline_text(c.work, 200)}")
        if c.yearOrEra:
            parts.append(f"Year/Era: {_sanitize_inline_text(c.yearOrEra, 100)}")
        if c.groundingTier:
            parts.append(f"Grounding: {_sanitize_inline_text(c.groundingTier, 80)}")
        if c.contentGranularity:
            parts.append(f"Granularity: {_sanitize_inline_text(c.contentGranularity, 40)}")
        if c.excerpt:
            parts.append(f"Excerpt: {_sanitize_inline_text(c.excerpt, 280)}")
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
        safe_url = sanitize_http_url(cit.url)
        if not safe_url or not is_citation_url_owned(report_id, safe_url):
            continue
        cit_tokens = set(
            tokenize_unicode(
                f"{cit.title or ''} {cit.authorOrSource or ''} {cit.work or ''} {cit.excerpt or ''}"
            )
        )
        overlap = len(answer_tokens & cit_tokens) if answer_tokens else 0
        scored.append((overlap, -idx, cit.model_copy(update={"url": safe_url})))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored[:limit]]


@router.post("/api/v1/chat")
async def followup_chat_endpoint(request: Request, req: FollowUpChatRequest):
    """
    AI SDK UI Message Stream v1 SSE Follow-Up Chat endpoint.
    - Enforces server-side prompt-injection protection via citation_registry (accepts Tier 1 & Tier 2).
    - Handles unknown/missing report IDs gracefully without requiring curated dossiers.
    - Streams clean markdown prose via `llm_gateway.stream_text(role="fast")` with full model failover.
    """
    topic = (
        _sanitize_inline_text(
            req.activeTopic or req.topicOrClaim or req.topic_or_claim,
            MAX_QUERY_LEN,
        )
        or "General Inquiry"
    )
    category = (
        _sanitize_inline_text(req.category, MAX_CATEGORY_LEN) or "All Categories"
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
    # Never trust unvalidated raw client contextSummary when reportId is unregistered server-side.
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
            f"Authoritative background context from the active investigation: {authoritative_context}"
            if authoritative_context
            else ""
        ),
        "Answer the user's follow-up question directly, naturally, and conversationally in clean markdown prose based on the ongoing conversation history.",
        'Do NOT wrap your answer in JSON. Do NOT use rigid templates, pre-defined synthesis breakdowns, "4-Domain & Provenance Synthesis" headers, or "Linguistic Root Recovery" templates.',
    ]
    if citations:
        instruction_parts.extend(
            [
                "GROUNDED CITATIONS FROM THE ACTIVE INVESTIGATION:",
                _format_citation_block(citations),
                "Ground your answer in the citations above where relevant. Distinguish clearly between verbatim full-text quotes and abstract/snippet summaries. NEVER invent URLs or fabricate quotes.",
            ]
        )
    else:
        instruction_parts.append(
            "No verified source citations are attached to this chat session; answer clearly and honestly, and NEVER invent URLs or claim you read retrieved sources."
        )

    system_instruction = "\n".join(filter(None, instruction_parts))

    # Open stream via llm_gateway (fast role + full failover chain) and pre-flight first chunk
    # so missing API keys or unavailable models return consistent sanitized HTTP 503/502 errors.
    stream_iter = llm_gateway.stream_text(
        role="fast",
        prompt=contents,
        max_output_tokens=_CHAT_MAX_OUTPUT_TOKENS,
        endpoint="chat",
        system_instruction=system_instruction,
        timeout_s=20.0,
    )
    first_chunk: Optional[str] = None
    try:
        first_chunk = await stream_iter.__anext__()
    except StopAsyncIteration:
        first_chunk = None
    except LLMGatewayError as exc:
        if hasattr(stream_iter, "aclose"):
            await stream_iter.aclose()
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.public_message,
        ) from None
    except Exception as exc:
        if hasattr(stream_iter, "aclose"):
            await stream_iter.aclose()
        logger.warning("Follow-up chat stream initialization failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="The AI synthesis service is temporarily unavailable. Please try again shortly.",
        ) from None

    async def _sse_generator() -> AsyncGenerator[str, None]:
        message_id = f"msg-{uuid.uuid4().hex}"
        text_part_id = f"text-{uuid.uuid4().hex}"
        yield _format_ui_sse({"type": "start", "messageId": message_id})
        yield _format_ui_sse({"type": "text-start", "id": text_part_id})

        collected_chunks: List[str] = []
        had_error = False

        try:
            if first_chunk:
                collected_chunks.append(first_chunk)
                yield _format_ui_sse(
                    {"type": "text-delta", "id": text_part_id, "delta": first_chunk}
                )

            async for delta in stream_iter:
                if await request.is_disconnected():
                    break
                if delta:
                    collected_chunks.append(delta)
                    yield _format_ui_sse(
                        {"type": "text-delta", "id": text_part_id, "delta": delta}
                    )
        except asyncio.CancelledError:
            raise
        except LLMGatewayError as exc:
            had_error = True
            logger.warning("Follow-up chat stream interrupted: %s", exc.reason)
            yield _format_ui_sse({"type": "text-end", "id": text_part_id})
            yield _format_ui_sse(
                {
                    "type": "error",
                    "errorText": exc.public_message,
                }
            )
            yield _format_ui_sse({"type": "finish", "finishReason": "error"})
            yield "data: [DONE]\n\n"
            return
        except Exception as exc:
            had_error = True
            logger.warning("Follow-up chat stream failed: %s", type(exc).__name__)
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
        finally:
            if hasattr(stream_iter, "aclose"):
                try:
                    await stream_iter.aclose()
                except Exception:
                    pass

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
