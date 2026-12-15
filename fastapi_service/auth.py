import hmac

from fastapi import HTTPException, Request

from .config import get_api_auth_token, is_auth_required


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


def verify_api_auth(request: Request) -> None:
    """
    Validate incoming API authentication via Bearer token or X-API-Key header.
    Fails closed (503) when REQUIRE_AUTH=true and API_AUTH_TOKEN is unset;
    allows open local-dev access when REQUIRE_AUTH=false and API_AUTH_TOKEN is empty.
    """
    expected = get_api_auth_token()
    if not expected:
        if is_auth_required():
            raise HTTPException(
                status_code=503,
                detail="Server authentication is required but API_AUTH_TOKEN is not configured.",
            )
        return

    presented = ""
    auth_header = _get_header_ci(request, "authorization").strip()
    if auth_header:
        parts = auth_header.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            presented = parts[1].strip()

    if not presented:
        presented = _get_header_ci(request, "x-api-key").strip()

    if not presented or not hmac.compare_digest(
        presented.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
