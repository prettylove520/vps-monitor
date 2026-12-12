from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import logging
import os
import sys
from typing import Any

from . import __version__
from .config import Settings


def main(argv: list[str] | None = None) -> int:
    # The database, secret.key and backups hold credentials. systemd sets UMask=0077 for the service, but commands
    # run by hand or by the install script (runuser) inherit 022 and would create world-readable files.
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="vpswatch", description="VPS 补货监控")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="启动网页和后台监控")
    sub.add_parser("set-password", help="设置管理员密码")
    sub.add_parser("version", help="显示版本")
    sub.add_parser("has-password", help="已设置管理员密码时退出码为 0（安装脚本用）")
    pv = sub.add_parser("preview", help="试运行一个商家适配并打印商品，不保存")
    pv.add_argument("provider", help="商家类型，如 whmcs、jsonapi、html")
    pv.add_argument("options", help="参数 JSON")
    pv.add_argument("--proxy", default="")
    iv = sub.add_parser("import-v0", help="从 v0.6 的 watch.db 导入任务、通知渠道和管理员密码（只读旧库）")
    iv.add_argument("db", help="v0.6 的 watch.db，例如 /var/lib/vps-watch/watch.db（encryption.key 需在同一目录）")
    iv.add_argument("--force", action="store_true", help="v1 里已有站点时仍然导入")
    args = parser.parse_args(argv)
    settings = Settings.from_env()

    if args.command == "version":
        print(__version__)
    elif args.command == "has-password":
        from .services import open_repository

        return 0 if open_repository(settings).get_setting("admin_password") else 1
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
    elif args.command == "import-v0":
        from pathlib import Path

        from .errors import VpsWatchError
        from .importer import import_v0
        from .services import open_repository

        try:
            report = import_v0(Path(args.db), open_repository(settings), force=args.force)
        except VpsWatchError as error:
            print(f"导入失败：{error}", file=sys.stderr)
            return 1
        print("\n".join(report.lines()))
    elif args.command == "serve":
        import uvicorn

        from .api.app import create_app
        from .services import Services

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        app = create_app(Services.build(settings))
        uvicorn.Server(server_config(app, settings.host, settings.port)).run()
    return 0


def server_config(app: Any, host: str, port: int) -> Any:
    import uvicorn

    return uvicorn.Config(
        app,
        host=host,
        port=port,
        # proxy_headers off: the app reads X-Forwarded-For itself, and only from trusted proxies.
        proxy_headers=False,
        access_log=False,
        # Open pages hold /api/stream (server-sent events) for hours and never close it themselves. Without a limit
        # uvicorn waits for them forever and systemd has to SIGKILL the service after 90 s on every restart.
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    sys.exit(main())
