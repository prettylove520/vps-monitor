"""Order locking against a fake WHMCS shop. The key promise: no request ever reaches a payment endpoint."""

from __future__ import annotations

from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from conftest import MemoryChannel
from vpswatch import providers
from vpswatch.domain import Product, Stock, Watch
from vpswatch.errors import AccountError, PaymentRefused
from vpswatch.fetch import Fetcher
from vpswatch.providers import Account, Context, OrderSpec, PaymentGuard
from vpswatch.providers.base import PAYMENT_URL_MARKERS
from vpswatch.providers.whmcs import Whmcs, group_products

BASE = "https://shop.example.com/"
CONFIGURE = """<form id="frmConfigureProduct" method="post" action="cart.php?a=confproduct&i=0">
<input type="hidden" name="token" value="t1"><input type="hidden" name="configure" value="true">
<select name="billingcycle"><option value="monthly" selected>Monthly</option><option value="annually">Annually</option>
</select><input name="hostname" value=""><input name="rootpw" value=""><input type="submit" value="Continue"></form>"""
VIEW = """<form method="post" action="cart.php?a=view"><input type="hidden" name="token" value="t1">
<input name="promocode"><button name="validatepromo" value="Validate">Validate</button></form>
<div id="totalDueToday">${total} USD</div>"""
CHECKOUT = """<form id="frmCheckout" method="post" action="cart.php?a=checkout"><input type="hidden" name="token"
value="t1"><input type="hidden" name="submit" value="true"><input type="radio" name="paymentmethod" value="paypal"
checked><input type="radio" name="paymentmethod" value="stripe"><input type="checkbox" name="applycredit" value="1"
checked>{tos}<input type="checkbox" name="marketingoptin" value="1" checked></form>"""
TOS = '<input type="checkbox" name="accepttos" id="accepttos">'
LOGIN = """<form method="post" action="index.php?rp=/login"><input type="hidden" name="token" value="t0">
<input name="username"><input type="password" name="password">{captcha}</form>"""


class Shop:
    """Just enough WHMCS: login, cart, configure, coupon, checkout. Records every request."""

    def __init__(self, *, total: str = "5.00", tos: bool = False, captcha: bool = False, after_checkout: str = ""):
        self.total = total
        self.tos = tos
        self.captcha = captcha
        self.after_checkout = after_checkout or f"{BASE}viewinvoice.php?id=777"
        self.logged_in = False
        self.cart: list[str] = []
        self.requests: list[tuple[str, str, dict[str, list[str]]]] = []
        self.coupon = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode()) if request.method == "POST" else {}
        self.requests.append((request.method, str(request.url), form))
        url = urlsplit(str(request.url))
        query = parse_qs(url.query)
        a = query.get("a", [""])[0]
        authed = self.logged_in or request.headers.get("cookie", "").find("WHMCSsession=ok") >= 0
        if url.path == "/clientarea.php":
            if not authed:
                return httpx.Response(302, headers={"location": f"{BASE}index.php?rp=/login"})
            return httpx.Response(200, text='<a href="logout.php">Logout</a>')
        if url.path == "/login.php" or query.get("rp") == ["/login"] and request.method == "GET":
            captcha = '<div class="g-recaptcha"></div>' if self.captcha else ""
            return httpx.Response(200, text=LOGIN.format(captcha=captcha))
        if query.get("rp") == ["/login"]:
            if form.get("username") == ["me@example.com"] and form.get("password") == ["right"]:
                self.logged_in = True
                return httpx.Response(302, headers={"location": f"{BASE}clientarea.php",
                                                    "set-cookie": "WHMCSsession=ok; path=/"})  # fmt: skip
            return httpx.Response(200, text=LOGIN.format(captcha="") + '<div class="alert-danger">Login failed</div>')
        if url.path == "/cart.php" and a == "empty":
            self.cart.clear()
            return httpx.Response(200, text="empty")
        if url.path == "/cart.php" and a == "add":
            self.cart.append(query["pid"][0])
            return httpx.Response(302, headers={"location": f"{BASE}cart.php?a=confproduct&i=0"})
        if url.path == "/cart.php" and a == "confproduct":
            if request.method == "POST":
                return httpx.Response(302, headers={"location": f"{BASE}cart.php?a=confdomains"})
            return httpx.Response(200, text=CONFIGURE)
        if url.path == "/cart.php" and a == "view":
            if request.method == "POST":
                self.coupon = form.get("promocode", [""])[0]
                return httpx.Response(302, headers={"location": f"{BASE}cart.php?a=view"})
            return httpx.Response(200, text=VIEW.replace("${total}", "$" + self.total))
        if url.path == "/cart.php" and a == "checkout":
            if request.method == "POST":
                return httpx.Response(302, headers={"location": self.after_checkout})
            return httpx.Response(200, text=CHECKOUT.format(tos=TOS if self.tos else ""))
        if url.path == "/cart.php" and a == "complete":
            return httpx.Response(200, text="<p>Your Order Number is: 4242</p>")
        return httpx.Response(404)

    def paid(self) -> list[str]:
        return [u for _, u, _ in self.requests if any(m in u.casefold() for m in PAYMENT_URL_MARKERS)]

    def posts(self, action: str) -> list[dict[str, list[str]]]:
        return [f for m, u, f in self.requests if m == "POST" and f"a={action}" in u]


@pytest.fixture(autouse=True)
def no_gap(monkeypatch):
    monkeypatch.setattr(Whmcs, "REQUEST_GAP", 0)


def guarded(shop: Shop, account: Account | None = None) -> Context:
    fetcher = Fetcher(transport=httpx.MockTransport(shop), check_public=False)
    account = account or Account("me@example.com", "right")
    return Context(PaymentGuard(fetcher), account)  # type: ignore[arg-type]


def whmcs() -> Whmcs:
    return providers.create("whmcs", {"base_url": BASE, "products": [{"pid": 12, "name": "Tiny"}]})  # type: ignore


PRODUCT = Product("12", "Tiny", f"{BASE}cart.php?a=add&pid=12", Stock.IN)


async def test_locks_order_and_never_touches_payment():
    shop = Shop()
    result = await whmcs().place_order(guarded(shop), PRODUCT, OrderSpec(cycle="annually", coupon="SAVE"))
    assert result.ok, result.message
    assert "账单 #777" in result.message and "未付款" in result.message
    assert result.invoice_url == f"{BASE}viewinvoice.php?id=777"
    assert result.total is not None and result.total.amount == Decimal("5.00")
    assert shop.paid() == []  # the invoice link is reported, never opened
    configure = shop.posts("confproduct")[0]
    assert configure["billingcycle"] == ["annually"] and configure["hostname"][0] and configure["rootpw"][0]
    checkout = shop.posts("checkout")[0]
    assert checkout["applycredit"] == ["0"]  # credit is never spent
    assert "marketingoptin" not in checkout
    assert shop.coupon == "SAVE"


async def test_price_cap_stops_before_checkout():
    shop = Shop(total="12.00")
    result = await whmcs().place_order(guarded(shop), PRODUCT, OrderSpec(max_total=Decimal("10")))
    assert not result.ok and "超过价格上限" in result.message
    assert shop.posts("checkout") == []


async def test_terms_need_owner_permission():
    shop = Shop(tos=True)
    result = await whmcs().place_order(guarded(shop), PRODUCT, OrderSpec())
    assert not result.ok and "服务条款" in result.message
    assert shop.posts("checkout") == []
    shop = Shop(tos=True)
    result = await whmcs().place_order(guarded(shop, Account("me@example.com", "right", accept_tos=True)), PRODUCT,
                                       OrderSpec())  # fmt: skip
    assert result.ok and shop.posts("checkout")[0]["accepttos"] == ["on"]


async def test_redirect_to_gateway_is_not_followed():
    shop = Shop(after_checkout=f"{BASE}modules/gateways/paypal.php?invoice=777")
    result = await whmcs().place_order(guarded(shop), PRODUCT, OrderSpec())
    assert result.ok and "clientarea.php?action=invoices" in result.invoice_url
    assert shop.paid() == []


async def test_complete_page_order_number():
    shop = Shop(after_checkout=f"{BASE}cart.php?a=complete")
    result = await whmcs().place_order(guarded(shop), PRODUCT, OrderSpec())
    assert result.ok and "订单号 4242" in result.message


async def test_dry_run_empties_cart_and_submits_nothing():
    shop = Shop()
    result = await whmcs().place_order(guarded(shop), PRODUCT, OrderSpec(dry_run=True))
    assert result.ok and "试运行" in result.message
    assert shop.posts("checkout") == [] and shop.cart == []


async def test_login_errors():
    with pytest.raises(AccountError, match="人机验证"):
        await whmcs().login(guarded(Shop(captcha=True)))
    with pytest.raises(AccountError, match="登录失败"):
        await whmcs().login(guarded(Shop(), Account("me@example.com", "wrong")))
    with pytest.raises(AccountError, match="没有配置"):
        await whmcs().login(guarded(Shop(), Account()))


async def test_saved_cookies_skip_password_login():
    shop = Shop()
    account = Account(cookies=[{"name": "WHMCSsession", "value": "ok", "domain": "shop.example.com", "path": "/"}])
    await whmcs().login(guarded(shop, account))
    assert not shop.posts("") and all("rp=/login" not in u for _, u, _ in shop.requests)


async def test_guard_refuses_payment():
    fetcher = Fetcher(transport=httpx.MockTransport(lambda r: httpx.Response(200)), check_public=False)
    guard = PaymentGuard(fetcher)
    for url in (f"{BASE}creditcard.php?invoiceid=1", f"{BASE}viewinvoice.php?id=1", f"{BASE}modules/gateways/x.php"):
        with pytest.raises(PaymentRefused):
            await guard.get(url)
    with pytest.raises(PaymentRefused):
        await guard.post(f"{BASE}cart.php?a=checkout", {"applycredit": "1"})
    with pytest.raises(PaymentRefused):
        await guard.post(f"{BASE}cart.php?a=checkout", {"ccnumber": "4111"})
    redirecting = PaymentGuard(Fetcher(transport=httpx.MockTransport(
        lambda r: httpx.Response(302, headers={"location": f"{BASE}creditcard.php"})), check_public=False))  # fmt: skip
    with pytest.raises(PaymentRefused):
        await redirecting.get(f"{BASE}cart.php?a=view")


def test_group_discovery_parsing():
    html = """<div id="product1"><header><span id="product1-name">Tiny KVM</span></header>
    <a href="cart.php?a=add&amp;pid=12">Order Now</a></div>
    <div><h3>Big KVM</h3><a href="/store/cart.php?a=add&pid=13">Order</a></div>"""
    assert group_products(html) == [(12, "Tiny KVM"), (13, "Big KVM")]


async def test_catalog_with_group():
    def handler(request: httpx.Request) -> httpx.Response:
        if "gid=4" in str(request.url):
            return httpx.Response(200, text='<div><h3>Tiny</h3><a href="cart.php?a=add&pid=12">Order</a></div>')
        return httpx.Response(302, headers={"location": f"{BASE}cart.php?a=confproduct&i=0"})

    provider = providers.create("whmcs", {"base_url": BASE, "groups": [4]})
    products = await provider.catalog(Context(Fetcher(transport=httpx.MockTransport(handler), check_public=False)))
    assert [(p.key, p.name, p.stock) for p in products] == [("12", "Tiny", Stock.IN)]


# service level: restock -> auto order -> notification -------------------------------------------------------
async def test_restock_auto_orders_with_saved_account(tmp_path, clock):
    from vpswatch.config import Settings
    from vpswatch.services import Services

    shop = Shop()
    services = Services.build(
        Settings(data_dir=tmp_path, cookie_secure=False, host_spacing=0),
        fetcher_factory=lambda proxy: Fetcher(transport=httpx.MockTransport(shop), check_public=False),
        clock=clock,
        background=False,
    )
    try:
        repo = services.repo
        repo.create_channel("memory", "m", {}, [], True)
        site_id = repo.create_site("Shop", "whmcs", {"base_url": BASE, "products": [{"pid": 12, "name": "Tiny"}]}, 60)
        repo.create_watch(Watch(0, site_id, "any", auto_order=True, max_price=Decimal("10")))
        repo.save_account(site_id, Account("me@example.com", "right"), clock())

        await services.engine.check_now(site_id)
        await services.engine.wait_idle()
        await services.outbox.deliver_due()

        orders = repo.list_orders()
        assert [o["status"] for o in orders] == ["locked"]
        assert orders[0]["invoice_url"].endswith("viewinvoice.php?id=777") and orders[0]["total"] == "5.00"
        titles = [e.title for e in MemoryChannel.sent]
        assert "补货：Tiny" in titles and "已锁单，请尽快付款：Tiny" in titles
        assert shop.paid() == []
        info = repo.account_info(site_id)
        assert info and info["status"] == "ok" and info["has_cookies"]  # session kept for next time

        # max_orders=1: the next restock alerts but does not order again
        clock.now += 120
        repo.save_watch_state(repo.list_watches()[0].id, {})
        await services.engine.check_now(site_id)
        await services.engine.wait_idle()
        assert len(repo.list_orders()) == 1
    finally:
        services.close()


async def test_order_without_account_fails_cleanly(services):
    site_id = services.repo.create_site("Shop", "whmcs", {"base_url": BASE, "products": [{"pid": 12}]}, 60)
    site = services.repo.get_site(site_id)
    watch_id = services.repo.create_watch(Watch(0, site_id, "any", auto_order=True))
    watch = services.repo.get_watch(watch_id)
    result = await services.orders.place(site, whmcs(), watch, PRODUCT)
    assert result is not None and not result.ok and "没有配置商家账号" in result.message
    assert services.repo.list_orders()[0]["status"] == "failed"
