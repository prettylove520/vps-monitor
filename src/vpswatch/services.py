"""Composition root: the one place where components are wired together (also used by tests)."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from .bus import Bus
from .config import Settings
from .engine import Engine
from .engine.engine import FetcherFactory
from .fetch import Fetcher
from .notify import Outbox
from .orders import OrderService
from .security import SecretBox
from .store import Database, Repository


def open_repository(settings: Settings) -> Repository:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(settings.data_dir / "vpswatch.db")
    db.migrate()
    return Repository(db, SecretBox(settings.data_dir / "secret.key"))


@dataclass
class Services:
    settings: Settings
    repo: Repository
    outbox: Outbox
    engine: Engine
    orders: OrderService
    bus: Bus
    background: bool = True

    @classmethod
    def build(
        cls,
        settings: Settings,
        *,
        fetcher_factory: FetcherFactory | None = None,
        notify_client: Callable[[], httpx.AsyncClient] | None = None,
        clock: Callable[[], float] = time.time,
        background: bool = True,
    ) -> Services:
        repo = open_repository(settings)
        factory: FetcherFactory = fetcher_factory or (lambda proxy: Fetcher(proxy))
        bus = Bus()
        outbox = Outbox(repo, clock=clock, bus=bus, **({"client_factory": notify_client} if notify_client else {}))
        orders = OrderService(repo, outbox, factory, clock)
        engine = Engine(repo, outbox, fetcher_factory=factory, orders=orders, clock=clock, bus=bus,
                        max_concurrency=settings.max_concurrency, host_spacing=settings.host_spacing)  # fmt: skip
        return cls(settings, repo, outbox, engine, orders, bus, background)

    def close(self) -> None:
        self.repo.db.close()
