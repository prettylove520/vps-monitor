from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import logging
import sys

from . import __version__
from .config import Settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vpswatch", description="VPS 补货监控")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="启动网页和后台监控")
    sub.add_parser("set-password", help="设置管理员密码")
    sub.add_parser("version", help="显示版本")
    pv = sub.add_parser("preview", help="试运行一个商家适配并打印商品，不保存")
    pv.add_argument("provider", help="商家类型，如 whmcs、jsonapi、html")
    pv.add_argument("options", help="参数 JSON")
    pv.add_argument("--proxy", default="")
    args = parser.parse_args(argv)
    settings = Settings.from_env()

    if args.command == "version":
        print(__version__)
    elif args.command == "set-password":
        from .security import hash_password
        from .services import open_repository

        password = getpass.getpass("管理员密码（至少 12 位）：")
        if len(password) < 12 or password != getpass.getpass("再次输入："):
            print("密码太短或两次输入不一致", file=sys.stderr)
            return 1
        open_repository(settings).set_setting("admin_password", hash_password(password))
        print("管理员密码已保存。")
    elif args.command == "preview":
        from .engine import preview
        from .errors import VpsWatchError
        from .fetch import Fetcher

        try:
            products = asyncio.run(preview(args.provider, json.loads(args.options), args.proxy, Fetcher))
        except (VpsWatchError, ValueError) as error:
            print(f"失败：{error}", file=sys.stderr)
            return 1
        for p in products:
            price = "；".join(str(x) for x in p.prices) or "-"
            print(f"{p.stock.value:13} {p.key:20} {p.name}  {price}  {p.note}")
    elif args.command == "serve":
        import uvicorn

        from .api.app import create_app
        from .services import Services

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        app = create_app(Services.build(settings))
        # proxy_headers off: the app reads X-Forwarded-For itself, and only from trusted proxies.
        uvicorn.run(app, host=settings.host, port=settings.port, proxy_headers=False, access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
