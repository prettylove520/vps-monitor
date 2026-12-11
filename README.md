# VPS Watch v1（开发中）

自托管的 VPS 补货监控：一个站点监控多个商品，有货时多渠道提醒，可选自动锁单（只生成未付款账单，不会自动付款）。

> 当前稳定版是 `main` 分支上的 v0.6.x。v1 是完全重写，在 `v1` 分支开发，完成迁移工具后再合并发布。

- 架构说明：[docs/architecture.md](docs/architecture.md)
- 内置商家：WHMCS（按 pid）、JSON 接口、通用网页规则
- 通知渠道：Telegram、Bark、Server 酱、Webhook

## 开发

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q
ruff check src tests && ruff format --check src tests
```

试跑一个商家适配，不启动服务、不保存：

```bash
vpswatch preview whmcs '{"base_url":"https://example.com/billing/","products":[{"pid":1}]}'
```

启动：

```bash
export VPSWATCH_DATA=./data VPSWATCH_COOKIE_SECURE=0
vpswatch set-password
vpswatch serve   # http://127.0.0.1:18080
```

网页前端在 `web/`（Vue 3 + Vite），构建产物放进 Python 包里由 `vpswatch serve` 直接提供：

```bash
cd web && npm ci && npm run build   # 输出到 src/vpswatch/web/dist
npm run dev                         # 开发模式，http://127.0.0.1:5173，接口转发到 18080
```

## 原则

- 不绕过验证码或人机验证，不伪装浏览器。网站拒绝访问时放慢重试，并通知你。
- 不自动付款。
- 只访问公网 HTTPS 地址。通知密钥和代理地址加密保存。

许可证：MIT
