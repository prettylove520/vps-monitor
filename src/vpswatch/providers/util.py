from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from bs4 import BeautifulSoup

from ..fetch import check_url

_NUMBER = re.compile(r"\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?")


def https_url(value: str) -> str:
    check_url(value)
    return value.strip()


def parse_money(text: str) -> Decimal | None:
    """First amount in a price text: "€4.99", "1,234.50 USD", "49,00 EUR" -> Decimal."""
    match = _NUMBER.search(text or "")
    if not match:
        return None
    raw = match.group()
    tail = re.search(r"[.,](\d{1,2})$", raw)
    whole, frac = (raw[: tail.start()], tail.group(1)) if tail else (raw, "0")
    return Decimal(f"{re.sub(r'[.,]', '', whole)}.{frac}")


def to_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float | Decimal):
        number = Decimal(str(value))
    elif isinstance(value, str):
        return parse_money(value)
    else:
        return None
    try:
        return number if number.is_finite() else None
    except InvalidOperation:
        return None


def visible_soup(html: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "template", "noscript"]):
        tag.decompose()
    return soup
