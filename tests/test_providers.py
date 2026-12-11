import json
from decimal import Decimal

import httpx
import pytest

from vpswatch import providers
from vpswatch.domain import Stock
from vpswatch.errors import ConfigError, ParseError
from vpswatch.fetch import Fetcher
from vpswatch.providers import Context
from vpswatch.providers.util import parse_money
from vpswatch.providers.whmcs import Whmcs


def ctx(handler):
    return Context(Fetcher(transport=httpx.MockTransport(handler), check_public=False))


@pytest.mark.parametrize(
    "text,value",
    [
        ("€4.99/mo", "4.99"),
        ("1,234.50 USD", "1234.50"),
        ("49,00 EUR", "49.00"),
        ("¥1.234", "1234"),
        ("free", None),
    ],
)
def test_parse_money(text, value):
    assert parse_money(text) == (Decimal(value) if value else None)


async def test_whmcs(monkeypatch):
    monkeypatch.setattr(Whmcs, "REQUEST_GAP", 0)

    def handler(request):
        pid = request.url.params["pid"]
        if pid == "1":
            return httpx.Response(302, headers={"Location": "/billing/cart.php?a=confproduct&i=0"})
        if pid == "2":
            return httpx.Response(200, html="<div class='alert'>Out of Stock</div>")
        return httpx.Response(302, headers={"Location": "/billing/cart.php"})

    provider = providers.create(
        "whmcs",
        {"base_url": "https://shop.example.com/billing/cart.php?a=add&pid=1",
         "products": [{"pid": 1, "name": "Tiny"}, {"pid": 2}, {"pid": 3}]},
    )  # fmt: skip
    assert provider.options.base_url == "https://shop.example.com/billing/"
    products = await provider.catalog(ctx(handler))
    assert [(p.key, p.stock) for p in products] == [("1", Stock.IN), ("2", Stock.OUT), ("3", Stock.UNKNOWN)]
    assert products[0].name == "Tiny" and "已下架" in products[2].note


async def test_whmcs_all_unknown_is_an_error(monkeypatch):
    monkeypatch.setattr(Whmcs, "REQUEST_GAP", 0)
    provider = providers.create("whmcs", {"base_url": "https://shop.example.com/", "products": [{"pid": 9}]})
    with pytest.raises(ParseError):
        await provider.catalog(ctx(lambda r: httpx.Response(200, html="<p>Welcome</p>")))


async def test_jsonapi():
    data = {"data": {"items": [{"id": 13, "title": "Plus", "stock": 2, "price": "99.00"},
                               {"id": 14, "title": "Max", "stock": 0, "price": 199},
                               {"id": 15, "title": "Gift", "stock": True}]}}  # fmt: skip
    provider = providers.create(
        "jsonapi",
        {"url": "https://api.example.com/p/1", "page_url": "https://store.example.com/p/1", "items_path": "data.items",
         "name_field": "title", "price_field": "price", "currency": "CNY"},
    )  # fmt: skip
    products = await provider.catalog(ctx(lambda r: httpx.Response(200, text=json.dumps(data))))
    assert [(p.key, p.stock, p.quantity) for p in products] == [
        ("13", Stock.IN, 2), ("14", Stock.OUT, 0), ("15", Stock.IN, None)
    ]  # fmt: skip
    assert products[0].prices[0].amount == Decimal("99.00") and products[0].url == "https://store.example.com/p/1"


async def test_html():
    page = """<div class="plan"><h3>Small</h3><span class="p">$5.00</span><a href="/buy/1">Buy</a></div>
              <div class="plan"><h3>Large</h3><span class="p">$9.00</span><a href="/buy/2">Sold out</a></div>"""
    provider = providers.create(
        "html",
        {"url": "https://shop.example.com/plans", "item_selector": ".plan", "name_selector": "h3",
         "price_selector": ".p", "link_selector": "a", "currency": "USD", "out_stock_text": "sold out"},
    )  # fmt: skip
    products = await provider.catalog(ctx(lambda r: httpx.Response(200, html=page)))
    assert [(p.key, p.name, p.stock) for p in products] == [
        ("/buy/1", "Small", Stock.IN),
        ("/buy/2", "Large", Stock.OUT),
    ]


def test_invalid_options():
    for kind, options in [("whmcs", {"base_url": "http://x.example.com", "products": [{"pid": 1}]}),
                          ("whmcs", {"base_url": "https://x.example.com", "products": []}),
                          ("html", {"url": "https://x.example.com", "item_selector": "[", "name_selector": "h3",
                                    "out_stock_text": "x"}),
                          ("nope", {})]:  # fmt: skip
        with pytest.raises(ConfigError):
            providers.create(kind, options)


def test_schemas_for_forms():
    for meta in providers.all_meta():
        assert providers.describe(meta)["schema"]["type"] == "object"
