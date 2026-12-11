"""Generic HTML shop: one CSS selector per product card, plus in-stock / sold-out texts."""

from __future__ import annotations

from urllib.parse import urljoin, urlsplit

import soupsieve
from pydantic import Field, field_validator, model_validator

from ..domain import Price, Product, Stock
from ..errors import ParseError
from .base import Context, Options, Provider, ProviderMeta
from .registry import register
from .util import https_url, parse_money, visible_soup


class HtmlOptions(Options):
    url: str = Field(title="页面地址", description="商品列表页面")
    item_selector: str = Field(
        title="商品卡片选择器", min_length=1, max_length=200, description="每个商品卡片的 CSS 选择器"
    )
    name_selector: str = Field(title="名称选择器", min_length=1, max_length=200, description="卡片内商品名称的选择器")
    price_selector: str = Field(title="价格选择器", default="", max_length=200)
    link_selector: str = Field(
        title="链接选择器", default="", max_length=200, description="卡片内商品链接，用作商品标识"
    )
    currency: str = Field(title="币种", default="", max_length=8)
    out_stock_text: str = Field(title="缺货文字", min_length=1, max_length=100, description="缺货时卡片里出现的文字")
    in_stock_text: str = Field(
        title="有货文字",
        default="",
        max_length=100,
        description="有货时出现的文字；留空表示没有缺货文字就算有货（页面改版时可能误报）",
    )

    @field_validator("url")
    @classmethod
    def check_main_url(cls, value: str) -> str:
        return https_url(value)

    @field_validator("item_selector", "name_selector", "price_selector", "link_selector")
    @classmethod
    def _selector(cls, value: str) -> str:
        if value:
            try:
                soupsieve.compile(value)
            except Exception:
                raise ValueError("CSS 选择器格式错误") from None
        return value

    @model_validator(mode="after")
    def _texts(self) -> HtmlOptions:
        if self.in_stock_text and self.in_stock_text.casefold() == self.out_stock_text.casefold():
            raise ValueError("有货文字和缺货文字不能相同")
        return self

    def host(self) -> str:
        return urlsplit(self.url).hostname or ""


@register
class Html(Provider):
    meta = ProviderMeta(
        kind="html",
        label="通用网页规则",
        description="静态商品页面：用 CSS 选择器找到商品卡片，按文字判断库存。",
        options=HtmlOptions,
    )
    options: HtmlOptions

    async def catalog(self, ctx: Context) -> list[Product]:
        o = self.options
        page = await ctx.fetcher.get(o.url)
        cards = visible_soup(page.text).select(o.item_selector)
        if not cards:
            raise ParseError("页面上没有找到商品卡片（item_selector 未匹配）")
        products, seen = [], set()
        for card in cards:
            name_tag = card.select_one(o.name_selector)
            if name_tag is None:
                continue
            name = name_tag.get_text(" ", strip=True)[:200]
            text = card.get_text(" ", strip=True).casefold()
            if o.out_stock_text.casefold() in text:
                stock = Stock.OUT
            elif not o.in_stock_text or o.in_stock_text.casefold() in text:
                stock = Stock.IN
            else:
                stock = Stock.UNKNOWN
            url = page.url
            link = card.select_one(o.link_selector) if o.link_selector else None
            if link is not None and link.get("href"):
                candidate = urljoin(page.url, str(link["href"]))
                if urlsplit(candidate).hostname == urlsplit(page.url).hostname:
                    url = candidate
            key = urlsplit(url).path + ("?" + urlsplit(url).query if urlsplit(url).query else "")
            key = key if url != page.url else name
            base, n = key, 2
            while key in seen:
                key, n = f"{base}#{n}", n + 1
            seen.add(key)
            price_tag = card.select_one(o.price_selector) if o.price_selector else None
            amount = parse_money(price_tag.get_text(" ", strip=True)) if price_tag is not None else None
            prices = (Price(amount, o.currency),) if amount is not None else ()
            products.append(Product(key, name, url, stock, prices=prices))
        if not products:
            raise ParseError("找到了商品卡片，但卡片里没有名称（name_selector 未匹配）")
        return products
