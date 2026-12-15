import logging
from typing import List, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from google.genai import types

from .citation_registry import is_citation_url_owned
from .config import get_genai_client, get_model_chain, with_retry
from .rate_limit import limiter
from .schemas import (
    ChatSourceLink,
    FollowUpChatLLMOutput,
    FollowUpChatRequest,
    FollowUpChatResponse,
    VerifiedChatCitation,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _is_safe_http_url(url: Optional[str]) -> bool:
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urlsplit(raw)
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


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
        text = str(turn.get("text") or "").strip()
        if not text:
            continue
        if not normalized:
            if role == "model":
                continue
            normalized.append({"role": role, "text": text})
        elif normalized[-1]["role"] == role:
            normalized[-1]["text"] = f"{normalized[-1]['text']}\n\n{text}"
        else:
            normalized.append({"role": role, "text": text})

    if not normalized and fallback_question.strip():
        normalized.append({"role": "user", "text": fallback_question.strip()})
    return normalized


def _format_citation_block(citations: List[VerifiedChatCitation]) -> str:
    lines: List[str] = []
    for idx, c in enumerate(citations):
        parts = [f"[{idx}] {c.title or 'Untitled Source'}"]
        if c.authorOrSource:
            parts.append(f"Author: {c.authorOrSource}")
        if c.work:
            parts.append(f"Work: {c.work}")
        if c.yearOrEra:
            parts.append(f"Era: {c.yearOrEra}")
        if c.excerpt:
            parts.append(f"Excerpt: {c.excerpt[:260]}")
        if c.url:
            parts.append(f"URL: {c.url}")
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def _map_cited_sources(
    parsed: FollowUpChatLLMOutput,
    citations: List[VerifiedChatCitation],
    report_id: Optional[str],
) -> List[ChatSourceLink]:
    mapped: List[ChatSourceLink] = []
    seen_urls: set[str] = set()
    for item in parsed.cited_sources:
        idx = item.citation_index
        if not (0 <= idx < len(citations)):
            continue
        cit = citations[idx]
        url = (cit.url or "").strip()
        if not _is_safe_http_url(url) or not is_citation_url_owned(report_id, url):
            continue
        norm_url = url.lower()
        if norm_url in seen_urls:
            continue
        seen_urls.add(norm_url)
        source_name = (
            cit.sourcePlatform
            or cit.work
            or cit.authorOrSource
            or "Verified Archive"
        ).strip()
        note = (item.interpretation_note or "").strip() or (
            f"Cited from {cit.pillar or 'investigation'} dossier ({cit.stance or 'reference'})."
        )
        mapped.append(
            ChatSourceLink(
                title=(cit.title or source_name).strip(),
                url=url,
                sourceName=source_name,
                interpretationNote=note,
            )
        )
        if len(mapped) >= 3:
            break
    return mapped


@router.post("/api/v1/chat", response_model=FollowUpChatResponse)
@limiter.limit("20/minute")
def followup_chat_endpoint(request: Request, req: FollowUpChatRequest):
    """
    Unified multi-turn Follow-Up Chat endpoint using google-genai SDK.
    Caps conversation history to the last 10 turns, normalizes alternating roles,
    and verifies cited URLs server-side against the citation ownership registry.
    """
    client = get_genai_client()
    if client is None:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY is not set.")

    topic = (req.topicOrClaim or req.topic_or_claim or "General Historical Inquiry").strip()
    category = (req.category or "Occult History").strip()
    context = (req.contextSummary or req.context_summary or "").strip()
    raw_turns = req.messages if req.messages else req.history
    user_question = (req.question or "").strip()

    turns: List[dict] = []
    for t in raw_turns:
        role = "model" if str(t.role or "user").lower() in ("assistant", "model") else "user"
        text = str(t.content if t.content else (t.text or "")).strip()
        if text:
            turns.append({"role": role, "text": text})

    if not user_question and turns:
        for t in reversed(turns):
            if t["role"] == "user":
                user_question = t["text"]
                break

    if not user_question:
        raise HTTPException(status_code=400, detail="Please enter a valid follow-up question.")

    if not turns or turns[-1]["role"] != "user" or turns[-1]["text"] != user_question:
        turns.append({"role": "user", "text": user_question})

    # Server-side cap to last 10 turns, then normalize alternating user/model turns
    turns = _normalize_turns(turns[-10:], fallback_question=user_question)

    contents = [
        types.Content(role=t["role"], parts=[types.Part.from_text(text=t["text"])])
        for t in turns
    ]

    report_id = (req.reportId or req.report_id or "").strip() or None
    raw_citations = list(req.verifiedCitations or req.verified_citations or [])[:16]
    citations: List[VerifiedChatCitation] = []
    for cit in raw_citations:
        cit_url = (cit.url or "").strip()
        if cit_url and _is_safe_http_url(cit_url) and is_citation_url_owned(report_id, cit_url):
            citations.append(cit.model_copy(update={"url": cit_url}))
        else:
            citations.append(cit.model_copy(update={"url": None}))

    base_instruction_parts = [
        f'You are a knowledgeable, conversational research assistant helping the user explore "{topic}" ({category}).',
        f"Background context from the current investigation: {context}" if context else "",
        "Answer the user's follow-up question directly, naturally, and conversationally based on the ongoing conversation history.",
        'Do NOT use rigid templates, pre-defined synthesis breakdowns, "4-Domain & Provenance Synthesis" headers, or "Linguistic Root Recovery" templates.',
    ]
    plain_system_instruction = "\n".join(filter(None, base_instruction_parts))

    structured_system_instruction = "\n".join(
        filter(
            None,
            [
                *base_instruction_parts,
                "VERIFIED CITATIONS FROM THE ACTIVE INVESTIGATION:",
                _format_citation_block(citations) if citations else "",
                "Ground your answer in the verified citations above where relevant. In `cited_sources`, return up to 3 indices (`citation_index` matching `[idx]` above) with a concise `interpretation_note`. NEVER invent URLs or cite indices outside the list.",
            ],
        )
    )

    last_err = None
    for model_name in get_model_chain(prefer_reasoning=False):
        if citations:
            try:
                response = with_retry(
                    lambda m=model_name: client.models.generate_content(
                        model=m,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=structured_system_instruction,
                            response_mime_type="application/json",
                            response_schema=FollowUpChatLLMOutput,
                            temperature=0.5,
                        ),
                    ),
                    attempts=2,
                    base_delay=0.5,
                )
                if response.text:
                    try:
                        parsed = FollowUpChatLLMOutput.model_validate_json(response.text)
                        answer = (parsed.answer or "").strip()
                        if answer:
                            sources = _map_cited_sources(parsed, citations, report_id)
                            return FollowUpChatResponse(
                                answer=answer, reply=answer, sources=sources
                            )
                    except Exception as parse_exc:
                        logger.warning(
                            "Follow-up chat JSON parse fallback (%s): %s", model_name, parse_exc
                        )
                        plain_resp = with_retry(
                            lambda m=model_name: client.models.generate_content(
                                model=m,
                                contents=contents,
                                config=types.GenerateContentConfig(
                                    system_instruction=plain_system_instruction,
                                    temperature=0.5,
                                ),
                            ),
                            attempts=2,
                            base_delay=0.5,
                        )
                        plain_answer = (plain_resp.text or "").strip()
                        if plain_answer:
                            return FollowUpChatResponse(
                                answer=plain_answer, reply=plain_answer, sources=[]
                            )
            except Exception as exc:
                logger.warning("Follow-up chat (%s) failed: %s", model_name, exc)
                last_err = exc
        else:
            try:
                response = with_retry(
                    lambda m=model_name: client.models.generate_content(
                        model=m,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=plain_system_instruction,
                            temperature=0.5,
                        ),
                    ),
                    attempts=2,
                    base_delay=0.5,
                )
                answer = (response.text or "").strip()
                if answer:
                    return FollowUpChatResponse(answer=answer, reply=answer, sources=[])
            except Exception as exc:
                logger.warning("Follow-up chat (%s) failed: %s", model_name, exc)
                last_err = exc

    raise HTTPException(status_code=502, detail=f"LLM request failed: {last_err}")
