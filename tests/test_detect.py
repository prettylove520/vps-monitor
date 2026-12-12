import json

import httpx
import pytest

from vpswatch import providers
from vpswatch.engine.engine import preview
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


async def test_whmcs_group_page_fills_every_machine_with_its_name():
    page = """<title>Hong Kong - Shopping Cart - Example Host</title>
      <div><h3>HK Lite</h3><a href="cart.php?a=add&amp;pid=11">Order</a></div>
      <div><h3>HK Pro</h3><a href="cart.php?a=add&amp;pid=12">Order</a></div><a href="cart.php?gid=2">x</a>"""
    async with fetcher({"/cart.php?gid=5": (200, "text/html", page)}) as f:
        found = await detect("https://shop.example.com/cart.php?gid=5", f)
    assert found["options"]["products"] == [{"pid": 11, "name": "HK Lite"}, {"pid": 12, "name": "HK Pro"}]
    assert found["options"]["groups"] == []
    assert "gid 5" in found["hint"]
    assert found["options"]["base_url"] == "https://shop.example.com/"
    assert found["name"] == "Example Host"
    assert f.seen == ["/cart.php?gid=5"]  # no extra request when the page already answers
    valid(found)


async def test_whmcs_order_link_watches_that_pid_by_name():
    configure = """<meta property="og:site_name" content="Example Host">
      <form id="frmConfigureProduct"><div class="product-info"><p class="product-title">Tokyo KVM 2G</p></div></form>"""
    async with fetcher({"/store/cart.php?a=add&pid=42": (200, "text/html", configure)}) as f:
        found = await detect("https://shop.example.com/store/cart.php?a=add&pid=42", f)
    assert found["provider"] == "whmcs"
    assert found["options"]["products"] == [{"pid": 42, "name": "Tokyo KVM 2G"}]
    assert found["name"] == "Example Host"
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


async def test_sold_out_order_link_takes_the_name_from_the_store_front():
    sold = "<p>Out of Stock</p><footer>Powered by WHMCS</footer>"
    store = '<div><h4>LAX Mini</h4><a href="cart.php?a=add&amp;pid=3">Order</a></div>'
    pages = {"/cart.php?a=add&pid=3": (200, "text/html", sold), "/cart.php": (200, "text/html", store)}
    async with fetcher(pages) as f:
        found = await detect("https://shop.example.com/cart.php?a=add&pid=3", f)
    assert found["options"]["products"] == [{"pid": 3, "name": "LAX Mini"}]


@pytest.mark.parametrize(
    "title,name",
    [
        ("Shopping Cart - RackNerd LLC", "RackNerd LLC"),
        ("购物车 | 某某云", "某某云"),
        ("Client Area", ""),
    ],
)
def test_site_name_skips_generic_title_parts(title, name):
    from vpswatch.providers.detect import site_name

    assert site_name(f"<html><head><title>{title}</title></head></html>") == name


async def test_whmcs_address_behind_a_browser_check_says_so():
    page = (403, "text/html", "<title>Just a moment...</title>")
    async with fetcher({"/cart.php?a=add&pid=7": page}) as f:
        found = await detect("https://shop.example.com/cart.php?a=add&pid=7", f)
    assert "人机验证" in found["reasons"][1]
    assert "换一个商家" in found["hint"]


SPA = '<html><body><div id="app"></div><script type="module" src="/assets/app-1a2b.js"></script></body></html>'
PRODUCTS = json.dumps({"data": {"items": [{"id": 1, "name": "HK Lite", "stock": 0, "price": "29.00"},
                                           {"id": 2, "name": "LAX Mini", "stock": 5, "price": "19.00"}]}})  # fmt: skip


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr("vpswatch.providers.detect.CANDIDATE_GAP", 0)


async def test_javascript_page_finds_its_product_api():
    bundle = 'const a=axios.create({baseURL:"https://api.example.com"});a.get("/api/user/login");a.get("/api/product/stock-list")'
    pages = {
        "/": (200, "text/html", SPA),
        "/assets/app-1a2b.js": (200, "text/javascript", bundle),
        "/api/product/stock-list": (200, "application/json", PRODUCTS),  # the mock answers any host by path
    }
    async with fetcher(pages) as f:
        found = await detect("https://shop.example.com/", f)
    assert found["provider"] == "jsonapi"
    assert found["options"]["url"] == "https://api.example.com/api/product/stock-list"
    assert found["options"]["items_path"] == "data.items"
    assert found["options"]["stock_field"] == "stock"
    assert found["options"]["page_url"] == "https://shop.example.com/"
    assert "/api/product/stock-list" in found["reasons"][0]
    assert not any("login" in path for path in f.seen)  # account-looking endpoints are never called
    valid(found)


async def test_discovery_ignores_other_sites_and_non_product_json():
    bundle = 'fetch("https://cdn.other.net/api/products");fetch("/api/product/list")'
    pages = {
        "/": (200, "text/html", SPA),
        "/assets/app-1a2b.js": (200, "text/javascript", bundle),
        "/api/product/list": (200, "application/json", json.dumps({"ok": True})),
    }
    async with fetcher(pages) as f:
        found = await detect("https://shop.example.com/", f)
    assert found["confidence"] == "low"
    assert "F12" in found["hint"]
    assert "/api/products" not in f.seen  # other.net is a different site


async def test_discovery_is_bounded():
    paths = "".join(f'fetch("/api/product/list{n}");' for n in range(40))
    pages = {"/": (200, "text/html", SPA), "/assets/app-1a2b.js": (200, "text/javascript", paths)}
    async with fetcher(pages) as f:
        await detect("https://shop.example.com/", f)
    assert len(f.seen) <= 1 + 6 + 8  # the page, its scripts, the candidates


BERO = """<html><body><div wire:id="x"><div class="d-flex flex-wrap">
{cards}</div></div></body></html>"""
BERO_CARD = """<div class="m-3" wire:click="selectPackage({n})">{sold}
<div class="text-white box"><h4 class="color-orange text-center fw-bold">{name}</h4>
<div><span class="me-2">RAM:</span><span class="ms-auto">{ram} GB</span></div>
<div><h5 class="m-0 text-center">{price} €</h5><small>INKL. MWST.</small></div></div></div>"""


def bero_page(sold_out: set[int]) -> str:
    cards = "".join(
        BERO_CARD.format(
            n=40 + i, name=name, ram=6 * (i + 1), price=f"{5.9 * (i + 1):.2f}".replace(".", ","),
            sold='<h4 class="text-center color-orange">Ausverkauft</h4>' if 40 + i in sold_out else "",
        )
        for i, name in enumerate(["Basic", "Advanced", "Power", "Beast"])
    )  # fmt: skip
    return BERO.format(cards=cards)


async def test_cards_without_a_class_and_a_sold_out_banner():
    """Livewire shop: cards are told apart only by wire:click="selectPackage(40)"; the banner is not the name."""
    pages = {"/shop": (200, "text/html", bero_page({40, 41, 42, 43}))}
    async with fetcher(pages) as f:
        found = await detect("https://shop.example.com/shop", f)
    options = found["options"]
    assert found["provider"] == "html"
    assert options["item_selector"] == "div.m-3"  # the wrapper, which holds the banner, not the inner box
    assert options["name_selector"] == "h4.fw-bold"
    assert options["price_selector"] == "h5.m-0"
    assert options["out_stock_text"] == "Ausverkauft"
    assert options["currency"] == "EUR"
    valid(found)
    # the guessed settings read back the four packages, all sold out
    products = await preview(found["provider"], found["options"], "", lambda proxy: fetcher(pages))
    assert [(p.name, p.stock.value) for p in products] == [
        ("Basic", "out_of_stock"), ("Advanced", "out_of_stock"), ("Power", "out_of_stock"), ("Beast", "out_of_stock"),
    ]  # fmt: skip


async def test_cards_told_apart_only_by_an_attribute():
    page = bero_page({41}).replace(' class="m-3"', "")
    async with fetcher({"/shop": (200, "text/html", page)}) as f:
        found = await detect("https://shop.example.com/shop", f)
    assert found["options"]["item_selector"] == 'div[wire\\:click^="selectPackage"]'
    assert found["options"]["out_stock_text"] == "Ausverkauft"
    valid(found)


async def test_nothing_sold_out_now_still_fills_the_sold_out_text():
    page = bero_page(set()).replace("<html>", '<html lang="de">')
    async with fetcher({"/shop": (200, "text/html", page)}) as f:
        found = await detect("https://shop.example.com/shop", f)
    assert found["options"]["out_stock_text"] == "Ausverkauft"
    assert "Ausverkauft" in found["hint"]
    valid(found)
