from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LoginIn(Body):
    password: str = Field(max_length=300)


class PreviewIn(Body):
    provider: str = Field(max_length=40)
    options: dict[str, Any]
    proxy: str = Field(default="", max_length=500)
    site_id: int | None = Field(default=None, description="代理留空时沿用该站点已保存的代理")


class DetectIn(Body):
    url: str = Field(min_length=1, max_length=2000)
    proxy: str = Field(default="", max_length=500)


class SiteIn(Body):
    name: str = Field(min_length=1, max_length=60)
    provider: str = Field(max_length=40)
    options: dict[str, Any]
    interval: int | None = Field(default=None, ge=1, le=86400)
    proxy: str | None = Field(default=None, max_length=500, description="None 保持不变，空字符串清除")
    enabled: bool = True


class WatchIn(Body):
    site_id: int
    name: str = Field(min_length=1, max_length=60)
    product_keys: list[str] = Field(default_factory=list, max_length=50)
    name_contains: str = Field(default="", max_length=100)
    max_price: Decimal | None = Field(default=None, ge=0, le=1_000_000)
    currency: str = Field(default="", max_length=8)
    cycle: str = Field(default="", max_length=30)
    auto_order: bool = False
    coupon: str = Field(default="", max_length=60)
    max_orders: int = Field(default=1, ge=1, le=5)
    enabled: bool = True


class ChannelIn(Body):
    kind: str = Field(max_length=30)
    name: str = Field(min_length=1, max_length=60)
    config: dict[str, Any] | None = Field(default=None, description="修改时 None 表示保持原配置")
    events: list[str] = Field(default_factory=list, description="空表示接收全部事件")
    enabled: bool = True


class AccountIn(Body):
    username: str = Field(default="", max_length=200)
    password: str | None = Field(default=None, max_length=300, description="None 保持不变，空字符串清除")
    cookies: str | None = Field(
        default=None, max_length=8000, description="浏览器里复制的 Cookie 头（name=value; ...），None 保持不变"
    )
    accept_tos: bool = False


class OrderTestIn(Body):
    product_key: str = Field(min_length=1, max_length=100)
