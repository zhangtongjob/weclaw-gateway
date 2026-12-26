# Local Codex CLI Webhook Demo

基于 `weclaw-hook` SDK 封装的本地 Codex CLI 接入示例。支持文本问答、多轮上下文、入站图片识别、以及自动回传 Codex 在临时工作目录 `outputs/` 内生成的图片、Word、Excel、PDF 等文件。

## 前置条件

1. 本机已安装并登录 `codex` CLI（可通过 `CODEX_BIN` 环境变量显式指定可执行文件路径）。
2. 已在 `weclaw-gateway` 根目录执行 `uv sync`。

## 方式一：Docker Compose 部署（推荐）

在仓库根目录执行（会自动与 `weclaw-gateway` 同网络运行）：

1. 准备 Linux 兼容的 Codex 配置目录 `./data/codex/`（已包含在 `.gitignore` 中，不会被提交）：
   - 复制或提取 `config.toml` 到 `./data/codex/config.toml`（移除宿主机桌面端专用的 `notify`、`mcp_servers` 等本地路径配置，并确保容器内非 root 用户可读）。
   - 如使用官方账号登录态，同时放置 `./data/codex/auth.json`。
2. 在 `./data/config.yaml` 的 `security.allowed_internal_hosts` 中加入 `"codex-webhook"`。
3. 构建并启动服务（宿主机镜像源需鉴权时追加 `--pull=false`）：

```bash
docker compose build codex-webhook
docker compose up -d codex-webhook
docker compose restart gateway
```

4. 将网关路由注册到容器内部地址：

```bash
HOOK_URL=http://codex-webhook:9001/webhook/codex ./demos/codex_webhook/register_hook.sh
```

容器模式额外支持的环境变量：

- `CODEX_CONFIG_DIR`：宿主机挂载到 `/codex-config:ro` 的配置目录，默认 `./data/codex`
- `CODEX_SANDBOX_MODE`：沙盒模式，默认 `workspace-write`；若宿主机内核不支持 Landlock/bubblewrap，可设为 `danger-full-access` 或 `bypass`
- `GATEWAY_INTERNAL_URL`：重写入站媒体 `signed_url` 中 `localhost`/`127.0.0.1` 的目标地址，Docker Compose 默认设为 `http://gateway:8000`

## 方式二：宿主机启动服务

```bash
cd weclaw-gateway
WEBHOOK_SECRET="$(grep '^WEBHOOK_SECRET=' .env | cut -d= -f2-)" \
  uv run uvicorn demos.codex_webhook.server:app --host 0.0.0.0 --port 9001
```

可选环境变量：

- `CODEX_BIN`：`codex` 可执行文件路径（未设置时自动从 `PATH` 查找）
- `CODEX_TIMEOUT_SECONDS`：单次执行超时秒数，默认 `600`
- `CODEX_MAX_CONCURRENCY`：最大并发任务数，默认 `4`
- `CODEX_FIXED_COST`：每次成功调用扣费点数，默认 `1`
- `CODEX_SANDBOX_MODE`：沙盒模式，默认 `workspace-write`

## 注册到网关（宿主机模式）

```bash
./demos/codex_webhook/register_hook.sh
```

脚本会通过网关管理 API 将 `/codex` 和 `*`（默认兜底）注册到 `http://host.docker.internal:9001/webhook/codex`，超时 `630` 秒。
