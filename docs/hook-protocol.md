# WeClaw Gateway Webhook 协议规范

任何语言（Python / Node.js / Go / Java / Rust）只需实现一个 `POST` JSON 接口，即可接入 WeClaw Gateway 并获得微信扫码多租户、预冻结点数计费、防并发超扣与管理端全链路消息追踪能力。

## 请求头

网关发起 Webhook 请求时携带以下 HTTP Header：

| Header | 说明 |
| :--- | :--- |
| `Content-Type` | `application/json` |
| `X-Gateway-Timestamp` | Unix 秒级时间戳字符串 |
| `X-Gateway-Signature` | 当路由配置了 `secret` 时携带，`HMAC-SHA256(secret, timestamp + "." + raw_body)` 的十六进制小写摘要 |

### 验签示例

**Python**

```python
import hashlib, hmac, time

def verify(secret: str, ts: str, sig: str, body: bytes, max_skew: int = 300) -> bool:
    if abs(time.time() - int(ts)) > max_skew:
        return False
    expected = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)
```

**Node.js**

```js
import crypto from "node:crypto";

function verify(secret, ts, sig, rawBodyBuffer) {
  const mac = crypto.createHmac("sha256", secret);
  mac.update(ts + ".");
  mac.update(rawBodyBuffer);
  const expected = mac.digest("hex");
  return crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(sig));
}
```

**Go**

```go
func Verify(secret, ts, sig string, body []byte) bool {
    mac := hmac.New(sha256.New, []byte(secret))
    mac.Write([]byte(ts + "."))
    mac.Write(body)
    expected := hex.EncodeToString(mac.Sum(nil))
    return hmac.Equal([]byte(expected), []byte(sig))
}
```

## 请求体（Gateway -> Hook）

```json
{
  "message_id": "7542407150294368520",
  "user_id": 1,
  "tenant_id": "xxx@im.wechat",
  "session_id": "wx:xxx@im.wechat",
  "command": "/echo",
  "args": "请帮我总结这份表格",
  "raw_text": "/echo 请帮我总结这份表格",
  "quoted_text": "",
  "links": [
    {
      "url": "https://example.com",
      "title": "Example",
      "snippet": "网页摘要..."
    }
  ],
  "media_items": [
    {
      "media_type": "file",
      "signed_url": "http://localhost:8000/api/media/...",
      "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      "filename": "sales.xlsx",
      "extracted_text": "## 工作表: Sheet1\n| 月份 | 营收 |\n| --- | --- |\n| 2026-12 | 5200 |",
      "meta": {}
    }
  ],
  "history": [
    { "role": "user", "content": "你好" },
    { "role": "assistant", "content": "你好，有什么可以帮你？" }
  ]
}
```

- `media_type` 取值为 `image` / `voice` / `file` / `video`。
- 所有入站微信媒体已由网关完成 AES-128-ECB 解密；若 Hook 需要原始字节流，可直接 HTTP GET `signed_url`。
- `.docx`/`.doc`/`.xlsx`/`.xls`/`.csv` 与微信语音 ASR 转写正文会直接填充在 `extracted_text`。

## 响应体（Hook -> Gateway）

```json
{
  "reply_text": "已为您生成报表，请查收。",
  "billable": true,
  "cost_credits": 1,
  "links": [
    { "url": "https://example.com/detail", "title": "查看详情" }
  ],
  "media_list": [
    {
      "media_type": "file",
      "filename": "report.xlsx",
      "content_base64": "<base64 encoded bytes>"
    }
  ],
  "detail": {
    "provider": "my-service",
    "elapsed_ms": 120
  }
}
```

- `cost_credits` 会被网关上限截断为该路由的 `max_freeze_credits`，多余预冻结点数自动原路退回。
- `billable` 设为 `false`、返回非 `2xx` HTTP 状态码、响应超时或微信侧下发失败时，网关都会自动全额解冻，不扣客户点数。
- `media_list` 中 `media_type` 支持 `image`、`file`、`video`、`voice`（出站 `voice` 会自动以文件附件形式发送以规避 iLink SILK 拒收）。

## 安全说明

- 网关在调用 Webhook 前会强制校验目标 URL 解析后的 IP，默认拦截所有回环、私网与链路本地网段并禁用 HTTP 重定向。
- 仅在 `data/config.yaml` 的 `security.allowed_internal_hosts` 中显式声明的内部主机名才允许放行。
