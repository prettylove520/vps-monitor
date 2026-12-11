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


def form_fields(form: Any) -> dict[str, str]:
    """What a browser would submit for a <form> left at its defaults (no JavaScript, no submit button)."""
    data: dict[str, str] = {}
    radios: dict[str, str] = {}
    for tag in form.find_all(["input", "select", "textarea"]):
        name = tag.get("name")
        if not name or tag.has_attr("disabled"):
            continue
        if tag.name == "select":
            options = tag.find_all("option")
            chosen = next((o for o in options if o.has_attr("selected")), options[0] if options else None)
            if chosen is not None:
                data[name] = chosen.get("value", chosen.get_text(strip=True))
            continue
        if tag.name == "textarea":
            data[name] = tag.get_text()
            continue
        kind = (tag.get("type") or "text").lower()
        if kind in ("submit", "button", "image", "file", "reset"):
            continue
        if kind == "radio":
            if tag.has_attr("checked"):
                data[name] = tag.get("value", "on")
            else:
                radios.setdefault(name, tag.get("value", "on"))
            continue
        if kind == "checkbox":
            if tag.has_attr("checked"):
                data[name] = tag.get("value", "on")
            continue
        data[name] = tag.get("value", "")
    for name, value in radios.items():
        data.setdefault(name, value)  # browsers send nothing, but WHMCS radios always have one picked
    return data


def field_names(form: Any) -> set[str]:
    return {t.get("name") for t in form.find_all(["input", "select", "textarea"]) if t.get("name")}
