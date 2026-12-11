"""Notification channels. Error messages carry status codes only: request URLs may contain tokens."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ..domain import EVENT_KINDS, Event
from ..errors import ConfigError, VpsWatchError
from ..fetch import check_url
from ..providers.registry import validation_message


class NotifyError(VpsWatchError):
    pass


class ChannelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Channel(ABC):
    kind: ClassVar[str]
    label: ClassVar[str]
    Config: ClassVar[type[ChannelConfig]]

    def __init__(self, config: ChannelConfig):
        self.config = config

    @abstractmethod
    async def send(self, event: Event, client: httpx.AsyncClient) -> None: ...


_CHANNELS: dict[str, type[Channel]] = {}


def register_channel(cls: type[Channel]) -> type[Channel]:
    _CHANNELS[cls.kind] = cls
    return cls


def create_channel(kind: str, config: dict[str, Any]) -> Channel:
    cls = _CHANNELS.get(kind)
    if cls is None:
        raise ConfigError(f"不支持的通知渠道：{kind}")
    try:
        return cls(cls.Config.model_validate(config))
    except ValidationError as error:
        raise ConfigError(validation_message(error)) from None


def all_kinds() -> list[dict[str, Any]]:
    return [{"kind": c.kind, "label": c.label, "schema": c.Config.model_json_schema()} for c in _CHANNELS.values()]


def check_events(events: list[str]) -> list[str]:
    unknown = [e for e in events if e not in EVENT_KINDS]
    if unknown:
        raise ConfigError(f"未知的事件类型：{', '.join(unknown)}")
    return events


async def _post(client: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
    try:
        response = await client.post(url, **kwargs)
    except httpx.HTTPError as error:
        raise NotifyError(f"网络错误：{type(error).__name__}") from None
    if response.status_code >= 300:
        raise NotifyError(f"HTTP {response.status_code}")
    return response


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        raise NotifyError("返回内容不是 JSON") from None
    return data if isinstance(data, dict) else {}


@register_channel
class Telegram(Channel):
    kind, label = "telegram", "Telegram"

    class Config(ChannelConfig):
        bot_token: str = Field(
            title="Bot Token", pattern=r"^\d{5,}:[A-Za-z0-9_-]{30,}$", description="@BotFather 给的 Token"
        )
        chat_id: str = Field(title="Chat ID", pattern=r"^-?\d{1,20}$|^@\w{5,}$")

    config: Config

    async def send(self, event: Event, client: httpx.AsyncClient) -> None:
        url = f"https://api.telegram.org/bot{self.config.bot_token}/sendMessage"
        body = {"chat_id": self.config.chat_id, "text": event.text[:4000], "disable_web_page_preview": True}
        if not _json(await _post(client, url, json=body)).get("ok"):
            raise NotifyError("Telegram 拒绝了消息")


@register_channel
class Bark(Channel):
    kind, label = "bark", "Bark（iOS）"

    class Config(ChannelConfig):
        server: str = Field(title="服务器", default="https://api.day.app")
        device_key: str = Field(title="设备 Key", pattern=r"^[A-Za-z0-9]{10,64}$")
        sound: str = Field(title="紧急提醒铃声", default="alarm", max_length=40)

        @field_validator("server")
        @classmethod
        def check_server(cls, value: str) -> str:
            check_url(value)
            return value.rstrip("/")

    config: Config

    async def send(self, event: Event, client: httpx.AsyncClient) -> None:
        body = {"device_key": self.config.device_key, "title": event.title, "body": event.body[:2000],
                "group": "vpswatch", "level": "critical" if event.urgent else "active"}  # fmt: skip
        if event.url:
            body["url"] = event.url
        if event.urgent:
            body |= {"sound": self.config.sound, "volume": 8}
        if _json(await _post(client, f"{self.config.server}/push", json=body)).get("code") != 200:
            raise NotifyError("Bark 拒绝了消息")


@register_channel
class ServerChan(Channel):
    kind, label = "serverchan", "Server 酱（微信）"

    class Config(ChannelConfig):
        send_key: str = Field(title="SendKey", pattern=r"^[A-Za-z0-9]{10,80}$")

    config: Config

    async def send(self, event: Event, client: httpx.AsyncClient) -> None:
        url = f"https://sctapi.ftqq.com/{self.config.send_key}.send"
        body = event.body + (f"\n\n[打开链接]({event.url})" if event.url else "")
        if _json(await _post(client, url, data={"title": event.title[:32], "desp": body})).get("code") != 0:
            raise NotifyError("Server 酱拒绝了消息")


@register_channel
class Webhook(Channel):
    kind, label = "webhook", "Webhook（JSON）"

    class Config(ChannelConfig):
        url: str = Field(title="接收地址", description="HTTPS 地址，收到事件的 JSON")

        @field_validator("url")
        @classmethod
        def check_target(cls, value: str) -> str:
            check_url(value)
            return value

    config: Config

    async def send(self, event: Event, client: httpx.AsyncClient) -> None:
        await _post(client, self.config.url, json=event.to_dict())
