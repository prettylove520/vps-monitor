"""Provider contract.

A provider turns one site's configuration into a list of products. It never decides about alerts, retries or
notifications; it only reports what the shop shows, or raises an error from errors.py.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict

from ..domain import Price, Product
from ..errors import PaymentRefused
from ..fetch import Fetcher, Response


class Options(BaseModel):
    """Provider parameters. The JSON schema of the subclass drives the settings form in the web UI."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    def host(self) -> str:
        """Host polled by this site; the engine spaces requests per host."""
        raise NotImplementedError


@dataclass(frozen=True)
class ProviderMeta:
    kind: str
    label: str
    description: str
    options: type[Options]
    default_interval: int = 60
    min_interval: int = 30
    can_order: bool = False


@dataclass
class Account:
    """A merchant login used only for locking orders. Stored encrypted; the password never leaves the server."""

    username: str = ""
    password: str = ""
    cookies: list[dict[str, str]] = field(default_factory=list)
    accept_tos: bool = False  # the owner allowed ticking the shop's terms-of-service box at checkout

    def to_dict(self) -> dict[str, Any]:
        return {"username": self.username, "password": self.password, "cookies": self.cookies,
                "accept_tos": self.accept_tos}  # fmt: skip

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Account:
        return cls(data.get("username", ""), data.get("password", ""), list(data.get("cookies", [])),
                   bool(data.get("accept_tos", False)))  # fmt: skip


@dataclass
class Context:
    fetcher: Fetcher
    account: Account | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class Provider(ABC):
    meta: ClassVar[ProviderMeta]

    def __init__(self, options: Options):
        self.options = options

    @abstractmethod
    async def catalog(self, ctx: Context) -> list[Product]:
        """Products currently offered. Keys must be unique and stable."""

    def order_url(self, product: Product) -> str:
        """Link put into notifications."""
        return product.url


@dataclass(frozen=True)
class OrderSpec:
    cycle: str = ""
    coupon: str = ""
    max_total: Decimal | None = None
    dry_run: bool = False


@dataclass(frozen=True)
class OrderResult:
    ok: bool
    message: str
    invoice_url: str = ""
    total: Price | None = None


class Orderer(ABC):
    """Optional mixin. Contract: create an unpaid order or invoice and stop. Never call a payment endpoint.

    The order service hands an Orderer a PaymentGuard instead of the plain fetcher, so a mistake here fails loudly
    instead of paying.
    """

    @abstractmethod
    async def login(self, ctx: Context) -> None:
        """Make ctx.fetcher logged in, from saved cookies or the password. Raise AccountError when impossible."""

    @abstractmethod
    async def logged_in(self, ctx: Context) -> bool:
        """Whether the cookies in ctx.fetcher are still a live session."""

    @abstractmethod
    async def place_order(self, ctx: Context, product: Product, spec: OrderSpec) -> OrderResult: ...


# Anything that moves money. Checked against every URL (path and query) an Orderer requests.
PAYMENT_URL_MARKERS = (
    "creditcard.php", "/modules/gateways/", "viewinvoice.php", "applycredit", "makepayment", "dopayment",
    "a=pay", "/pay/", "/checkout/pay", "paypal.com", "stripe.com", "alipay", "/payment/",
)  # fmt: skip
# Form fields that would spend account credit or carry card data.
PAYMENT_FIELDS = ("ccnumber", "cardnum", "cccvv", "cardcvv", "ccexpirydate", "creditcard")


class PaymentGuard:
    """Wraps a Fetcher for ordering: refuses payment URLs and any form that applies credit or carries a card."""

    def __init__(self, fetcher: Fetcher):
        self._fetcher = fetcher
        self.requests: list[tuple[str, str]] = []  # (method, url), for tests and logs

    def _check(self, method: str, url: str, data: dict[str, str] | None = None) -> None:
        low = url.casefold()
        if any(marker in low for marker in PAYMENT_URL_MARKERS):
            raise PaymentRefused(f"锁单流程试图访问付款地址，已拦截：{url}")
        for key, value in (data or {}).items():
            k = key.casefold()
            if any(f in k for f in PAYMENT_FIELDS):
                raise PaymentRefused("锁单表单里出现了银行卡字段，已拦截")
            if "applycredit" in k and str(value).strip() not in ("", "0", "false", "off"):
                raise PaymentRefused("锁单表单试图使用账户余额抵扣，已拦截")
        self.requests.append((method, url))

    async def get(self, url: str, *, follow: bool = True, headers: dict[str, str] | None = None) -> Response:
        self._check("GET", url)
        response = await self._fetcher.get(url, follow=False, headers=headers)
        hops = 0
        while follow and response.location and hops < 5:  # follow by hand so every hop is checked
            self._check("GET", response.location)
            response = await self._fetcher.get(response.location, follow=False, headers=headers)
            hops += 1
        return response

    async def post(self, url: str, data: dict[str, str], *, headers: dict[str, str] | None = None) -> Response:
        self._check("POST", url, data)
        return await self._fetcher.post(url, data, follow=False, headers=headers)

    def export_cookies(self) -> list[dict[str, str]]:
        return self._fetcher.export_cookies()

    def import_cookies(self, cookies: list[dict[str, str]]) -> None:
        self._fetcher.import_cookies(cookies)
