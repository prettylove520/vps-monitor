"""All SQL lives here. Other modules work with domain objects."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from ..domain import Change, Event, Product, Site, Watch
from ..providers.base import Account
from ..security import SecretBox
from .db import Database

KEEP_STOCK_EVENTS = 1000
KEEP_LOGS = 5000
LOGIN_LIMIT = 5
LOGIN_WINDOW = 900


@dataclass(frozen=True)
class OutboxItem:
    id: int
    channel_id: int
    kind: str
    config: dict[str, Any]
    event: Event
    attempts: int


class Repository:
    def __init__(self, db: Database, box: SecretBox):
        self.db = db
        self.box = box

    # settings -------------------------------------------------------------------------------------------
    def get_setting(self, key: str, default: str = "") -> str:
        row = self.db.one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.db.tx() as c:
            c.execute(
                "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    # sites ----------------------------------------------------------------------------------------------
    def _site(self, row: sqlite3.Row) -> Site:
        return Site(
            id=row["id"],
            name=row["name"],
            provider=row["provider"],
            options=json.loads(row["options"]),
            interval=row["interval"],
            proxy=self.box.decrypt(row["proxy"]) if row["proxy"] else "",
            enabled=bool(row["enabled"]),
            status=row["status"],
            failures=row["failures"],
            alerted=bool(row["alerted"]),
            last_error=row["last_error"],
            last_check=row["last_check"],
            next_check=row["next_check"],
            revision=row["revision"],
        )

    def create_site(
        self,
        name: str,
        provider: str,
        options: dict[str, Any],
        interval: int,
        proxy: str = "",
        enabled: bool = True,
    ) -> int:
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT INTO sites(name,provider,options,interval,proxy,enabled,created) VALUES (?,?,?,?,?,?,?)",
                (name, provider, json.dumps(options, ensure_ascii=False), interval,
                 self.box.encrypt(proxy) if proxy else "", int(enabled), time.time()),
            )  # fmt: skip
            return int(cur.lastrowid or 0)

    def update_site(
        self, id: int, name: str, provider: str, options: dict[str, Any], interval: int, proxy: str | None
    ) -> bool:
        """Configuration changed: product keys may differ, so history-free state starts over."""
        with self.db.tx() as c:
            fields = "name=?,provider=?,options=?,interval=?,status='pending',failures=0,alerted=0,last_error='',"
            fields += "next_check=0,revision=revision+1"
            args: list[Any] = [name, provider, json.dumps(options, ensure_ascii=False), interval]
            if proxy is not None:
                fields += ",proxy=?"
                args.append(self.box.encrypt(proxy) if proxy else "")
            if not c.execute(f"UPDATE sites SET {fields} WHERE id=?", (*args, id)).rowcount:
                return False
            c.execute("DELETE FROM snapshots WHERE site_id=?", (id,))
            c.execute("DELETE FROM watch_state WHERE watch_id IN (SELECT id FROM watches WHERE site_id=?)", (id,))
            return True

    def set_site_enabled(self, id: int, enabled: bool) -> bool:
        with self.db.tx() as c:
            return bool(
                c.execute(
                    "UPDATE sites SET enabled=?,next_check=CASE WHEN ? THEN 0 ELSE next_check END,"
                    "revision=revision+1 WHERE id=?",
                    (int(enabled), int(enabled), id),
                ).rowcount
            )

    def delete_site(self, id: int) -> bool:
        with self.db.tx() as c:
            return bool(c.execute("DELETE FROM sites WHERE id=?", (id,)).rowcount)

    def get_site(self, id: int) -> Site | None:
        row = self.db.one("SELECT * FROM sites WHERE id=?", (id,))
        return self._site(row) if row else None

    def list_sites(self) -> list[Site]:
        return [self._site(r) for r in self.db.all("SELECT * FROM sites ORDER BY id")]

    def due_sites(self, now: float) -> list[Site]:
        rows = self.db.all("SELECT * FROM sites WHERE enabled=1 AND next_check<=? ORDER BY next_check,id", (now,))
        return [self._site(r) for r in rows]

    def mark_ok(self, site: Site, now: float, next_check: float) -> bool:
        with self.db.tx() as c:
            return bool(
                c.execute(
                    "UPDATE sites SET status='ok',failures=0,alerted=0,last_error='',last_check=?,last_ok=?,"
                    "next_check=? WHERE id=? AND revision=?",
                    (now, now, next_check, site.id, site.revision),
                ).rowcount
            )

    def mark_failed(
        self, site: Site, status: str, error: str, failures: int, alerted: bool, now: float, next_check: float
    ) -> bool:
        with self.db.tx() as c:
            return bool(
                c.execute(
                    "UPDATE sites SET status=?,last_error=?,failures=?,alerted=?,last_check=?,next_check=? "
                    "WHERE id=? AND revision=?",
                    (status, error[:500], failures, int(alerted), now, next_check, site.id, site.revision),
                ).rowcount
            )

    def snapshot(self, site_id: int) -> dict[str, Product] | None:
        row = self.db.one("SELECT products FROM snapshots WHERE site_id=?", (site_id,))
        if not row:
            return None
        return {p["key"]: Product.from_dict(p) for p in json.loads(row["products"])}

    def save_poll(self, site_id: int, products: list[Product], changes: list[Change], now: float) -> None:
        data = json.dumps([p.to_dict() for p in products], ensure_ascii=False)
        with self.db.tx() as c:
            c.execute(
                "INSERT INTO snapshots VALUES (?,?,?) ON CONFLICT(site_id) DO UPDATE SET "
                "products=excluded.products,updated=excluded.updated",
                (site_id, data, now),
            )
            for change in changes:
                c.execute(
                    "INSERT INTO stock_events(site_id,product_key,kind,product,created) VALUES (?,?,?,?,?)",
                    (site_id, change.product.key, change.kind.value,
                     json.dumps(change.product.to_dict(), ensure_ascii=False), now),
                )  # fmt: skip
            if changes:
                c.execute(
                    "DELETE FROM stock_events WHERE site_id=? AND id NOT IN "
                    "(SELECT id FROM stock_events WHERE site_id=? ORDER BY id DESC LIMIT ?)",
                    (site_id, site_id, KEEP_STOCK_EVENTS),
                )

    def stock_events(self, site_id: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
        where, args = ("WHERE site_id=?", (site_id,)) if site_id else ("", ())
        rows = self.db.all(f"SELECT * FROM stock_events {where} ORDER BY id DESC LIMIT ?", (*args, limit))
        return [{**dict(r), "product": json.loads(r["product"])} for r in rows]

    # watches --------------------------------------------------------------------------------------------
    def _watch(self, row: sqlite3.Row) -> Watch:
        return Watch.from_rule(row["id"], row["site_id"], row["name"], row["enabled"], json.loads(row["rule"]))

    def create_watch(self, watch: Watch) -> int:
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT INTO watches(site_id,name,rule,enabled,created) VALUES (?,?,?,?,?)",
                (watch.site_id, watch.name, json.dumps(watch.rule()), int(watch.enabled), time.time()),
            )
            return int(cur.lastrowid or 0)

    def update_watch(self, watch: Watch) -> bool:
        with self.db.tx() as c:
            count = c.execute(
                "UPDATE watches SET site_id=?,name=?,rule=?,enabled=? WHERE id=?",
                (watch.site_id, watch.name, json.dumps(watch.rule()), int(watch.enabled), watch.id),
            ).rowcount
            c.execute("DELETE FROM watch_state WHERE watch_id=?", (watch.id,))
            return bool(count)

    def delete_watch(self, id: int) -> bool:
        with self.db.tx() as c:
            return bool(c.execute("DELETE FROM watches WHERE id=?", (id,)).rowcount)

    def get_watch(self, id: int) -> Watch | None:
        row = self.db.one("SELECT * FROM watches WHERE id=?", (id,))
        return self._watch(row) if row else None

    def list_watches(self, site_id: int | None = None) -> list[Watch]:
        if site_id:
            rows = self.db.all("SELECT * FROM watches WHERE site_id=? ORDER BY id", (site_id,))
        else:
            rows = self.db.all("SELECT * FROM watches ORDER BY id")
        return [self._watch(r) for r in rows]

    def watch_state(self, watch_id: int) -> dict[str, bool]:
        rows = self.db.all("SELECT product_key,hit FROM watch_state WHERE watch_id=?", (watch_id,))
        return {r["product_key"]: bool(r["hit"]) for r in rows}

    def save_watch_state(self, watch_id: int, state: dict[str, bool]) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM watch_state WHERE watch_id=?", (watch_id,))
            c.executemany("INSERT INTO watch_state VALUES (?,?,?)", [(watch_id, k, int(v)) for k, v in state.items()])

    # orders ---------------------------------------------------------------------------------------------
    def begin_order(self, watch: Watch, product_key: str, now: float, dry_run: bool = False) -> int | None:
        """Reserve an order slot; None when the limit is reached or the same product is already in flight.

        Dry runs never count against the limit, but still wait for a real order of the watch in flight."""
        with self.db.tx() as c:
            busy = c.execute(
                "SELECT count(*) FROM orders WHERE watch_id=? AND product_key=? AND status='pending'",
                (watch.id, product_key),
            ).fetchone()[0]
            done = c.execute(
                "SELECT count(*) FROM orders WHERE watch_id=? AND dry_run=0 AND status IN ('locked','pending')",
                (watch.id,),
            ).fetchone()[0]
            if busy or (not dry_run and done >= watch.max_orders):
                return None
            cur = c.execute(
                "INSERT INTO orders(watch_id,site_id,product_key,status,created,dry_run) VALUES (?,?,?,'pending',?,?)",
                (watch.id, watch.site_id, product_key, now, int(dry_run)),
            )
            return int(cur.lastrowid or 0)

    def finish_order(self, id: int, status: str, message: str, invoice_url: str, now: float, total: str = "") -> None:
        with self.db.tx() as c:
            c.execute(
                "UPDATE orders SET status=?,message=?,invoice_url=?,finished=?,total=? WHERE id=?",
                (status, message[:500], invoice_url, now, total, id),
            )

    def fail_stale_orders(self) -> int:
        """At start-up: an order still pending was cut off by a restart and must not block the watch forever."""
        with self.db.tx() as c:
            return c.execute(
                "UPDATE orders SET status='failed',message='程序重启，锁单中断，请到商家确认' WHERE status='pending'"
            ).rowcount

    # merchant accounts ----------------------------------------------------------------------------------
    def get_account(self, site_id: int) -> Account | None:
        row = self.db.one("SELECT data FROM accounts WHERE site_id=?", (site_id,))
        return Account.from_dict(json.loads(self.box.decrypt(row["data"]))) if row else None

    def account_info(self, site_id: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM accounts WHERE site_id=?", (site_id,))
        if not row:
            return None
        account = Account.from_dict(json.loads(self.box.decrypt(row["data"])))
        return {"site_id": site_id, "username": account.username, "has_password": bool(account.password),
                "has_cookies": bool(account.cookies), "accept_tos": account.accept_tos, "status": row["status"],
                "last_error": row["last_error"], "checked": row["checked"], "updated": row["updated"]}  # fmt: skip

    def save_account(self, site_id: int, account: Account, now: float) -> None:
        data = self.box.encrypt(json.dumps(account.to_dict()))
        with self.db.tx() as c:
            c.execute(
                "INSERT INTO accounts(site_id,data,updated) VALUES (?,?,?) ON CONFLICT(site_id) DO UPDATE SET "
                "data=excluded.data,updated=excluded.updated,status='unchecked',last_error=''",
                (site_id, data, now),
            )

    def account_checked(self, site_id: int, ok: bool, error: str, now: float, cookies: list[dict[str, str]]) -> None:
        """Record a login check; keep the fresh cookies so the next order starts logged in."""
        with self.db.tx() as c:
            row = c.execute("SELECT data FROM accounts WHERE site_id=?", (site_id,)).fetchone()
            if not row:
                return
            account = Account.from_dict(json.loads(self.box.decrypt(row["data"])))
            if ok:
                account.cookies = cookies
            c.execute(
                "UPDATE accounts SET data=?,status=?,last_error=?,checked=? WHERE site_id=?",
                (self.box.encrypt(json.dumps(account.to_dict())), "ok" if ok else "error", error[:300], now, site_id),
            )

    def delete_account(self, site_id: int) -> bool:
        with self.db.tx() as c:
            return bool(c.execute("DELETE FROM accounts WHERE site_id=?", (site_id,)).rowcount)

    def accounts_due(self, before: float) -> list[int]:
        rows = self.db.all(
            "SELECT accounts.site_id FROM accounts JOIN sites ON sites.id=accounts.site_id "
            "WHERE sites.enabled=1 AND (accounts.checked IS NULL OR accounts.checked<?) ORDER BY accounts.checked",
            (before,),
        )
        return [r["site_id"] for r in rows]

    def list_orders(self, limit: int = 100) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.all("SELECT * FROM orders ORDER BY id DESC LIMIT ?", (limit,))]

    # channels -------------------------------------------------------------------------------------------
    def create_channel(self, kind: str, name: str, config: dict[str, Any], events: list[str], enabled: bool) -> int:
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT INTO channels(kind,name,config,events,enabled,created) VALUES (?,?,?,?,?,?)",
                (
                    kind,
                    name,
                    self.box.encrypt(json.dumps(config)),
                    json.dumps(events),
                    int(enabled),
                    time.time(),
                ),
            )
            return int(cur.lastrowid or 0)

    def update_channel(
        self, id: int, name: str, config: dict[str, Any] | None, events: list[str], enabled: bool
    ) -> bool:
        fields, args = "name=?,events=?,enabled=?", [name, json.dumps(events), int(enabled)]
        if config is not None:
            fields += ",config=?"
            args.append(self.box.encrypt(json.dumps(config)))
        with self.db.tx() as c:
            return bool(c.execute(f"UPDATE channels SET {fields} WHERE id=?", (*args, id)).rowcount)

    def delete_channel(self, id: int) -> bool:
        with self.db.tx() as c:
            return bool(c.execute("DELETE FROM channels WHERE id=?", (id,)).rowcount)

    def list_channels(self) -> list[dict[str, Any]]:
        rows = self.db.all("SELECT id,kind,name,events,enabled,created FROM channels ORDER BY id")
        return [{**dict(r), "events": json.loads(r["events"]), "enabled": bool(r["enabled"])} for r in rows]

    def channel_config(self, id: int) -> tuple[str, dict[str, Any]] | None:
        row = self.db.one("SELECT kind,config FROM channels WHERE id=?", (id,))
        return (row["kind"], json.loads(self.box.decrypt(row["config"]))) if row else None

    # outbox ---------------------------------------------------------------------------------------------
    def enqueue(self, event: Event, now: float) -> int:
        data = json.dumps(event.to_dict(), ensure_ascii=False)
        with self.db.tx() as c:
            channels = c.execute("SELECT id,events FROM channels WHERE enabled=1").fetchall()
            ids = [r["id"] for r in channels if not json.loads(r["events"]) or event.kind in json.loads(r["events"])]
            c.executemany(
                "INSERT INTO outbox(channel_id,event,next_try,created) VALUES (?,?,?,?)",
                [(i, data, now, now) for i in ids],
            )
            return len(ids)

    def due_outbox(self, now: float, limit: int = 20) -> list[OutboxItem]:
        rows = self.db.all(
            "SELECT outbox.*,channels.kind,channels.config FROM outbox JOIN channels ON channels.id=outbox.channel_id "
            "WHERE outbox.status='pending' AND outbox.next_try<=? ORDER BY outbox.id LIMIT ?",
            (now, limit),
        )
        return [
            OutboxItem(r["id"], r["channel_id"], r["kind"], json.loads(self.box.decrypt(r["config"])),
                       Event.from_dict(json.loads(r["event"])), r["attempts"])
            for r in rows
        ]  # fmt: skip

    def outbox_update(self, id: int, status: str, attempts: int, next_try: float, error: str = "") -> None:
        with self.db.tx() as c:
            c.execute(
                "UPDATE outbox SET status=?,attempts=?,next_try=?,error=? WHERE id=?",
                (status, attempts, next_try, error[:300], id),
            )

    def outbox_rows(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.all("SELECT * FROM outbox ORDER BY id DESC LIMIT ?", (limit,))
        return [{**dict(r), "event": json.loads(r["event"])} for r in rows]

    # logs -----------------------------------------------------------------------------------------------
    def log(self, site_id: int | None, level: str, message: str) -> None:
        with self.db.tx() as c:
            c.execute(
                "INSERT INTO logs(site_id,level,message,created) VALUES (?,?,?,?)",
                (site_id, level, message[:1000], time.time()),
            )
            c.execute("DELETE FROM logs WHERE id <= (SELECT max(id) FROM logs) - ?", (KEEP_LOGS,))

    def logs(self, site_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
        where, args = ("WHERE site_id=?", (site_id,)) if site_id else ("", ())
        return [dict(r) for r in self.db.all(f"SELECT * FROM logs {where} ORDER BY id DESC LIMIT ?", (*args, limit))]

    # sessions & login -----------------------------------------------------------------------------------
    def create_session(self, token_hash: str, csrf: str, expires: float) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
            c.execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash, csrf, expires))

    def get_session(self, token_hash: str, now: float) -> sqlite3.Row | None:
        return self.db.one("SELECT * FROM sessions WHERE token_hash=? AND expires>?", (token_hash, now))

    def delete_session(self, token_hash: str) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def login_attempt(self, ip: str, now: float) -> bool:
        """Count an attempt before checking the password. False once the address used up its attempts."""
        with self.db.tx() as c:
            c.execute("DELETE FROM login_attempts WHERE until<?", (now,))
            row = c.execute("SELECT count FROM login_attempts WHERE ip=?", (ip,)).fetchone()
            if row and row["count"] >= LOGIN_LIMIT:
                return False
            c.execute(
                "INSERT INTO login_attempts VALUES (?,1,?) ON CONFLICT(ip) DO UPDATE SET count=count+1",
                (ip, now + LOGIN_WINDOW),
            )
            return True

    def login_reset(self, ip: str) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM login_attempts WHERE ip=?", (ip,))
