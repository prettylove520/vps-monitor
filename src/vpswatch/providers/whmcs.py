"""Generic WHMCS shop.

Stock is read the way the "Order Now" button works: request cart.php?a=add&pid=N without following redirects.
  in stock     -> redirect to cart.php?a=confproduct (or the domain step)
  out of stock -> the page shows WHMCS's out-of-stock notice
  hidden/wrong -> redirect elsewhere: reported as a parse problem for that product
Independent of the theme, no login needed.
"""

from __future__ import annotations

import asyncio
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..domain import Product, Stock
from ..errors import ParseError
from ..fetch import Response, check_url
from .base import Context, Options, Provider, ProviderMeta
from .registry import register
from .util import visible_soup

OUT_OF_STOCK = (
    "out of stock", "缺货", "售罄", "无库存", "已售完", "庫存不足", "缺貨", "ausverkauft", "nicht vorrätig",
    "nicht auf lager", "rupture de stock", "agotado", "esaurito", "нет в наличии",
)  # fmt: skip
CONFIGURE_MARKERS = ("frmConfigureProduct", "a=confproduct", 'id="productConfigurationForm"')
DOMAIN_MARKERS = ("frmProductDomain", 'id="productDomain"', "a=domainoptions")


class WhmcsProduct(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    pid: int = Field(title="商品编号 pid", ge=1, le=999_999_999, description="下单链接 cart.php?a=add&pid= 后面的数字")
    name: str = Field(title="显示名称", default="", max_length=100, description="显示名称，留空用 pid")


class WhmcsOptions(Options):
    base_url: str = Field(
        title="WHMCS 地址", description="WHMCS 地址，如 https://example.com/billing/，也可以粘贴任意下单链接"
    )
    products: list[WhmcsProduct] = Field(title="监控的商品", min_length=1, max_length=50)

    @field_validator("base_url")
    @classmethod
    def _base(cls, value: str) -> str:
        parts = check_url(value)
        path = parts.path or "/"
        last = path.rsplit("/", 1)[-1]
        if "." in last:  # cart.php, index.php, store.php ...
            path = path[: -len(last)]
        if not path.endswith("/"):
            path += "/"
        return urlunsplit(("https", parts.netloc, path, "", ""))

    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""


def classify(response: Response) -> tuple[Stock, str]:
    if response.location:
        target = urlsplit(response.location)
        action = parse_qs(target.query).get("a", [""])[0]
        if target.path.endswith("cart.php") and action in ("confproduct", "confdomains"):
            return Stock.IN, "已进入下单配置页"
        if "login" in target.path or action == "login":
            raise ParseError("该商品需要登录才能下单，无法公开监控")
        raise ParseError(f"商品编号无效、已下架或被隐藏（跳转到 {target.path or '/'}）")
    html = response.text
    text = visible_soup(html).get_text(" ", strip=True).casefold()
    sold = any(word in text for word in OUT_OF_STOCK)
    configure = any(m in html for m in CONFIGURE_MARKERS + DOMAIN_MARKERS)
    if sold and configure:
        raise ParseError("页面同时出现缺货提示和配置表单，无法判断")
    if sold:
        return Stock.OUT, "WHMCS 显示缺货"
    if configure:
        return Stock.IN, "页面显示下单配置表单"
    raise ParseError("未识别的 WHMCS 页面：既没有缺货提示，也没有进入配置页")


@register
class Whmcs(Provider):
    meta = ProviderMeta(
        kind="whmcs",
        label="WHMCS 商家",
        description="大多数小型 VPS 商家使用的 WHMCS 系统，按 pid 监控，不需要登录。",
        options=WhmcsOptions,
        default_interval=60,
        min_interval=30,
    )
    options: WhmcsOptions
    REQUEST_GAP = 2.0  # seconds between products of one site

    def add_url(self, pid: int) -> str:
        return f"{self.options.base_url}cart.php?{urlencode({'a': 'add', 'pid': pid})}"

    async def catalog(self, ctx: Context) -> list[Product]:
        products: list[Product] = []
        errors: list[ParseError] = []
        for i, item in enumerate(self.options.products):
            if i and self.REQUEST_GAP:
                await asyncio.sleep(self.REQUEST_GAP)
            url = self.add_url(item.pid)
            try:
                stock, note = classify(await ctx.fetcher.get(url, follow=False))
            except ParseError as error:
                stock, note = Stock.UNKNOWN, str(error)
                errors.append(error)
            products.append(Product(str(item.pid), item.name or f"pid {item.pid}", url, stock, note=note))
        if errors and len(errors) == len(products):
            raise errors[0]
        return products
