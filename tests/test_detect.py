import json

import httpx
import pytest

from vpswatch import providers
from vpswatch.errors import ConfigError
from vpswatch.fetch import Fetcher
from vpswatch.providers.detect import detect


def fetcher(pages):
    """pages: {path_with_query: (status, content_type, body)}; anything else is a 404."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.raw_path.decode()
        seen.append(key)
        status, kind, body = pages.get(key, (404, "text/html", "<title>Not found</title>"))
        return httpx.Response(status, headers={"content-type": kind}, text=body)

    f = Fetcher(transport=httpx.MockTransport(handler), check_public=False)
    f.seen = seen
    return f


def valid(found):
    """The guess must be accepted by the provider's own option checks."""
    providers.create(found["provider"], found["options"])


async def test_whmcs_store_front_lists_groups():
    home = '<html><a href="/billing/cart.php">Store</a><footer>Powered by WHMCS</footer></html>'
    cart = '<a href="cart.php?gid=3">HK</a><a href="cart.php?language=en&amp;gid=7">LA</a>'
    async with fetcher({"/": (200, "text/html", home), "/billing/cart.php": (200, "text/html", cart)}) as f:
        found = await detect("https://shop.example.com/", f)
    assert found["provider"] == "whmcs"
    assert found["confidence"] == "high"
    assert found["options"] == {"base_url": "https://shop.example.com/billing/", "products": [], "groups": [3, 7]}
    assert found["name"] == "shop.example.com"
    valid(found)


async def test_whmcs_group_page_uses_that_group():
    page = '<div><h3>HK Lite</h3><a href="cart.php?a=add&amp;pid=11">Order</a></div><a href="cart.php?gid=2">x</a>'
    async with fetcher({"/cart.php?gid=5": (200, "text/html", page)}) as f:
        found = await detect("https://shop.example.com/cart.php?gid=5", f)
    assert found["options"]["groups"] == [5]
    assert found["options"]["base_url"] == "https://shop.example.com/"
    assert f.seen == ["/cart.php?gid=5"]  # no extra request when the page already answers
    valid(found)


async def test_whmcs_order_link_watches_that_pid():
    async with fetcher({"/store/cart.php?a=add&pid=42": (200, "text/html", "<form id='frmConfigureProduct'>")}) as f:
        found = await detect("https://shop.example.com/store/cart.php?a=add&pid=42", f)
    assert found["provider"] == "whmcs"
    assert found["options"]["products"] == [{"pid": 42, "name": ""}]
    assert found["options"]["base_url"] == "https://shop.example.com/store/"
    valid(found)


async def test_whmcs_order_links_on_a_landing_page():
    page = """<html><body>
      <div class="plan"><h3>Tokyo 1G</h3><a href="https://shop.example.com/cart.php?a=add&amp;pid=8">Buy</a></div>
      <div class="plan"><h3>Tokyo 2G</h3><a href="https://shop.example.com/cart.php?a=add&amp;pid=9">Buy</a></div>
    </body></html>"""
    async with fetcher({"/": (200, "text/html", page)}) as f:
        found = await detect("https://shop.example.com/", f)
    assert found["provider"] == "whmcs"
    assert found["options"]["products"] == [{"pid": 8, "name": "Tokyo 1G"}, {"pid": 9, "name": "Tokyo 2G"}]
    valid(found)


async def test_json_endpoint_fields():
    body = json.dumps({"code": 0, "data": {"list": [{"id": 1, "title": "HK", "stock": 3, "price": "9.90"}]}})
    async with fetcher({"/api/products": (200, "application/json", body)}) as f:
        found = await detect("https://shop.example.com/api/products", f)
    assert found["provider"] == "jsonapi"
    assert found["confidence"] == "high"
    assert found["options"] == {
        "url": "https://shop.example.com/api/products",
        "items_path": "data.list",
        "key_field": "id",
        "name_field": "title",
        "stock_field": "stock",
        "price_field": "price",
    }
    valid(found)


async def test_static_html_cards():
    page = """<html><body><main>
      <div class="card"><h4 class="pname">LAX Mini</h4><span class="price">$4.99/mo</span><b>Out of Stock</b></div>
      <div class="card"><h4 class="pname">LAX Std</h4><span class="price">$8.99/mo</span><a>Order</a></div>
      <div class="card"><h4 class="pname">LAX Max</h4><span class="price">$15.00/mo</span><a>Order</a></div>
    </main></body></html>"""
    async with fetcher({"/vps": (200, "text/html", page)}) as f:
        found = await detect("https://shop.example.com/vps", f)
    assert found["provider"] == "html"
    o = found["options"]
    assert o["item_selector"] == "div.card"
    assert o["name_selector"] == "h4.pname"
    assert o["price_selector"] == "span.price"
    assert o["currency"] == "USD"
    assert o["out_stock_text"] == "Out of Stock"
    valid(found)


async def test_javascript_page_points_to_devtools():
    page = '<html><body><div id="app"></div><script src="/app.js"></script></body></html>'
    async with fetcher({"/": (200, "text/html", page)}) as f:
        found = await detect("https://shop.example.com/", f)
    assert found["provider"] == "jsonapi"
    assert found["confidence"] == "low"
    assert "F12" in found["hint"]


async def test_rejects_private_addresses():
    async with fetcher({}) as f:
        with pytest.raises(ConfigError):
            await detect("https://127.0.0.1/", f)
        with pytest.raises(ConfigError):
            await detect("http://shop.example.com/", f)


async def test_whmcs_mention_without_store_is_only_a_guess():
    async with fetcher({"/": (200, "text/html", "<p>Billing Powered by WHMCS</p>")}) as f:
        found = await detect("https://shop.example.com/", f)
    assert found["provider"] == "whmcs"
    assert found["confidence"] == "low"  # the editor will not auto-preview an empty WHMCS form
    assert "pid" in found["hint"]


async def test_whmcs_address_still_recognised_when_the_shop_blocks_us():
    async with fetcher({"/cart.php?a=add&pid=7": (403, "text/html", "<title>Forbidden</title>")}) as f:
        found = await detect("https://shop.example.com/cart.php?a=add&pid=7", f)
    assert found["provider"] == "whmcs"
    assert found["confidence"] == "medium"
    assert found["options"]["products"] == [{"pid": 7, "name": ""}]
    assert "403" in found["reasons"][1]
    valid(found)
