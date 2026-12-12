# VPS Watch v1 架构

本文是 v1 重写的设计说明。v0.6 的代码留在 `main` 分支的历史里，v1 不复用它的结构，只沿用已经验证过的商家判断规则（例如 WHMCS 的加购跳转判断）。

## 1. 目标与边界

**要做到：**

- 一个站点可以监控多个商品。一次抓取得到整站商品快照，所有关注规则都基于这份快照判断，不再一个任务抓一次。
- 新增商家只需写一个文件，前端表单根据商家的参数定义自动生成。
- 通知不丢：先写入发件箱再投递，失败自动重试，服务重启也不会丢。
- 被网站拦截时不停用，改为长间隔自动重试，异常和恢复各通知一次。
- 有货时可以自动锁单，生成未付款账单并推送付款链接。
- 单进程、单个 SQLite 文件、单个 systemd 服务，部署和升级都简单。

**明确不做：**

- 不绕过验证码或 Cloudflare 质询，遇到就报告受限并放慢重试。
- 不自动付款。锁单接口约定必须停在付款前，这一点写进接口约定和测试。
- 不伪装浏览器指纹。需要换出口 IP 时使用站点级代理（参见 `contrib/ssr-socks.sh`）。

## 2. 总体结构

```
                ┌──────────────────────── vpswatch serve（单进程，asyncio）─────────────────────────┐
 浏览器 ─HTTPS─ nginx ─► API（FastAPI）──┐                                                             │
                │                        │ 读写                                                        │
                │   Engine（调度）───────┼──► Repository ──► SQLite（WAL）                            │
                │     │  按站点到期轮询   │                                                             │
                │     ▼                  │                                                             │
                │   Provider.catalog()   │   Outbox（发件箱）──► Channel：Telegram / Bark / Server酱 / Webhook
                │     │ 经 Fetcher 抓取   │        ▲                                                    │
                │     ▼                  │        │ publish(Event)                                     │
                │   快照 → 差异 → 关注匹配 ─┴────────┤                                                    │
                │                                   └── OrderService ──► Orderer.place_order()（只锁单）  │
                └────────────────────────────────────────────────────────────────────────────────────┘
```

v0.6 的网页进程和 worker 是两个进程，要靠心跳判断 worker 是否还活着。v1 合成一个进程，调度和网页同生同死，由 systemd 负责重启，不再需要心跳告警。

## 3. 目录与模块

```
src/vpswatch/
  domain.py           领域模型：Product、Price、Stock、Change、Watch、Site、Event。纯数据，不做 I/O
  errors.py           错误分类：ConfigError、Blocked、RateLimited、TransientError、ProxyError、ParseError
  config.py           从环境变量读取配置
  security.py         scrypt 密码哈希、Fernet 加密（通知密钥和代理地址）、会话令牌
  fetch.py            唯一的出网通道：只允许 HTTPS、拦截内网地址、限制响应大小、把 HTTP 状态归类成错误
  providers/          商家适配
    base.py           Provider（必须实现）、Orderer（可选，只锁单）、Options（参数模型即表单定义）
    registry.py       注册表：按 kind 查找、校验参数、导出 JSON Schema 给前端
    whmcs.py          通用 WHMCS：用 cart.php?a=add&pid= 是否跳到配置页判断库存
    jsonapi.py        通用 JSON 接口：适用于 JavaScript 渲染的商店（如 ESTKme）
    html.py           通用 HTML：CSS 选择器加有货 / 缺货文字
    detect.py         贴网址自动识别（/api/detect）：猜出商家类型并预填参数，不保存；一般 1～2 次请求，JavaScript 页面会再读脚本找接口（最多 6 个脚本、8 个接口、40 秒）
  engine/
    diff.py           快照合并（UNKNOWN 沿用上次状态）与差异计算
    policy.py         成功、失败的下次检查时间，以及何时告警
    engine.py         调度循环、单站点轮询、关注匹配、触发锁单
  orders.py           锁单服务：次数上限、防重复，结果推送
  notify/
    channels.py       通知渠道插件：Telegram、Bark、Server 酱、Webhook
    outbox.py         发件箱：入队、投递、指数退避重试、过期丢弃
  store/
    db.py             SQLite 连接、事务、按编号执行迁移
    migrations/       001_init.sql……只增不改
    repo.py           全部 SQL 集中在这里，其他模块不写 SQL
  api/
    app.py            应用组装、生命周期（启动调度和发件箱）、安全响应头、错误格式
    auth.py           登录、会话、CSRF、按真实 IP 限流
    routes.py         REST 接口
  services.py         把以上组件装配在一起（依赖注入的唯一入口，测试也用它）
  cli.py              vpswatch serve / set-password / preview / version
  bus.py              进程内事件总线，供 /api/stream（SSE）推送给网页
  web/dist/           前端构建产物（不入库，由 web/ 构建）
web/                  Vue 3 + Vite 前端
  src/schema.js       把商家和通知渠道的 JSON Schema 变成表单
  src/views/          总览（库存墙）、站点、站点详情、关注规则、通知渠道、记录
```

前端没有引入 UI 组件库和路由库，只依赖 Vue 和自托管的 Inter 字体。CSP 只允许同源资源。
界面的设计决定和数字见 `docs/ui-design.md`，改界面前先改那份。

依赖方向只能向下：`api → services → engine / orders / notify → providers → fetch → errors / domain`，`store` 只被 `services`、`engine`、`orders`、`notify`、`api` 使用。`domain` 不依赖任何模块。

## 4. 关键流程

### 4.1 一次站点轮询

1. 调度循环每秒取出到期且已启用的站点。同一主机同时只跑一个，两次之间至少间隔 `host_spacing` 秒，最多 `max_concurrency` 个站点并发。
2. `Provider.catalog()` 返回商品列表。商品的 `key` 在站点内必须唯一且稳定（pid、SKU 等）。
3. 合并快照：本次是 `UNKNOWN` 的商品沿用上次的已知状态，临时报错不会制造假补货。
4. 和上次快照做差异，记录 `new / removed / restock / soldout / price` 事件，用于补货历史和规律统计。
5. 对该站点每条启用的关注规则逐个商品判断：命中条件是「有货且满足规则」。从未命中变为命中时告警一次，结果保存在 `watch_state` 表。所以：
   - 新建的关注规则若商品当前就有货，会立即提醒一次；
   - 价格从超出上限降到上限以内也会提醒；
   - 服务重启不会重复提醒；
   - 修改规则后状态清空，重新评估。
6. 告警写入发件箱。规则开启了自动锁单时，同时在后台启动锁单任务，不阻塞轮询。
7. 写回站点状态时带上 `revision` 条件。用户在抓取过程中改了站点，这次结果直接丢弃。

### 4.2 失败与风控

| 错误 | 典型原因 | 下次检查 | 告警 |
|---|---|---|---|
| `Blocked` | 401、403、质询页 | 1、2、4 小时，之后每 6 小时 | 第一次就告警 |
| `RateLimited` | 429、带 Retry-After 的 503 | 退避时间和 Retry-After 取较大值 | 连续 3 次后告警 |
| `TransientError` / `ProxyError` | 超时、5xx、网络或代理不通 | 从检查间隔开始翻倍，最长 1 小时 | 连续 3 次后告警 |
| `ParseError` / `ConfigError` | 页面结构变了、参数错了 | 同上 | 连续 3 次后告警 |

所有间隔都加 ±10% 随机抖动。告警后标记 `alerted`，首次恢复成功时发送「恢复」通知并清除标记。站点永远不会因为出错被自动停用。

### 4.3 通知发件箱

`Outbox.publish(event)` 按渠道的事件过滤条件，为每个启用的渠道写一行 `outbox`。投递循环取出到期的行发送：

- 成功：标记为 `sent`。
- 失败：30 秒起指数退避，最长 1 小时，8 次后标记为 `failed`。
- 补货消息超过 30 分钟还没发出去，标记为 `expired`，不再发送过时的补货提醒。

错误信息只记录异常类型和状态码，不记录请求 URL，避免泄露 Telegram Token。

### 4.4 自动锁单

`OrderService.place()` 先在 `orders` 表占位：同一规则的成功锁单数达到 `max_orders`，或同一商品已有进行中的锁单，就不再下单。然后调用商家的 `Orderer.place_order()`，把结果和付款链接作为紧急通知推送。

接口约定：`place_order` 只能做到生成未付款账单为止，不能调用任何付款接口。

落实方式（M3）：

- `OrderService` 交给 Orderer 的不是原始 Fetcher，而是 `PaymentGuard`。它逐跳检查每个请求（包括重定向）：命中 `creditcard.php`、`viewinvoice.php`、`modules/gateways/`、`paypal.com` 等付款地址，或表单里出现银行卡字段、`applycredit` 非 0（用账户余额抵扣），就抛出 `PaymentRefused`，锁单记为失败。
- WHMCS 锁单流程：登录（优先用保存的 Cookie）→ 清空购物车 → 加入商品 → 按默认值提交配置表单（付款周期按规则，主机名和 root 密码自动生成）→ 应用优惠码 → 读应付金额，超过价格上限就停 → 提交结账表单（`applycredit=0`，不勾营销订阅；商家要求勾服务条款时，只有账号设置里允许才勾）→ 从跳转地址读账单号。账单链接只推送，不打开。
- `tests/test_orders.py` 用模拟的 WHMCS 商店跑完整流程，断言没有任何请求命中付款地址。
- 商家账号（`accounts` 表）按站点保存，账号、密码、Cookie 整体用 SecretBox 加密。后台每 6 小时验证一次会话，并把新的 Cookie 存回去，补货时不必等登录。登录页有人机验证或账号开了两步验证时不尝试绕过，提示用户在浏览器登录后粘贴 Cookie。
- 试运行（`POST /api/watches/{id}/order-test`）走到读出应付金额为止，然后清空购物车，不提交订单，也不占用锁单次数。
- 程序重启时，仍处于 pending 的锁单记为失败，避免永久占位。

## 5. 数据模型（001_init.sql）

| 表 | 内容 |
|---|---|
| `sites` | 站点：商家类型、参数（JSON）、间隔、代理（加密）、状态、失败次数、`revision` |
| `snapshots` | 每个站点最近一次的商品快照 |
| `stock_events` | 库存与价格变化历史，每站点保留 1000 条 |
| `watches` | 关注规则：商品 key、名称关键字、价格上限、币种、周期、自动锁单、优惠码、锁单次数 |
| `watch_state` | 每条规则对每个商品当前是否命中 |
| `orders` | 锁单记录（含应付金额、是否试运行） |
| `accounts` | 商家账号，每站点一个，加密保存，记录最近一次登录验证结果 |
| `channels` | 通知渠道，配置整体加密 |
| `outbox` | 待发、已发、失败、过期的通知 |
| `logs` | 运行日志，可按站点筛选 |
| `sessions` / `login_attempts` | 服务端会话、登录限流 |
| `settings` | 管理员密码哈希等 |

迁移文件按编号顺序执行，版本记录在 `PRAGMA user_version`。已发布的迁移文件不能修改，改表结构只能新增文件。

## 6. 安全

- **登录**：scrypt 哈希；会话令牌只在数据库里保存 SHA-256，Cookie 设为 HttpOnly 和 SameSite=Strict；非 GET 请求必须带 `X-CSRF-Token`。
- **真实 IP**：只有来自 `VPSWATCH_TRUSTED_PROXIES`（默认本机）的连接才读取 `X-Forwarded-For`，从右往左跳过可信代理，取第一个不可信地址。IPv6 按 /64 计数。同一 IP 15 分钟内最多失败 5 次。修复了 v0.6 中所有人共用 `127.0.0.1` 计数的问题。
- **出网**：只允许 HTTPS 和 443 端口，拒绝内网、回环和保留地址，DNS 解析结果也会检查。跳转到其他域名会报错。响应体最大 5 MB。使用代理时由代理解析域名，因此跳过 DNS 检查。
- **密钥**：通知配置和代理地址用数据目录下的 `secret.key`（Fernet）加密。接口永远不返回明文。
- **响应头**：CSP、X-Frame-Options、nosniff、no-referrer、no-store。

已知限制：DNS 检查和实际连接之间存在重绑定窗口。站点地址只能由管理员填写，风险可以接受，记录在此。

## 7. 扩展方式

**新增商家**：在 `providers/` 下新建文件，定义一个 `Options`（pydantic 模型，字段说明就是表单提示，必须实现 `host()`），再定义一个带 `@register` 的 `Provider` 子类，实现 `catalog()`。需要锁单的再继承 `Orderer`。然后在 `providers/__init__.py` 导入这个文件。用 `vpswatch preview <kind> '<参数 JSON>'` 可以直接看抓取结果，不必启动服务。

**新增通知渠道**：在 `notify/channels.py` 里加一个带 `@register` 的 `Channel` 子类，定义 `Config` 并实现 `send()`。

## 8. 部署与升级

- 发布：推送标签 `vX.Y.Z`（必须等于 `vpswatch.__version__`）触发 `.github/workflows/release.yml`：跑测试、构建前端和 wheel，把 wheel、`vpswatchctl.sh` 和 `SHA256SUMS` 发到 GitHub Release。
- 安装和升级：`deploy/vpswatchctl.sh`。每个版本装进独立的 venv `/opt/vpswatch/releases/<版本>`，`/opt/vpswatch/current` 是指向当前版本的符号链接，systemd 服务从 `current` 启动。升级 = 校验并装好新版本 → 备份数据库 → 切换链接 → 重启 → 检查 `/healthz` 报告的版本号；不通过就切回旧链接、恢复备份。手动 `rollback` 时，只有数据库结构变了才需要恢复备份（会丢升级后的新数据，所以要 `--yes`）。
- 迁移：`vpswatch import-v0` 只读打开 v0.6 的 `watch.db`，按「适配方式 + 商店地址 + 解析规则 + 代理」把任务合并成站点，每个任务变成一条关注规则；先校验 `encryption.key` 能解开所有密钥，再写入任何数据。通用网页规则的任务缺少 v1 需要的名称选择器，导入时猜一个并暂停站点。v0.6 的 werkzeug 密码哈希可以直接验证，首次登录后换成 scrypt。
- v0.6 的「一键更新」读取 `main` 上的 `version.py` 并要求 `app.py` 等文件存在。v1 没有这些文件，所以 `main` 合并 v1 后，旧服务器的检查更新只会失败，不会被更新坏；迁移必须在服务器上手动运行安装脚本。

## 9. 里程碑

| 阶段 | 内容 | 状态 |
|---|---|---|
| M1 | 核心骨架：领域模型、抓取、三个通用商家、调度、发件箱、四个通知渠道、存储、REST API、CLI、测试、CI | 本次完成 |
| M2 | 前端：Vue 3 + Vite，根据 JSON Schema 自动生成表单，「先预览、再保存」，补货历史图表，SSE 实时刷新 | 已完成 |
| M3 | 商家账号（加密保存、会话保活）、WHMCS 锁单（付款拦截、试运行），WHMCS 商品组自动发现 | 已完成。VMISS / DMIT 都是 WHMCS 店，先用通用 WHMCS 适配；遇到它们的特殊页面再加专用适配 |
| M4 | 安装脚本、按 Release 标签升级并可回滚、v0.6 数据迁移，合并到 `main` 并发布 v1.0.0 | 已完成 |
| M5 | 补货规律统计（间隔、持续时长）、无人关注的站点自动降频、按渠道路由不同事件 | 待做 |
