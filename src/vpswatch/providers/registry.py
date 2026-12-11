from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from ..errors import ConfigError
from .base import Provider, ProviderMeta

_REGISTRY: dict[str, type[Provider]] = {}


def register(cls: type[Provider]) -> type[Provider]:
    kind = cls.meta.kind
    if kind in _REGISTRY and _REGISTRY[kind] is not cls:
        raise RuntimeError(f"provider {kind} registered twice")
    _REGISTRY[kind] = cls
    return cls


def get(kind: str) -> type[Provider]:
    try:
        return _REGISTRY[kind]
    except KeyError:
        raise ConfigError(f"不支持的商家类型：{kind}") from None


def create(kind: str, options: dict[str, Any]) -> Provider:
    cls = get(kind)
    try:
        return cls(cls.meta.options.model_validate(options))
    except ValidationError as error:
        raise ConfigError(validation_message(error)) from None


def all_meta() -> list[ProviderMeta]:
    return [cls.meta for cls in _REGISTRY.values()]


def describe(meta: ProviderMeta) -> dict[str, Any]:
    return {
        "kind": meta.kind,
        "label": meta.label,
        "description": meta.description,
        "default_interval": meta.default_interval,
        "min_interval": meta.min_interval,
        "can_order": meta.can_order,
        "schema": meta.options.model_json_schema(),
    }


def validation_message(error: ValidationError) -> str:
    parts = []
    for item in error.errors()[:3]:
        where = ".".join(str(x) for x in item["loc"])
        message = str(item["msg"]).removeprefix("Value error, ")
        parts.append(f"{where}：{message}" if where else message)
    return "参数不正确：" + "；".join(parts)
