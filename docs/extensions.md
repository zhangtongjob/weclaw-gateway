# 扩展开发指南与 Demo 演练

WeClaw Gateway 提供三种互补的扩展方式：跨语言 HTTP Webhook（配套官方 Python SDK `weclaw-hook`）、内置 OpenAI 兼容多模态路由，以及启动期加载的原生 Python 插件。本文档介绍三者的选型对比、路由优先级、开发示例与两个开箱即用 Demo。

## 1. 三种扩展方式对比与路由优先级

### 1.1 路由匹配优先级

实现位于 `app/extensions/registry.py`（`resolve_handler`）与 `app/main.py`（`reload_routes`）：

1. **内置免费系统指令**：`/redeem`、`/balance`、`/web`、`/clear`、`/help`（最高优先级，永远拦截且免计费）。
2. **原生 Python 插件**（`plugins/*.py` 精确指令匹配）。
3. **数据库动态路由**（管理后台 `/admin/routes` 保存，同名指令会覆盖 YAML 静态路由）。
4. **YAML 静态路由**（`data/config.yaml` 中 `routes`）。
5. **通配兜底路由 `*`**：先查插件中的 `*`，再查路由中的 `*`。

### 1.2 选型对比

| 维度 | 方式一：HTTP Webhook + `weclaw-hook` | 方式二：OpenAI 兼容路由 | 方式三：原生 Python 插件 |
| :--- | :--- | :--- | :--- |
| 开发语言 | 任意语言（官方提供 Python SDK） | 零代码配置 | 仅 Python |
| 进程隔离 | 独立进程/容器，故障不拖垮网关 | 外部 HTTP 服务 | 运行在网关进程内，共享 `ctx.http_client` |
| 热更新 | 管理后台动态增删改，即时生效 | 管理后台动态增删改，即时生效 | 仅启动期扫描一次，修改需重启 |
| 多模态回传 | 支持返回 `image`/`file`/`video`/`voice` + `links` | 仅文本回复（不调用生图 API） | 支持返回 `OutgoingMedia` + `OutgoingLink` |
| 动态预冻结 | 固定按 `max_freeze_credits` 预冻结，实扣可更少 | 按字符/图片/输出上限动态估算并封顶 | 可重写 `estimate_freeze_credits(ctx)` 自定义 |
| 典型场景 | 本地工具桥接（如 Codex CLI）、独立业务微服务、生图/报表服务 | 快速接入 OpenAI/DeepSeek/OpenRouter/New-API/Ollama | 低延迟内部工具、需要复用网关连接池的轻量能力 |

## 2. 方式一：HTTP Webhook 与 `weclaw-hook` SDK

任何语言只需暴露一个 `POST` JSON 接口即可接入，完整 HTTP 协议与 Go/Node.js/Python 验签示例见 [Webhook 协议规范](hook-protocol.md)。Python 服务推荐使用官方 SDK [weclaw-hook](../sdk/python/README.md)。

### 2.1 安装 SDK

```bash
# 在仓库根目录
uv pip install -e sdk/python
# 或
pip install -e sdk/python
```

### 2.2 编写最小 Hook 服务

```python
import os
from weclaw_hook import (
    HookRequest,
    HookResponse,
    OutgoingLink,
    WeClawHookApp,
    file_from_bytes,
)

hook = WeClawHookApp(
    secret=os.getenv("WEBHOOK_SECRET", ""),
    title="My WeClaw Hook",
    default_cost=1,
)

@hook.handle("/webhook/hello", cost_credits=1)
async def handle_hello(req: HookRequest) -> HookResponse:
    text = req.query or "（无纯文本）"
    return HookResponse(
        reply_text=f"你好，收到：{text}",
        billable=True,
        cost_credits=1,
        links=[OutgoingLink(url="https://example.com", title="示例链接")],
        detail={"provider": "my-hook"},
    )

@hook.handle("/webhook/txt-export", cost_credits=2)
async def handle_export(req: HookRequest) -> HookResponse:
    content = f"user_id={req.user_id}\nquery={req.query}\n".encode("utf-8")
    return HookResponse(
        reply_text="已生成文本文件",
        billable=True,
        cost_credits=2,
        media_list=[file_from_bytes(content, "result.txt")],
    )

app = hook.fastapi
```

`WeClawHookApp` 自动提供：
- `GET /health` 健康检查端点。
- `X-Gateway-Timestamp` 防重放校验与 `X-Gateway-Signature` `HMAC-SHA256` 自动验签。
- 强类型 `HookRequest`（含 `message_id`、`user_id`、`tenant_id`、`session_id`、`command`、`args`、`raw_text`、`query`、`quoted_text`、`links`、`media_items`、`history`）。
- 强类型 `HookResponse`（含 `reply_text`、`billable`、`cost_credits`、`links`、`media_list`、`detail`）。

### 2.3 媒体助手与工具导出

- `image_from_bytes` / `image_from_path`：构造图片回传附件。
- `file_from_bytes` / `file_from_path`：构造 Word/Excel/PDF/TXT 等文件回传附件。
- `video_from_path` / `voice_from_path`：构造视频/语音回传附件（出站语音由网关自动降级为文件附件发送）。
- `download_media_to_dir`：将入站 `media_items` 中的 `signed_url` 批量下载到本地临时目录。
- `collect_output_files`：扫描指定输出目录，自动收集新生成的图片、音视频与 Office/PDF 文件构造 `media_list`。
- `sign_payload` / `verify_signature`：独立 HMAC 签名与验签函数。

### 2.4 CLI 与 Python 客户端注册路由

启动 Hook 服务后，使用 `weclaw-hook` CLI 注册到网关：

```bash
uv run weclaw-hook register \
  --gateway http://127.0.0.1:8000 \
  --admin-token "$ADMIN_SECRET_TOKEN" \
  --command /hello \
  --endpoint http://host.docker.internal:9002/webhook/hello \
  --secret "$WEBHOOK_SECRET" \
  --timeout 60 --freeze 1 --cost 1 --desc "Hello 示例"
```

或在 Python 中使用 `GatewayAdminClient` 编程式管理：

```python
from weclaw_hook import GatewayAdminClient

with GatewayAdminClient("http://127.0.0.1:8000", "your-admin-token") as client:
    client.register_webhook(
        command="/hello",
        endpoint="http://host.docker.internal:9002/webhook/hello",
        secret="your-webhook-secret",
        timeout_seconds=60,
        max_freeze_credits=1,
        fixed_cost=1,
        description="Hello 示例",
    )
```

> 若网关在 Docker 中运行且 `endpoint` 指向宿主机 `host.docker.internal`，请先在 `data/config.yaml` 中加入 `security.allowed_internal_hosts: ["host.docker.internal"]` 并重启容器。

## 3. 方式二：OpenAI 兼容多模态路由（零代码）

在管理后台 `/admin/routes` 或 `data/config.yaml` 中新增 `type: openai` 路由即可接入任何兼容 `POST {base_url}/chat/completions` 的服务。

### 3.1 预冻结估算公式

实现位于 `app/extensions/openai_handler.py`（`estimate_freeze_credits`）：

```text
text_len = len(system_prompt) + len(raw_text) + len(quoted_text)
         + sum(len(turn.content) for turn in history)
         + sum(len(media.extracted_text) for media in media_items)
         + sum(len(link.url) + len(link.title) + len(link.snippet) for link in links)

est_input_tokens = int(text_len * 0.7) + 256 * count(image 或 video 附件)
est_total_tokens = est_input_tokens + max_tokens
est_cost = max(1, ceil((est_total_tokens / 1000) * credits_per_1k_tokens))
freeze_amount = min(est_cost, max_freeze_credits)
```

下游响应返回 `usage.total_tokens` 后按实际 Token 计算实扣点数（未返回时默认实扣 `1` 点），并受 `freeze_amount` 封顶，多余部分自动退回。

### 3.2 多模态注入方式

- **文本、引用、超链接、语音 ASR 转写、Word/Excel/CSV 正文**：按段拼接进入 `user` 消息正文。
- **图片与视频封面**：读取本地解密文件并编码为 `data:<mime>;base64,...` 作为 Vision `image_url` 发送（视频同时附带时长说明文字）。
- **消息日志脱敏**：`api_trace["request"]` 会自动省略 `data:...;base64,...` 正文与敏感请求头，防止撑爆数据库。

常用服务商 `base_url` 与注意事项见 [配置说明与操作手册](configuration.md#3-外部-openai-兼容服务接入示例)。

## 4. 方式三：原生 Python 插件（`plugins/*.py`）

网关启动时调用 `load_static_plugins("plugins")`（`app/extensions/loader.py`），按文件名排序加载所有不以 `_` 开头的 `.py` 文件。**不提供运行时热重载**，避免全局状态污染；更新插件后需重启网关。

### 4.1 插件契约

核心基类与数据模型定义在 `app/extensions/contract.py`：

- `BaseHandler`：抽象基类，含属性 `name`、`description`、`default_freeze_credits`、`timeout_seconds`，可重写 `estimate_freeze_credits(ctx)`，必须实现 `async def handle(self, ctx: MessageContext) -> HandlerResult`。
- `@register_command("/cmd", description="...")`：类装饰器，自动实例化并注册到 `_PLUGIN_HANDLERS`。
- `MessageContext`：提供 `http_client`（网关全局共享 `httpx.AsyncClient` 连接池）、`media_items`（含本地 `local_path`、`thumb_path`、`signed_url`、`extracted_text`）、`links`、`history`、`quoted_text`、`unsupported_card_notice`、`api_trace`。
- `HandlerResult`：包含 `reply_text`、`links`、`media_list`、`billable`、`save_to_history`、`usage: BillingUsage`。

### 4.2 参考示例

仓库内置了完整示例 [plugins/example_analyze.py](../plugins/example_analyze.py)：

```python
from app.extensions.contract import BaseHandler, BillingUsage, HandlerResult, MessageContext
from app.extensions.registry import register_command


@register_command("/analyze", description="示例插件：统计文本/文档字符数与附件信息（每次 1 点）")
class ExampleAnalyzeHandler(BaseHandler):
    name = "example_analyze"
    default_freeze_credits = 1
    timeout_seconds = 15.0

    async def handle(self, ctx: MessageContext) -> HandlerResult:
        lines = [f"已收到分析请求（来自 user_id={ctx.user_id}）"]
        if ctx.args:
            lines.append(f"- 文本长度：{len(ctx.args)} 字符")
        if ctx.links:
            lines.append(f"- 识别超链接：{len(ctx.links)} 个")
        if ctx.media_items:
            summary = ", ".join(f"{m.media_type}({m.filename or 'inline'})" for m in ctx.media_items)
            lines.append(f"- 附件明细：{summary}")
            extracted_len = sum(len(m.extracted_text) for m in ctx.media_items)
            if extracted_len:
                lines.append(f"- 已提取正文：{extracted_len} 字符")
        return HandlerResult(
            reply_text="\n".join(lines),
            billable=True,
            usage=BillingUsage(cost_credits=1, detail={"chars": len(ctx.args)}),
        )
```

### 4.3 开发最佳实践

- **复用连接池**：发起外部 HTTP 请求请直接使用 `ctx.http_client`，不要在 `handle()` 内反复创建和销毁 `httpx.AsyncClient`。
- **避免阻塞事件循环**：CPU 密集型解析、文件转换或同步 I/O 请包在 `await asyncio.to_thread(...)` 中。
- **自定义日志追踪**：向 `ctx.api_trace` 写入 `endpoint`、`status_code`、`request`、`response`（经 `sanitize_for_log` 脱敏），即可在管理后台 `/admin/messages` 中直观查看调用详情。
- **动态预冻结**：若插件费用与输入规模强相关，重写 `estimate_freeze_credits(self, ctx)` 并在 `handle()` 返回准确 `BillingUsage(cost_credits=...)`。
- **Docker 挂载部署**：`docker-compose.yml` 已默认挂载 `./plugins:/app/plugins`，将自定义 `.py` 文件放入宿主机 `plugins/` 后执行 `docker compose restart gateway` 即可生效。如果插件依赖额外第三方包，请同步更新依赖并重新构建镜像。

## 5. 开箱即用 Demo 演练

### 5.1 Echo & Office（零 API Key）

位置：[demos/echo_office/](../demos/echo_office/README.md)

演示内容：
- `/webhook/echo`（绑定指令 `/echo`）：回显文本、引用、超链接数量、附件清单、提取正文字符数及历史轮次数，并附带 `OutgoingLink`。
- `/webhook/report`（绑定指令 `/report`）：在内存中通过 `openpyxl` 动态生成包含“请求摘要”与“附件清单”双工作表的 `.xlsx` 文件，通过 `file_from_bytes` 回传微信。

启动与注册：

```bash
WEBHOOK_SECRET="$(grep '^WEBHOOK_SECRET=' .env | cut -d= -f2-)" \
  uv run uvicorn demos.echo_office.server:app --host 0.0.0.0 --port 9002

uv run python demos/echo_office/register.py
```

在微信对话框发送 `/echo 你好` 或 `/report 本周销售汇总`（也可同时附带 Word/Excel/图片测试）。

### 5.2 Local Codex CLI（支持生图与 Word/Excel 自动回传）

位置：[demos/codex_webhook/](../demos/codex_webhook/README.md)

核心实现特点：
- 使用 `asyncio.Semaphore` 控制并发（默认 `CODEX_MAX_CONCURRENCY=4`）。
- 每次请求创建独立临时目录，`codex exec` 在 `--sandbox workspace-write --ephemeral` 沙盒下运行。
- 自动将当前 Python 虚拟环境（含 `python-docx`、`openpyxl`）和 `codex` 所在目录前置到子进程 `PATH`，并在提示词中告知 `sys.executable` 路径，确保生成 `.docx`/`.xlsx` 时直接命中预装依赖。
- 默认执行超时 `CODEX_TIMEOUT_SECONDS=600` 秒；注册脚本 `register_hook.sh` 默认为 `/codex` 和 `*` 配置 `timeout_seconds: 630` 秒（对齐网关 `billing.hold_ttl_seconds: 900`）。
- 将入站图片下载到 `inputs/` 并通过 `-i` 传入模型；执行完成后通过 `collect_output_files` 自动扫描 `outputs/` 下的生成文件（图片、Word、Excel、PDF、音视频）打包为 `media_list` 回传微信，无需新增额外指令。

启动与注册：

```bash
# 若 codex 不在默认 PATH 中，可显式设置 CODEX_BIN
export CODEX_WEBHOOK_SECRET="$(grep '^WEBHOOK_SECRET=' .env | cut -d= -f2-)"
export CODEX_BIN="$(which codex)"
uv run uvicorn demos.codex_webhook.server:app --host 0.0.0.0 --port 9001

./demos/codex_webhook/register_hook.sh
```

在微信中直接发送自然语言（例如“画一只正在晒太阳的小橘猫”或“生成小学一年级数学试卷，做成 word 给我”），无需切换命令即可收到生成的图片或文档附件。
