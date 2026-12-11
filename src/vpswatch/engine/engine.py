"""Scheduler and the poll pipeline: fetch catalog -> merge -> diff -> evaluate watches -> notify / order."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .. import providers
from ..bus import Bus
from ..domain import Event, Product, Site, Watch
from ..errors import Blocked, ConfigError, FetchError, ParseError, VpsWatchError
from ..fetch import Fetcher
from ..providers import Context, Provider
from ..store import Repository
from .diff import carry_forward, check_unique, diff
from .policy import failure_delay, should_alert, success_delay

if TYPE_CHECKING:
    from ..notify.outbox import Outbox
    from ..orders import OrderService

log = logging.getLogger(__name__)
FetcherFactory = Callable[[str], Fetcher]


@dataclass
class PollResult:
    ok: bool
    products: list[Product] = field(default_factory=list)
    error: str = ""
    alerts: list[tuple[int, str]] = field(default_factory=list)  # (watch id, product key)
    discarded: bool = False  # the site changed while it was being polled


async def preview(kind: str, options: dict[str, Any], proxy: str, fetcher_factory: FetcherFactory) -> list[Product]:
    """Run a provider once without saving anything: the "test before save" step and the CLI."""
    provider = providers.create(kind, options)
    async with fetcher_factory(proxy) as fetcher:
        products = await provider.catalog(Context(fetcher))
    check_unique(products)
    return products


class Engine:
    def __init__(
        self,
        repo: Repository,
        outbox: Outbox,
        *,
        fetcher_factory: FetcherFactory,
        orders: OrderService | None = None,
        max_concurrency: int = 4,
        host_spacing: float = 10.0,
        clock: Callable[[], float] = time.time,
        bus: Bus | None = None,
    ):
        self.repo = repo
        self.bus = bus or Bus()
        self.outbox = outbox
        self.orders = orders
        self.fetcher_factory = fetcher_factory
        self.host_spacing = host_spacing
        self.clock = clock
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._running: set[int] = set()
        self._busy_hosts: set[str] = set()
        self._host_next: dict[str, float] = {}
        self._tasks: set[asyncio.Task[Any]] = set()

    # scheduling -----------------------------------------------------------------------------------------
    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                self.dispatch_due()
            except Exception:
                log.exception("scheduler round failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=1)
            except TimeoutError:
                pass
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def dispatch_due(self) -> int:
        now = self.clock()
        started = 0
        for site in self.repo.due_sites(now):
            if site.id in self._running:
                continue
            try:
                host = providers.create(site.provider, site.options).options.host()
            except ConfigError as error:
                self._failed(site, error)
                continue
            if host in self._busy_hosts or self._host_next.get(host, 0) > now:
                continue
            self._host_next[host] = now + self.host_spacing
            self._busy_hosts.add(host)
            self._running.add(site.id)
            self._spawn(self._run_one(site, host))
            started += 1
        return started

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _run_one(self, site: Site, host: str) -> None:
        try:
            async with self._semaphore:
                await self.poll(site)
        finally:
            self._running.discard(site.id)
            self._busy_hosts.discard(host)

    async def check_now(self, site_id: int) -> PollResult:
        site = self.repo.get_site(site_id)
        if site is None:
            raise ConfigError("站点不存在")
        if site.id in self._running:
            raise ConfigError("该站点正在检查，请稍候")
        self._running.add(site.id)
        try:
            return await self.poll(site)
        finally:
            self._running.discard(site.id)

    async def wait_idle(self) -> None:
        """Wait for background order tasks and polls (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    # one poll -------------------------------------------------------------------------------------------
    async def poll(self, site: Site) -> PollResult:
        result = await self._poll(site)
        self.bus.publish({"type": "site", "id": site.id, "ok": result.ok})
        return result

    async def _poll(self, site: Site) -> PollResult:
        try:
            provider = providers.create(site.provider, site.options)
            async with self.fetcher_factory(site.proxy) as fetcher:
                products = await provider.catalog(Context(fetcher))
            check_unique(products)
        except (FetchError, ParseError, ConfigError) as error:
            return self._failed(site, error)
        except Exception as error:  # a provider bug must not stop the scheduler
            log.exception("provider %s failed", site.provider)
            return self._failed(site, ParseError(f"检查失败：{type(error).__name__}"))
        return self._succeeded(site, provider, products)

    def _failed(self, site: Site, error: VpsWatchError) -> PollResult:
        now = self.clock()
        failures = site.failures + 1
        alert = not site.alerted and should_alert(failures, error)
        status = "blocked" if isinstance(error, Blocked) else "error"
        next_check = now + failure_delay(site.interval, failures, error)
        if not self.repo.mark_failed(site, status, str(error), failures, site.alerted or alert, now, next_check):
            return PollResult(False, error=str(error), discarded=True)
        self.repo.log(site.id, "warning", str(error))
        if alert:
            retry = (
                "将每隔 1～6 小时自动重试，恢复时通知。" if isinstance(error, Blocked) else "正在退避重试，恢复时通知。"
            )
            self.outbox.publish(Event("site_error", f"监控异常：{site.name}", f"{error}\n{retry}"))
        return PollResult(False, error=str(error))

    def _succeeded(self, site: Site, provider: Provider, fetched: list[Product]) -> PollResult:
        now = self.clock()
        previous = self.repo.snapshot(site.id)
        products = carry_forward(previous, fetched)
        changes = diff(previous, products)
        if not self.repo.mark_ok(site, now, now + success_delay(site.interval)):
            return PollResult(True, products, discarded=True)
        self.repo.save_poll(site.id, products, changes, now)
        if site.alerted:
            self.outbox.publish(Event("site_recovered", f"监控恢复：{site.name}", "站点已能正常检查。"))
            self.repo.log(site.id, "info", "站点恢复正常")
        alerts = []
        for watch in self.repo.list_watches(site.id):
            if not watch.enabled:
                continue
            state = self.repo.watch_state(watch.id)
            fresh = {p.key: watch.hits(p) for p in products}
            for product in products:
                if fresh[product.key] and not state.get(product.key):
                    alerts.append((watch.id, product.key))
                    self._alert(site, provider, watch, product)
            self.repo.save_watch_state(watch.id, fresh)
        return PollResult(True, products, alerts=alerts)

    def _alert(self, site: Site, provider: Provider, watch: Watch, product: Product) -> None:
        ordering = watch.auto_order and self.orders is not None
        lines = [f"站点：{site.name}　关注：{watch.name}"]
        lines.append("价格：" + ("；".join(str(p) for p in product.prices[:3]) if product.prices else "页面未提供"))
        if product.quantity is not None:
            lines.append(f"库存：{product.quantity}")
        if watch.coupon:
            lines.append(f"优惠码：{watch.coupon}")
        lines.append("已开始自动锁单，结果另行通知（不会自动付款）。" if ordering else "未下单。")
        url = provider.order_url(product)
        self.outbox.publish(Event("restock", f"补货：{product.name}", "\n".join(lines), url, urgent=True))
        self.repo.log(site.id, "info", f"补货提醒：{product.name}（{watch.name}）")
        if ordering and self.orders is not None:
            self._spawn(self.orders.place(site, provider, watch, product))
