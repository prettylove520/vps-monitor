"""Sessions, CSRF and the client address used for login rate limiting."""

from __future__ import annotations

import hmac
import ipaddress
import time

from fastapi import HTTPException, Request

from ..config import Network

COOKIE = "vw_session"
SESSION_TTL = 12 * 3600
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(value.strip().split("%")[0])
    except ValueError:
        return None


def client_ip(request: Request, trusted: tuple[Network, ...]) -> str:
    """Walk X-Forwarded-For from the right while the hop is a trusted proxy; the first other hop is the client.

    Only a trusted peer may speak for someone else, so a forged header from the internet is ignored.
    IPv6 clients are counted per /64, which one user usually owns entirely.
    """
    peer = request.client.host if request.client else ""
    address = _ip(peer)
    hops = [h for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    while address is not None and hops and any(address in net for net in trusted):
        address = _ip(hops.pop())
    if address is None:
        return peer or "unknown"
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def require_user(request: Request) -> None:
    from ..security import hash_token

    services = request.app.state.services
    token = request.cookies.get(COOKIE, "")
    row = services.repo.get_session(hash_token(token), time.time()) if token else None
    if row is None:
        raise HTTPException(401, "请先登录")
    if request.method not in SAFE_METHODS:
        if not hmac.compare_digest(request.headers.get("x-csrf-token", ""), row["csrf"]):
            raise HTTPException(403, "会话已过期，请刷新页面")
