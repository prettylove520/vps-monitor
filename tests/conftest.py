from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

import httpx
import pytest

from vpswatch.config import Settings
from vpswatch.domain import Event, Product
from vpswatch.fetch import Fetcher
from vpswatch.notify import Channel, NotifyError, register_channel
from vpswatch.notify.channels import ChannelConfig
from vpswatch.providers import Context, Options, Provider, ProviderMeta, register
from vpswatch.services import Services


class FakeOptions(Options):
    url: str = "https://shop.example.com/"

    def host(self) -> str:
        return "shop.example.com"


@register
class FakeProvider(Provider):
    """Returns whatever the test puts into `result`."""

    meta = ProviderMeta(kind="fake", label="测试商家", description="", options=FakeOptions, min_interval=1)
    result: ClassVar[list[Product] | Exception] = []

    async def catalog(self, ctx: Context) -> list[Product]:
        if isinstance(FakeProvider.result, Exception):
            raise FakeProvider.result
        return list(FakeProvider.result)


@register_channel
class MemoryChannel(Channel):
    kind, label = "memory", "内存"
    sent: ClassVar[list[Event]] = []
    fail: ClassVar[bool] = False

    class Config(ChannelConfig):
        name: str = ""

    async def send(self, event: Event, client: httpx.AsyncClient) -> None:
        if MemoryChannel.fail:
            raise NotifyError("HTTP 500")
        MemoryChannel.sent.append(event)


class Clock:
    def __init__(self, now: float = 1_800_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def reset_fakes() -> None:
    FakeProvider.result = []
    MemoryChannel.sent = []
    MemoryChannel.fail = False


def mock_fetcher(handler: Callable[[httpx.Request], httpx.Response]) -> Callable[[str], Fetcher]:
    return lambda proxy: Fetcher(transport=httpx.MockTransport(handler), check_public=False)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def services(tmp_path: Any, clock: Clock) -> Services:
    settings = Settings(data_dir=tmp_path, cookie_secure=False, host_spacing=0)
    built = Services.build(
        settings,
        fetcher_factory=mock_fetcher(lambda r: httpx.Response(404)),
        clock=clock,
        background=False,
    )
    yield built
    built.close()
