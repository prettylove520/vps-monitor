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
from ..fetch import Fetcher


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
class Context:
    fetcher: Fetcher
    session: dict[str, Any] | None = None  # merchant cookies once accounts exist (M3)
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
    """Optional mixin. Contract: create an unpaid order or invoice and stop. Never call a payment endpoint."""

    @abstractmethod
    async def place_order(self, ctx: Context, product: Product, spec: OrderSpec) -> OrderResult: ...
