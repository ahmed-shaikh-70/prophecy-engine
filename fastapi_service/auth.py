import hashlib
import hmac
import secrets
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .config import (
    get_api_auth_token,
    get_session_ttl_seconds,
    is_auth_required,
    is_cookie_secure,
)
from .storage import session_create, session_delete, session_validate

SESSION_COOKIE_NAME = "prophecy_session"

auth_router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    token: str


def _hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _get_header_ci(request: Request, name: str) -> str:
    headers = getattr(request, "headers", None)
    if headers is None:
        return ""
    val = headers.get(name)
    if val is not None:
        return str(val)
    target = name.lower()
    for k, v in headers.items():
        if str(k).lower() == target:
            return str(v)
    return ""


def _extract_header_token(request: Request) -> str:
    auth_header = _get_header_ci(request, "authorization").strip()
    if auth_header:
        parts = auth_header.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()
    return _get_header_ci(request, "x-api-key").strip()


def _extract_session_cookie(request: Request) -> str:
    cookies = getattr(request, "cookies", None)
    if not cookies:
        return ""
    return str(cookies.get(SESSION_COOKIE_NAME) or "").strip()


def _is_request_authenticated(request: Request, expected_token: str) -> bool:
    if not expected_token:
        return False

    presented = _extract_header_token(request)
    if presented and hmac.compare_digest(
        presented.encode("utf-8"), expected_token.encode("utf-8")
    ):
        return True

    cookie_token = _extract_session_cookie(request)
    if cookie_token and session_validate(_hash_session_token(cookie_token)):
        return True

    return False


@auth_router.post("/login")
def login(request: Request, payload: LoginRequest):
    """Validate API token and mint an HttpOnly SQLite-backed session cookie."""
    expected = get_api_auth_token()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Authentication is required but API_AUTH_TOKEN is not configured.",
        )

    presented = (payload.token or "").strip()
    if not presented or not hmac.compare_digest(
        presented.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid API authentication token.",
        )

    raw_session = secrets.token_urlsafe(32)
    ttl = get_session_ttl_seconds()
    session_create(_hash_session_token(raw_session), ttl_seconds=ttl)

    response = JSONResponse(status_code=200, content={"authenticated": True})
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_session,
        max_age=ttl,
        httponly=True,
        samesite="lax",
        path="/",
        secure=is_cookie_secure(request),
    )
    return response


@auth_router.get("/session")
def get_session_status(request: Request):
    """Public auth session status check (never triggers 401)."""
    expected = get_api_auth_token()
    required_setting = is_auth_required()
    misconfigured = bool(required_setting and not expected)
    auth_required = bool(required_setting or expected)
    authenticated = (
        False
        if (misconfigured or not expected)
        else _is_request_authenticated(request, expected)
    )
    return {
        "authenticated": authenticated,
        "authRequired": auth_required,
        "misconfigured": misconfigured,
    }


@auth_router.post("/logout")
def logout(request: Request):
    """Invalidate any active session cookie in SQLite and clear the browser cookie."""
    cookie_token = _extract_session_cookie(request)
    if cookie_token:
        session_delete(_hash_session_token(cookie_token))

    response = JSONResponse(status_code=200, content={"authenticated": False})
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_cookie_secure(request),
    )
    return response


def verify_api_auth(request: Request) -> None:
    """
    Validate incoming API authentication via Bearer token, X-API-Key header, or HttpOnly cookie.
    Fails closed (503) when auth is required (production or REQUIRE_AUTH=true) and API_AUTH_TOKEN is unset;
    allows open local-dev access when auth is not required and API_AUTH_TOKEN is empty.
    """
    expected = get_api_auth_token()
    if not expected:
        if is_auth_required():
            raise HTTPException(
                status_code=503,
                detail="Authentication is required but API_AUTH_TOKEN is not configured.",
            )
        return

    if _is_request_authenticated(request, expected):
        return

    raise HTTPException(
        status_code=401,
        detail="Invalid or missing API authentication token.",
        headers={"WWW-Authenticate": "Bearer"},
    )
