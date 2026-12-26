# 配置说明与操作手册

本文档提供 WeClaw Gateway 的完整环境变量说明、`data/config.yaml` 字段参考、超时链路配置原则、管理后台与客户自助端操作手册、外部 OpenAI 兼容服务接入示例以及消息日志排障流程。

## 1. 环境变量参考（`.env`）

环境变量由 `app/core/config.py` 中的 `EnvSettings` 加载，模板见项目根目录 [.env.example](../.env.example)。

| 变量名 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `MASTER_ENCRYPTION_KEY` | 是 | `dev-insecure-change-me-32-bytes-key` | 主加密密钥。用于 AES-256-GCM 加密 `bot_token`，并派生 JWT、`/web` 魔术链接与临时媒体签名密钥。**上线后请勿随意更换**，否则已保存的 `bot_token` 无法解密 |
| `ADMIN_SECRET_TOKEN` | 是 | `dev-admin-change-me` | 管理后台登录密钥，同时用于 API 请求头 `X-Admin-Token` 鉴权 |
| `DATABASE_URL` | 否 | `sqlite+aiosqlite:///./data/gateway.db` | 数据库异步连接串。Docker Compose 默认覆盖为 `sqlite+aiosqlite:////app/data/gateway.db`；可替换为 `postgresql+asyncpg://...` |
| `REDIS_URL` | 否 | 空 | 预留扩展字段（当前单进程内存限流与对话记忆不依赖 Redis） |
| `CONFIG_PATH` | 否 | `./data/config.yaml` | YAML 配置文件路径；文件不存在时自动回退读取 `config.example.yaml` |
| `MEDIA_TMP_DIR` | 否 | `./data/media_tmp` | 入站解密后的临时媒体落盘目录，后台每 5 分钟清理超期文件 |
| `MEDIA_SIGNING_TTL_SECONDS` | 否 | `3600` | 临时媒体签名 URL（`/api/media/{token}`）有效期，单位秒 |
| `PUBLIC_BASE_URL` | 否 | `http://localhost:8000` | 网关对外可达的基础 URL，用于生成 `/web` 魔术链接与传给外部 Webhook 的 `signed_url` |
| `ILINK_BASE_URL` | 否 | `https://ilinkai.weixin.qq.com` | 微信 iLink API 默认地址（登录确认后按返回的 `baseurl` 写入租户记录） |
| `ILINK_CDN_BASE_URL` | 否 | `https://novac2c.cdn.weixin.qq.com/c2c` | 微信 CDN 默认上传/下载基地址 |
| `UPSTREAM_API_KEY` | 否 | 空 | 可选变量，供 `config.yaml` 通过 `${UPSTREAM_API_KEY}` 引用 |
| `WEBHOOK_SECRET` | 否 | 空 | 可选变量，供 `config.yaml` 与 Demo 脚本通过 `${WEBHOOK_SECRET}` 引用 |

### 生成强随机密钥

```bash
python3 -c "import base64, os; print('MASTER_ENCRYPTION_KEY=' + base64.urlsafe_b64encode(os.urandom(32)).decode())"
python3 -c "import secrets; print('ADMIN_SECRET_TOKEN=' + secrets.token_urlsafe(32))"
python3 -c "import secrets; print('WEBHOOK_SECRET=' + secrets.token_urlsafe(24))"
```

## 2. YAML 配置文件参考（`data/config.yaml`）

配置模型定义在 `app/core/config.py` 的 `YamlConfig`，字符串值支持 `${ENV_VAR}` 环境变量插值（若变量未设置则替换为空字符串）。修改 `data/config.yaml` 后**需重启网关容器或进程**方可生效。

### 2.1 `security` 安全设置

| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `allowed_internal_hosts` | `list[str]` | `[]` | SSRF 白名单主机名（不区分大小写）。Webhook 默认禁止访问回环、私网、链路本地与云元数据 IP；Docker 访问宿主机服务时需填入 `host.docker.internal` |
| `fetch_link_preview` | `bool` | `false` | 开启后网关会对入站文本/引用消息中的超链接发起 SSRF 防护 GET（超时 8s）并提取 HTML `<title>` 与前 400 字摘要 |

### 2.2 `billing` 计费与休眠设置

| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `enable_signup_gift` | `bool` | `false` | 是否向首次扫码绑定的新用户赠送体验点数（默认关闭以防刷量） |
| `signup_gift_credits` | `int` | `0` | 开启赠点时赠送的点数，且会在 `billing_ledger` 记录 `signup_gift` |
| `insufficient_reply` | `str` | `当前可用点数不足，请直接在此对话发送 /redeem 加您的卡密完成充值。` | 余额不足拦截时的微信回复文案 |
| `hold_ttl_seconds` | `int` | `900` | 预冻结单最大存活时间（秒）。后台维护协程每分钟扫描释放超期仍处于 `held` 状态的冻结单 |
| `hibernate_inactive_days` | `int` | `7` | `billing_limited` 欠费租户连续多少天无入站消息后自动转入 `hibernated` 休眠态 |

### 2.3 `media` 媒体与文档限额

| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `max_image_bytes` | `int` | `10485760` (10 MB) | 入站图片流式解密上限 |
| `max_voice_bytes` | `int` | `5242880` (5 MB) | 入站语音流式解密上限 |
| `max_file_bytes` | `int` | `20971520` (20 MB) | 入站文档/通用附件流式解密上限 |
| `max_video_bytes` | `int` | `52428800` (50 MB) | 入站视频流式解密上限 |
| `max_extracted_chars` | `int` | `20000` | Word/Excel/CSV 提取文本的最大字符数 |
| `max_zip_uncompressed_bytes` | `int` | `104857600` (100 MB) | `.docx`/`.xlsx` 解压总体积上限（Zip-bomb 防护） |

### 2.4 `memory` 多轮对话记忆

| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `max_turns` | `int` | `10` | 每个会话保留的最近轮次上限（内部保留 `max_turns * 2` 条 user/assistant 消息） |
| `ttl_seconds` | `int` | `7200` | 会话记忆空闲过期时间（秒），默认 2 小时 |

### 2.5 `routes` 静态路由列表

每项对应 `RouteConfig`：

| 字段 | 适用类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `command` | 通用 | 必填 | 触发指令（如 `/translate`、`/codex`），或 `*` 作为默认兜底路由 |
| `type` | 通用 | 必填 | `webhook` 或 `openai` |
| `description` | 通用 | `""` | 显示在 `/help` 指令列表中的说明 |
| `enabled` | 通用 | `true` | 是否启用 |
| `timeout_seconds` | 通用 | `30.0` | 下游调用与 `asyncio.wait_for` 执行超时（秒） |
| `max_freeze_credits` | 通用 | `10` | 预冻结点数上限（Webhook 固定按此预冻结并截断实扣；OpenAI 按估算值取 `min(est, max_freeze_credits)`） |
| `endpoint` | `webhook` | `""` | 下游 HTTP POST 接口 URL |
| `secret` | `webhook` | `""` | HMAC-SHA256 签名密钥，留空表示不发送 `X-Gateway-Signature` |
| `fixed_cost` | `webhook` | `1` | 下游响应未返回 `cost_credits` 时的默认扣费点数 |
| `base_url` | `openai` | `https://api.openai.com/v1` | OpenAI 兼容服务基地址（网关自动拼接 `/chat/completions`） |
| `api_key` | `openai` | `""` | 上游服务密钥，可用 `${UPSTREAM_API_KEY}` 引用 |
| `model` | `openai` | `gpt-4o-mini` | 上游模型名称 |
| `max_tokens` | `openai` | `2000` | 最大输出 Token 数（运行时强制不低于 `64`） |
| `credits_per_1k_tokens` | `openai` | `10` | 每千 Token 折算点数 |
| `system_prompt` | `openai` | `你是一个专业、简洁的微信 AI 助手。` | 默认系统提示词 |

### 2.6 超时链路对齐原则

长耗时任务（例如调用 Codex CLI 生成 Word、Excel 或图片）必须保持三层超时逐级递增：

```text
billing.hold_ttl_seconds  >  route.timeout_seconds  >  下游服务自身执行超时
```

以本项目 `demos/codex_webhook` 为例：

| 层级 | 配置项 | 推荐值 |
| :--- | :--- | :--- |
| 下游执行层 | `CODEX_TIMEOUT_SECONDS` | `600` 秒 |
| 网关路由层 | `timeout_seconds`（管理后台表单范围 `1` ~ `1800` 秒） | `630` 秒 |
| 预冻结保护层 | `billing.hold_ttl_seconds` | `900` 秒 |

若反向代理（Nginx/Caddy）转发了管理端或长请求接口，也应同步调大代理读取超时。

## 3. 外部 OpenAI 兼容服务接入示例

网关内置 `OpenAIHandler`（`app/extensions/openai_handler.py`），可以直接在管理后台 `/admin/routes` 或 `data/config.yaml` 中接入任何兼容 `POST {base_url}/chat/completions` 的服务，无需编写额外代码。

| 服务商 | `base_url` | 示例 `model` | 备注 |
| :--- | :--- | :--- | :--- |
| OpenAI 官方 | `https://api.openai.com/v1` | `gpt-4o-mini` / `gpt-4o` | 需出口网络可达 |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` | 纯文本/文档提取正文对话 |
| OpenRouter | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | 支持聚合多厂商模型 |
| New-API / One-API 中转 | `https://your-relay.example.com/v1` | 视中转站配置 | 兼容自定义域名与令牌 |
| Ollama（本机/内网） | `http://host.docker.internal:11434/v1` | `qwen2.5:7b` | **注意**：`OpenAIHandler` 当前要求 `api_key` 非空（可填任意占位值如 `ollama`） |

> **能力与限制说明**：
> - 支持多轮对话记忆、文本/引用、超链接文本、语音 ASR 转写、Word/Excel/CSV 提取正文，以及图片和视频封面的 Vision（`image_url` Base64）输入。
> - **不会自动调用生图 API**；需要生成图片、Word、Excel 等文件回传微信时，请使用 Webhook 扩展模式（参考 `demos/codex_webhook` 或 `demos/echo_office`）。
> - 管理后台动态路由表单（`RouteModal.vue`）目前只为 `webhook` 类型暴露 `timeout_seconds` 输入框；`openai` 类型默认 `30.0` 秒，如需更长超时，可在 `data/config.yaml` 中配置或通过 `POST /api/admin/routes` 在 `config_json.timeout_seconds` 中指定。
> - `OpenAIHandler` 不经过 SSRF 白名单检查，如填写内网地址请仅由可信管理员操作。

## 4. 管理后台操作手册（Vue 3 SPA）

管理后台地址：`http://<host>:8000/admin/`（访问 `/admin` 或 `/admin.html` 会自动重定向）。

### 4.1 登录与会话保持（`/admin/login`）

1. 输入 `.env` 中配置的 `ADMIN_SECRET_TOKEN`。
2. 勾选“记住登录状态”时，网关下发 `Max-Age=604800`（7 天）的 HttpOnly Cookie `gw_admin_session`；不勾选时为 24 小时 JWT 会话 Cookie（关闭浏览器失效）。
3. 顶部或侧栏点击“退出登录”调用 `POST /api/admin/auth/logout` 清除 Cookie。
4. 若通过脚本调用管理 API，可省略登录直接携带请求头 `X-Admin-Token: <ADMIN_SECRET_TOKEN>`。

### 4.2 运行总览（`/admin/overview`）

展示实时核心指标：

- 租户总数与当前活跃长轮询协程数（`active_pollers`）。
- 5 种绑定状态分布：`running`、`billing_limited`、`cooldown_err14`、`hibernated`、`token_revoked`。
- 剩余总可用点数与总预冻结点数。
- 未使用 / 已使用卡密数、动态路由数、消息记录总数。
- 已生效的全部指令清单（含插件与路由）及当前生效的 `allowed_internal_hosts` 白名单。

### 4.3 租户管理（`/admin/tenants`）

- 查看每位用户的 `user_id`、`ilink_user_id`、计费模式、余额/冻结点数、到期时间、RPM 限流、`poll_status`、`poller_active` 与 `err14_streak`。
- **手动调账**：打开调账弹窗填写增减点数（支持负数，但不得扣成负余额）及备注；正数调账会自动把 `billing_limited` 或 `hibernated` 租户唤醒为 `running`。
- **禁用 / 启用与限流调整**：通过 `PATCH /api/admin/tenants/{user_id}` 修改 `status`（`active`/`banned`）或 `rate_limit_rpm`（范围 `1` ~ `600`）；禁用会立即停止该租户的长轮询协程。
- **唤醒 / 停止轮询**：排查异常租户时可手动重启或停止其轮询任务。
- **租户账单抽屉**：查看该用户最近 50 条点数变动流水。

### 4.4 卡密管理（`/admin/cdks`）

- **批量生成**：选择奖励类型（`credits` 点数或 `days` 订阅天数）、面值、数量（`1` ~ `500`）、可选批次号 `batch_id` 与有效期天数 `expires_days`。生成的卡密格式为 `WX-XXXX-XXXX-XXXX`。
- **筛选与导出**：按批次或状态筛选，点击导出按钮下载 `cdks.csv`（接口 `GET /api/admin/cdk/export`）。
- **作废未用卡密**：对 `unused` 状态卡密执行作废（状态置为 `revoked`）。

### 4.5 路由管理（`/admin/routes`）

- 支持增、改、启停、删数据库动态路由（保存后即时调用 `reload_routes()` 热更新生效，无需重启网关）。
- **优先级提醒**：如果某个指令已在 `plugins/*.py` 中注册，Python 插件优先于数据库动态路由；数据库动态路由优先于 `data/config.yaml` 中的同名静态路由。
- **Webhook 校验**：保存 Webhook 路由时，后端会立刻执行 SSRF 地址校验；若返回“Webhook 地址被安全策略拦截”，请先将该主机名加入 `data/config.yaml` 的 `security.allowed_internal_hosts` 并重启网关。
- **动态路由表单默认项**：新建时 Webhook 默认 `timeout_seconds=60`、`max_freeze_credits=1`、`fixed_cost=1`；OpenAI 默认 `base_url=https://api.openai.com/v1`、`model=gpt-4o-mini`、`max_tokens=2000`、`credits_per_1k_tokens=10`、`max_freeze_credits=30`。

### 4.6 消息记录（`/admin/messages`）

用于排查每条消息的完整生命周期：

- 支持按 `user_id`、`status`（`delivered`/`system`/`blocked`/`timeout`/`error`/`delivery_failed`）、`handler_name` 或关键词（匹配入站正文、回复、指令、`message_id`、`ilink_user_id`）过滤并分页。
- 点击任意记录打开详情抽屉，可查看：
  - 完整入站文本与解析后的 `inbound_meta`（引用文本、识别链接、附件列表与提取字数、raw `item_type`）。
  - 下游 `api_endpoint`、`api_status_code` 以及脱敏后的原始 `api_request` / `api_response`。
  - 微信侧 `delivery_response`（每条文本分片与媒体附件的下发结果或报错）。
  - 实扣点数、耗时（`elapsed_ms`）与错误信息。

### 4.7 全局账单（`/admin/ledger`）

按 `change_type`（`signup_gift`、`cdk_redeem`、`api_usage`、`admin_adjust`）或 `user_id` 查询最近最多 `200` 条账务变动明细。

## 5. 客户自助端操作手册（轻量静态页）

### 5.1 扫码绑定页（`/`）

1. 用户打开网关首页，前端调用 `POST /api/onboarding/qrcode` 获取二维码，同时渲染带 `viewBox` 的 SVG 与高清 PNG Data URI（`<img>`），避免缩放裁剪导致无法识别。
2. 微信扫码确认后，前端轮询 `GET /api/onboarding/qrcode/{qrcode}/status` 收到 `confirmed`。
3. 网关按 `ilink_user_id` 幂等创建或合并原账户并保留历史余额，加密写入 `bot_token` 并启动长轮询协程，同时下发 24 小时有效的 `gw_customer_session` Cookie。

### 5.2 自助查账与卡密充值页（`/account.html`）

- 客户可在微信对话框发送 `/web` 获取 5 分钟有效、仅限打开一次的魔术登录链接（`/api/account/magic?token=...`）。
- 登录后可查看当前账户状态、计费模式、可用/冻结点数、订阅到期时间及最近 50 条账务流水。
- 支持直接输入卡密完成点数充值或订阅续费；对于已进入 `hibernated` 休眠态而未登录网页的用户，可在未登录表单中填写 `ilink_user_id` 与有效卡密完成充值并自动唤醒轮询。

## 6. 通过消息记录快速排障

| 消息状态 / 现象 | 常见原因 | 排查与处理 |
| :--- | :--- | :--- |
| `blocked` + `insufficient_balance` | 可用余额低于路由 `max_freeze_credits` | 提醒用户在微信发送 `/redeem <卡密>` 或管理端调账；或调低路由预冻结上限 |
| `blocked` + `no_matching_handler` | 未配置对应指令且无 `*` 兜底路由 | 在 `/admin/routes` 新增该指令或 `*` 默认路由 |
| `blocked` + `rate_limited` | 超过该用户 `rate_limit_rpm` | 在 `/admin/tenants` 适度上调限流值 |
| `timeout` | 下游执行时间超过路由 `timeout_seconds` | 点数已自动退回；检查 `api_endpoint` 耗时，按“超时链路对齐原则”同步调大超时 |
| `error` + `401/403` | 上游 OpenAI Key 错误或 Webhook 验签失败 | 在消息详情查看 `api_status_code` 与 `api_response`，核对 `api_key` 或 `secret` 一致性 |
| `error` + `SSRFBlockedError` | Webhook 指向内网/宿主机且未加白 | 将主机名加入 `data/config.yaml` 的 `security.allowed_internal_hosts` 并重启 |
| `delivery_failed` | `context_token` 过期或微信 CDN 上传失败 | 查看详情中 `delivery_response` 的具体报错；系统已自动 `release_hold` 全额退款 |
| `delivered` 但未返回预期图片/文档 | 下游返回了文本描述而非 `media_list` | 查看详情 `api_response` 是否包含 `media_list`；对于 Codex Demo，确认文件已保存到 `outputs/` 目录 |
