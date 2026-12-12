from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from .. import __version__, providers
from ..domain import Site, Watch
from ..errors import ConfigError
from ..fetch import check_proxy
from ..notify import all_kinds, create_channel
from ..notify.channels import check_events
from ..providers import Account
from ..security import hash_password, hash_token, needs_rehash, new_token, verify_password
from ..services import Services
from .auth import COOKIE, SESSION_TTL, client_ip, require_user
from .schemas import AccountIn, ChannelIn, DetectIn, LoginIn, OrderTestIn, PreviewIn, SiteIn, WatchIn

public = APIRouter()
api = APIRouter(prefix="/api", dependencies=[Depends(require_user)])


def svc(request: Request) -> Services:
    return request.app.state.services


def missing(what: str) -> HTTPException:
    return HTTPException(404, f"{what}不存在")


# public ---------------------------------------------------------------------------------------------------
@public.get("/healthz")
def health() -> dict[str, str]:
    return {"application": "vps-watch", "version": __version__}


@public.get("/api/session")
def session(request: Request) -> dict[str, Any]:
    s = svc(request)
    token = request.cookies.get(COOKIE, "")
    row = s.repo.get_session(hash_token(token), time.time()) if token else None
    return {"authenticated": row is not None, "csrf": row["csrf"] if row else "", "version": __version__}


@public.post("/api/login")
def login(body: LoginIn, request: Request, response: Response) -> dict[str, str]:
    s = svc(request)
    ip = client_ip(request, s.settings.trusted_proxies)
    now = time.time()
    if not s.repo.login_attempt(ip, now):
        raise HTTPException(429, "尝试次数过多，请 15 分钟后再试")
    stored = s.repo.get_setting("admin_password")
    if not stored or not verify_password(body.password, stored):
        raise HTTPException(401, "密码不正确，或尚未用 vpswatch set-password 设置管理员密码")
    s.repo.login_reset(ip)
    if needs_rehash(stored):
        s.repo.set_setting("admin_password", hash_password(body.password))
    token, csrf = new_token(), new_token()
    s.repo.create_session(hash_token(token), csrf, now + SESSION_TTL)
    response.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="strict",
                        secure=s.settings.cookie_secure, path="/")  # fmt: skip
    return {"csrf": csrf}


@public.post("/api/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    token = request.cookies.get(COOKIE, "")
    if token:
        svc(request).repo.delete_session(hash_token(token))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


# providers & preview --------------------------------------------------------------------------------------
@api.get("/providers")
def provider_list() -> list[dict[str, Any]]:
    return [providers.describe(m) for m in providers.all_meta()]


@api.post("/preview")
async def preview(body: PreviewIn, request: Request) -> dict[str, Any]:
    from ..engine import preview as run_preview

    s = svc(request)
    proxy = check_proxy(body.proxy)
    if not proxy and body.site_id:
        site = s.repo.get_site(body.site_id)
        proxy = site.proxy if site else ""
    products = await run_preview(body.provider, body.options, proxy, s.engine.fetcher_factory)
    return {"products": [p.to_dict() for p in products]}


@api.post("/detect")
async def detect_site(body: DetectIn, request: Request) -> dict[str, Any]:
    """Paste a shop address, get a provider and pre-filled settings back. Nothing is saved."""
    from ..providers.detect import detect

    async with svc(request).engine.fetcher_factory(check_proxy(body.proxy)) as fetcher:
        return await detect(body.url, fetcher)


# sites ----------------------------------------------------------------------------------------------------
def site_out(s: Services, site: Site) -> dict[str, Any]:
    data = asdict(site)
    data["has_proxy"] = bool(data.pop("proxy"))
    snapshot = s.repo.snapshot(site.id) or {}
    data["products"] = [p.to_dict() for p in snapshot.values()]
    return data


def validated_site(body: SiteIn) -> tuple[dict[str, Any], int]:
    provider = providers.create(body.provider, body.options)
    meta = provider.meta
    interval = meta.default_interval if body.interval is None else body.interval
    if interval < meta.min_interval:
        raise ConfigError(f"{meta.label} 的检查间隔不能少于 {meta.min_interval} 秒")
    return provider.options.model_dump(mode="json"), interval


@api.get("/sites")
def list_sites(request: Request) -> list[dict[str, Any]]:
    s = svc(request)
    return [site_out(s, site) for site in s.repo.list_sites()]


@api.post("/sites", status_code=201)
def create_site(body: SiteIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    options, interval = validated_site(body)
    id = s.repo.create_site(body.name, body.provider, options, interval, check_proxy(body.proxy or ""), body.enabled)
    s.repo.log(id, "info", "站点已创建")
    return site_out(s, s.repo.get_site(id))  # type: ignore[arg-type]


@api.get("/sites/{id}")
def get_site(id: int, request: Request) -> dict[str, Any]:
    s = svc(request)
    site = s.repo.get_site(id)
    if site is None:
        raise missing("站点")
    return site_out(s, site)


@api.put("/sites/{id}")
def update_site(id: int, body: SiteIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    options, interval = validated_site(body)
    proxy = None if body.proxy is None else check_proxy(body.proxy)
    if not s.repo.update_site(id, body.name, body.provider, options, interval, proxy):
        raise missing("站点")
    s.repo.set_site_enabled(id, body.enabled)
    s.repo.log(id, "info", "站点配置已修改，关注状态已重置")
    return get_site(id, request)


@api.delete("/sites/{id}")
def delete_site(id: int, request: Request) -> dict[str, bool]:
    if not svc(request).repo.delete_site(id):
        raise missing("站点")
    return {"ok": True}


@api.post("/sites/{id}/{action}")
async def site_action(id: int, action: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    if action == "check":
        result = await s.engine.check_now(id)
        return {"ok": result.ok, "error": result.error, "alerts": len(result.alerts),
                "products": [p.to_dict() for p in result.products]}  # fmt: skip
    if action not in ("enable", "disable"):
        raise missing("操作")
    if not s.repo.set_site_enabled(id, action == "enable"):
        raise missing("站点")
    return {"ok": True}


# merchant accounts (order locking) ------------------------------------------------------------------------
def parse_cookie_header(raw: str, host: str) -> list[dict[str, str]]:
    raw = raw.strip()
    if raw.lower().startswith("cookie:"):
        raw = raw[7:]
    cookies = []
    for part in raw.split(";"):
        name, sep, value = part.strip().partition("=")
        if not sep or not name.strip():
            continue
        cookies.append({"name": name.strip(), "value": value.strip(), "domain": host, "path": "/"})
    if raw and not cookies:
        raise ConfigError("Cookie 格式应为 name=value; name2=value2")
    return cookies


@api.get("/sites/{id}/account")
def get_account(id: int, request: Request) -> dict[str, Any]:
    s = svc(request)
    if s.repo.get_site(id) is None:
        raise missing("站点")
    return s.repo.account_info(id) or {"site_id": id, "configured": False}


@api.put("/sites/{id}/account")
def put_account(id: int, body: AccountIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    site = s.repo.get_site(id)
    if site is None:
        raise missing("站点")
    provider = providers.create(site.provider, site.options)
    if not provider.meta.can_order:
        raise ConfigError(f"{provider.meta.label} 不支持锁单，不需要商家账号")
    old = s.repo.get_account(id) or Account()
    password = old.password if body.password is None else body.password
    cookies = old.cookies if body.cookies is None else parse_cookie_header(body.cookies, provider.options.host())
    if not cookies and not (body.username and password):
        raise ConfigError("请填写账号和密码，或粘贴已登录的 Cookie")
    s.repo.save_account(id, Account(body.username, password, cookies, body.accept_tos), time.time())
    s.repo.log(id, "info", "商家账号已保存")
    return s.repo.account_info(id)  # type: ignore[return-value]


@api.delete("/sites/{id}/account")
def delete_account(id: int, request: Request) -> dict[str, bool]:
    if not svc(request).repo.delete_account(id):
        raise missing("商家账号")
    return {"ok": True}


@api.post("/sites/{id}/account/check")
async def check_account(id: int, request: Request) -> dict[str, Any]:
    s = svc(request)
    ok, message = await s.orders.check_account(id)
    return {"ok": ok, "message": message, "account": s.repo.account_info(id)}


# watches --------------------------------------------------------------------------------------------------
def watch_from(body: WatchIn, id: int = 0) -> Watch:
    return Watch(id=id, site_id=body.site_id, name=body.name, product_keys=tuple(body.product_keys),
                 name_contains=body.name_contains, max_price=body.max_price, currency=body.currency.upper(),
                 cycle=body.cycle, auto_order=body.auto_order, coupon=body.coupon, max_orders=body.max_orders,
                 enabled=body.enabled)  # fmt: skip


def watch_out(watch: Watch) -> dict[str, Any]:
    return {
        "id": watch.id,
        "site_id": watch.site_id,
        "name": watch.name,
        "enabled": watch.enabled,
        **watch.rule(),
    }


@api.get("/watches")
def list_watches(request: Request, site_id: int | None = None) -> list[dict[str, Any]]:
    return [watch_out(w) for w in svc(request).repo.list_watches(site_id)]


@api.post("/watches", status_code=201)
def create_watch(body: WatchIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    if s.repo.get_site(body.site_id) is None:
        raise missing("站点")
    id = s.repo.create_watch(watch_from(body))
    return watch_out(s.repo.get_watch(id))  # type: ignore[arg-type]


@api.put("/watches/{id}")
def update_watch(id: int, body: WatchIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    if s.repo.get_site(body.site_id) is None:
        raise missing("站点")
    if not s.repo.update_watch(watch_from(body, id)):
        raise missing("关注规则")
    return watch_out(s.repo.get_watch(id))  # type: ignore[arg-type]


@api.post("/watches/{id}/order-test")
async def order_test(id: int, body: OrderTestIn, request: Request) -> dict[str, Any]:
    """Dry run: log in, add to cart, apply the coupon, compare the total, empty the cart. Never submits."""
    s = svc(request)
    watch = s.repo.get_watch(id)
    if watch is None:
        raise missing("关注规则")
    site = s.repo.get_site(watch.site_id)
    if site is None:
        raise missing("站点")
    product = (s.repo.snapshot(site.id) or {}).get(body.product_key)
    if product is None:
        raise ConfigError("站点快照里没有这个商品，请先检查一次站点")
    result = await s.orders.place(site, providers.create(site.provider, site.options), watch, product, dry_run=True)
    if result is None:
        raise ConfigError("这个商品正在锁单，请稍后再试")
    return {"ok": result.ok, "message": result.message, "total": str(result.total.amount) if result.total else ""}


@api.delete("/watches/{id}")
def delete_watch(id: int, request: Request) -> dict[str, bool]:
    if not svc(request).repo.delete_watch(id):
        raise missing("关注规则")
    return {"ok": True}


# channels -------------------------------------------------------------------------------------------------
@api.get("/channel-kinds")
def channel_kinds() -> list[dict[str, Any]]:
    return all_kinds()


@api.get("/channels")
def list_channels(request: Request) -> list[dict[str, Any]]:
    return svc(request).repo.list_channels()


def validated_channel(body: ChannelIn) -> dict[str, Any] | None:
    check_events(body.events)
    if body.config is None:
        return None
    return create_channel(body.kind, body.config).config.model_dump(mode="json")


@api.post("/channels", status_code=201)
def create_channel_route(body: ChannelIn, request: Request) -> dict[str, int]:
    config = validated_channel(body)
    if config is None:
        raise ConfigError("请填写渠道配置")
    return {"id": svc(request).repo.create_channel(body.kind, body.name, config, body.events, body.enabled)}


@api.put("/channels/{id}")
def update_channel(id: int, body: ChannelIn, request: Request) -> dict[str, bool]:
    s = svc(request)
    found = s.repo.channel_config(id)
    if found is None:
        raise missing("渠道")
    if found[0] != body.kind:
        raise ConfigError("不能修改渠道类型，请新建一个渠道")
    s.repo.update_channel(id, body.name, validated_channel(body), body.events, body.enabled)
    return {"ok": True}


@api.delete("/channels/{id}")
def delete_channel(id: int, request: Request) -> dict[str, bool]:
    if not svc(request).repo.delete_channel(id):
        raise missing("渠道")
    return {"ok": True}


@api.post("/channels/test-all")
async def test_all_channels(request: Request) -> list[dict[str, Any]]:
    s = svc(request)
    results = []
    for channel in s.repo.list_channels():
        error = await s.outbox.test(channel["id"])
        results.append({"id": channel["id"], "name": channel["name"], "ok": not error, "error": error})
    return results


@api.post("/channels/{id}/test")
async def test_channel(id: int, request: Request) -> dict[str, Any]:
    error = await svc(request).outbox.test(id)
    return {"ok": not error, "error": error}


# history --------------------------------------------------------------------------------------------------
@api.get("/stock-events")
def stock_events(request: Request, site_id: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
    return svc(request).repo.stock_events(site_id, min(limit, 1000))


@api.get("/logs")
def logs(request: Request, site_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
    return svc(request).repo.logs(site_id, min(limit, 1000))


@api.get("/orders")
def orders(request: Request) -> list[dict[str, Any]]:
    s = svc(request)
    sites = {site.id: site.name for site in s.repo.list_sites()}
    watches = {w.id: w.name for w in s.repo.list_watches()}
    return [{**o, "site_name": sites.get(o["site_id"], ""), "watch_name": watches.get(o["watch_id"], ""),
             "dry_run": bool(o["dry_run"])} for o in s.repo.list_orders()]  # fmt: skip


@api.get("/outbox")
def outbox(request: Request) -> list[dict[str, Any]]:
    return svc(request).repo.outbox_rows()


# live stream ----------------------------------------------------------------------------------------------
@api.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    """Server-sent events: site polled, notification queued. The UI reloads what changed."""
    bus = svc(request).bus

    async def events():  # type: ignore[no-untyped-def]
        async with bus.subscribe() as queue:
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(message, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
