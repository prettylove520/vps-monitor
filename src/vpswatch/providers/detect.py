"""Guess which provider fits a shop from one pasted address, and pre-fill its settings.

At most two requests: the page itself, and for a WHMCS shop its cart.php (to list product groups).
The guess is only a starting point: the site editor still previews the settings before saving.

  WHMCS      the address or the page shows WHMCS (cart.php, clientarea.php, rp=/store, "Powered by WHMCS",
             order links cart.php?a=add&pid=N) -> base address + product groups or pids found on the pages
  JSON       the address answers JSON -> the first list of objects and the fields that look like id/name/stock/price
  HTML       products and prices are in the page source -> repeated product-card selector, name, price, sold-out text
  otherwise  the page is drawn by JavaScript -> JSON, with the steps to find its endpoint in the browser
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Tag
from httpx import Headers

from ..errors import Blocked, FetchError, ParseError
from ..fetch import Fetcher, Response, check_url
from .util import visible_soup
from .whmcs import ADD_LINK, MAX_PIDS, OUT_OF_STOCK, group_products

WHMCS_PATHS = ("cart.php", "clientarea.php", "submitticket.php", "knowledgebase.php", "announcements.php")
WHMCS_MARKERS = ("powered by whmcs", "whmcs", "templates/orderforms", "rp=/store", "rp=/login", "clientarea.php")
GROUP_LINK = re.compile(r"cart\.php\?(?:[^\"'#]*?&(?:amp;)?)?gid=(\d+)")
PRICE = re.compile(
    r"(?:[$€£¥￥]|\b(?:USD|EUR|CNY|RMB|HKD|GBP|JPY)\b)\s?\d"
    r"|\d+(?:[.,]\d{1,2})?\s?(?:[$€£¥￥元]|USD|EUR|CNY|HKD)"
)
CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "CNY", "￥": "CNY", "元": "CNY"}
NAME_KEYS = ("name", "title", "product_name", "productName", "label")
KEY_KEYS = ("id", "pid", "key", "sku", "slug", "code", "product_id", "productId")
STOCK_KEYS = ("stock", "qty", "quantity", "inventory", "available", "in_stock", "inStock", "stock_num", "remain",
              "remaining", "stock_count", "stockCount", "available_count")  # fmt: skip
PRICE_KEYS = ("price", "amount", "monthly", "price_monthly", "cost", "fee")


def result(provider: str, options: dict[str, Any], confidence: str, reasons: list[str], hint: str = "") -> dict:
    return {"provider": provider, "options": options, "confidence": confidence, "reasons": reasons, "hint": hint}


GENERIC_TITLES = (
    "shopping cart", "cart", "store", "shop", "order", "order now", "products", "client area", "clientarea",
    "portal", "home", "homepage", "billing", "login", "configure", "checkout", "welcome", "购物车", "商店", "订购",
    "产品", "客户中心", "用户中心", "首页", "登录", "結帳", "購物車",
)  # fmt: skip
TITLE_SPLIT = re.compile(r"\s+[-|–—·:]\s+|\s*[|｜]\s*")
PRODUCT_TITLE = (
    ".product-info .product-title", "#productConfigurationForm .product-title", ".product-title",
    ".summary-container .product-name", ".order-summary .product-name", "#producttotal .product-name",
    ".product-name", ".product-info h3", ".product-info strong",
)  # fmt: skip


async def detect(url: str, fetcher: Fetcher) -> dict[str, Any]:
    out = await _detect(url, fetcher)
    out["name"] = out.pop("site_name", "") or (urlsplit(url).hostname or "").removeprefix("www.")[:60]
    return out


def site_name(html: str) -> str:
    """The shop's own name: og:site_name, else the part of <title> that is not "Shopping Cart" or the like."""
    soup = BeautifulSoup(html[:200_000], "html.parser")
    meta = soup.find("meta", attrs={"property": "og:site_name"}) or soup.find(
        "meta", attrs={"name": "application-name"}
    )
    if meta and meta.get("content", "").strip():
        return meta["content"].strip()[:60]
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    parts = [p.strip() for p in TITLE_SPLIT.split(title) if p.strip()]
    useful = [p for p in parts if p.casefold() not in GENERIC_TITLES and len(p) <= 60]
    return useful[-1] if useful else ""


def product_title(html: str) -> str:
    """Product name on WHMCS's configure-product page (standard and common third-party order forms)."""
    soup = visible_soup(html)
    for css in PRODUCT_TITLE:
        node = soup.select_one(css)
        if node and (text := node.get_text(" ", strip=True)) and len(text) <= 100:
            return text
    return ""


async def _detect(url: str, fetcher: Fetcher) -> dict[str, Any]:
    parts = check_url(url)
    pid = parse_qs(parts.query).get("pid", [""])[0]
    try:
        page = await fetcher.get(url)
    except (FetchError, ParseError) as error:
        if not whmcs_signs(parts.path, parts.query, url, ""):
            raise
        # the address alone says WHMCS: fill in what it tells, the preview will show whether the shop can be read
        base = whmcs_base(Response(url, 0, Headers(), ""))
        options = {"base_url": base, "products": [{"pid": int(pid), "name": ""}] if pid.isdigit() else [], "groups": []}
        gid = parse_qs(parts.query).get("gid", [""])[0]
        if gid.isdigit():
            options["groups"] = [int(gid)]
        reasons = ["网址是 WHMCS 的页面", f"但这次没打开页面：{error}"]
        hint = (
            "这个网站开了人机验证，监控大概率读不到，建议换一个商家或找它不经过验证的库存接口。"
            if isinstance(error, Blocked) and "人机验证" in str(error)
            else "网站拦了服务器或暂时打不开：可以在下面填出口代理再预览。"
        ) + ("" if pid.isdigit() or gid.isdigit() else "还需要填商品 pid 或商品组 gid。")
        return result("whmcs", options, "medium", reasons, hint)
    if is_json(page):
        return guess_json(page)
    out = await _guess_page(page, parts, pid, fetcher)
    out["site_name"] = site_name(page.text)
    return out


async def _guess_page(page: Response, parts: Any, pid: str, fetcher: Fetcher) -> dict[str, Any]:
    lowered = page.text.casefold()
    whmcs_reasons = whmcs_signs(parts.path, parts.query, page.url, lowered)
    if whmcs_reasons:
        return await guess_whmcs(page, fetcher, whmcs_reasons, int(pid) if pid.isdigit() else 0)
    html = guess_html(page)
    if html:
        return html
    try:
        async with asyncio.timeout(DISCOVER_BUDGET):
            found = await discover_api(page, fetcher)
    except TimeoutError:
        found = None
    if found:
        return found
    return result(
        "jsonapi",
        {"page_url": page.url},
        "low",
        ["网页源代码里没有商品和价格（商品是 JavaScript 加载的），也没能从页面脚本里自动找到可读的商品接口"],
        "常见原因：接口要 POST 请求或带登录信息，或被人机验证挡住。"
        "可以按 F12 打开开发者工具 → Network（网络）→ Fetch/XHR，刷新页面，点开每个请求看「响应」，"
        "找到含商品名和库存的那个，把它的地址填到「接口地址」。",
    )


# JavaScript pages: look for the data endpoint ------------------------------------------------------------
DISCOVER_BUDGET = 40.0  # seconds for the whole search
MAX_SCRIPTS = 6
MAX_CANDIDATES = 8
CANDIDATE_GAP = 0.5  # seconds between requests to the same site
SCRIPT_SRC = re.compile(r"<script[^>]+src=[\"']([^\"']+\.js[^\"']*)[\"']", re.I)
API_URL = re.compile(r"[\"'`](https://[A-Za-z0-9.-]+(?::443)?/[A-Za-z0-9_./~%?=&-]{2,160})[\"'`]")
API_PATH = re.compile(
    r"[\"'`](/(?:api|v\d|json|ajax|data|rest|public)[A-Za-z0-9_./-]{1,120})(?:\?[A-Za-z0-9_=&.-]{0,80})?[\"'`]"
)
BASE_URL = re.compile(
    r"(?:baseURL|baseUrl|BASE_URL|API_URL|apiUrl|API_BASE|apiBase)[\"']?\s*[:=]\s*[\"'`](https://[A-Za-z0-9.-]+)", re.I
)
GOOD_WORDS = ("stock", "inventory", "product", "plan", "package", "goods", "sku", "commodity", "vps", "list", "store")
BAD_WORDS = ("login", "logout", "auth", "token", "user", "account", "comment", "cart", "order", "pay", "admin",
             "register", "password", "captcha", "upload", "like", "feedback", "recommend", "notice", "banner",
             "analytics", "track", "log")  # fmt: skip
ASSET_END = (
    ".js",
    ".css",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".gif",
    ".webp",
    ".ico",
    ".woff",
    ".woff2",
    ".map",
    ".html",
)


def same_site(a: str, b: str) -> bool:
    """Same registrable-ish domain: shop.example.com and api.example.com."""
    return a == b or a.split(".")[-2:] == b.split(".")[-2:]


def api_score(url: str) -> int:
    tail = urlsplit(url).path.casefold()
    if any(bad in tail for bad in BAD_WORDS) or tail.endswith(ASSET_END) or "${" in url or ":" in tail:
        return -1
    return sum(word in tail for word in GOOD_WORDS)


def api_candidates(page: Response, sources: list[str]) -> list[str]:
    host = urlsplit(page.url).hostname or ""
    own = urlsplit(page.url)._replace(path="", query="", fragment="").geturl()
    text = "\n".join(sources)
    origins = []  # a base address the scripts declare beats the page's own address for relative paths
    for base in BASE_URL.findall(text):
        if base not in origins and same_site(urlsplit(base).hostname or "", host):
            origins.append(base)
    origins.append(own)
    found: dict[str, int] = {}
    for url in API_URL.findall(text):
        if same_site(urlsplit(url).hostname or "", host) and (score := api_score(url)) >= 0:
            found.setdefault(url, score)
    for path in API_PATH.findall(text):
        for origin in origins:
            url = origin + path
            if (score := api_score(url)) >= 0:
                found.setdefault(url, score)
    ranked = sorted(found, key=lambda u: -found[u])  # sorted is stable: page order breaks ties
    return [u for u in ranked if found[u] > 0][:MAX_CANDIDATES]


async def discover_api(page: Response, fetcher: Fetcher) -> dict[str, Any] | None:
    """Read the page's own scripts for API addresses and GET the likeliest ones until one returns a product list.

    Only GET, only the same site, a handful of requests. It cannot see endpoints that need POST, a login or a
    browser check; those fall through to the manual steps.
    """
    host = urlsplit(page.url).hostname or ""
    sources = [page.text]
    scripts = [urljoin(page.url, s) for s in SCRIPT_SRC.findall(page.text)]
    scripts = [s for s in dict.fromkeys(scripts) if same_site(urlsplit(s).hostname or "", host)][:MAX_SCRIPTS]
    for src in scripts:
        try:
            sources.append((await fetcher.get(src)).text)
        except (FetchError, ParseError):
            continue
        await asyncio.sleep(CANDIDATE_GAP)
    tried = 0
    for url in api_candidates(page, sources):
        tried += 1
        try:
            reply = await fetcher.get(url)
            if not is_json(reply):
                continue
            guess = guess_json(reply)
        except (FetchError, ParseError):
            continue
        finally:
            await asyncio.sleep(CANDIDATE_GAP)
        if guess["options"].get("stock_field") and guess["options"].get("name_field"):
            guess["options"]["page_url"] = page.url
            guess["reasons"] = [
                f"商品是 JavaScript 加载的；从页面脚本里找到商品接口 {url}（试了 {tried} 个地址）",
                *guess["reasons"],
            ]
            guess["hint"] = "接口是自动找的，预览核对商品名和库存是否对；不对就按 F12 手动找。"
            return guess
    return None


# WHMCS ----------------------------------------------------------------------------------------------------
def whmcs_signs(path: str, query: str, final_url: str, lowered: str) -> list[str]:
    reasons = []
    last = path.rsplit("/", 1)[-1].casefold()
    if last in WHMCS_PATHS or "rp=/store" in query or "rp=/store" in final_url:
        reasons.append("网址是 WHMCS 的页面（cart.php / clientarea.php / rp=/store）")
    if "powered by whmcs" in lowered or 'content="whmcs' in lowered:
        reasons.append("页面写着 Powered by WHMCS")
    if ADD_LINK.search(lowered):
        reasons.append("页面里有 WHMCS 的下单链接 cart.php?a=add&pid=")
    elif not reasons and sum(m in lowered for m in WHMCS_MARKERS) >= 2:
        reasons.append("页面里有 WHMCS 模板的特征")
    return reasons


def whmcs_base(page: Response) -> str:
    """Directory holding cart.php: from the address itself, else from the first cart.php link on the page."""
    parts = urlsplit(page.url)
    last = parts.path.rsplit("/", 1)[-1]
    if last.casefold() in WHMCS_PATHS or last.casefold() == "index.php":
        return urlunsplit(("https", parts.netloc, parts.path[: -len(last)] or "/", "", ""))
    soup = BeautifulSoup(page.text, "html.parser")
    for link in soup.find_all("a", href=True):
        href = link["href"]
        if "cart.php" in href or "clientarea.php" in href:
            target = urlsplit(urljoin(page.url, href))
            if target.hostname == parts.hostname:
                path = target.path.rsplit("/", 1)[0] + "/"
                return urlunsplit(("https", target.netloc, path, "", ""))
    return urlunsplit(("https", parts.netloc, "/", "", ""))


def found_groups(text: str) -> list[int]:
    return list(dict.fromkeys(int(g) for g in GROUP_LINK.findall(text.replace("&amp;", "&"))))[:10]


async def guess_whmcs(page: Response, fetcher: Fetcher, reasons: list[str], pid: int = 0) -> dict[str, Any]:
    base = whmcs_base(page)
    notes = list(reasons)
    if pid:  # an order link was pasted: watch exactly that product, named as the shop names it
        name = product_title(page.text)
        if not name:  # sold out pages carry no title: look the pid up on the store front
            try:
                name = dict(group_products((await fetcher.get(urljoin(base, "cart.php"))).text)).get(pid, "")
            except (FetchError, ParseError):
                name = ""
        options = {"base_url": base, "products": [{"pid": pid, "name": name}], "groups": []}
        notes.append(f"网址是下单链接，监控「{name}」（pid {pid}）" if name else f"网址是下单链接，监控商品 pid {pid}")
        return result("whmcs", options, "high", notes, "想多监控几款，在下面继续加 pid 或商品组。")
    query = parse_qs(urlsplit(page.url).query)
    gid = next((int(g) for g in query.get("gid", []) if g.isdigit()), 0)
    items = group_products(page.text)
    if items:  # a product list is on screen: fill the table with every machine and its name
        options = {"base_url": base, "products": [{"pid": p, "name": n} for p, n in items[:MAX_PIDS]], "groups": []}
        notes.append(f"找到 {len(items)} 款机器，已按商家写的名称填好")
        hint = "删掉不想监控的行即可。" + (f"想让以后新上架的机器也自动加入，可以改填商品组 gid {gid}。" if gid else "")
        return result("whmcs", options, "high", notes, hint)
    groups = [gid] if gid else found_groups(page.text)
    if not groups:
        try:  # the store front lists the groups
            cart = await fetcher.get(urljoin(base, "cart.php"))
        except (FetchError, ParseError):
            cart = None
        if cart is not None:
            groups = found_groups(cart.text)
            items = group_products(cart.text)
    options: dict[str, Any] = {"base_url": base, "products": [], "groups": []}
    if groups:
        options["groups"] = groups
        notes.append(f"找到 {len(groups)} 个商品组，检查时会自动列出组里的全部商品")
        hint = "预览会列出每台机器的名称。想把机器逐个填进表格，就贴某个分类页（网址带 cart.php?gid=）重新识别。"
    elif items:
        options["products"] = [{"pid": pid, "name": name} for pid, name in items[:MAX_PIDS]]
        notes.append(f"找到 {len(items)} 个下单链接")
        hint = "只留下想监控的商品即可。"
    else:
        # a WHMCS mention without a reachable store (a WHMCS customer's landing page, or WHMCS's own site)
        notes.append("但没找到商品组或下单链接")
        hint = (
            "打开商家的购买页，把「立即订购」链接 cart.php?a=add&pid= 后面的数字填进来；"
            "或者把购买页网址贴进来重新识别。"
        )
        return result("whmcs", options, "low", notes, hint)
    return result("whmcs", options, "high", notes, hint)


# JSON -----------------------------------------------------------------------------------------------------
def is_json(page: Response) -> bool:
    if "json" in page.headers.get("content-type", ""):
        return True
    return page.text.lstrip()[:1] in ("{", "[") and "<html" not in page.text[:500].casefold()


def find_list(data: Any, path: str = "", depth: int = 0) -> tuple[str, list[dict[str, Any]]] | None:
    if isinstance(data, list) and data and all(isinstance(x, dict) for x in data[:5]):
        return path, data
    if isinstance(data, dict) and depth < 4:
        for key, value in data.items():
            found = find_list(value, f"{path}.{key}" if path else str(key), depth + 1)
            if found:
                return found
    return None


def pick(item: dict[str, Any], names: tuple[str, ...], kinds: tuple[type, ...]) -> str:
    lowered = {k.casefold(): k for k in item}
    for name in names:
        key = lowered.get(name.casefold())
        if key is not None and isinstance(item[key], kinds):
            return key
    return ""


def guess_json(page: Response) -> dict[str, Any]:
    try:
        data = json.loads(page.text)
    except ValueError:
        raise ParseError("网址返回的内容像 JSON，但解析失败") from None
    found = find_list(data)
    if not found:
        return result("jsonapi", {"url": page.url}, "low", ["网址返回的是 JSON，但没找到商品列表"],
                      "在 JSON 里找到商品数组的位置，填进「商品列表路径」，如 data.items。")  # fmt: skip
    path, items = found
    sample = items[0]
    options: dict[str, Any] = {"url": page.url, "items_path": path}
    fields = {
        "key_field": pick(sample, KEY_KEYS, (int, str)),
        "name_field": pick(sample, NAME_KEYS, (str,)),
        "stock_field": pick(sample, STOCK_KEYS, (int, float, bool, str)),
        "price_field": pick(sample, PRICE_KEYS, (int, float, str)),
    }
    options.update({k: v for k, v in fields.items() if v})
    missing = [label for k, label in (("name_field", "名称"), ("stock_field", "库存")) if not fields[k]]
    reasons = [f"网址返回 JSON，商品列表在{f' {path}' if path else '最外层'}，共 {len(items)} 项"]
    hint = f"没认出{'、'.join(missing)}字段，请对照接口内容填写。" if missing else "预览核对一下字段是否正确。"
    return result("jsonapi", options, "medium" if missing else "high", reasons, hint)


# plain HTML -----------------------------------------------------------------------------------------------
SOLD_BY_LANG = {"de": "Ausverkauft", "zh": "缺货", "fr": "Rupture de stock", "es": "Agotado", "it": "Esaurito"}
SKIP_ATTRS = {"class", "id", "style", "href", "src", "alt", "title", "role", "type", "name", "value", "target", "rel"}
HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]


def selectors(tag: Tag) -> list[str]:
    """Selectors that could pick every card of a list: a class, or an attribute whose value only differs by number
    (wire:click="selectPackage(40)", data-plan="plan-3"), for cards that have no class of their own."""
    found = []
    classes = [c for c in tag.get("class", []) if re.fullmatch(r"[A-Za-z_][\w-]*", c)]
    if classes:
        found.append(f"{tag.name}.{classes[0]}")
    for attr, value in tag.attrs.items():
        if attr in SKIP_ATTRS or not isinstance(value, str):
            continue
        match = re.fullmatch(r"([A-Za-z][A-Za-z_.:-]{2,40}?)[(_-]?\d+\)?", value)
        if match and re.fullmatch(r"[A-Za-z@:_.-]+", attr):
            found.append(f'{tag.name}[{attr.replace(":", chr(92) + ":")}^="{match.group(1)}"]')
    return found


def pinpoint(card: Tag, target: Tag) -> str:
    """A selector that, searched inside the card, finds `target` first: tag + one or two of its classes."""
    classes = [c for c in target.get("class", []) if re.fullmatch(r"[A-Za-z_][\w-]*", c)]
    options = [f"{target.name}.{c}" for c in classes]
    options += [f"{target.name}.{a}.{b}" for n, a in enumerate(classes) for b in classes[n + 1 :]]
    options.append(target.name)  # most descriptive first, the bare tag last
    for css in options:
        hit = card.select_one(css)
        if hit is target:
            return css
    return ""


def is_stock_word(text: str) -> bool:
    folded = text.strip().casefold()
    return folded in ("in stock", "available", "verfügbar", "有货", "sold out") or any(
        w == folded for w in OUT_OF_STOCK
    )


def name_of(card: Tag) -> Tag | None:
    """The element inside a card that names the product: a heading, else a name/title class, else bold text.
    A sold-out banner ("Ausverkauft") laid over the card is not the name."""
    for found in (
        card.find_all(HEADINGS),
        card.find_all(class_=re.compile(r"name|title", re.I)),
        card.find_all(["strong", "b"]),
    ):
        for tag in found:
            text = tag.get_text(" ", strip=True)
            if text and not is_stock_word(text) and not PRICE.search(text) and len(text) <= 100:
                return tag
    return None


def price_of(card: Tag) -> Tag | None:
    """The smallest element holding a price, preferring one whose class says price."""
    named = card.find(class_=re.compile(r"price|amount|cost|preis", re.I))
    if named is not None and PRICE.search(named.get_text(" ", strip=True)):
        return named
    holders = [t for t in card.find_all(True) if PRICE.search(t.get_text(" ", strip=True))]
    return min(holders, key=lambda t: len(t.get_text(strip=True)), default=None)


def guess_html(page: Response) -> dict[str, Any] | None:
    """Find a selector that repeats on several elements which each hold a name and a price: the product cards."""
    soup = visible_soup(page.text)
    page_text = soup.get_text(" ", strip=True)
    lowered = page_text.casefold()
    sold = next((w for w in OUT_OF_STOCK if w in lowered), "")
    counts: Counter[str] = Counter()
    for tag in soup.find_all(True):
        text = tag.get_text(" ", strip=True)
        if len(text) < 1500 and PRICE.search(text) and name_of(tag) is not None:
            for sel in selectors(tag):
                counts[sel] += 1
    cards = [(sel, n) for sel, n in counts.items() if 2 <= n <= 200]
    # a sold-out label belongs to its card: when the page shows one, the cards must contain it
    if sold:
        labelled = [c for c in cards if any(sold in t.get_text(" ", strip=True).casefold() for t in soup.select(c[0]))]
        cards = labelled or cards
    if not cards:
        return None

    # the innermost repeated element that still holds a name and a price: fewest characters per card
    def size(sel: str) -> int:
        return sum(len(t.get_text(strip=True)) for t in soup.select(sel)) // max(1, len(soup.select(sel)))

    best = min(cards, key=lambda c: (-min(c[1], 50), size(c[0])))
    item_sel = best[0]
    # a wrapper that holds exactly one of these cards is the real card: labels such as a sold-out banner sit in the
    # wrapper next to the box, not inside it
    for sel, n in cards:
        if n == best[1] and sel != item_sel:
            outer = {id(t) for t in soup.select(sel)}
            if all(outer & {id(a) for a in t.parents} for t in soup.select(item_sel)):
                item_sel = sel
    first = soup.select(item_sel)
    card = first[0]
    options: dict[str, Any] = {"url": page.url, "item_selector": item_sel}
    if (name_tag := name_of(card)) is not None:
        options["name_selector"] = pinpoint(card, name_tag) or name_tag.name
    if (price_tag := price_of(card)) is not None and (price_sel := pinpoint(card, price_tag)):
        options["price_selector"] = price_sel
    for symbol, code in CURRENCY.items():
        if symbol in page_text:
            options["currency"] = code
            break
    if sold:
        start = lowered.index(sold)
        options["out_stock_text"] = page_text[start : start + len(sold)]
    else:  # nothing sold out right now: guess the usual wording for the page's language, the user confirms it
        lang = str((soup.html or soup).get("lang", "")).casefold()
        options["out_stock_text"] = next((w for k, w in SOLD_BY_LANG.items() if lang.startswith(k)), "Out of Stock")
    reasons = [f"商品写在网页源代码里：{len(first)} 个「{item_sel}」，每个都带价格"]
    hint = "选择器是自动猜的，请预览核对商品名和价格。"
    if not sold:
        hint += (
            f"页面上现在没有缺货文字（可能正好有货），「缺货文字」先按页面语言填了「{options['out_stock_text']}」，"
            "请对照商家缺货时的写法确认。"
        )
    return result("html", options, "medium", reasons, hint)
