# WeClaw Gateway

[![CI](https://github.com/zhangtongjob/weclaw-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/zhangtongjob/weclaw-gateway/actions/workflows/ci.yml)
[![GHCR](https://img.shields.io/badge/GHCR-weclaw--gateway-2563eb?logo=docker&logoColor=white)](https://github.com/zhangtongjob/weclaw-gateway/pkgs/container/weclaw-gateway)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12+-059669.svg)](https://www.python.org/)
[![Admin UI](https://img.shields.io/badge/Admin-Vue_3_+_TypeScript-42b883.svg)](web/admin)

简体中文 | [English](README.en.md)

面向「想把微信 iLink AI 当服务运营」的开源**多租户账号托管、三段式预冻结计费与全链路审计网关**。配套 Vue 3 + TypeScript 独立管理后台与 `weclaw-hook` Python SDK。

### 为什么需要 WeClaw Gateway？

如果你只是**自己一个人**在微信里用 AI，腾讯官方插件、AstrBot、LangBot 或 OpenClaw 已经足够好用。WeClaw Gateway 解决的是「多客户账号托管 + 计费账本 + 通道故障排查」：

| 场景 | 官方插件 / AstrBot / LangBot | WeClaw Gateway |
| :--- | :--- | :--- |
| 自己一个人用 | 更合适，直接用它们 | 过度设计 |
| 托管 10~200 个客户微信账号 | 需开 N 个实例、手工维护 token | 单实例扫码托管，token AES-256-GCM 静态加密，重绑自动合并 |
| 按点数 / 包期订阅收费 | 无 | 原子预冻结账本 + 卡密核销 + 欠费不断连（`/redeem` 自助复活） |
| 通道抖动、丢消息排查 | 翻日志猜原因 | 全链路消息记录（入站 / 上游请求返回 / 微信下发结果） |
| 复杂对话编排 | 强（工作流、知识库） | 不管，可作为它们的上游账号池与账本 |

> **一句话组合思路**：AstrBot / LangBot / OpenClaw 负责对话逻辑，WeClaw Gateway 负责多租户账号池、预冻结账本与全链路审计。

> **合规与免责提示**：本网关仅基于腾讯官方 ClawBot 个人 `iLink Bot API` 实现，不支持好友群聊与跨天主动推送；单出口 IP 大规模托管存在流控与上游静默丢消息风险，**不承诺商用 SLA**。若对外提供收费的生成式 AI 服务，部署方须遵守当地法规（中国大陆须按《生成式人工智能服务管理暂行办法》履行备案或登记义务，并接入合规模型）。详情见 [SECURITY.md](SECURITY.md)。

## 界面预览

### 微信端交互效果

| 欠费充值与异常免扣费 | `/help` 内置与扩展指令 | 订阅续费与 AI 生图回传 |
| :---: | :---: | :---: |
| ![欠费充值与异常免扣费](docs/images/07-wechat-redeem-fallback.jpg) | ![内置与扩展指令](docs/images/08-wechat-help.jpg) | ![订阅续费与 AI 生图回传](docs/images/09-wechat-image-gen.jpg) |

### 网页端与管理后台

以下网页端截图使用脱敏演示数据截取：

| 扫码绑定首页 | 客户自助查账与卡密充值 |
| :---: | :---: |
| ![扫码绑定首页](docs/images/01-onboarding.png) | ![客户自助查账与卡密充值](docs/images/02-account.png) |

| 运行总览与资金盘面 | 租户管理与轮询状态 |
| :---: | :---: |
| ![运行总览与资金盘面](docs/images/04-admin-overview.png) | ![租户管理与轮询状态](docs/images/03-admin-tenants.png) |

| 动态路由与扩展配置 | 全链路消息记录与 API 详情 |
| :---: | :---: |
| ![动态路由与扩展配置](docs/images/05-admin-routes.png) | ![全链路消息记录与 API 详情](docs/images/06-admin-messages.png) |

## 核心特性

- **多租户扫码托管与重绑合并**：每位用户扫码授权独立通道，凭证以 AES-256-GCM 加密落库；重新扫码自动按 `ilink_user_id` 合并原账户并保留余额。
- **三段式预冻结账务闭环**：请求进入下游前原子冻结 `balance -> frozen_balance`，下游执行且微信投递双成功后实扣退差；任意失败、超时或投递失败自动全额解冻，杜绝并发超扣与投递失败吞点。
- **欠费降级不断连**：余额归零进入 `billing_limited` 受限轮询态，仍放行 `/redeem`、`/balance`、`/web`、`/clear`、`/help`，用户可在微信对话框内直接发送卡密自助复活。
- **7 种消息模态双向支持**：
  - 入站：文本与引用、超链接（可选 SSRF 防护预览）、图片、Word（`.docx`/`.doc`）、Excel（`.xlsx`/`.xls`/`.csv`）、语音（WeChat ASR 转写 + 可选 `pilk` SILK 转 WAV）、视频（流式 AES-128-ECB 解密 + 封面提取）。
  - 出站：长文本自动按 1800 字分片、超链接格式化拼接、图片/视频/文档 AES-128-ECB 加密上传微信 CDN；出站语音自动降级为文件附件规避 iLink 拒收。
- **会话守卫状态机**：拉取协程与消费队列解耦，空轮询游标内存缓冲降低 SQLite 写入；命中微信 `errcode -14` 时自动冷却 60 分钟后再单次探测，连续 3 次失败才标记 `token_revoked`。
- **双模式扩展 + 官方 Hook SDK**：
  - 模式 A：启动期静态加载 `plugins/*.py` Python 插件（注入共享 HTTP 连接池）。
  - 模式 B：跨语言 HTTP Webhook（带 `HMAC-SHA256` 签名、防重放与 SSRF 私网拦截）及内置 OpenAI 兼容多模态适配器。
  - 官方 Python SDK **`weclaw-hook`**：15 行代码构建带验签、强类型模型与媒体回传的 Hook 服务，附带路由注册 CLI。
- **Vue 3 + TypeScript 管理后台**：独立 `/admin/login` 登录界面与 7 天持久化 HttpOnly Cookie 会话，支持运行总览、租户管理、卡密批次与 CSV 导出、可视化路由表单、全局账单流水与**全链路消息记录**（可查看入站内容、回复、底层 API 请求与原始返回、微信下发结果）。

## 架构概览

```mermaid
flowchart TB
    User["客户微信 ClawBot 会话"]
    WebUI["扫码绑定 / 自助查账 (app/static)"]
    AdminUI["管理后台 (Vue 3 + TS /admin/)"]

    subgraph Core["WeClaw Gateway (FastAPI + asyncio)"]
        Poller["TenantPollerManager (长轮询 + -14 冷却)"]
        Queue["异步消费队列 + inbound_dedup 幂等表"]
        Media["CDN AES-128-ECB 双向加解密 + 7 模态解析"]
        Pipeline["八阶段计费责任链 + 消息日志采集"]
        Billing["预冻结 / 多退少补 / 失败解冻 / 卡密核销"]
        DB[("SQLite WAL / PostgreSQL")]
    end

    subgraph Ext["扩展层"]
        Plugin["Python 插件 (plugins/*.py)"]
        Hook["Webhook 服务 (weclaw-hook SDK)"]
        LLM["OpenAI 兼容接口"]
    end

    User <-->|"iLink API"| Poller
    Poller --> Queue --> Pipeline
    Pipeline <--> Media
    Pipeline <--> Billing <--> DB
    Pipeline --> Ext
    WebUI <--> Core
    AdminUI <--> Core
```

## 目录结构

```text
weclaw-gateway/
├── app/                     # FastAPI 网关核心
│   ├── api/                 # 扫码绑定、临时签名媒体、管理后台 API
│   ├── billing/             # 预冻结账务、卡密核销与账户合并
│   ├── channels/wechat_ilink/ # iLink 协议、CDN 加解密、7 模态处理器、轮询与消费池
│   ├── core/                # 配置、SQLite WAL、加密与 JWT、SSRF 防护、日志脱敏
│   ├── extensions/          # 插件 SPI、Webhook 与 OpenAI 适配器
│   ├── models/              # SQLAlchemy 2.0 ORM 模型
│   ├── pipeline/            # 八阶段责任链与内置系统指令
│   └── static/              # 轻量扫码绑定页与自助查账页
├── web/admin/               # Vue 3 + TypeScript + Vite 管理后台源码
├── sdk/python/              # 独立 Python Hook SDK (weclaw-hook)
├── demos/
│   ├── echo_office/         # 零密钥示例：多模态 Echo 与 Excel 报表回传
│   └── codex_webhook/       # 本地 Codex CLI 接入示例（支持生图与 Word/Excel 回传）
├── plugins/                 # 挂载目录：自定义 Python 业务插件
├── alembic/                 # 数据库迁移脚本
├── docs/
│   ├── images/              # 界面展示截图
│   ├── architecture.md      # 实现原理、状态机、预冻结账务、7 模态加解密与安全模型
│   ├── configuration.md     # 环境变量、config.yaml、管理后台/自助端操作手册与排障
│   ├── deployment.md        # Docker / uv+systemd / PostgreSQL / HTTPS / WAL 热备份
│   ├── extensions.md        # 三种扩展方式对比、weclaw-hook SDK、插件与 Demo 演练
│   └── hook-protocol.md     # 完整 Webhook HTTP 协议与多语言验签规范
├── Dockerfile               # 三阶段构建（Node 22 + uv + Python 3.12）
└── docker-compose.yml       # 一键部署编排
```

## 快速开始

### 方式一：直接运行预构建 GHCR 镜像（最快，免编译）

仓库通过 GitHub Actions 在发布 `v*` 标签时自动构建 `linux/amd64` 与 `linux/arm64` 多架构镜像（推送至 GHCR 后即可直接拉取）：

```bash
docker run -d --name weclaw-gateway \
  -p 8000:8000 \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/plugins:/app/plugins \
  -e MASTER_ENCRYPTION_KEY="请替换为32字节以上随机强密钥" \
  -e ADMIN_SECRET_TOKEN="请替换为随机管理员令牌" \
  --restart unless-stopped \
  ghcr.io/zhangtongjob/weclaw-gateway:latest
```

### 方式二：Docker Compose 本地构建启动

```bash
git clone https://github.com/zhangtongjob/weclaw-gateway.git weclaw-gateway
cd weclaw-gateway
cp .env.example .env
# 编辑 .env，填入随机生成的 MASTER_ENCRYPTION_KEY 与 ADMIN_SECRET_TOKEN
docker compose up -d --build
```

首次启动时，`docker-entrypoint.sh` 会自动将 `config.example.yaml` 复制为 `./data/config.yaml` 并执行 `alembic upgrade head` 建表。

访问地址：
- 扫码绑定页：`http://localhost:8000/`
- 自助查账页：`http://localhost:8000/account.html`
- 管理后台登录：`http://localhost:8000/admin/login`
- 健康检查：`http://localhost:8000/health`

### 方式三：本地源码运行（uv + Python 3.12）

```bash
cp .env.example .env
# 生成并填写密钥
uv sync --python 3.12

# 构建 Vue 3 管理后台
cd web/admin && npm ci && npm run build && cd ../..

# 执行迁移并启动
uv run alembic upgrade head
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

> 单容器/单进程模式必须保持 `--workers 1`，确保每个微信租户的 `bot_token` 仅由唯一长轮询协程持有。

如需启用语音 SILK 转 WAV 本地解码，可安装可选依赖：

```bash
uv sync --python 3.12 --extra voice
```

## 内置微信系统指令（免计费）

| 指令 | 说明 |
| :--- | :--- |
| `/redeem <卡密>` | 核销点数或订阅天数卡密，欠费受限态下可直接对话复活 |
| `/balance` | 查询可用点数、预冻结点数与订阅到期时间 |
| `/web` | 生成 5 分钟有效、单次消费的网页查账与充值链接 |
| `/clear` | 清空当前多轮对话滑动窗口记忆 |
| `/help` | 查看全部已注册指令与支持的消息模态 |

## 文档导航

| 文档 | 内容说明 |
| :--- | :--- |
| [架构与实现原理](docs/architecture.md) | 项目目的、iLink 协议边界与七接口契约、`-14` 状态机、八阶段责任链、原子预冻结 SQL、7 模态加解密、消息日志脱敏与安全架构 |
| [配置说明与操作手册](docs/configuration.md) | `.env` 与 `data/config.yaml` 完整字段参考、超时链路对齐原则、外部 OpenAI 兼容服务配置、管理后台与客户自助端操作手册及排障表 |
| [部署与运维指南](docs/deployment.md) | Docker Compose 一键部署、`uv` + `systemd` 源码部署、PostgreSQL 迁移、Nginx/Caddy HTTPS、SQLite WAL 热备份与升级清单 |
| [扩展开发指南](docs/extensions.md) | Webhook（`weclaw-hook` SDK）、OpenAI 兼容路由与 `plugins/*.py` 原生插件对比、路由优先级、开发最佳实践与 Demo 演练 |
| [Webhook 协议规范](docs/hook-protocol.md) | 跨语言 HTTP 请求/响应契约及 Python / Node.js / Go `HMAC-SHA256` 验签示例 |
| [weclaw-hook SDK](sdk/python/README.md) | 官方 Python Webhook SDK 安装、导出 API 与 `weclaw-hook` CLI 说明 |

## 扩展方式概览

网关路由按以下优先级解析：**内置免费指令** → **Python 插件（`plugins/*.py`）** → **数据库动态路由（`/admin/routes`）** → **YAML 静态路由（`data/config.yaml`）** → **兜底路由 `*`**。

| 扩展方式 | 语言 / 隔离 | 热更新 | 适用场景 |
| :--- | :--- | :--- | :--- |
| HTTP Webhook + `weclaw-hook` | 任意语言，独立进程 | 支持（后台保存即生效） | 微服务、本地 CLI（如 Codex）、生图/Word/Excel 回传 |
| OpenAI 兼容路由 | 零代码配置 | 支持（后台保存即生效） | 接入 OpenAI、DeepSeek、OpenRouter、New-API、Ollama |
| 原生 Python 插件 | Python，网关进程内 | 不支持（重启生效） | 低延迟工具、复用共享 `ctx.http_client` 连接池 |

完整示例与选型细节请见 [扩展开发指南](docs/extensions.md)。

## 使用 `weclaw-hook` SDK 快速接入业务

SDK 位于 [sdk/python](sdk/python/README.md)，提供 `@hook.handle` 自动 HMAC 验签、防重放时间戳校验、强类型 `HookRequest`/`HookResponse`、媒体文件构造助手以及 `weclaw-hook` 路由注册 CLI。

```python
import os
from weclaw_hook import HookRequest, HookResponse, WeClawHookApp

hook = WeClawHookApp(secret=os.getenv("WEBHOOK_SECRET", ""))

@hook.handle("/webhook/hello", cost_credits=1)
async def hello(req: HookRequest) -> HookResponse:
    return HookResponse(reply_text=f"你好，收到消息：{req.query}", cost_credits=1)

app = hook.fastapi
```

启动 Hook 服务后，一行命令注册到网关：

```bash
uv run weclaw-hook register \
  --gateway http://127.0.0.1:8000 \
  --admin-token "$ADMIN_SECRET_TOKEN" \
  --command /hello \
  --endpoint http://host.docker.internal:9002/webhook/hello \
  --secret "$WEBHOOK_SECRET" \
  --timeout 60 --freeze 1 --cost 1 --desc "Hello 示例"
```

跨语言（Go / Node.js / Java 等）接入请查阅完整协议文档：[docs/hook-protocol.md](docs/hook-protocol.md)。

## 开箱即用 Demo

### 1. Echo & Office（零 API Key）

位于 [demos/echo_office](demos/echo_office/README.md)，演示多模态消息解析、链接回传与内存中生成 `.xlsx` Excel 报表回传微信：

```bash
WEBHOOK_SECRET="$(grep '^WEBHOOK_SECRET=' .env | cut -d= -f2-)" \
  uv run uvicorn demos.echo_office.server:app --host 0.0.0.0 --port 9002
uv run python demos/echo_office/register.py
```

### 2. Local Codex CLI（生图 / Word / Excel 自动回传）

位于 [demos/codex_webhook](demos/codex_webhook/README.md)，将微信消息桥接至本机 `codex exec`（隔离临时目录、`workspace-write` 沙盒、600s 超时），自动收集 `outputs/` 下生成的图片、Word、Excel、PDF 回传微信：

```bash
WEBHOOK_SECRET="$(grep '^WEBHOOK_SECRET=' .env | cut -d= -f2-)" \
  uv run uvicorn demos.codex_webhook.server:app --host 0.0.0.0 --port 9001
./demos/codex_webhook/register_hook.sh
```

> 若网关运行在 Docker 容器中且需要访问宿主机上的 Webhook（`host.docker.internal`），请先在 `./data/config.yaml` 中添加白名单并重启容器：
> ```yaml
> security:
>   allowed_internal_hosts:
>     - "host.docker.internal"
> ```

## 核心配置说明

### 环境变量（`.env`）

| 变量 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `MASTER_ENCRYPTION_KEY` | 是 | - | 主加密密钥（32 字节 Base64 或强口令），用于 AES-256-GCM 凭证加密与 JWT/HMAC 签名 |
| `ADMIN_SECRET_TOKEN` | 是 | - | 管理后台登录密钥与 `X-Admin-Token` 接口令牌 |
| `DATABASE_URL` | 否 | `sqlite+aiosqlite:///./data/gateway.db` | 数据库连接串，可切换至 `postgresql+asyncpg://...` |
| `CONFIG_PATH` | 否 | `./data/config.yaml` | YAML 配置文件路径 |
| `MEDIA_TMP_DIR` | 否 | `./data/media_tmp` | 入站解密临时媒体存储目录 |
| `MEDIA_SIGNING_TTL_SECONDS` | 否 | `3600` | 临时签名媒体 URL 有效期（秒） |
| `PUBLIC_BASE_URL` | 否 | `http://localhost:8000` | 用于生成 `/web` 魔术链接与签名媒体 URL |
| `UPSTREAM_API_KEY` | 否 | 空 | `config.yaml` 中 `${UPSTREAM_API_KEY}` 引用 |
| `WEBHOOK_SECRET` | 否 | 空 | `config.yaml` 与 Demo 共用的 HMAC 签名密钥 |

### `config.yaml` 关键项

- `security.allowed_internal_hosts`：Webhook SSRF 防护默认拦截全部回环/私网/云元数据地址，仅显式列出的主机名允许访问。
- `security.fetch_link_preview`：是否使用 SSRF 防护 GET 抓取入站超链接标题与摘要。
- `billing.hold_ttl_seconds`：预冻结单超时自动回滚时间，默认 `900` 秒（15 分钟）。
- `billing.enable_signup_gift`：是否开启新用户扫码赠送体验点数，默认关闭防薅羊毛。
- `media.*`：各类媒体大小上限、提取字符上限与 zip-bomb 未压缩体积防护阈值。
- `routes`：静态配置 Webhook 与 OpenAI 兼容路由（数据库动态路由优先级高于 YAML，Python 插件优先级最高）。

## 运行测试

```bash
uv run pytest -v
```

测试套件同时覆盖网关核心（并发预冻结防穿透、多退少补结算、失败解冻、卡密防双花、`-14` 冷却状态机、7 模态加解密与文档解析、SSRF 防护、消息日志脱敏、持久化 Cookie 鉴权）和 `weclaw-hook` SDK。

## 常见问题

1. **Docker 构建提示镜像源 401**：请检查本机 Docker 镜像加速配置是否需要登录认证，或将 `Dockerfile` 基础镜像改为可访问的仓库源。
2. **微信收到“Webhook 地址被安全策略拦截”**：网关默认开启 SSRF 防护；访问宿主机 `host.docker.internal` 或内网服务时，请将其加入 `data/config.yaml` 的 `security.allowed_internal_hosts` 并重启容器。
3. **长耗时任务超时但扣费吗？**：不扣费。处理超时、下游报错或微信投递失败都会自动触发 `release_hold` 全额解冻，可在管理后台 `/admin/messages` 查看每次调用的原始请求与返回详情。

## 参与贡献

请查看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 开源协议

本项目基于 [MIT License](LICENSE) 协议开源。
