import pytest
from fastapi.testclient import TestClient

from conftest import FakeProvider
from vpswatch.api.app import create_app
from vpswatch.domain import Product, Stock
from vpswatch.security import hash_password

PASSWORD = "correct horse battery"


@pytest.fixture
def client(services):
    services.repo.set_setting("admin_password", hash_password(PASSWORD))
    with TestClient(create_app(services), client=("127.0.0.1", 50000)) as c:
        yield c


def login(client, ip="203.0.113.1", password=PASSWORD):
    return client.post("/api/login", json={"password": password}, headers={"X-Forwarded-For": ip})


def authed(client):
    r = login(client)
    assert r.status_code == 200
    client.headers["X-CSRF-Token"] = r.json()["csrf"]
    return client


def test_health_and_auth(client):
    assert client.get("/healthz").json()["application"] == "vps-watch"
    assert client.get("/api/sites").status_code == 401
    authed(client)
    assert client.get("/api/sites").status_code == 200
    assert client.get("/api/session").json()["authenticated"]
    del client.headers["X-CSRF-Token"]
    assert client.post("/api/sites/1/check").status_code == 403


def test_login_limit_counts_real_client_addresses(client):
    for _ in range(5):
        assert login(client, "203.0.113.9", "wrong").status_code == 401
    assert login(client, "203.0.113.9").status_code == 429
    assert login(client, "198.51.100.4").status_code == 200  # someone else is not locked out


def test_forged_header_from_untrusted_peer_is_ignored(services):
    services.repo.set_setting("admin_password", hash_password(PASSWORD))
    with TestClient(create_app(services), client=("192.0.2.7", 1)) as c:
        for i in range(5):
            login(c, f"203.0.113.{i}", "wrong")
        assert login(c, "198.51.100.4").status_code == 429


def test_site_watch_and_check(client):
    authed(client)
    assert (
        client.post("/api/sites", json={"name": "S", "provider": "fake", "options": {}, "interval": 0}).status_code
        == 422
    )
    r = client.post(
        "/api/sites",
        json={"name": "S", "provider": "fake", "options": {}, "proxy": "socks5://127.0.0.1:1080"},
    )
    assert r.status_code == 201, r.text
    site = r.json()
    assert site["has_proxy"] and "proxy" not in site
    assert client.post("/api/watches", json={"site_id": site["id"], "name": "W"}).status_code == 201
    FakeProvider.result = [Product("a", "A", "https://shop.example.com/a", Stock.IN)]
    r = client.post(f"/api/sites/{site['id']}/check")
    assert r.json()["ok"] and r.json()["alerts"] == 1
    assert client.get(f"/api/sites/{site['id']}").json()["products"][0]["key"] == "a"
    bad = client.post("/api/sites", json={"name": "S", "provider": "whmcs", "options": {"base_url": "http://x"}})
    assert bad.status_code == 400 and "参数不正确" in bad.json()["error"]


def test_channel_secrets_not_returned(client):
    authed(client)
    token = "12345:" + "b" * 35
    r = client.post(
        "/api/channels",
        json={"kind": "telegram", "name": "tg", "config": {"bot_token": token, "chat_id": "7"}},
    )
    assert r.status_code == 201
    assert token not in client.get("/api/channels").text
    assert (
        client.post("/api/channels", json={"kind": "telegram", "name": "x", "config": {"bot_token": "bad"}}).status_code
        == 400
    )


def test_merchant_account(client, services):
    authed(client)
    options = {"base_url": "https://shop.example.com", "products": [{"pid": 1}]}
    site = client.post("/api/sites", json={"name": "S", "provider": "whmcs", "options": options}).json()
    url = f"/api/sites/{site['id']}/account"
    assert client.get(url).json()["configured"] is False
    assert client.put(url, json={"username": "me@example.com"}).status_code == 400  # no password, no cookie
    body = {"username": "me@example.com", "password": "merchant-secret-1234", "accept_tos": True}
    info = client.put(url, json=body).json()
    assert info["has_password"] and "password" not in info and info["accept_tos"]
    info = client.put(url, json={"username": "me@example.com", "cookies": "Cookie: WHMCSx=1; b=2"}).json()
    assert info["has_password"] and info["has_cookies"]  # password kept when not sent
    account = services.repo.get_account(site["id"])
    assert account.password == "merchant-secret-1234" and [c["name"] for c in account.cookies] == ["WHMCSx", "b"]
    assert account.cookies[0]["domain"] == "shop.example.com"
    raw = services.repo.db.one("SELECT data FROM accounts")["data"]
    assert "merchant-secret-1234" not in raw and "WHMCSx=" not in raw  # stored encrypted
    assert client.delete(url).status_code == 200
    other = client.post("/api/sites", json={"name": "F", "provider": "fake", "options": {}})
    assert other.status_code == 201
    r = client.put(f"/api/sites/{other.json()['id']}/account", json={"username": "a", "password": "b"})
    assert r.status_code == 400 and "不支持锁单" in r.json()["error"]


def test_detect_needs_login_and_reports_fetch_errors(client):
    assert client.post("/api/detect", json={"url": "https://shop.example.com/"}).status_code == 401
    authed(client)
    r = client.post("/api/detect", json={"url": "https://shop.example.com/"})  # the test fetcher answers 404
    assert r.status_code == 400
    assert "404" in r.json()["error"]
    assert client.post("/api/detect", json={"url": "https://10.0.0.1/"}).json()["kind"] == "config"
