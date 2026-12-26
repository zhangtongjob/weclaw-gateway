# WeClaw Gateway

[![CI](https://github.com/zhangtongjob/weclaw-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/zhangtongjob/weclaw-gateway/actions/workflows/ci.yml)
[![GHCR](https://img.shields.io/badge/GHCR-weclaw--gateway-2563eb?logo=docker&logoColor=white)](https://github.com/zhangtongjob/weclaw-gateway/pkgs/container/weclaw-gateway)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12+-059669.svg)](https://www.python.org/)
[![Admin UI](https://img.shields.io/badge/Admin-Vue_3_+_TypeScript-42b883.svg)](web/admin)

[简体中文](README.md) | English

An open-source **multi-tenant account pool, atomic pre-freeze billing ledger, and full-trace audit gateway** for operators turning WeChat iLink (ClawBot) AI into a paid or shared service. Ships with a Vue 3 + TypeScript admin console and the `weclaw-hook` Python SDK.

### Why WeClaw Gateway?

If you only need WeChat AI **for yourself**, Tencent's official plugin, AstrBot, LangBot, or OpenClaw already work great. WeClaw Gateway exists for **hosting multiple customer accounts, metering credits accurately, and auditing channel failures**:

| Scenario | Official Plugin / AstrBot / LangBot | WeClaw Gateway |
| :--- | :--- | :--- |
| Single personal account | Better fit — use them directly | Over-engineered |
| Managing 10–200 customer accounts | Run N instances, manage tokens manually | Single-instance QR onboarding, AES-256-GCM encrypted tokens, auto-merge on re-scan |
| Charging credits or subscriptions | Not built in | Atomic pre-freeze ledger, CDK top-ups, non-disconnecting `/redeem` recovery |
| Debugging silent drops / jitter | Guess from raw logs | Full sanitized message logs (inbound, upstream request/response, WeChat delivery) |
| Conversation workflows & RAG | Strong (agents, knowledge bases) | Out of scope — use WeClaw upstream as the account pool & ledger |

> **Composable by design**: Let AstrBot / LangBot / OpenClaw handle chat logic and workflows; let WeClaw Gateway handle the multi-tenant account pool, billing ledger, and delivery audit trail.

> **Compliance & disclaimer**: Built on Tencent's official personal 1:1 `iLink Bot API` (no group chats, no arbitrary cross-day proactive pushes). Single-IP deployments may hit rate limits and upstream silent drops — **no guaranteed commercial SLA**. If you charge external users for generative AI services, you are responsible for complying with local regulations (including filing/registration requirements under China's Interim Measures for Generative AI Services where applicable). See [SECURITY.md](SECURITY.md).

## UI Screenshots

### WeChat Chat Experience

| Low-Balance Redeem & Free Failure Fallback | `/help` Built-in & Extension Commands | Subscription Renew & AI Image Return |
| :---: | :---: | :---: |
| ![Low-Balance Redeem & Free Failure Fallback](docs/images/07-wechat-redeem-fallback.jpg) | ![Built-in & Extension Commands](docs/images/08-wechat-help.jpg) | ![Subscription Renew & AI Image Return](docs/images/09-wechat-image-gen.jpg) |

### Web Portal & Admin Console

The web screenshots below use sanitized demo data:

| QR Onboarding Home | Customer Account & CDK Top-Up |
| :---: | :---: |
| ![QR Onboarding Home](docs/images/01-onboarding.png) | ![Customer Account & CDK Top-Up](docs/images/02-account.png) |

| Admin Overview & Credit Balance | Tenant Management & Polling Status |
| :---: | :---: |
| ![Admin Overview & Credit Balance](docs/images/04-admin-overview.png) | ![Tenant Management & Polling Status](docs/images/03-admin-tenants.png) |

| Dynamic Routes & Extensions | Full Message Logs & API Trace Drawer |
| :---: | :---: |
| ![Dynamic Routes & Extensions](docs/images/05-admin-routes.png) | ![Full Message Logs & API Trace Drawer](docs/images/06-admin-messages.png) |

## Key Features

- **Multi-tenant QR onboarding and merge**: Each user binds an isolated channel via QR scan. Credentials are encrypted with AES-256-GCM; re-scanning merges into the existing account by `ilink_user_id` and preserves balances.
- **Three-stage atomic pre-freeze billing**: Pre-freezes credits before downloading large attachments or invoking downstream handlers, settles actual cost after successful WeChat delivery, and auto-refunds on failure or timeout.
- **Non-disconnecting low-balance mode**: Zero-balance accounts enter `billing_limited` polling while still allowing `/redeem`, `/balance`, `/web`, `/clear`, and `/help` so users can top up right inside WeChat.
- **7-modality bidirectional media**:
  - Inbound: text and quotes, hyperlinks (optional SSRF-guarded preview), images, Word (`.docx`/`.doc`), Excel (`.xlsx`/`.xls`/`.csv`), voice (WeChat ASR plus optional `pilk` SILK-to-WAV), and video (streaming AES-128-ECB decryption plus thumbnail).
  - Outbound: 1800-char chunking, formatted link lists, and AES-128-ECB encrypted uploads to WeChat CDN. Outbound voice automatically falls back to a file attachment (`type=4`) to avoid iLink rejection.
- **Session guard state machine**: Long-polling workers are decoupled from the consumer pool with an in-memory cursor buffer to reduce SQLite writes. Hitting `errcode -14` cools down for 60 minutes before probing again, marking `token_revoked` only after 3 consecutive failures.
- **Three extension modes plus `weclaw-hook` SDK**: Static `plugins/*.py` plugins with a shared pooled HTTP client, HMAC-SHA256 signed HTTP Webhooks with SSRF protection, and built-in OpenAI-compatible multimodal routing.
- **Vue 3 + TypeScript admin console**: Standalone `/admin/login` page with a 7-day persistent HttpOnly cookie session, covering overview metrics, tenant management, CDK batches and CSV export, visual route configuration, global billing ledger, and **full message logs** with sanitized downstream requests/responses and WeChat delivery results.

## Architecture Overview

```mermaid
flowchart TB
    User["WeChat ClawBot Session"]
    WebUI["QR Onboarding / Self-Service (app/static)"]
    AdminUI["Admin Console (Vue 3 + TS /admin/)"]

    subgraph Core["WeClaw Gateway (FastAPI + asyncio)"]
        Poller["TenantPollerManager (Long-poll + -14 Cooldown)"]
        Queue["Async Queue + inbound_dedup Table"]
        Media["CDN AES-128-ECB Crypto + 7-Modality Parser"]
        Pipeline["8-Stage Billing Pipeline + Message Logging"]
        Billing["Pre-freeze / Settle / Refund / CDK Redeem"]
        DB[("SQLite WAL / PostgreSQL")]
    end

    subgraph Ext["Extension Layer"]
        Plugin["Python Plugins (plugins/*.py)"]
        Hook["Webhook Services (weclaw-hook SDK)"]
        LLM["OpenAI-Compatible APIs"]
    end

    User <-->|"iLink API"| Poller
    Poller --> Queue --> Pipeline
    Pipeline <--> Media
    Pipeline <--> Billing <--> DB
    Pipeline --> Ext
    WebUI <--> Core
    AdminUI <--> Core
```

## Directory Structure

```text
weclaw-gateway/
├── app/                     # FastAPI gateway core
│   ├── api/                 # Onboarding, signed temp media, admin APIs
│   ├── billing/             # Pre-freeze billing, CDK redemption, account merge
│   ├── channels/wechat_ilink/ # iLink client, CDN crypto, 7-modality media, poller/consumer
│   ├── core/                # Config, SQLite WAL, crypto/JWT, SSRF guard, log sanitization
│   ├── extensions/          # Plugin SPI, Webhook and OpenAI adapters
│   ├── models/              # SQLAlchemy 2.0 ORM models
│   ├── pipeline/            # 8-stage pipeline and built-in free commands
│   └── static/              # Lightweight QR onboarding and customer account pages
├── web/admin/               # Vue 3 + TypeScript + Vite admin SPA source
├── sdk/python/              # Standalone Python Hook SDK (weclaw-hook)
├── demos/
│   ├── echo_office/         # Zero-API-key demo: multimodal echo and .xlsx report return
│   └── codex_webhook/       # Dockerized local Codex CLI bridge (images / Word / Excel return)
├── plugins/                 # Mounted directory for native Python plugins
├── alembic/                 # Database migrations
├── docs/
│   ├── images/              # README UI screenshots
│   ├── architecture.md      # Architecture, state machine, billing SQL, media & security (zh)
│   ├── configuration.md     # Env vars, config.yaml, admin & portal manual (zh)
│   ├── deployment.md        # Docker / uv+systemd / PostgreSQL / HTTPS / backup (zh)
│   ├── extensions.md        # Extension modes, weclaw-hook SDK, plugins & demos (zh)
│   └── hook-protocol.md     # Webhook HTTP contract & multi-language signing (zh)
├── Dockerfile               # 3-stage build (Node 22 + uv + Python 3.12)
└── docker-compose.yml       # Compose stack (gateway + optional codex-webhook)
```

## Quick Start

### Option 1: Prebuilt GHCR Image (Fastest, No Build)

Multi-arch images (`linux/amd64`, `linux/arm64`) are built automatically via GitHub Actions on `v*` tags:

```bash
docker run -d --name weclaw-gateway \
  -p 8000:8000 \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/plugins:/app/plugins \
  -e MASTER_ENCRYPTION_KEY="replace_with_32+_char_random_key" \
  -e ADMIN_SECRET_TOKEN="replace_with_random_admin_token" \
  --restart unless-stopped \
  ghcr.io/zhangtongjob/weclaw-gateway:latest
```

### Option 2: Docker Compose (Build Locally)

```bash
git clone https://github.com/zhangtongjob/weclaw-gateway.git weclaw-gateway
cd weclaw-gateway
cp .env.example .env
# Edit .env and set random MASTER_ENCRYPTION_KEY and ADMIN_SECRET_TOKEN values
docker compose up -d --build gateway
```

On first start, `docker-entrypoint.sh` copies `config.example.yaml` to `./data/config.yaml` and runs `alembic upgrade head`.

Default endpoints:
- QR onboarding: `http://localhost:8000/`
- Customer self-service portal: `http://localhost:8000/account.html`
- Admin console login: `http://localhost:8000/admin/login`
- Health check: `http://localhost:8000/health`

### Option 3: Run from Source (uv + Python 3.12)

```bash
cp .env.example .env
# Generate and fill secrets
uv sync --python 3.12

# Build Vue 3 admin console
cd web/admin && npm ci && npm run build && cd ../..

# Migrate and run
uv run alembic upgrade head
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

> Always keep `--workers 1` in single-process deployments so each tenant `bot_token` is held by exactly one long-polling coroutine.

To enable local SILK-to-WAV voice decoding:

```bash
uv sync --python 3.12 --extra voice
```

## Built-In Free WeChat Commands

| Command | Description |
| :--- | :--- |
| `/redeem <code>` | Redeem a credit or subscription-day CDK; works even in `billing_limited` state |
| `/balance` | Show available credits, frozen credits, and subscription expiration |
| `/web` | Generate a single-use, 5-minute web link to view ledger and redeem CDKs |
| `/clear` | Clear sliding-window multi-turn conversation memory |
| `/help` | List all registered commands and supported media modalities |

## Documentation Index

Detailed guides are currently written in Simplified Chinese:

| Document | Contents |
| :--- | :--- |
| [architecture.md](docs/architecture.md) | Purpose, iLink 7-endpoint contract, `-14` state machine, 8-stage pipeline, atomic billing SQL, 7-modality crypto, log sanitization, and security model |
| [configuration.md](docs/configuration.md) | Full `.env` and `data/config.yaml` reference, timeout alignment rule, OpenAI-compatible provider examples, admin/portal operations manual, and troubleshooting |
| [deployment.md](docs/deployment.md) | Docker Compose, `uv` + `systemd`, PostgreSQL migration, Nginx/Caddy HTTPS proxy, SQLite WAL hot backup, and upgrade checklist |
| [extensions.md](docs/extensions.md) | Comparison of all three extension modes, route precedence, `weclaw-hook` SDK, native plugins, and demo walkthroughs |
| [hook-protocol.md](docs/hook-protocol.md) | Language-agnostic Webhook HTTP contract with Python, Node.js, and Go `HMAC-SHA256` verification examples |
| [weclaw-hook SDK](sdk/python/README.md) | Python Webhook SDK installation, exported helpers, and CLI usage |

## Extension Modes Overview

Routes are resolved in strict precedence: **built-in free commands** -> **Python plugins (`plugins/*.py`)** -> **DB dynamic routes (`/admin/routes`)** -> **YAML static routes (`data/config.yaml`)** -> **wildcard `*`**.

| Mode | Language / Isolation | Hot Reload | Best For |
| :--- | :--- | :--- | :--- |
| HTTP Webhook + `weclaw-hook` | Any language, separate process | Yes (instant on save) | Microservices, local CLIs (Codex), image/Word/Excel generation |
| OpenAI-Compatible Route | Zero code | Yes (instant on save) | OpenAI, DeepSeek, OpenRouter, New-API, Ollama |
| Native Python Plugin | Python, in-process | No (restart required) | Low-latency tools reusing the shared `ctx.http_client` pool |

## Build a Webhook in 15 Lines with `weclaw-hook`

The SDK lives in [sdk/python](sdk/python/README.md) and includes automatic HMAC verification, timestamp replay protection, typed `HookRequest`/`HookResponse` models, media helpers, and a route registration CLI.

```python
import os
from weclaw_hook import HookRequest, HookResponse, WeClawHookApp

hook = WeClawHookApp(secret=os.getenv("WEBHOOK_SECRET", ""))

@hook.handle("/webhook/hello", cost_credits=1)
async def hello(req: HookRequest) -> HookResponse:
    return HookResponse(reply_text=f"Hello, received: {req.query}", cost_credits=1)

app = hook.fastapi
```

Register the running Webhook service with a single command:

```bash
uv run weclaw-hook register \
  --gateway http://127.0.0.1:8000 \
  --admin-token "$ADMIN_SECRET_TOKEN" \
  --command /hello \
  --endpoint http://host.docker.internal:9002/webhook/hello \
  --secret "$WEBHOOK_SECRET" \
  --timeout 60 --freeze 1 --cost 1 --desc "Hello example"
```

For Go, Node.js, Java, or Rust integrations, see [docs/hook-protocol.md](docs/hook-protocol.md).

## Ready-to-Run Demos

### 1. Echo & Office (Zero API Key)

Located at [demos/echo_office](demos/echo_office/README.md). Summarizes multimodal inputs, returns links, and generates an in-memory `.xlsx` report back to WeChat:

```bash
WEBHOOK_SECRET="$(grep '^WEBHOOK_SECRET=' .env | cut -d= -f2-)" \
  uv run uvicorn demos.echo_office.server:app --host 0.0.0.0 --port 9002
uv run python demos/echo_office/register.py
```

### 2. Local Codex CLI (Dockerized, Image / Word / Excel Return)

Located at [demos/codex_webhook](demos/codex_webhook/README.md). Bridges WeChat messages to `codex exec` inside an isolated temporary workspace with a 600s timeout and automatically returns generated images, Word, Excel, and PDF files from `outputs/`.

See `demos/codex_webhook/README.md` for both Docker Compose (`codex-webhook` service on port 9001) and host launch steps.

> When the gateway runs in Docker and calls a host or sibling container Webhook (`host.docker.internal` or `codex-webhook`), add the hostname to `security.allowed_internal_hosts` in `./data/config.yaml` and restart `gateway`.

## Core Configuration

### Environment Variables (`.env`)

| Variable | Required | Default | Description |
| :--- | :--- | :--- | :--- |
| `MASTER_ENCRYPTION_KEY` | Yes | - | 32-byte Base64 key or strong passphrase for AES-256-GCM encryption and JWT/HMAC signing |
| `ADMIN_SECRET_TOKEN` | Yes | - | Admin login secret and `X-Admin-Token` header value |
| `DATABASE_URL` | No | `sqlite+aiosqlite:///./data/gateway.db` | Async SQLAlchemy DB URL (`postgresql+asyncpg://...` supported) |
| `CONFIG_PATH` | No | `./data/config.yaml` | Path to YAML config file |
| `MEDIA_TMP_DIR` | No | `./data/media_tmp` | Temporary directory for decrypted inbound media |
| `MEDIA_SIGNING_TTL_SECONDS` | No | `3600` | TTL in seconds for signed temporary media URLs |
| `PUBLIC_BASE_URL` | No | `http://localhost:8000` | Base URL used for `/web` magic links and signed media URLs |
| `UPSTREAM_API_KEY` | No | empty | Referenced via `${UPSTREAM_API_KEY}` in `config.yaml` |
| `WEBHOOK_SECRET` | No | empty | Shared HMAC secret referenced in `config.yaml` and demos |

### Key `config.yaml` Settings

- `security.allowed_internal_hosts`: SSRF protection blocks all loopback, private, and link-local IPs by default; only explicitly listed hostnames are allowed.
- `security.fetch_link_preview`: Enables SSRF-guarded HTTP GET previews for inbound hyperlinks.
- `billing.hold_ttl_seconds`: Expiration timeout for stuck pre-freeze holds (default `900` seconds).
- `billing.enable_signup_gift`: Optional free starter credits for first-time users (default `false`).
- `media.*`: Per-modality size limits, extracted text cap, and zip-bomb uncompressed limit.
- `routes`: Static Webhook and OpenAI-compatible route definitions.

## Running Tests

```bash
uv run pytest -v
```

Covers concurrent pre-freeze protection, settle/refund and release flows, single-use CDK guards, the `-14` cooldown state machine, 7-modality crypto and parsing, SSRF protection, message log sanitization, persistent cookie auth, and the `weclaw-hook` SDK.

## FAQ

1. **Docker build fails with mirror 401**: Check your Docker registry mirror credentials, or build using `--pull=false` when base images are already cached locally.
2. **Webhook blocked by security policy**: SSRF protection is enabled by default. Add `host.docker.internal` or trusted service names to `security.allowed_internal_hosts` in `data/config.yaml` and restart the gateway.
3. **Are users charged on timeout or delivery failure?**: No. Timeouts, downstream errors, and WeChat delivery failures automatically call `release_hold` and refund 100% of frozen credits. Inspect raw traces under `/admin/messages`.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Licensed under the [MIT License](LICENSE).
