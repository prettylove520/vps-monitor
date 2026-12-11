"""Import a v0.6 installation (watch.db + encryption.key) into v1.

v0.6 had one task per product; v1 has one site per shop with watch rules over its products. Tasks of the same
shop (same adapter, address, parsing rules and proxy) become one site, and every task becomes one watch rule.

What is carried over: tasks (as sites + watches), notification channels v1 knows (Telegram, Bark, Server酱), the
admin password. What is not: BERO tasks and merchant accounts, armed automatic payments (v1 never pays; auto
locking starts off), PushPlus and WeCom channels, per-task channel routing, two-factor login, history and logs.
The v0.6 database is opened read-only and never changed.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit, urlunsplit

from cryptography.fernet import Fernet, InvalidToken
from pydantic import ValidationError

from . import providers
from .domain import Watch
from .errors import ConfigError
from .fetch import check_proxy
from .notify import create_channel
from .store import Repository

VMISS_URL = "https://app.vmiss.com/store/us-los-angeles-tri"
SECRET_SETTINGS = ("telegram_token", "bark_endpoint", "push_serverchan", "push_pushplus", "push_wecom")
GENERIC_NAME_GUESS = "h1, h2, h3, h4, h5, h6, .name, .title, strong"


@dataclass
class Report:
    sites: list[str] = field(default_factory=list)
    watches: int = 0
    channels: list[str] = field(default_factory=list)
    password: bool = False
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        password = "已沿用旧密码" if self.password else "未迁移，请运行 vpswatch set-password"
        out = [
            f"站点 {len(self.sites)} 个：" + ("、".join(self.sites) or "无"),
            f"关注规则 {self.watches} 条",
            "通知渠道：" + ("、".join(self.channels) or "无"),
            "管理员密码：" + password,
        ]
        out += [f"提示：{n}" for n in self.notes]
        out += [f"未迁移：{s}" for s in self.skipped]
        return out


@dataclass
class _Site:
    name: str
    provider: str
    options: dict[str, Any]
    interval: int
    proxy: str
    enabled: bool
    watches: list[Watch] = field(default_factory=list)


class V0:
    """Read-only view of a v0.6 data directory."""

    def __init__(self, db_path: Path):
        if not db_path.is_file():
            raise ConfigError(f"找不到 v0.6 数据库：{db_path}")
        self.conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"tasks", "settings"} <= tables:
            raise ConfigError("这不是 v0.6 的 watch.db（缺少 tasks 或 settings 表）")
        key_path = db_path.parent / "encryption.key"
        self.fernet: Fernet | None = None
        if key_path.is_file():
            raw = bytes.fromhex(key_path.read_text().strip())
            self.fernet = Fernet(base64.urlsafe_b64encode(raw))
        for key in SECRET_SETTINGS:  # fail before anything is written, not halfway through
            self.secret(key)

    def setting(self, key: str) -> str:
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else ""

    def secret(self, key: str) -> str:
        value = self.setting(key)
        if not value:
            return ""
        if self.fernet is None:
            raise ConfigError("缺少 encryption.key，无法解密 v0.6 保存的通知密钥")
        try:
            return self.fernet.decrypt(value.encode()).decode()
        except InvalidToken:
            raise ConfigError("encryption.key 与数据库不匹配，无法解密通知密钥") from None

    def tasks(self) -> list[tuple[int, dict[str, Any], bool]]:
        rows = self.conn.execute("SELECT id, config, enabled FROM tasks ORDER BY id").fetchall()
        return [(r["id"], json.loads(r["config"]), bool(r["enabled"])) for r in rows]

    def close(self) -> None:
        self.conn.close()


def _price(value: Any) -> Decimal | None:
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def _whmcs_base(url: str) -> str:
    p = urlsplit(url)
    path = p.path
    if path.endswith("cart.php"):
        path = path[: -len("cart.php")]
    elif not path.endswith("/"):
        path = path.rsplit("/", 1)[0] + "/"
    return urlunsplit(("https", p.netloc, path or "/", "", ""))


def _pid(url: str, cfg: dict[str, Any]) -> int | None:
    pid = str(cfg.get("pid") or parse_qs(urlsplit(url).query).get("pid", [""])[0]).strip()
    return int(pid) if pid.isdigit() else None


def _convert(task_id: int, cfg: dict[str, Any], enabled: bool, report: Report) -> tuple[tuple, _Site, str] | None:
    """(grouping key, site skeleton, product key) for one task, or None when it cannot be migrated."""
    adapter = cfg.get("adapter", "")
    name = cfg.get("name") or f"任务 {task_id}"
    proxy = cfg.get("proxy", "")
    interval = int(cfg.get("interval") or 60)
    url = cfg.get("url", "")
    host = urlsplit(url).hostname or ""
    if adapter == "whmcs" or adapter == "vmiss":
        if adapter == "vmiss":
            base, pid, label = "https://app.vmiss.com/", 32, "US.LA.TRI.Basic"
            report.notes.append(f"「{name}」原是 VMISS 专用适配，已改为 WHMCS pid 32，请在站点页预览确认")
        else:
            base, pid, label = _whmcs_base(url), _pid(url, cfg), ""
            if pid is None:
                report.skipped.append(f"「{name}」：WHMCS 任务没有 pid")
                return None
        site = _Site(urlsplit(base).hostname or base, "whmcs", {"base_url": base, "products": []}, interval, proxy,
                     enabled)  # fmt: skip
        site.options["products"].append({"pid": pid, "name": label or name})
        return ("whmcs", base, proxy), site, str(pid)
    if adapter == "jsonapi":
        options = {"url": url, "page_url": cfg.get("page_url", ""), "items_path": cfg.get("list_path", ""),
                   "key_field": cfg.get("match_field") or "id", "name_field": "title",
                   "stock_field": cfg.get("stock_field") or "stock", "price_field": cfg.get("price_field", ""),
                   "currency": cfg.get("currency", ""), "only_keys": [str(cfg.get("match_value", ""))]}  # fmt: skip
        key = ("jsonapi", url, options["items_path"], options["key_field"], options["stock_field"],
               options["price_field"], options["page_url"], proxy)  # fmt: skip
        return key, _Site(host, "jsonapi", options, interval, proxy, enabled), str(cfg.get("match_value", ""))
    if adapter == "generic":
        options = {"url": url, "item_selector": cfg.get("scope", ""), "name_selector": GENERIC_NAME_GUESS,
                   "price_selector": cfg.get("price_selector", ""), "currency": cfg.get("currency", ""),
                   "out_stock_text": cfg.get("out_stock", ""), "in_stock_text": cfg.get("in_stock", "")}  # fmt: skip
        site = _Site(f"{host}（{name}）", "html", options, interval, proxy, False)
        report.notes.append(f"「{name}」是通用网页规则，名称选择器是猜的，站点已暂停：请预览确认后再启用")
        return ("html", task_id), site, ""
    if adapter == "bero":
        report.skipped.append(f"「{name}」：BERO 任务不迁移")
    else:
        report.skipped.append(f"「{name}」：不认识的适配方式 {adapter or '（空）'}")
    return None


def _watch(cfg: dict[str, Any], product_key: str, enabled: bool, identity: str = "") -> Watch:
    return Watch(id=0, site_id=0, name=(cfg.get("name") or "关注")[:60],
                 product_keys=(product_key,) if product_key else (), name_contains=identity[:100],
                 max_price=_price(cfg.get("max_price")), currency=(cfg.get("currency") or "").upper(),
                 coupon=(cfg.get("coupon") or "")[:60], auto_order=False, enabled=enabled)  # fmt: skip


def _channels(v0: V0, repo: Repository, report: Report) -> None:
    def add(kind: str, name: str, config: dict[str, Any], enabled: bool) -> None:
        try:
            clean = create_channel(kind, config).config.model_dump(mode="json")
        except (ConfigError, ValidationError, ValueError) as error:
            report.skipped.append(f"{name} 通知：设置不符合 v1 的格式（{str(error)[:80]}）")
            return
        repo.create_channel(kind, name, clean, [], enabled)
        report.channels.append(name + ("" if enabled else "（已停用）"))

    token, chat = v0.secret("telegram_token"), v0.setting("telegram_chat")
    if token and chat:
        add("telegram", "Telegram", {"bot_token": token, "chat_id": chat}, v0.setting("telegram_enabled") != "0")
    endpoint = v0.secret("bark_endpoint")
    if endpoint:
        options = json.loads(v0.setting("bark_options") or "{}")
        p = urlsplit(endpoint)
        add("bark", "Bark", {"server": f"https://{p.hostname}", "device_key": unquote(p.path.strip("/")),
                             "sound": options.get("sound", "alarm")}, bool(options.get("enabled", False)))  # fmt: skip
    for name, label in (("serverchan", "Server酱"), ("pushplus", "PushPlus"), ("wecom", "企业微信")):
        raw = v0.secret("push_" + name)
        if not raw:
            continue
        saved = json.loads(raw)
        if name == "serverchan":
            add("serverchan", label, {"send_key": saved.get("secret", "")}, bool(saved.get("enabled")))
        else:
            report.skipped.append(f"{label} 通知：v1 暂不支持，请改用 Telegram、Bark 或 Server酱")
    if v0.setting("admin_totp"):
        report.notes.append("v0.6 的两步验证不迁移，v1 只用密码登录（请用强密码，并放在 HTTPS 后面）")


def import_v0(db_path: Path, repo: Repository, *, force: bool = False) -> Report:
    if repo.list_sites() and not force:
        raise ConfigError("v1 里已经有站点了。为避免重复导入，请在空数据目录里导入，或加 --force")
    v0 = V0(db_path)
    report = Report()
    try:
        groups: dict[tuple, _Site] = {}
        for task_id, cfg, enabled in v0.tasks():
            converted = _convert(task_id, cfg, enabled, report)
            if converted is None:
                continue
            key, site, product_key = converted
            target = groups.setdefault(key, site)
            if target is not site:  # another task of the same shop
                target.interval = min(target.interval, site.interval)
                target.enabled = target.enabled or site.enabled
                if site.provider == "whmcs":
                    pids = {p["pid"] for p in target.options["products"]}
                    target.options["products"] += [p for p in site.options["products"] if p["pid"] not in pids]
                elif site.provider == "jsonapi":
                    target.options["only_keys"] += site.options["only_keys"]
            identity = cfg.get("identity", "") if site.provider == "html" else ""
            target.watches.append(_watch(cfg, product_key, enabled, identity))
        for site in groups.values():
            _save_site(site, repo, report)
        _channels(v0, repo, report)
        stored = v0.setting("admin_password")
        if stored and not repo.get_setting("admin_password"):
            repo.set_setting("admin_password", stored)  # werkzeug format; upgraded to scrypt on first login
            report.password = True
    finally:
        v0.close()
    repo.log(None, "info", "已从 v0.6 导入：" + "；".join(report.lines())[:900])
    return report


def _save_site(site: _Site, repo: Repository, report: Report) -> None:
    try:
        provider = providers.create(site.provider, site.options)
    except ConfigError as error:
        report.skipped.append(f"站点「{site.name}」：{error}（关联的 {len(site.watches)} 条关注一起跳过）")
        return
    meta = provider.meta
    try:
        proxy = check_proxy(site.proxy)
    except ConfigError:
        proxy = ""
        report.notes.append(f"站点「{site.name}」的代理格式 v1 不认识，已改为直连，请到站点设置里重新填写")
    interval = max(site.interval, meta.min_interval)
    names = {s.name for s in repo.list_sites()}
    name, n = site.name[:60] or meta.label, 2
    while name in names:
        name, n = f"{site.name[:55]} {n}", n + 1
    site_id = repo.create_site(name, site.provider, provider.options.model_dump(mode="json"), interval,
                               proxy, site.enabled)  # fmt: skip
    for watch in site.watches:
        repo.create_watch(dataclasses.replace(watch, site_id=site_id))
        report.watches += 1
    report.sites.append(name)
