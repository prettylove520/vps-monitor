from decimal import Decimal

from conftest import FakeProvider
from vpswatch.domain import Price, Product, Stock, Watch
from vpswatch.engine.diff import carry_forward, diff
from vpswatch.errors import Blocked, TransientError


def product(stock, key="a", price=None):
    prices = (Price(Decimal(price), "USD"),) if price else ()
    return Product(key, f"Plan {key}", f"https://shop.example.com/{key}", stock, prices=prices)


def setup(services, **rule):
    repo = services.repo
    site_id = repo.create_site("Shop", "fake", {}, 60)
    repo.create_channel("memory", "m", {}, [], True)
    repo.create_watch(Watch(id=0, site_id=site_id, name="Rule", **rule))
    return site_id


def kinds(services):
    return [row["event"]["kind"] for row in reversed(services.repo.outbox_rows())]


async def poll(services, site_id, result):
    FakeProvider.result = result
    return await services.engine.poll(services.repo.get_site(site_id))


async def test_restock_alerts_once_per_transition(services):
    site = setup(services)
    await poll(services, site, [product(Stock.OUT)])
    assert kinds(services) == []
    await poll(services, site, [product(Stock.IN)])
    await poll(services, site, [product(Stock.IN)])
    assert kinds(services) == ["restock"]
    await poll(services, site, [product(Stock.UNKNOWN)])  # a glitch keeps the last known stock
    await poll(services, site, [product(Stock.IN)])
    assert kinds(services) == ["restock"]
    await poll(services, site, [product(Stock.OUT)])
    await poll(services, site, [product(Stock.IN)])
    assert kinds(services) == ["restock", "restock"]
    events = [e["kind"] for e in services.repo.stock_events(site)]
    assert events == ["restock", "soldout", "restock"]


async def test_new_watch_on_product_in_stock_alerts_immediately(services):
    site = setup(services)
    result = await poll(services, site, [product(Stock.IN)])
    assert len(result.alerts) == 1


async def test_price_cap_and_drop(services):
    site = setup(services, max_price=Decimal("10"), currency="USD")
    await poll(services, site, [product(Stock.IN, price="12")])
    assert kinds(services) == []
    await poll(services, site, [product(Stock.IN, price="9.50")])
    assert kinds(services) == ["restock"]


async def test_product_filter(services):
    site = setup(services, product_keys=("b",))
    await poll(services, site, [product(Stock.IN, "a"), product(Stock.IN, "b")])
    assert len(services.repo.outbox_rows()) == 1


async def test_blocked_retries_slowly_and_alerts_once_then_recovers(services, clock):
    site = setup(services)
    await poll(services, site, Blocked("访问被拒绝（HTTP 403）"))
    s = services.repo.get_site(site)
    assert (s.status, s.enabled, s.failures, s.alerted) == ("blocked", True, 1, True)
    assert s.next_check - clock.now >= 3600 * 0.9
    await poll(services, site, Blocked("访问被拒绝（HTTP 403）"))
    assert services.repo.get_site(site).next_check - clock.now >= 7200 * 0.9
    assert kinds(services) == ["site_error"]
    await poll(services, site, [product(Stock.OUT)])
    assert kinds(services) == ["site_error", "site_recovered"]
    assert services.repo.get_site(site).status == "ok"


async def test_transient_errors_alert_after_three(services):
    site = setup(services)
    for _ in range(2):
        await poll(services, site, TransientError("请求超时"))
    assert kinds(services) == []
    await poll(services, site, TransientError("请求超时"))
    assert kinds(services) == ["site_error"]


async def test_edit_during_poll_discards_result(services):
    site = setup(services)
    stale = services.repo.get_site(site)
    services.repo.update_site(site, "Shop 2", "fake", {}, 60, None)
    FakeProvider.result = [product(Stock.IN)]
    result = await services.engine.poll(stale)
    assert result.discarded and kinds(services) == []


async def test_dispatch_spaces_hosts(services):
    services.repo.create_site("A", "fake", {}, 60)
    services.repo.create_site("B", "fake", {}, 60)
    assert services.engine.dispatch_due() == 1  # same host: one at a time
    await services.engine.wait_idle()


def test_diff_pure():
    before = {"a": product(Stock.OUT), "b": product(Stock.IN, "b")}
    after = carry_forward(before, [product(Stock.IN), product(Stock.UNKNOWN, "c")])
    assert {(c.kind.value, c.product.key) for c in diff(before, after)} == {
        ("restock", "a"), ("new", "c"), ("removed", "b")
    }  # fmt: skip
    assert diff(None, after) == []


async def test_live_bus_reports_polls_and_events(services):
    site = setup(services)
    async with services.bus.subscribe() as queue:
        await poll(services, site, [product(Stock.IN)])
        messages = [queue.get_nowait() for _ in range(queue.qsize())]
    assert {"type": "event", "kind": "restock", "title": "补货：Plan a", "urgent": True} in messages
    assert {"type": "site", "id": site, "ok": True} in messages
