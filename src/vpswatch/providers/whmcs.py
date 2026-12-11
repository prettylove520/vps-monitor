"""Generic WHMCS shop.

Stock is read the way the "Order Now" button works: request cart.php?a=add&pid=N without following redirects.
  in stock     -> redirect to cart.php?a=confproduct (or the domain step)
  out of stock -> the page shows WHMCS's out-of-stock notice
  hidden/wrong -> redirect elsewhere: reported as a parse problem for that product
Independent of the theme, no login needed.

Product groups (cart.php?gid=N) can be listed instead of single pids: their pids are discovered on every check.

Order locking (needs a merchant account) walks the shop the way a customer does and stops at the unpaid invoice:
  log in -> empty cart -> add pid -> submit the configuration form with its defaults (+ cycle, hostname, password)
  -> apply the coupon -> read the total and compare with the price cap -> submit checkout without applying credit
  -> read the invoice number from the redirect. It never opens the invoice, a gateway or the credit-card page; the
  order service enforces that with PaymentGuard.
"""

from __future__ import annotations

import asyncio
import re
import secrets
import string
from decimal import Decimal
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..domain import Price, Product, Stock
from ..errors import AccountError, ParseError
from ..fetch import Response, check_url
from .base import PAYMENT_URL_MARKERS, Context, Options, Orderer, OrderResult, OrderSpec, Provider, ProviderMeta
from .registry import register
from .util import field_names, form_fields, parse_money, visible_soup

OUT_OF_STOCK = (
    "out of stock", "缺货", "售罄", "无库存", "已售完", "庫存不足", "缺貨", "ausverkauft", "nicht vorrätig",
    "nicht auf lager", "rupture de stock", "agotado", "esaurito", "нет в наличии",
)  # fmt: skip
CONFIGURE_MARKERS = ("frmConfigureProduct", "a=confproduct", 'id="productConfigurationForm"')
DOMAIN_MARKERS = ("frmProductDomain", 'id="productDomain"', "a=domainoptions")
CAPTCHA_MARKERS = ("g-recaptcha", "h-captcha", "cf-turnstile", "captcha.php", "recaptcha/api.js", "hcaptcha.com")
TWO_FACTOR_MARKERS = ("/login/challenge", "twofa", "two-factor", "backupcode")
ADD_LINK = re.compile(r"a=add(?:&|&amp;)pid=(\d+)")
ORDER_NUMBER = re.compile(r"(?:order number|订单号|訂單號)[^0-9]{0,40}(\d{1,12})", re.I)
INVOICE_ID = re.compile(r"viewinvoice\.php\?id=(\d+)")
MAX_PIDS = 50


class WhmcsProduct(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    pid: int = Field(title="商品编号 pid", ge=1, le=999_999_999, description="下单链接 cart.php?a=add&pid= 后面的数字")
    name: str = Field(title="显示名称", default="", max_length=100, description="显示名称，留空用 pid")


class WhmcsOptions(Options):
    base_url: str = Field(
        title="WHMCS 地址", description="WHMCS 地址，如 https://example.com/billing/，也可以粘贴任意下单链接"
    )
    products: list[WhmcsProduct] = Field(title="监控的商品", default=[], max_length=MAX_PIDS)
    groups: list[int] = Field(
        title="商品组 gid（可选）",
        default=[],
        max_length=10,
        description="填商品组页 cart.php?gid= 后面的数字，每次检查自动找出组里的全部商品",
    )

    @model_validator(mode="after")
    def _something(self) -> WhmcsOptions:
        if not self.products and not self.groups:
            raise ValueError("至少填一个商品 pid 或一个商品组 gid")
        if any(g < 1 for g in self.groups):
            raise ValueError("商品组 gid 是正整数")
        return self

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


def group_products(html: str) -> list[tuple[int, str]]:
    """(pid, name) for every "Order Now" link on a product group page, in page order."""
    soup = BeautifulSoup(html, "html.parser")
    found: dict[int, str] = {}
    for link in soup.find_all("a", href=True):
        match = ADD_LINK.search(link["href"])
        if not match or int(match.group(1)) in found:
            continue
        name, node = "", link
        for _ in range(6):  # the product box holding the link carries the name in a heading
            node = node.parent
            if node is None:
                break
            heading = node.find(["h3", "h4", "h2", "header"]) or node.find(id=re.compile(r"product\d+-name"))
            if heading and heading.get_text(strip=True):
                name = heading.get_text(" ", strip=True)[:100]
                break
        found[int(match.group(1))] = name
    return list(found.items())


def find_form(html: str, *, has: str = "", form_id: str = "", action: str = "") -> BeautifulSoup | None:
    soup = BeautifulSoup(html, "html.parser")
    for form in soup.find_all("form"):
        if form_id and form.get("id") == form_id:
            return form
        if action and action in (form.get("action") or ""):
            return form
        if has and form.find(attrs={"name": has}) is not None:
            return form
    return None


def page_errors(html: str) -> str:
    soup = visible_soup(html)
    boxes = soup.select("#containerProductValidationErrors li, .alert-danger li, .alert-danger, .alert-error")
    text = "；".join(dict.fromkeys(b.get_text(" ", strip=True) for b in boxes if b.get_text(strip=True)))
    return text[:300]


def due_today(html: str) -> Decimal | None:
    soup = BeautifulSoup(html, "html.parser")
    for selector in ("#totalDueToday", ".total-due-today .amt", ".total-due-today", "#totalCartPrice"):
        node = soup.select_one(selector)
        if node and (amount := parse_money(node.get_text(" ", strip=True))) is not None:
            return amount
    return None


def secret_password() -> str:
    alphabet = string.ascii_letters + string.digits
    core = "".join(secrets.choice(alphabet) for _ in range(14))
    return core + secrets.choice("!@#%") + secrets.choice(string.digits)


@register
class Whmcs(Provider, Orderer):
    meta = ProviderMeta(
        kind="whmcs",
        label="WHMCS 商家",
        description="大多数小型 VPS 商家使用的 WHMCS 系统，按 pid 或商品组监控，监控不需要登录；配置账号后可自动锁单。",
        options=WhmcsOptions,
        default_interval=60,
        min_interval=30,
        can_order=True,
    )
    options: WhmcsOptions
    REQUEST_GAP = 2.0  # seconds between requests to one shop

    def url(self, path: str) -> str:
        return urljoin(self.options.base_url, path)

    def add_url(self, pid: int | str) -> str:
        return f"{self.options.base_url}cart.php?{urlencode({'a': 'add', 'pid': pid})}"

    async def _pause(self) -> None:
        if self.REQUEST_GAP:
            await asyncio.sleep(self.REQUEST_GAP)

    async def _items(self, ctx: Context) -> list[tuple[int, str]]:
        items = {p.pid: p.name for p in self.options.products}
        for gid in self.options.groups:
            await self._pause()
            page = await ctx.fetcher.get(self.url(f"cart.php?{urlencode({'gid': gid})}"))
            found = group_products(page.text)
            if not found:
                raise ParseError(f"商品组 {gid} 里没有找到下单链接")
            for pid, name in found:
                items.setdefault(pid, name)
        return list(items.items())[:MAX_PIDS]

    async def catalog(self, ctx: Context) -> list[Product]:
        products: list[Product] = []
        errors: list[ParseError] = []
        for i, (pid, name) in enumerate(await self._items(ctx)):
            if i or self.options.groups:
                await self._pause()
            url = self.add_url(pid)
            try:
                stock, note = classify(await ctx.fetcher.get(url, follow=False))
            except ParseError as error:
                stock, note = Stock.UNKNOWN, str(error)
                errors.append(error)
            products.append(Product(str(pid), name or f"pid {pid}", url, stock, note=note))
        if errors and len(errors) == len(products):
            raise errors[0]
        return products

    # account ----------------------------------------------------------------------------------------------
    async def logged_in(self, ctx: Context) -> bool:
        page = await ctx.fetcher.get(self.url("clientarea.php"), follow=False)
        if page.location:
            return False
        html = page.text
        return ("logout" in html.casefold()) and find_form(html, has="password") is None

    async def login(self, ctx: Context) -> None:
        account = ctx.account
        if account is None or not (account.cookies or account.password):
            raise AccountError("没有配置商家账号，无法锁单")
        if account.cookies:
            ctx.fetcher.import_cookies(account.cookies)
            if await self.logged_in(ctx):
                return
        if not (account.username and account.password):
            raise AccountError("保存的登录 Cookie 已失效，请重新粘贴，或填写账号密码")
        page = await ctx.fetcher.get(self.url("login.php"))
        html = page.text
        if any(m in html for m in CAPTCHA_MARKERS):
            raise AccountError("商家登录页有人机验证，不能自动登录。请在浏览器登录后粘贴 Cookie")
        form = find_form(html, has="password")
        if form is None:
            raise ParseError("没有找到商家的登录表单")
        data = form_fields(form)
        user_field = next((n for n in ("username", "email", "loginemail") if n in field_names(form)), "username")
        data[user_field] = account.username
        data["password"] = account.password
        if "rememberme" in field_names(form):
            data["rememberme"] = "on"
        action = urljoin(page.url, form.get("action") or page.url)
        result = await ctx.fetcher.post(action, data)
        target = (result.location or "").casefold()
        if any(m in target for m in TWO_FACTOR_MARKERS) or "/login/challenge" in result.text:
            raise AccountError("账号开启了两步验证，不能自动登录。请在浏览器登录后粘贴 Cookie")
        if not await self.logged_in(ctx):
            raise AccountError("登录失败：账号或密码不正确，或商家限制了自动登录")

    # ordering ---------------------------------------------------------------------------------------------
    async def place_order(self, ctx: Context, product: Product, spec: OrderSpec) -> OrderResult:
        f = ctx.fetcher
        await self.login(ctx)
        await f.get(self.url("cart.php?a=empty"))  # a leftover item would be ordered too

        # 1. add to cart
        added = await f.get(self.add_url(product.key), follow=False)
        if not added.location:
            if any(m in added.text for m in DOMAIN_MARKERS):
                return OrderResult(False, "这个商品要先填写域名，暂不支持自动锁单")
            stock, _ = classify(added)
            return OrderResult(False, "下单时已经缺货" if stock is Stock.OUT else "没有进入下单配置页")
        action = parse_qs(urlsplit(added.location).query).get("a", [""])[0]
        if action == "confproduct":
            await self._pause()
            failed = await self._configure(ctx, added.location, spec)
            if failed:
                return failed
        elif action != "confdomains":
            return OrderResult(False, f"加入购物车后跳到了意外的页面（{urlsplit(added.location).path}）")

        # 2. coupon
        note = ""
        if spec.coupon:
            note = await self._coupon(ctx, spec.coupon)

        # 3. total vs price cap
        cart = await f.get(self.url("cart.php?a=view"))
        total = due_today(cart.text)
        currency = ""
        if spec.max_total is not None:
            if total is None:
                return OrderResult(False, "读不出购物车的应付金额，设置了价格上限，所以没有下单")
            if total > spec.max_total:
                return OrderResult(False, f"应付 {total} 超过价格上限 {spec.max_total}，没有下单")
        price = Price(total, currency) if total is not None else None
        if spec.dry_run:
            await f.get(self.url("cart.php?a=empty"))
            shown = f"，应付 {total}" if total is not None else ""
            message = f"试运行通过：已登录并加入购物车{shown}。{note}没有提交订单，购物车已清空。"
            return OrderResult(True, message, total=price)

        # 4. checkout, stopping at the unpaid invoice
        await self._pause()
        checkout = await f.get(self.url("cart.php?a=checkout"))
        if "login" in urlsplit(checkout.url).path or "rp=/login" in checkout.url:
            raise AccountError("结账时登录已失效")
        if any(m in checkout.text for m in CAPTCHA_MARKERS):
            return OrderResult(False, "结账页有人机验证，不能自动提交，请手动下单")
        form = find_form(checkout.text, form_id="frmCheckout") or find_form(checkout.text, action="a=checkout")
        if form is None:
            return OrderResult(False, "没有找到结账表单")
        names = field_names(form)
        data = form_fields(form)
        if "accepttos" in names:
            if not (ctx.account and ctx.account.accept_tos):
                return OrderResult(False, "商家要求勾选服务条款；账号设置里没有允许代为勾选，所以没有下单")
            data["accepttos"] = "on"
        if "applycredit" in names:
            data["applycredit"] = "0"  # spending account credit would be paying
        for key in [k for k in data if k.startswith("marketingoptin")]:
            data.pop(key)
        data.setdefault("submit", "true")
        done = await f.post(urljoin(checkout.url, form.get("action") or "cart.php?a=checkout"), data)
        return await self._finish(ctx, done, price, note)

    async def _configure(self, ctx: Context, url: str, spec: OrderSpec) -> OrderResult | None:
        page = await ctx.fetcher.get(url)
        form = find_form(page.text, form_id="frmConfigureProduct") or find_form(page.text, has="configure")
        if form is None:
            return OrderResult(False, "没有找到商品配置表单")
        data = form_fields(form)
        names = field_names(form)
        if spec.cycle:
            select = form.find("select", attrs={"name": "billingcycle"})
            if select is not None:
                cycles = [o.get("value", "") for o in select.find_all("option")]
            else:
                cycles = [data.get("billingcycle", "")]
            if spec.cycle not in cycles:
                listed = "、".join(c for c in cycles if c)
                return OrderResult(False, f"这个商品没有「{spec.cycle}」付款周期（可选：{listed}）")
            data["billingcycle"] = spec.cycle
        tag = secrets.token_hex(3)
        defaults = {"hostname": f"vps-{tag}.localdomain", "rootpw": secret_password(),
                    "ns1prefix": "ns1", "ns2prefix": "ns2"}  # fmt: skip
        for key, value in defaults.items():
            if key in names and not data.get(key):
                data[key] = value
        data["configure"] = "true"
        done = await ctx.fetcher.post(urljoin(page.url, form.get("action") or "cart.php?a=confproduct"), data)
        if done.location:
            return None
        errors = page_errors(done.text)
        return OrderResult(False, f"商品配置没有通过：{errors or '商家没有说明原因'}")

    async def _coupon(self, ctx: Context, code: str) -> str:
        view = await ctx.fetcher.get(self.url("cart.php?a=view"))
        form = find_form(view.text, has="promocode")
        if form is None:
            return "购物车页没有优惠码输入框，优惠码未使用。"
        data = {k: v for k, v in form_fields(form).items() if k in ("token", "promocode")}
        data.update({"promocode": code, "validatepromo": "true"})
        result = await ctx.fetcher.post(urljoin(view.url, form.get("action") or "cart.php?a=view"), data)
        errors = "" if result.location else page_errors(result.text)
        return f"优惠码没有生效（{errors}），按原价下单。" if errors else f"已使用优惠码 {code}。"

    async def _finish(self, ctx: Context, done: Response, total: Price | None, note: str) -> OrderResult:
        target = done.location
        if not target:
            errors = page_errors(done.text)
            if errors:
                return OrderResult(False, f"提交订单被拒绝：{errors}")
            return self._from_complete_page(done.text, total, note)
        if match := INVOICE_ID.search(target):
            return self._locked(match.group(1), "", total, note)
        parts = urlsplit(target)
        leaves = parts.hostname and parts.hostname != urlsplit(self.options.base_url).hostname
        if leaves or any(m in target.casefold() for m in PAYMENT_URL_MARKERS):
            return OrderResult(True, f"订单已提交，商家想直接跳到支付页，没有打开。请到客户中心的账单里付款。{note}",
                               self.url("clientarea.php?action=invoices"), total)  # fmt: skip
        page = await ctx.fetcher.get(target)
        return self._from_complete_page(page.text, total, note)

    def _from_complete_page(self, html: str, total: Price | None, note: str) -> OrderResult:
        invoice = INVOICE_ID.search(html)
        order = ORDER_NUMBER.search(visible_soup(html).get_text(" ", strip=True))
        if not invoice and not order:
            return OrderResult(False, "提交后没有看到订单号或账单，请到商家客户中心确认是否下单成功")
        return self._locked(invoice.group(1) if invoice else "", order.group(1) if order else "", total, note)

    def _locked(self, invoice: str, order: str, total: Price | None, note: str) -> OrderResult:
        parts = [f"订单号 {order}" if order else "", f"账单 #{invoice}" if invoice else ""]
        url = self.url(f"viewinvoice.php?id={invoice}") if invoice else self.url("clientarea.php?action=invoices")
        detail = "，".join(p for p in parts if p)
        return OrderResult(True, f"已锁单（{detail}），账单未付款，请尽快付款。{note}".replace("（）", ""), url, total)
