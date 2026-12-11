"""Transactional outbox: publish() only writes rows; a loop delivers them with retries."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import replace

import httpx

from ..bus import Bus
from ..domain import Event
from ..errors import VpsWatchError
from ..store import Repository
from .channels import create_channel

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 8
STALE_RESTOCK = 30 * 60  # an old restock alert is worse than none


def retry_delay(attempts: int) -> float:
    return min(3600.0, 30.0 * 2 ** (attempts - 1))


class Outbox:
    def __init__(
        self,
        repo: Repository,
        *,
        client_factory: Callable[[], httpx.AsyncClient] = lambda: httpx.AsyncClient(timeout=15),
        clock: Callable[[], float] = time.time,
        bus: Bus | None = None,
    ):
        self.repo = repo
        self.bus = bus or Bus()
        self.client_factory = client_factory
        self.clock = clock
        self.wakeup = asyncio.Event()

    def publish(self, event: Event) -> int:
        event = replace(event, created=event.created or self.clock())
        count = self.repo.enqueue(event, self.clock())
        if not count:
            self.repo.log(None, "warning", f"没有可用的通知渠道，消息未发送：{event.title}")
        self.wakeup.set()
        self.bus.publish({"type": "event", "kind": event.kind, "title": event.title, "urgent": event.urgent})
        return count

    async def deliver_due(self) -> int:
        items = self.repo.due_outbox(self.clock())
        if not items:
            return 0
        sent = 0
        async with self.client_factory() as client:
            for item in items:
                now = self.clock()
                if item.event.kind == "restock" and now - item.event.created > STALE_RESTOCK:
                    self.repo.outbox_update(item.id, "expired", item.attempts, now, "超过 30 分钟未送达，已放弃")
                    continue
                try:
                    await create_channel(item.kind, item.config).send(item.event, client)
                except VpsWatchError as error:
                    self._retry(item.id, item.attempts + 1, str(error))
                except Exception as error:
                    log.exception("channel %s failed", item.kind)
                    self._retry(item.id, item.attempts + 1, type(error).__name__)
                else:
                    self.repo.outbox_update(item.id, "sent", item.attempts + 1, now)
                    sent += 1
        return sent

    def _retry(self, id: int, attempts: int, error: str) -> None:
        now = self.clock()
        status = "failed" if attempts >= MAX_ATTEMPTS else "pending"
        self.repo.outbox_update(id, status, attempts, now + retry_delay(attempts), error)

    async def test(self, channel_id: int) -> str:
        """Send a test message right away. Returns '' on success, else the error."""
        found = self.repo.channel_config(channel_id)
        if found is None:
            return "渠道不存在"
        event = Event(
            "test", "VPS Watch 测试通知", "通知渠道连接正常。此消息不代表补货或已下单。", created=self.clock()
        )
        try:
            async with self.client_factory() as client:
                await create_channel(*found).send(event, client)
        except VpsWatchError as error:
            return str(error)
        except Exception as error:
            return type(error).__name__
        return ""

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.deliver_due()
            except Exception:
                log.exception("outbox round failed")
            self.wakeup.clear()
            waiters = [asyncio.ensure_future(stop.wait()), asyncio.ensure_future(self.wakeup.wait())]
            await asyncio.wait(waiters, timeout=1, return_when=asyncio.FIRST_COMPLETED)
            for waiter in waiters:
                waiter.cancel()
