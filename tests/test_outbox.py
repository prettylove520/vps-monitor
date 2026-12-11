from conftest import MemoryChannel
from vpswatch.domain import Event


async def test_retry_then_deliver(services, clock):
    services.repo.create_channel("memory", "m", {}, [], True)
    services.outbox.publish(Event("site_error", "t", "b"))
    MemoryChannel.fail = True
    assert await services.outbox.deliver_due() == 0
    row = services.repo.outbox_rows()[0]
    assert (row["status"], row["attempts"], row["error"]) == ("pending", 1, "HTTP 500")
    assert await services.outbox.deliver_due() == 0  # not due yet
    MemoryChannel.fail = False
    clock.now += 31
    assert await services.outbox.deliver_due() == 1
    assert services.repo.outbox_rows()[0]["status"] == "sent"


async def test_stale_restock_is_dropped(services, clock):
    services.repo.create_channel("memory", "m", {}, [], True)
    services.outbox.publish(Event("restock", "t", "b"))
    clock.now += 31 * 60
    await services.outbox.deliver_due()
    assert services.repo.outbox_rows()[0]["status"] == "expired" and MemoryChannel.sent == []


async def test_event_filter_and_disabled_channels(services):
    services.repo.create_channel("memory", "only restock", {}, ["restock"], True)
    services.repo.create_channel("memory", "off", {}, [], False)
    assert services.outbox.publish(Event("site_error", "t", "b")) == 0
    assert services.outbox.publish(Event("restock", "t", "b")) == 1


async def test_secrets_encrypted_at_rest(services):
    services.repo.create_channel("telegram", "tg", {"bot_token": "12345:" + "a" * 35, "chat_id": "1"}, [], True)
    raw = services.repo.db.one("SELECT config FROM channels")["config"]
    assert "aaaa" not in raw
    assert services.repo.channel_config(1)[1]["chat_id"] == "1"
