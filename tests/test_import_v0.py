"""Import from a v0.6 data directory built the way v0.6 stored it."""

from __future__ import annotations

import base64
import json
import os
import secrets
import sqlite3
from decimal import Decimal

import pytest
from cryptography.fernet import Fernet

from vpswatch.cli import main
from vpswatch.errors import ConfigError
from vpswatch.importer import import_v0
from vpswatch.security import needs_rehash, verify_password

# werkzeug.security.generate_password_hash("old-password-123"), as v0.6 stored it
WERKZEUG_SCRYPT = (
    "scrypt:32768:8:1$SZQKU1yhmJNzeXIL$f8795bdfdcb3fa7474e23b07d3637d85669d69efc04d6e7f49aca308a774fba1519f0309eb"
    "eeaff2435d01b660fc71af247fe4b3226d3f09ffecc680858df426"
)
WERKZEUG_PBKDF2 = "pbkdf2:sha256:1000$ikt40lzvUcZfxArY$d160b73ff9e269376cf1d0bf5038ae2d1a44c0458b8131ef45733723a7889895"
SCHEMA = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE tasks (id INTEGER PRIMARY KEY, config TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'pending', result TEXT, last_check REAL, next_check REAL NOT NULL DEFAULT 0,
  queued INTEGER NOT NULL DEFAULT 0, lease REAL NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
  failures INTEGER NOT NULL DEFAULT 0, notified INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
"""
TASKS = [
    ({"adapter": "whmcs", "name": "Tiny LA", "url": "https://shop.example.com/billing/cart.php?a=add&pid=12",
      "pid": "12", "max_price": "5.00", "currency": "USD", "coupon": "SAVE10", "interval": 20, "note": ""}, 1),
    ({"adapter": "whmcs", "name": "Big LA", "url": "https://shop.example.com/billing/", "pid": "13",
      "max_price": "9.00", "currency": "USD", "coupon": "", "interval": 120}, 0),
    ({"adapter": "whmcs", "name": "Other shop", "url": "https://other.example.net/cart.php?a=add&pid=7",
      "pid": "7", "max_price": "3.00", "currency": "EUR", "coupon": "", "interval": 60,
      "proxy": "socks5://user:pw@127.0.0.1:1080"}, 1),
    ({"adapter": "jsonapi", "name": "ESTKme Plus+", "url": "https://api.estk.me/user/shop/products/1",
      "page_url": "https://store.estk.me/products/1", "list_path": "data.product.items", "match_field": "id",
      "match_value": "13", "stock_field": "stock", "price_field": "price", "max_price": "200.00",
      "currency": "CNY", "coupon": "", "interval": 60}, 1),
    ({"adapter": "jsonapi", "name": "ESTKme Max+", "url": "https://api.estk.me/user/shop/products/1",
      "page_url": "https://store.estk.me/products/1", "list_path": "data.product.items", "match_field": "id",
      "match_value": "14", "stock_field": "stock", "price_field": "price", "max_price": "",
      "currency": "CNY", "coupon": "", "interval": 60}, 1),
    ({"adapter": "vmiss", "name": "VMISS · TRI Basic", "url": "https://app.vmiss.com/store/us-los-angeles-tri",
      "max_price": "5.00", "currency": "CAD", "coupon": "10%OFF", "interval": 300}, 1),
    ({"adapter": "generic", "name": "Card shop", "url": "https://cards.example.org/vps", "scope": "#plan-1",
      "identity": "2 GB", "price_selector": ".price", "in_stock": "Order", "out_stock": "Sold out",
      "max_price": "4.00", "currency": "EUR", "coupon": "", "interval": 60}, 1),
    ({"adapter": "bero", "name": "BERO VPS", "url": "https://bero-host.de/x", "max_price": "1.00",
      "currency": "EUR", "coupon": "", "interval": 60}, 1),
]  # fmt: skip


def make_v0(tmp_path, password=WERKZEUG_SCRYPT):
    data = tmp_path / "v0"
    data.mkdir()
    key = secrets.token_hex(32)
    (data / "encryption.key").write_text(key)
    fernet = Fernet(base64.urlsafe_b64encode(bytes.fromhex(key)))

    def enc(value: str) -> str:
        return fernet.encrypt(value.encode()).decode()

    conn = sqlite3.connect(data / "watch.db")
    conn.executescript(SCHEMA)
    settings = {
        "admin_password": password,
        "telegram_token": enc("123456:ABCdefGhIJKlmnoPQRstuVWXyz012345678"),
        "telegram_chat": "-1001234567",
        "telegram_enabled": "1",
        "bark_endpoint": enc("https://api.day.app/AbCdEfGhIjKlMnOp"),
        "bark_options": json.dumps({"enabled": True, "sound": "minuet"}),
        "push_serverchan": enc(json.dumps({"secret": "SCT123456ABCDEFGH", "enabled": True})),
        "push_pushplus": enc(json.dumps({"secret": "0123456789abcdef0123", "enabled": True})),
        "admin_totp": enc(json.dumps({"secret": "ABC", "enabled": True})),
    }
    conn.executemany("INSERT INTO settings VALUES (?,?)", settings.items())
    conn.executemany("INSERT INTO tasks(config,enabled,created) VALUES (?,?,0)", [(json.dumps(c), e) for c, e in TASKS])
    conn.commit()
    conn.close()
    return data / "watch.db"


def test_import_groups_tasks_into_sites(services, tmp_path):
    db = make_v0(tmp_path)
    before = db.read_bytes()
    report = import_v0(db, services.repo)
    repo = services.repo
    sites = {s.name: s for s in repo.list_sites()}
    assert len(sites) == 5 and report.watches == 7

    shop = sites["shop.example.com"]
    assert shop.provider == "whmcs" and shop.options["base_url"] == "https://shop.example.com/billing/"
    assert [p["pid"] for p in shop.options["products"]] == [12, 13]
    assert shop.interval == 30  # v0.6 allowed 20 s; WHMCS minimum in v1 is 30
    assert shop.enabled  # one of its tasks was enabled
    assert sites["other.example.net"].proxy == "socks5://user:pw@127.0.0.1:1080"
    watches = {w.name: w for w in repo.list_watches(shop.id)}
    tiny = watches["Tiny LA"]
    assert tiny.product_keys == ("12",) and tiny.max_price == Decimal("5.00") and tiny.coupon == "SAVE10"
    assert tiny.currency == "USD" and tiny.enabled and not tiny.auto_order
    assert not watches["Big LA"].enabled

    estk = sites["api.estk.me"]
    assert estk.options["only_keys"] == ["13", "14"] and estk.options["name_field"] == "title"
    assert estk.options["items_path"] == "data.product.items"
    assert {w.name: w.max_price for w in repo.list_watches(estk.id)} == {"ESTKme Plus+": Decimal("200.00"),
                                                                        "ESTKme Max+": None}  # fmt: skip

    vmiss = sites["app.vmiss.com"]
    assert vmiss.options["products"] == [{"pid": 32, "name": "US.LA.TRI.Basic"}]
    html = next(s for s in sites.values() if s.provider == "html")
    assert not html.enabled and html.options["item_selector"] == "#plan-1"
    assert repo.list_watches(html.id)[0].name_contains == "2 GB"

    assert any("BERO" in s for s in report.skipped)
    assert any("PushPlus" in s for s in report.skipped)
    assert any("两步验证" in n for n in report.notes)
    channels = {c["kind"]: c for c in repo.list_channels()}
    assert set(channels) == {"telegram", "bark", "serverchan"}
    assert repo.channel_config(channels["bark"]["id"])[1]["sound"] == "minuet"
    assert repo.channel_config(channels["telegram"]["id"])[1]["chat_id"] == "-1001234567"

    assert report.password and verify_password("old-password-123", repo.get_setting("admin_password"))
    assert db.read_bytes() == before  # the v0.6 database is untouched

    with pytest.raises(ConfigError, match="已经有站点"):
        import_v0(db, repo)


def test_werkzeug_hashes():
    assert verify_password("old-password-123", WERKZEUG_SCRYPT)
    assert verify_password("old-password-123", WERKZEUG_PBKDF2)
    assert not verify_password("wrong", WERKZEUG_SCRYPT) and not verify_password("wrong", WERKZEUG_PBKDF2)
    assert needs_rehash(WERKZEUG_SCRYPT)


def test_login_upgrades_imported_hash(services, tmp_path):
    from fastapi.testclient import TestClient

    from vpswatch.api.app import create_app

    import_v0(make_v0(tmp_path, WERKZEUG_PBKDF2), services.repo)
    with TestClient(create_app(services), client=("127.0.0.1", 50000)) as client:
        assert client.post("/api/login", json={"password": "old-password-123"}).status_code == 200
    stored = services.repo.get_setting("admin_password")
    assert stored.startswith("scrypt$") and verify_password("old-password-123", stored)


def test_cli_and_bad_inputs(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VPSWATCH_DATA", str(tmp_path / "v1"))
    assert main(["import-v0", str(tmp_path / "missing.db")]) == 1
    assert "找不到" in capsys.readouterr().err
    db = make_v0(tmp_path)
    (db.parent / "encryption.key").write_text(secrets.token_hex(32))  # wrong key
    assert main(["import-v0", str(db)]) == 1
    assert "不匹配" in capsys.readouterr().err
    from vpswatch.config import Settings
    from vpswatch.services import open_repository

    assert open_repository(Settings(data_dir=tmp_path / "v1")).list_sites() == []  # nothing half-imported


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_cli_creates_private_files(tmp_path, monkeypatch):
    monkeypatch.setenv("VPSWATCH_DATA", str(tmp_path / "v1"))
    old = os.umask(0o022)  # what runuser and an interactive shell give
    try:
        assert main(["import-v0", str(make_v0(tmp_path))]) == 0
    finally:
        os.umask(old)
    for name in ("vpswatch.db", "secret.key"):
        assert (tmp_path / "v1" / name).stat().st_mode & 0o077 == 0, name
