"""Public JSON endpoint of a shop whose pages are rendered by JavaScript (e.g. ESTKme).

Find the endpoint in the browser's developer tools (Network -> Fetch/XHR). Every object of the list at
`items_path` becomes a product.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from ..domain import Price, Product, Stock
from ..errors import ParseError
from .base import Context, Options, Provider, ProviderMeta
from .registry import register
from .util import https_url, to_decimal


class JsonApiOptions(Options):
    url: str = Field(title="接口地址", description="接口地址")
    page_url: str = Field(title="商店页面", default="", description="通知里打开的商店页面，留空用接口地址")
    items_path: str = Field(
        title="商品列表路径", default="", max_length=120, description="商品列表路径，如 data.items；留空表示根就是列表"
    )
    key_field: str = Field(title="商品标识字段", default="id", min_length=1, max_length=60)
    name_field: str = Field(title="名称字段", default="name", min_length=1, max_length=60)
    stock_field: str = Field(
        title="库存字段", default="stock", min_length=1, max_length=60, description="大于 0 或 true 视为有货"
    )
    price_field: str = Field(title="价格字段", default="", max_length=60)
    currency: str = Field(title="币种", default="", max_length=8)
    only_keys: list[str] = Field(
        title="只监控这些商品", default_factory=list, max_length=200, description="只保留这些商品，留空保留全部"
    )

    @field_validator("url")
    @classmethod
    def check_main_url(cls, value: str) -> str:
        return https_url(value)

    @field_validator("page_url")
    @classmethod
    def _page(cls, value: str) -> str:
        return https_url(value) if value else ""

    def host(self) -> str:
        return urlsplit(self.url).hostname or ""


def dig(value: Any, path: str) -> Any:
    for part in filter(None, path.split(".")):
        if isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise ParseError(f"接口返回中找不到路径：{path}")
    return value


def stock_of(value: Any) -> tuple[Stock, int | None]:
    if isinstance(value, bool):
        return (Stock.IN if value else Stock.OUT), None
    number = to_decimal(value)
    if number is None:
        return Stock.UNKNOWN, None
    return (Stock.IN if number > 0 else Stock.OUT), int(number)


@register
class JsonApi(Provider):
    meta = ProviderMeta(
        kind="jsonapi",
        label="JSON 接口",
        description="页面由 JavaScript 加载的商店，直接读取页面背后的公开库存接口。",
        options=JsonApiOptions,
    )
    options: JsonApiOptions

    async def catalog(self, ctx: Context) -> list[Product]:
        o = self.options
        data = (await ctx.fetcher.get(o.url, headers={"Accept": "application/json"})).json()
        items = dig(data, o.items_path)
        if not isinstance(items, list):
            raise ParseError("商品列表路径指向的不是列表")
        products, seen = [], set()
        for item in items:
            if not isinstance(item, dict) or item.get(o.key_field) is None:
                continue
            key = str(item[o.key_field])
            if (o.only_keys and key not in o.only_keys) or key in seen:
                continue
            seen.add(key)
            stock, quantity = stock_of(item.get(o.stock_field))
            amount = to_decimal(item.get(o.price_field)) if o.price_field else None
            products.append(
                Product(
                    key=key,
                    name=str(item.get(o.name_field) or key)[:200],
                    url=o.page_url or o.url,
                    stock=stock,
                    prices=(Price(amount, o.currency),) if amount is not None else (),
                    quantity=quantity,
                    note="" if stock is not Stock.UNKNOWN else f"没有可识别的库存字段 {o.stock_field}",
                )
            )
        if not products:
            raise ParseError("接口里没有找到商品")
        return products
