# VPS Watch

自托管的 VPS 补货监控：一个站点监控多个商品，有货时多渠道提醒，可选自动锁单（只生成未付款账单，不会自动付款）。

- 架构说明：[docs/architecture.md](docs/architecture.md)，更新记录：[CHANGELOG.md](CHANGELOG.md)
- 内置商家：WHMCS（按 pid 或商品组，支持锁单）、JSON 接口、通用网页规则
- 通知渠道：Telegram、Bark、Server 酱、Webhook

## 安装（Debian / Ubuntu）

```bash
curl -fsSLO https://github.com/prettylove520/vps-monitor/releases/latest/download/vpswatchctl.sh
sudo bash vpswatchctl.sh install
```

安装最新的 Release（不跟随任何分支），校验 SHA256 后装到 `/opt/vpswatch/releases/<版本>`，数据在 `/var/lib/vpswatch`，服务名 `vpswatch`，网页只监听 `127.0.0.1:18080`，前面放 nginx（示例见 `deploy/nginx.conf.example`）。

```bash
sudo vpswatchctl upgrade          # 升级到最新 Release；新版本起不来会自动退回并恢复数据
sudo vpswatchctl upgrade 1.0.1    # 指定版本
sudo vpswatchctl rollback         # 退回上一个版本（数据库结构变过时需要 --yes，会恢复升级前的数据）
sudo vpswatchctl status
```

每次升级前数据库会备份到 `/var/backups/vpswatch`，保留最近 5 份。

## 从 v0.6 迁移

在装着 v0.6 的服务器上直接执行上面的安装命令。脚本发现 `/var/lib/vps-watch/watch.db` 时会：

1. 停用 v0.6 的服务（`vps-watch-web`、`vps-watch-worker`、网页更新），文件和数据原样保留；
2. 把 v0.6 的数据库和密钥备份一份，再从备份导入：同一个商家的任务合并成一个站点，每个任务变成一条关注规则（价格上限、币种、优惠码沿用）；Telegram、Bark、Server 酱沿用；管理员密码沿用（首次登录后自动换成新的哈希）；
3. 启动 v1。v1 监听的端口和 v0.6 一样，原来的 nginx 不用改。

不迁移的：BERO 任务和商家账号、已开启的自动付款（v1 不付款，自动锁单默认关闭）、PushPlus 和企业微信、按任务指定的通知渠道、两步验证、历史记录。导入结束会逐条列出。

v1 没有正常启动时会自动重新启用 v0.6。之后想退回 v0.6：`sudo vpswatchctl revert-v0`。也可以只导入不安装：`vpswatch import-v0 /var/lib/vps-watch/watch.db`（v0.6 的库只读打开，不会被改动）。

v0.6 网页上的「一键更新」不会把服务器更新到 v1（v1 的文件结构不同，旧的更新程序会拒绝），请用上面的命令迁移。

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
- 不自动付款。锁单流程的每个请求都经过付款拦截，测试断言没有请求碰到付款地址。
- 只访问公网 HTTPS 地址。通知密钥和代理地址加密保存。

许可证：MIT
