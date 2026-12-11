"""Order locking. Providers create an unpaid order; nothing here can pay.

Every request an Orderer makes goes through PaymentGuard, which refuses payment pages, gateways, card fields and
account credit. Merchant cookies are kept encrypted and refreshed in the background so a restock does not have to
wait for a login.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from . import providers
from .domain import Event, Product, Site, Watch
from .errors import AccountError, ConfigError, PaymentRefused, VpsWatchError
from .providers import Context, Orderer, OrderResult, OrderSpec, PaymentGuard, Provider

if TYPE_CHECKING:
    from .engine.engine import FetcherFactory
    from .notify.outbox import Outbox
    from .store import Repository

log = logging.getLogger(__name__)

KEEPALIVE_EVERY = 6 * 3600  # check each merchant session this often
KEEPALIVE_ROUND = 600  # how often the background loop looks for sessions to check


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
        self._locks: dict[int, asyncio.Lock] = {}  # one merchant session per site at a time

    def _lock(self, site_id: int) -> asyncio.Lock:
        return self._locks.setdefault(site_id, asyncio.Lock())

    # ordering -------------------------------------------------------------------------------------------
    async def place(
        self, site: Site, provider: Provider, watch: Watch, product: Product, *, dry_run: bool = False
    ) -> OrderResult | None:
        if not isinstance(provider, Orderer):
            unsupported = f"{provider.meta.label} 暂不支持自动锁单"
            if dry_run:
                return OrderResult(False, unsupported)
            self.outbox.publish(Event("order", f"未锁单：{product.name}", unsupported + "。"))
            return None
        order_id = self.repo.begin_order(watch, product.key, self.clock(), dry_run=dry_run)
        if order_id is None:
            return None  # limit reached or already in flight
        spec = OrderSpec(cycle=watch.cycle, coupon=watch.coupon, max_total=watch.max_price, dry_run=dry_run)
        result = await self._run(site, provider, lambda ctx: provider.place_order(ctx, product, spec))
        total = str(result.total.amount) if result.total else ""
        status = ("tested" if dry_run else "locked") if result.ok else "failed"
        self.repo.finish_order(order_id, status, result.message, result.invoice_url, self.clock(), total)
        level = "info" if result.ok else "warning"
        self.repo.log(site.id, level, f"{'试运行' if dry_run else '锁单'}：{result.message}")
        if not dry_run:
            title = f"已锁单，请尽快付款：{product.name}" if result.ok else f"锁单失败：{product.name}"
            body = result.message + (f"\n金额：{result.total}" if result.total else "")
            url = result.invoice_url or provider.order_url(product)
            self.outbox.publish(Event("order", title, body, url, urgent=True))
        return result

    async def _run(self, site: Site, provider: Orderer, step: Callable[[Context], Any]) -> OrderResult:
        """Run one Orderer step with the saved account behind PaymentGuard, then store the refreshed cookies."""
        account = self.repo.get_account(site.id)
        if account is None:
            return OrderResult(False, "这个站点没有配置商家账号，无法锁单")
        async with self._lock(site.id):
            try:
                async with self.fetcher_factory(site.proxy) as fetcher:
                    guard = PaymentGuard(fetcher)
                    ctx = Context(guard, account)  # type: ignore[arg-type]
                    result = await step(ctx)
                    self.repo.account_checked(site.id, True, "", self.clock(), guard.export_cookies())
                    return result
            except AccountError as error:
                self.repo.account_checked(site.id, False, str(error), self.clock(), [])
                return OrderResult(False, str(error))
            except PaymentRefused as error:
                log.error("payment guard: %s", error)
                return OrderResult(False, str(error))
            except VpsWatchError as error:
                return OrderResult(False, str(error))
            except Exception as error:
                log.exception("order failed")
                return OrderResult(False, f"锁单失败：{type(error).__name__}")

    # merchant sessions ----------------------------------------------------------------------------------
    async def check_account(self, site_id: int) -> tuple[bool, str]:
        """Log in (or confirm the saved cookies still work) and keep the session. Used by the UI and keep-alive."""
        site = self.repo.get_site(site_id)
        if site is None:
            raise ConfigError("站点不存在")
        provider = providers.create(site.provider, site.options)
        if not isinstance(provider, Orderer):
            raise ConfigError(f"{provider.meta.label} 不支持锁单，不需要商家账号")

        async def login(ctx: Context) -> OrderResult:
            await provider.login(ctx)
            return OrderResult(True, "登录正常")

        result = await self._run(site, provider, login)
        if not result.ok:  # a site error also means the account cannot be used right now
            self.repo.account_checked(site_id, False, result.message, self.clock(), [])
        return result.ok, result.message

    async def keepalive(self) -> int:
        checked = 0
        for site_id in self.repo.accounts_due(self.clock() - KEEPALIVE_EVERY):
            try:
                ok, message = await self.check_account(site_id)
            except VpsWatchError as error:
                ok, message = False, str(error)
            if not ok:
                self.repo.log(site_id, "warning", f"商家账号会话失效：{message}")
            checked += 1
        return checked

    async def run(self, stop: asyncio.Event) -> None:
        self.repo.fail_stale_orders()
        while not stop.is_set():
            try:
                await self.keepalive()
            except Exception:
                log.exception("keep-alive round failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=KEEPALIVE_ROUND)
            except TimeoutError:
                pass
