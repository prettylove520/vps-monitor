import httpx
import pytest

from vpswatch.errors import Blocked, ConfigError, ParseError, RateLimited, TransientError
from vpswatch.fetch import Fetcher, check_proxy, check_url


def fetcher(handler):
    return Fetcher(transport=httpx.MockTransport(handler), check_public=False)


@pytest.mark.parametrize(
    "url",
    ["http://example.com/", "https://127.0.0.1/", "https://10.0.0.1/", "https://[::1]/", "https://a:b@example.com/",
     "https://example.com:8443/", "https://localhost/", "https://intranet/"],
)  # fmt: skip
def test_rejects_unsafe_urls(url):
    with pytest.raises(ConfigError):
        check_url(url)


def test_proxy_formats():
    assert check_proxy("socks5h://u:p@127.0.0.1:1080") == "socks5://u:p@127.0.0.1:1080"
    assert check_proxy("") == ""
    for bad in ("ftp://x:1", "socks5://host", "http://"):
        with pytest.raises(ConfigError):
            check_proxy(bad)


@pytest.mark.parametrize(
    "response,error",
    [
        (httpx.Response(403), Blocked),
        (httpx.Response(429, headers={"Retry-After": "120"}), RateLimited),
        (httpx.Response(503, headers={"Retry-After": "60"}), RateLimited),
        (httpx.Response(502), TransientError),
        (httpx.Response(404), ParseError),
        (httpx.Response(200, html="<title>Just a moment...</title>"), Blocked),
    ],
)
async def test_status_classification(response, error):
    async with fetcher(lambda r: response) as f:
        with pytest.raises(error) as caught:
            await f.get("https://shop.example.com/")
    if error is RateLimited:
        assert caught.value.retry_after >= 60


async def test_redirects_stay_on_host():
    def handler(request):
        if request.url.path == "/a":
            return httpx.Response(302, headers={"Location": "/b"})
        if request.url.path == "/b":
            return httpx.Response(302, headers={"Location": "https://other.example.net/"})
        return httpx.Response(200, html="ok")

    async with fetcher(handler) as f:
        assert (await f.get("https://shop.example.com/x")).text == "ok"
        page = await f.get("https://shop.example.com/a", follow=False)
        assert page.location == "https://shop.example.com/b"
        with pytest.raises(ParseError):
            await f.get("https://shop.example.com/a")


async def test_network_errors_are_transient():
    def handler(request):
        raise httpx.ConnectTimeout("slow")

    async with fetcher(handler) as f:
        with pytest.raises(TransientError):
            await f.get("https://shop.example.com/")


@pytest.mark.parametrize(
    "response,words",
    [
        (httpx.Response(403, html="<title>Just a moment...</title>"), "人机验证"),
        (httpx.Response(403, headers={"cf-mitigated": "challenge"}, text=""), "人机验证"),
        (httpx.Response(503, html="<title>Just a moment...</title>"), "人机验证"),
        (httpx.Response(403, html="<title>Access Denied</title>"), "按 IP 拦截"),
        (httpx.Response(403), "按 IP 拦截"),
    ],
)
async def test_blocked_messages_say_why(response, words):
    def handler(request):
        return response

    async with Fetcher(transport=httpx.MockTransport(handler), check_public=False) as f:
        with pytest.raises(Blocked, match=words):
            await f.get("https://shop.example.com/")
