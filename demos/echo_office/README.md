# Echo & Office 零密钥开箱即用 Demo

无需任何外部 API Key，直接体验 `weclaw-hook` SDK 的多模态消息接收、HMAC 签名校验与 Excel 文件回传。

## 启动 Demo

```bash
cd weclaw-gateway
WEBHOOK_SECRET="$(grep '^WEBHOOK_SECRET=' .env | cut -d= -f2-)" \
  uv run uvicorn demos.echo_office.server:app --host 0.0.0.0 --port 9002
```

## 注册路由到网关

确保 `data/config.yaml` 中 `security.allowed_internal_hosts` 已包含 `host.docker.internal`（容器部署时）并重启网关，然后执行：

```bash
uv run python demos/echo_office/register.py
```

或使用 `weclaw-hook` CLI：

```bash
uv run weclaw-hook register \
  --command /echo \
  --endpoint http://host.docker.internal:9002/webhook/echo \
  --admin-token "$(grep '^ADMIN_SECRET_TOKEN=' .env | cut -d= -f2-)" \
  --secret "$(grep '^WEBHOOK_SECRET=' .env | cut -d= -f2-)"
```

## 微信内测试

- 发送 `/echo 你好`：返回消息摘要与可点击链接。
- 发送 `/report 月度测试数据`：自动生成 `weclaw_report_<user_id>.xlsx` 并回传到微信聊天窗口。
