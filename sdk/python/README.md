# weclaw-hook

WeClaw Gateway 的官方 Python Webhook SDK，提供 HMAC-SHA256 验签与防重放、强类型消息模型、媒体与文档回传助手以及网关路由注册 CLI。

## 安装

在仓库根目录或独立环境中安装：

```bash
pip install -e sdk/python
```

或使用 uv：

```bash
uv pip install -e sdk/python
```

## 15 行代码接入微信指令

```python
import os
from weclaw_hook import HookRequest, HookResponse, WeClawHookApp, image_from_bytes

hook = WeClawHookApp(secret=os.getenv("WEBHOOK_SECRET", ""))

@hook.handle("/webhook/echo", cost_credits=1)
async def handle_echo(req: HookRequest) -> HookResponse:
    return HookResponse(reply_text=f"收到：{req.query}", cost_credits=1)

app = hook.fastapi
```

启动服务：

```bash
uvicorn my_hook:app --host 0.0.0.0 --port 9002
```

## 注册路由到网关

使用 CLI 一键注册：

```bash
weclaw-hook register \
  --gateway http://127.0.0.1:8000 \
  --admin-token "$ADMIN_SECRET_TOKEN" \
  --command /echo \
  --endpoint http://host.docker.internal:9002/webhook/echo \
  --secret "$WEBHOOK_SECRET" \
  --timeout 60 --freeze 1 --cost 1 --desc "Echo 示例"
```

或在 Python 代码中使用 `GatewayAdminClient`：

```python
from weclaw_hook import GatewayAdminClient

with GatewayAdminClient("http://127.0.0.1:8000", "your-admin-token") as client:
    client.register_webhook(
        command="/echo",
        endpoint="http://host.docker.internal:9002/webhook/echo",
        secret="your-webhook-secret",
    )
```

## 主要导出

- `WeClawHookApp`：自动挂载 `GET /health`，并通过 `@hook.handle(path)` 自动完成 HMAC 验签、防重放校验与 `HookRequest` 解析。
- `HookRequest` / `HookResponse`：完整覆盖文本、引用、超链接、图片、语音转写、Word/Excel 提取正文、视频及多轮历史上下文。
- `image_from_bytes` / `image_from_path` / `file_from_bytes` / `file_from_path` / `video_from_path` / `voice_from_path`：快速构造回传附件。
- `download_media_to_dir`：批量下载网关签名临时媒体文件。
- `collect_output_files`：自动扫描指定输出目录下新生成的图片、音视频、Word、Excel、CSV 和 PDF 文件。
- `sign_payload` / `verify_signature`：独立签名与验签函数。
- `GatewayAdminClient`：编程式增删查网关动态路由。
