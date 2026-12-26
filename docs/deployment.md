# 部署与运维指南

本文档覆盖 Docker Compose 一键部署、宿主机 `uv` 源码部署、PostgreSQL 迁移、HTTPS 反向代理、SQLite WAL 热备份、版本升级以及常见部署故障排查。

## 1. 环境准备与资源建议

| 项目 | 最低建议 | 说明 |
| :--- | :--- | :--- |
| CPU / 内存 | 1 vCPU / 1 GB RAM | 若托管大量租户或频繁解析大体积 Excel/视频，建议 2 vCPU / 2 GB+ |
| 磁盘空间 | 10 GB | 主要用于 SQLite 数据库、`data/media_tmp` 临时解密文件与容器镜像 |
| 操作系统 | Linux / macOS | 生产环境推荐 Linux + Docker Engine + Compose v2 |
| 网络要求 | 可出站访问 `ilinkai.weixin.qq.com` 与 `novac2c.cdn.weixin.qq.com` | 仅在开放公网扫码页/查账页/外部 Webhook 下载媒体时需要入站 HTTPS |

> **关键约束**：无论采用 Docker 还是源码部署，都必须保持 Uvicorn `--workers 1`。多进程会导致同一 `bot_token` 出现多个并发长轮询协程，同时也会分散内存中的 `/web` 魔术链接 nonce、RPM 限流桶与多轮对话记忆。

## 2. 方式一：Docker Compose 一键部署（推荐）

### 2.1 初始化配置

```bash
git clone https://github.com/zhangtongjob/weclaw-gateway.git weclaw-gateway
cd weclaw-gateway
cp .env.example .env
```

编辑 `.env`，生成并填入随机强密钥（切勿使用示例默认值）：

```bash
python3 -c "import base64, os; print('MASTER_ENCRYPTION_KEY=' + base64.urlsafe_b64encode(os.urandom(32)).decode())"
python3 -c "import secrets; print('ADMIN_SECRET_TOKEN=' + secrets.token_urlsafe(32))"
python3 -c "import secrets; print('WEBHOOK_SECRET=' + secrets.token_urlsafe(24))"
```

如需公网访问，同时将 `PUBLIC_BASE_URL` 改为实际 HTTPS 域名（如 `https://wx.example.com`）。

### 2.2 构建与启动

```bash
docker compose up -d --build
docker compose logs -f gateway
```

`Dockerfile` 采用三阶段构建：
1. **Stage 0**（`node:22-bookworm`）：在 `web/admin` 执行 `npm ci && npm run build` 构建 Vue 3 管理后台。
2. **Stage 1**（`ghcr.io/astral-sh/uv:python3.12-bookworm-slim`）：通过 `uv sync --frozen --no-install-project --no-dev` 安装 Python 依赖与本地 `sdk/python`（`weclaw-hook`）。
3. **Stage 2**（`ghcr.io/astral-sh/uv:python3.12-bookworm-slim`）：安装 `antiword`（用于 `.doc` 解析），创建非 root 用户 `gateway`，拷贝构建产物并以 `USER gateway` 启动。

容器启动入口 `docker-entrypoint.sh` 会自动完成：
1. 创建 `/app/data` 与 `/app/data/media_tmp`。
2. 若 `/app/data/config.yaml` 不存在，从 `/app/config.example.yaml` 初始化。
3. 执行 `alembic upgrade head` 完成数据库建表与迁移。
4. 启动 `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`。

`docker-compose.yml` 已配置 `stop_grace_period: 30s`，确保停止容器时有充足时间关闭长轮询协程并将 `CursorBuffer` 中尚未刷盘的游标写入数据库。

### 2.3 验证启动

```bash
curl -fsS http://127.0.0.1:8000/health
```

正常返回示例：

```json
{"status":"ok","active_pollers":0,"cursor_buffer":{"tracked":0,"dirty":0}}
```

访问入口：
- 扫码绑定页：`http://localhost:8000/`
- 客户自助页：`http://localhost:8000/account.html`
- 管理后台登录：`http://localhost:8000/admin/login`

### 2.4 容器访问宿主机 Webhook

当业务 Hook 服务运行在宿主机（如 `demos/echo_office` 的 `9002` 端口或 `demos/codex_webhook` 的 `9001` 端口）时：

1. 在宿主机启动 Webhook 服务并监听 `0.0.0.0`。
2. 编辑 `./data/config.yaml`，将 `host.docker.internal` 加入 SSRF 白名单：
   ```yaml
   security:
     allowed_internal_hosts:
       - "host.docker.internal"
   ```
3. 重启网关容器使配置生效：
   ```bash
   docker compose restart gateway
   ```
4. Linux 服务器若提示无法解析 `host.docker.internal`，可在 `docker-compose.yml` 的 `gateway` 服务下补充：
   ```yaml
   extra_hosts:
     - "host.docker.internal:host-gateway"
   ```

### 2.5 镜像拉取与权限排查

- **国内镜像源返回 401**：部分宿主机配置的 Docker Mirror 需要鉴权或限流，若构建失败可改用 `--pull=false` 复用本地已缓存镜像，或更换可正常拉取的基础镜像源：
  ```bash
  docker compose build --pull=false && docker compose up -d
  ```
- **挂载卷权限错误**：容器内运行用户为非 root `gateway`。如果预先在宿主机手工创建了 `./data` 且权限为 `root` 只读，可能出现 SQLite `readonly database` 错误，可修正目录属主后重启容器：
  ```bash
  docker compose exec -u root gateway chown -R gateway:gateway /app/data
  docker compose restart gateway
  ```

## 3. 方式二：宿主机源码部署（uv + systemd）

### 3.1 安装依赖与构建前端

系统需准备 Python 3.12+、`uv`、Node.js 22+（构建管理后台），以及可选的 `antiword`（解析旧版 `.doc` 文档）：

```bash
# Ubuntu / Debian 示例
sudo apt-get update && sudo apt-get install -y antiword

git clone https://github.com/zhangtongjob/weclaw-gateway.git /opt/weclaw-gateway
cd /opt/weclaw-gateway
cp .env.example .env
# 编辑 .env 填入密钥
mkdir -p data/media_tmp
cp config.example.yaml data/config.yaml

# 安装 Python 依赖（如需 SILK 语音转 WAV 解码，追加 --extra voice）
uv sync --python 3.12 --no-dev
# 或：uv sync --python 3.12 --no-dev --extra voice

# 构建 Vue 3 管理后台静态产物
cd web/admin && npm ci && npm run build && cd ../..

# 执行数据库迁移
uv run alembic upgrade head
```

直接前台启动验证：

```bash
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

### 3.2 systemd 服务模板

创建 `/etc/systemd/system/weclaw-gateway.service`：

```ini
[Unit]
Description=WeClaw Gateway
After=network.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=/opt/weclaw-gateway
EnvironmentFile=/opt/weclaw-gateway/.env
ExecStart=/opt/weclaw-gateway/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
Restart=always
RestartSec=5
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
```

启用并查看状态：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now weclaw-gateway
sudo systemctl status weclaw-gateway
sudo journalctl -u weclaw-gateway -f
```

## 4. 切换至 PostgreSQL

默认使用 SQLite WAL，单机轻量且免运维。若需要更高并发查询或与既有数据库设施统一，可切换至 PostgreSQL：

1. 安装异步驱动：
   ```bash
   uv add asyncpg
   ```
   （Docker 部署需先更新 `pyproject.toml` 和 `uv.lock` 后重新构建镜像。）
2. 修改 `.env`（若使用 `docker-compose.yml`，请同步删除或替换 `environment:` 中的硬编码 `DATABASE_URL`）：
   ```env
   DATABASE_URL=postgresql+asyncpg://weclaw:STRONG_PASSWORD@db.internal:5432/weclaw
   ```
3. 执行迁移建表：
   ```bash
   uv run alembic upgrade head
   ```

> **提示**：迁移现有 SQLite 数据到 PostgreSQL 前，请先停机避免写入分叉；若 `alembic` 迁移表已在目标库存在，可仅导入业务数据并重置自增序列。

## 5. HTTPS 反向代理配置

生产环境建议在网关前部署 Nginx 或 Caddy 终止 TLS，并将 `.env` 中的 `PUBLIC_BASE_URL` 设为公网 `https://` 域名。

### 5.1 Nginx 示例

```nginx
server {
    listen 443 ssl http2;
    server_name wx.example.com;

    ssl_certificate /etc/letsencrypt/live/wx.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/wx.example.com/privkey.pem;

    client_max_body_size 60m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # 避免管理端长查询或慢接口被代理提前断开
        proxy_connect_timeout 30s;
        proxy_read_timeout 120s;
        proxy_send_timeout 120s;
    }
}
```

### 5.2 Caddy 示例

```caddyfile
wx.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

> 管理后台与客户自助端使用 `HttpOnly`、`SameSite=Lax` Cookie；请确保前后端访问域名一致，且 `PUBLIC_BASE_URL` 与实际访问协议、域名和端口一致，否则 `/web` 魔术链接与 Webhook 回调下载 `signed_url` 可能无法连通。

## 6. SQLite WAL 热备份与恢复

由于 SQLite 启用了 `WAL` 模式，**不要直接 `cp data/gateway.db`**（可能会遗漏 `-wal` 中尚未 checkpoint 的事务）。推荐使用 SQLite 在线热备份命令：

```bash
mkdir -p backups
sqlite3 data/gateway.db ".backup 'backups/gateway_$(date +%Y%m%d_%H%M%S).db'"
```

或配合 `cron` 每日凌晨备份并保留 14 天：

```cron
0 3 * * * cd /opt/weclaw-gateway && sqlite3 data/gateway.db ".backup 'backups/gateway_$(date +\%Y\%m\%d).db'" && find backups -name 'gateway_*.db' -mtime +14 -delete
```

除数据库外，请同步安全备份以下两项（**切勿提交到 Git**）：
- `.env`（丢失 `MASTER_ENCRYPTION_KEY` 将导致所有 `bot_token_enc` 无法解密，租户需全部重新扫码）
- `data/config.yaml`

恢复步骤：
1. 停止网关服务（`docker compose stop gateway` 或 `systemctl stop weclaw-gateway`）。
2. 移除旧的 `data/gateway.db-wal` 与 `data/gateway.db-shm`，将备份文件还原为 `data/gateway.db`。
3. 重新启动服务并检查 `/health` 与 `/admin/overview`。

## 7. 版本升级与迁移流程

### Docker Compose 升级

```bash
# 1. 先热备份数据库
sqlite3 data/gateway.db ".backup 'backups/gateway_pre_upgrade.db'"

# 2. 拉取最新代码并重建启动（entrypoint 会自动执行 alembic upgrade head）
git pull origin main
docker compose up -d --build

# 3. 观察日志与健康检查
docker compose logs --tail=100 gateway
curl -fsS http://127.0.0.1:8000/health
```

### 源码部署升级

```bash
sqlite3 data/gateway.db ".backup 'backups/gateway_pre_upgrade.db'"
git pull origin main
uv sync --python 3.12 --no-dev
cd web/admin && npm ci && npm run build && cd ../..
uv run alembic upgrade head
sudo systemctl restart weclaw-gateway
```

## 8. 运维检查清单

- [ ] `.env` 中的 `MASTER_ENCRYPTION_KEY` 与 `ADMIN_SECRET_TOKEN` 已替换为随机强密钥。
- [ ] Uvicorn 进程数严格保持 `--workers 1`。
- [ ] `data/config.yaml` 的 `security.allowed_internal_hosts` 仅列出确实可信的内部主机。
- [ ] 已关闭不需要的体验赠点（`billing.enable_signup_gift: false`），避免被刷量。
- [ ] `PUBLIC_BASE_URL` 指向公网或 Webhook 可达地址，并启用 HTTPS。
- [ ] 已配置 SQLite `.backup` 定时备份，并离线保存 `.env`。
- [ ] 定期查看 `/admin/overview` 中 `cooldown_err14` 与 `token_revoked` 数量；若大量租户集中出现限流或 `-14`，评估是否单出口 IP 承载过多租户。
- [ ] 升级后检查 `message_logs` 表体积增长，如有需要可在低峰期按时间清理历史记录。
