# Local Codex CLI Webhook Demo

基于 `weclaw-hook` SDK 封装的本地 Codex CLI 接入示例。支持文本问答、多轮上下文、入站图片识别、以及自动回传 Codex 在临时工作目录 `outputs/` 内生成的图片、Word、Excel、PDF 等文件。

## 前置条件

1. 本机已安装并登录 `codex` CLI（可通过 `CODEX_BIN` 环境变量显式指定可执行文件路径）。
2. 已在 `weclaw-gateway` 根目录执行 `uv sync`。

## 启动服务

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

## 注册到网关

```bash
./demos/codex_webhook/register_hook.sh
```

脚本会通过网关管理 API 将 `/codex` 和 `*`（默认兜底）注册到 `http://host.docker.internal:9001/webhook/codex`，超时 `630` 秒。
