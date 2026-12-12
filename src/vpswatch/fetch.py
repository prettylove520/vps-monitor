"""The only way out to the internet for providers.

HTTPS on port 443 only, public addresses only (checked again after DNS resolution), same-host redirects only,
bounded response size, and HTTP outcomes mapped onto the error classes in errors.py.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import SplitResult, urljoin, urlsplit

import httpx

from . import __version__
from .errors import Blocked, ConfigError, ParseError, ProxyError, RateLimited, TransientError

MAX_BYTES = 5 * 1024 * 1024
USER_AGENT = f"Mozilla/5.0 (compatible; vps-watch/{__version__}; +https://github.com/prettylove520/vps-monitor)"
CHALLENGE_MARKERS = (
    "just a moment",
    "attention required",
    "access denied",
    "ddos-guard",
    "checking your browser",
)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def check_url(url: str) -> SplitResult:
    if not isinstance(url, str) or not url.strip() or len(url) > 2000:
        raise ConfigError("网址格式不正确")
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise ConfigError("只支持 https:// 网址")
    if not parts.hostname or parts.username or parts.password:
        raise ConfigError("网址格式不正确")
    try:
        port = parts.port
    except ValueError:
        raise ConfigError("网址端口不正确") from None
    if port not in (None, 443):
        raise ConfigError("只支持默认的 443 端口")
    host = parts.hostname
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global:
            raise ConfigError("禁止访问内网、回环或保留地址")
    elif "." not in host or host.endswith((".localhost", ".local", ".internal")) or host == "localhost":
        raise ConfigError("禁止访问内网主机名")
    return parts


def check_proxy(proxy: str) -> str:
    """socks5://user:pass@host:port or http://host:port. Local proxies (127.0.0.1) are allowed."""
    proxy = (proxy or "").strip()
    if not proxy:
        return ""
    parts = urlsplit(proxy)
    scheme = {"socks5h": "socks5"}.get(parts.scheme, parts.scheme)
    if scheme not in ("socks5", "http") or not parts.hostname:
        raise ConfigError("代理格式：socks5://用户:密码@主机:端口 或 http://主机:端口")
    try:
        port = parts.port
    except ValueError:
        port = None
    if not port:
        raise ConfigError("代理地址需要端口")
    return parts._replace(scheme=scheme).geturl()


async def ensure_public(host: str) -> None:
    try:
        ipaddress.ip_address(host)
        return  # literal addresses were checked by check_url
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise TransientError(f"无法解析域名 {host}") from None
    for info in infos:
        if not ipaddress.ip_address(str(info[4][0]).split("%")[0]).is_global:
            raise ConfigError("域名解析到内网或保留地址，已拒绝访问")


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    headers: httpx.Headers
    text: str
    location: str = ""  # set for redirects returned with follow=False

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except ValueError:
            raise ParseError("接口返回的不是有效 JSON") from None


def retry_after(value: str | None) -> float:
    if not value:
        return 0.0
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return 0.0


def is_challenge(text: str) -> bool:
    match = _TITLE.search(text[:20000])
    title = match.group(1).strip().casefold() if match else ""
    return any(m in title for m in CHALLENGE_MARKERS) or "cf-chl-" in text[:50000]


CHALLENGE = "网站开了人机验证（如 Cloudflare「Just a moment」），只放行真实浏览器，程序读不到；换出口 IP 一般也过不去"
IP_BLOCKED = "网站拒绝访问（HTTP {status}），可能按 IP 拦截了服务器所在机房；可以给这个站点配一个家庭宽带出口代理再试"


def challenged(headers: httpx.Headers, text: str) -> bool:
    """A browser check page, as opposed to a plain refusal ("Access denied" is a refusal, usually by IP)."""
    if headers.get("cf-mitigated", "").casefold() == "challenge":
        return True
    match = _TITLE.search(text[:20000])
    title = match.group(1).strip().casefold() if match else ""
    if "access denied" in title:
        return False
    return is_challenge(text)


def classify(status: int, headers: httpx.Headers, text: str) -> None:
    if status in (401, 403):
        if challenged(headers, text):
            raise Blocked(f"{CHALLENGE}（HTTP {status}）")
        raise Blocked(IP_BLOCKED.format(status=status))
    if status == 429:
        raise RateLimited("请求过于频繁（HTTP 429）", retry_after(headers.get("retry-after")))
    if status >= 500:
        if challenged(headers, text):
            raise Blocked(f"{CHALLENGE}（HTTP {status}）")
        if headers.get("retry-after"):
            raise RateLimited(f"网站暂时不可用（HTTP {status}）", retry_after(headers.get("retry-after")))
        raise TransientError(f"网站返回 HTTP {status}")
    if status == 404:
        raise ParseError("页面不存在（HTTP 404）")
    if status != 200:
        raise TransientError(f"网站返回 HTTP {status}")
    if "html" in headers.get("content-type", "") and is_challenge(text):
        raise Blocked(CHALLENGE)


class Fetcher:
    def __init__(
        self,
        proxy: str = "",
        *,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
        check_public: bool = True,
    ):
        self._proxy = check_proxy(proxy)
        # With a proxy, the proxy resolves names, so a local DNS check would test the wrong thing.
        self._check_public = check_public and not self._proxy
        self._client = httpx.AsyncClient(
            proxy=self._proxy or None,
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.8,zh-CN;q=0.6"},
        )

    async def __aenter__(self) -> Fetcher:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    # cookies: merchant sessions are kept between runs (encrypted by the caller) -------------------------
    def export_cookies(self) -> list[dict[str, str]]:
        return [{"name": c.name, "value": c.value or "", "domain": c.domain, "path": c.path}
                for c in self._client.cookies.jar]  # fmt: skip

    def import_cookies(self, cookies: list[dict[str, str]]) -> None:
        for c in cookies:
            self._client.cookies.set(c["name"], c["value"], domain=c.get("domain", ""), path=c.get("path", "/"))

    async def get(
        self, url: str, *, follow: bool = True, headers: dict[str, str] | None = None, max_redirects: int = 5
    ) -> Response:
        return await self.request("GET", url, follow=follow, headers=headers, max_redirects=max_redirects)

    async def post(
        self, url: str, data: dict[str, str], *, follow: bool = False, headers: dict[str, str] | None = None
    ) -> Response:
        """Form POST. Redirects are not followed by default so the caller sees where the shop sends it."""
        return await self.request("POST", url, data=data, follow=follow, headers=headers)

    async def request(
        self,
        method: str,
        url: str,
        *,
        data: dict[str, str] | None = None,
        follow: bool = True,
        headers: dict[str, str] | None = None,
        max_redirects: int = 5,
    ) -> Response:
        origin = check_url(url).hostname
        for _ in range(max_redirects + 1):
            parts = check_url(url)
            if parts.hostname != origin:
                raise ParseError(f"网站跳转到其他域名（{parts.hostname}），请人工检查")
            if self._check_public:
                await ensure_public(parts.hostname)
            try:
                async with self._client.stream(method, url, headers=headers, data=data) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        location = urljoin(url, r.headers.get("location", ""))
                        if not r.headers.get("location"):
                            raise ParseError("重定向缺少目标地址")
                        if not follow:
                            return Response(url, r.status_code, r.headers, "", location)
                        url = location
                        if r.status_code not in (307, 308):
                            method, data = "GET", None
                        continue
                    body = await _read(r)
                    text = body.decode(r.encoding or "utf-8", "replace")
            except httpx.ProxyError:
                raise ProxyError("代理不可用，请检查代理地址和代理服务") from None
            except httpx.TimeoutException:
                raise TransientError("请求超时") from None
            except httpx.TransportError as error:
                if self._proxy and isinstance(error, httpx.ConnectError):
                    raise ProxyError("无法连接代理，请检查代理服务") from None
                raise TransientError(f"网络错误：{type(error).__name__}") from None
            classify(r.status_code, r.headers, text)
            return Response(url, r.status_code, r.headers, text)
        raise ParseError("重定向次数过多")


async def _read(response: httpx.Response) -> bytes:
    chunks, size = [], 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > MAX_BYTES:
            raise ParseError("页面超过 5 MB，已停止读取")
        chunks.append(chunk)
    return b"".join(chunks)
