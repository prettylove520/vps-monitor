"""Order locking. Providers create an unpaid order; nothing here can pay."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from .domain import Event, Product, Site, Watch
from .errors import VpsWatchError
from .providers import Context, Orderer, OrderResult, OrderSpec, Provider

if TYPE_CHECKING:
    from .engine.engine import FetcherFactory
    from .notify.outbox import Outbox
    from .store import Repository

log = logging.getLogger(__name__)


class OrderService:
    def __init__(
        self,
        repo: Repository,
        outbox: Outbox,
        fetcher_factory: FetcherFactory,
        clock: Callable[[], float] = time.time,
    ):
        self.repo = repo
        self.outbox = outbox
        self.fetcher_factory = fetcher_factory
        self.clock = clock

    async def place(self, site: Site, provider: Provider, watch: Watch, product: Product) -> OrderResult | None:
        if not isinstance(provider, Orderer):
            self.outbox.publish(Event("order", f"未锁单：{product.name}", f"{provider.meta.label} 暂不支持自动锁单。"))
            return None
        order_id = self.repo.begin_order(watch, product.key, self.clock())
        if order_id is None:
            return None  # limit reached or already in flight
        spec = OrderSpec(cycle=watch.cycle, coupon=watch.coupon, max_total=watch.max_price)
        try:
            async with self.fetcher_factory(site.proxy) as fetcher:
                result = await provider.place_order(Context(fetcher), product, spec)
        except VpsWatchError as error:
            result = OrderResult(False, str(error))
        except Exception as error:
            log.exception("order failed")
            result = OrderResult(False, f"锁单失败：{type(error).__name__}")
        self.repo.finish_order(order_id, "locked" if result.ok else "failed", result.message, result.invoice_url,
                               self.clock())  # fmt: skip
        title = f"已锁单，请尽快付款：{product.name}" if result.ok else f"锁单失败：{product.name}"
        body = result.message + (f"\n金额：{result.total}" if result.total else "")
        self.outbox.publish(Event("order", title, body, result.invoice_url or provider.order_url(product), urgent=True))
        return result
