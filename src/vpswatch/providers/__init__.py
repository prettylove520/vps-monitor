"""Built-in providers register themselves on import."""

from . import html, jsonapi, whmcs  # noqa: F401
from .base import Context, Options, Orderer, OrderResult, OrderSpec, Provider, ProviderMeta
from .registry import all_meta, create, describe, get, register

__all__ = [
    "Context", "Options", "OrderResult", "OrderSpec", "Orderer", "Provider", "ProviderMeta",
    "all_meta", "create", "describe", "get", "register",
]  # fmt: skip
