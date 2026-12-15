from fastapi import Request
from slowapi import Limiter

from .config import get_trusted_proxy_ips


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


def get_client_ip(request: Request) -> str:
    """
    Return the client IP address for rate limiting.
    Only trusts X-Forwarded-For / X-Real-IP when the immediate peer is in TRUSTED_PROXY_IPS.
    """
    peer = request.client.host if request.client and request.client.host else "127.0.0.1"
    trusted = get_trusted_proxy_ips()
    if "*" in trusted or peer in trusted:
        xff = _get_header_ci(request, "x-forwarded-for")
        if xff:
            for part in xff.split(","):
                candidate = part.strip()
                if candidate:
                    return candidate
        x_real_ip = _get_header_ci(request, "x-real-ip").strip()
        if x_real_ip:
            return x_real_ip
    return peer


limiter = Limiter(key_func=get_client_ip)
