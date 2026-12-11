"""Snapshot merging and change detection. Pure functions."""

from __future__ import annotations

from ..domain import Change, ChangeKind, Product, Stock
from ..errors import ParseError


def check_unique(products: list[Product]) -> None:
    seen: set[str] = set()
    for p in products:
        if p.key in seen:
            raise ParseError(f"商品标识重复：{p.key}")
        seen.add(p.key)


def carry_forward(previous: dict[str, Product] | None, current: list[Product]) -> list[Product]:
    """A product whose stock could not be read keeps its last known stock, so a glitch is no restock."""
    if not previous:
        return list(current)
    merged = []
    for product in current:
        old = previous.get(product.key)
        if product.stock is Stock.UNKNOWN and old is not None and old.stock is not Stock.UNKNOWN:
            product = product.replace(stock=old.stock)
        merged.append(product)
    return merged


def diff(previous: dict[str, Product] | None, current: list[Product]) -> list[Change]:
    """Changes since the last snapshot. The first snapshot is a baseline and has none."""
    if previous is None:
        return []
    changes: list[Change] = []
    keys = set()
    for product in current:
        keys.add(product.key)
        old = previous.get(product.key)
        if old is None:
            changes.append(Change(ChangeKind.NEW, product))
            continue
        if old.stock is Stock.OUT and product.stock is Stock.IN:
            changes.append(Change(ChangeKind.RESTOCK, product))
        elif old.stock is Stock.IN and product.stock is Stock.OUT:
            changes.append(Change(ChangeKind.SOLDOUT, product))
        if old.lowest is not None and product.lowest is not None and old.lowest != product.lowest:
            changes.append(Change(ChangeKind.PRICE, product))
    changes.extend(Change(ChangeKind.REMOVED, old) for key, old in previous.items() if key not in keys)
    return changes
