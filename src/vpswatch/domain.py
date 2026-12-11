"""Domain model shared by providers, the engine, storage and the API. No I/O here."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any


class Stock(StrEnum):
    IN = "in_stock"
    OUT = "out_of_stock"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Price:
    amount: Decimal
    currency: str = ""
    cycle: str = ""  # monthly, annually ... as the shop names it

    def to_dict(self) -> dict[str, str]:
        return {"amount": str(self.amount), "currency": self.currency, "cycle": self.cycle}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Price:
        return cls(Decimal(data["amount"]), data.get("currency", ""), data.get("cycle", ""))

    def __str__(self) -> str:
        return " ".join(x for x in (str(self.amount), self.currency, self.cycle and f"/ {self.cycle}") if x)


@dataclass(frozen=True)
class Product:
    key: str  # stable and unique within a site: pid, SKU ...
    name: str
    url: str
    stock: Stock
    prices: tuple[Price, ...] = ()
    quantity: int | None = None
    group: str = ""
    note: str = ""

    def replace(self, **changes: Any) -> Product:
        return dataclasses.replace(self, **changes)

    @property
    def lowest(self) -> Decimal | None:
        return min((p.amount for p in self.prices), default=None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "url": self.url,
            "stock": self.stock.value,
            "prices": [p.to_dict() for p in self.prices],
            "quantity": self.quantity,
            "group": self.group,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Product:
        return cls(
            key=data["key"],
            name=data["name"],
            url=data["url"],
            stock=Stock(data["stock"]),
            prices=tuple(Price.from_dict(p) for p in data.get("prices", ())),
            quantity=data.get("quantity"),
            group=data.get("group", ""),
            note=data.get("note", ""),
        )


class ChangeKind(StrEnum):
    NEW = "new"
    REMOVED = "removed"
    RESTOCK = "restock"
    SOLDOUT = "soldout"
    PRICE = "price"


@dataclass(frozen=True)
class Change:
    kind: ChangeKind
    product: Product


@dataclass(frozen=True)
class Site:
    id: int
    name: str
    provider: str
    options: dict[str, Any]
    interval: int
    proxy: str = ""
    enabled: bool = True
    status: str = "pending"  # pending, ok, error, blocked
    failures: int = 0
    alerted: bool = False
    last_error: str = ""
    last_check: float | None = None
    next_check: float = 0.0
    revision: int = 1


@dataclass(frozen=True)
class Watch:
    """A rule over one site's products. A product "hits" when it is in stock and matches."""

    id: int
    site_id: int
    name: str
    product_keys: tuple[str, ...] = ()  # empty: any product
    name_contains: str = ""
    max_price: Decimal | None = None
    currency: str = ""
    cycle: str = ""
    auto_order: bool = False
    coupon: str = ""
    max_orders: int = 1
    enabled: bool = True

    def matches(self, product: Product) -> bool:
        if self.product_keys and product.key not in self.product_keys:
            return False
        if self.name_contains and self.name_contains.casefold() not in product.name.casefold():
            return False
        if self.max_price is None or not product.prices:
            return True  # nothing to compare: the alert says the page gave no price
        return any(self._price_ok(p) for p in product.prices)

    def hits(self, product: Product) -> bool:
        return product.stock is Stock.IN and self.matches(product)

    def _price_ok(self, price: Price) -> bool:
        if self.currency and price.currency and price.currency.upper() != self.currency.upper():
            return False
        if self.cycle and price.cycle and price.cycle != self.cycle:
            return False
        return self.max_price is not None and price.amount <= self.max_price

    def rule(self) -> dict[str, Any]:
        return {
            "product_keys": list(self.product_keys),
            "name_contains": self.name_contains,
            "max_price": None if self.max_price is None else str(self.max_price),
            "currency": self.currency,
            "cycle": self.cycle,
            "auto_order": self.auto_order,
            "coupon": self.coupon,
            "max_orders": self.max_orders,
        }

    @classmethod
    def from_rule(cls, id: int, site_id: int, name: str, enabled: bool, rule: dict[str, Any]) -> Watch:
        price = rule.get("max_price")
        return cls(
            id=id,
            site_id=site_id,
            name=name,
            enabled=bool(enabled),
            product_keys=tuple(rule.get("product_keys", ())),
            name_contains=rule.get("name_contains", ""),
            max_price=None if price is None else Decimal(price),
            currency=rule.get("currency", ""),
            cycle=rule.get("cycle", ""),
            auto_order=bool(rule.get("auto_order", False)),
            coupon=rule.get("coupon", ""),
            max_orders=int(rule.get("max_orders", 1)),
        )


EVENT_KINDS = ("restock", "order", "site_error", "site_recovered", "test")


@dataclass(frozen=True)
class Event:
    kind: str
    title: str
    body: str
    url: str = ""
    urgent: bool = False
    created: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Event:
        return cls(**data)

    @property
    def text(self) -> str:
        return "\n".join(x for x in (self.title, self.body, self.url) if x)
