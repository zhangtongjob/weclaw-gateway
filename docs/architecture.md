# 架构与实现原理

本文档说明 WeClaw Gateway 的建设目的、核心能力、微信 iLink 协议边界，以及网关在会话守卫、三段式预冻结账务、7 模态加解密、消息日志脱敏与安全防护等方面的实现原理。

## 1. 项目目的与核心场景

WeClaw Gateway 是一个开源、可自托管的多租户微信 iLink（ClawBot）计费与可扩展 API 网关框架。它的目标是把原本只适合个人单机运行的微信 AI 助手通道，升级为具备多租户隔离、防超扣计费闭环、全链路可观测性与跨语言扩展能力的服务底座。

核心解决四类问题：

- **多租户接入与生命周期管理**：提供网页扫码绑定、凭证静态加密存储、`ilink_user_id` 重绑合并与 `errcode -14` 会话守卫，避免管理员手工维护多个 token 和轮询进程。
- **可靠的商业化计费闭环**：通过数据库原子条件更新实现“先预冻结、投递成功后再实扣退差、失败全额解冻”，消除并发穿透扣费与微信下发失败吞点。
- **富媒体与办公文档兼容**：屏蔽 iLink 底层的 CDN AES-128-ECB 加解密、多种 `aes_key` 编码变体以及 Word/Excel/CSV/SILK 语音解析细节，向下游暴露统一的强类型上下文。
- **低门槛业务扩展**：同时支持 Python 进程内插件、跨语言 HTTP Webhook（配套 `weclaw-hook` SDK）以及零代码 OpenAI 兼容多模态路由。

典型适用场景：

- 个人或小团队自托管多账号微信 AI 助手。
- 基于本地工具链（如 Codex CLI）或内部微服务的微信入口桥接。
- 面向小规模私域用户的按量点数/包期订阅工具服务。

## 2. 微信 iLink 协议边界与约束

WeClaw Gateway 仅基于腾讯官方 ClawBot 底层接口 `iLink Bot API`（默认 `https://ilinkai.weixin.qq.com`，CDN 默认 `https://novac2c.cdn.weixin.qq.com/c2c`）通信。设计必须严格遵循以下边界：

| 边界项 | 说明 | 网关应对方式 |
| :--- | :--- | :--- |
| 仅支持单聊会话 | 面向个人与 ClawBot 的 1v1 对话，不支持好友群聊 | 以 `wx:{ilink_user_id}` 作为隔离会话键 |
| 被动回复窗口限制 | 依赖入站消息携带的 `context_token` 完成回复，不支持跨天任意主动推送 | 所有回复与媒体下发均透传当次 `context_token` |
| 单出口 IP 流控风险 | 本项目不提供每租户独立代理池，全部租户复用共享直连 `httpx.AsyncClient` | 推荐个人、团队或中小规模托管；命中 `ret=-2` 或限流提示时执行指数退避（10s 起步，上限 120s） |
| 卡片与出站语音限制 | 转发富卡片可能不含正文；iLink 会拒收直接推送的原始 SILK 语音（`ret=-1`） | 未识别卡片标记 `unsupported_card_notice` 并引导发送原始链接；出站 `voice` 自动降级为 `file`（`type=4`）发送 |
| 单进程轮询约束 | 同一 `bot_token` 不可被多个进程同时长轮询 | 部署必须保持 `--workers 1`，由单进程 `TenantPollerManager` 统一托管 |

## 3. iLink 七接口契约与鉴权头

客户端实现位于 `app/channels/wechat_ilink/client.py`，覆盖 7 个接口：

| 接口路径 | 方法 | 用途 | 关键参数 / 返回 |
| :--- | :--- | :--- | :--- |
| `/ilink/bot/get_bot_qrcode` | `GET` | 获取绑定二维码 | `bot_type=3`，返回 `qrcode` 与 `qrcode_img_content` |
| `/ilink/bot/get_qrcode_status` | `GET` | 轮询扫码确认状态 | 返回 `status=confirmed` 时含 `bot_token`、`ilink_user_id`、`ilink_bot_id`、`baseurl` |
| `/ilink/bot/getconfig` | `POST` | 获取租户配置 | 返回 `typing_ticket` 用于“正在输入中”状态 |
| `/ilink/bot/getupdates` | `POST` | 长轮询拉取新消息 | 传入 `get_updates_buf`，服务端读取超时 `35s`（`httpx` 读超时 `40s`） |
| `/ilink/bot/sendtyping` | `POST` | 刷新对方输入状态提示 | 携带 `typing_ticket` 与 `status=1` |
| `/ilink/bot/getuploadurl` | `POST` | 申请微信 CDN 预签名上传参数 | `media_type`: `1=image`, `2=video`, `3=file`，含 `rawsize`、`rawfilemd5`、密文 `filesize`、`aeskey`（32 位十六进制） |
| `/ilink/bot/sendmessage` | `POST` | 下发文本或加密媒体消息 | `message_type=2`, `message_state=2`，透传 `context_token` 与 `item_list` |

除二维码申请与扫码查询外，其余 5 个接口均携带以下鉴权头：

```text
Content-Type: application/json
AuthorizationType: ilink_bot_token
Authorization: Bearer <bot_token>
X-WECHAT-UIN: <base64(str(random_uint32))>
```

错误分类逻辑（`_check_ilink_error`）：

- `errcode` 或 `ret` 为 `-14`：抛出 `SessionStaleError`，进入会话守卫冷却流程。
- `errcode` 或 `ret` 为 `-2` 或错误信息包含 `rate`：抛出 `RateLimitedError`，退避重试。
- `errcode` 属于 `{-100, -101, 401, 403}`、HTTP `401/403` 或提示 `invalid token` / `unauthorized`：抛出 `TokenRevokedError`，标记 `token_revoked` 并停止轮询。

## 4. 会话守卫状态机与游标缓冲

### 4.1 五态轮询状态机

`WechatBinding.poll_status` 共包含 5 种状态（常量见 `app/channels/wechat_ilink/poller.py`：`ERR14_COOLDOWN_SECONDS = 3600`，`ERR14_MAX_STREAK = 3`）：

```mermaid
stateDiagram-v2
    [*] --> running: "扫码绑定且余额>0或订阅有效"
    [*] --> billing_limited: "扫码绑定且余额为0且无赠点"
    running --> billing_limited: "结算后余额归零或预冻结发现余额不足"
    billing_limited --> running: "/redeem充值或管理员调账"
    billing_limited --> hibernated: "连续7天无入站消息"
    hibernated --> running: "网页填ilink_user_id兑换卡密或管理员调账"
    running --> cooldown_err14: "命中errcode -14 (streak=1或2)"
    billing_limited --> cooldown_err14: "命中errcode -14 (streak=1或2)"
    cooldown_err14 --> running: "冷却60分钟后拉到正常消息(streak归零)"
    cooldown_err14 --> token_revoked: "连续第3次命中errcode -14"
    running --> token_revoked: "HTTP 401/403 或明确吊销错误"
    token_revoked --> running: "用户重新扫码绑定(合并原账户)"
```

设计要点：

- **`billing_limited` 不断连**：余额归零后仍保持轻量轮询，仅拦截计费请求，确保用户可以直接在微信对话框内发送 `/redeem <卡密>` 自助复活。
- **`hibernated` 降低空转**：处于 `billing_limited` 且超过 `billing.hibernate_inactive_days`（默认 `7` 天）无入站消息的绑定会自动转入休眠并停止轮询协程，可在自助页凭 `ilink_user_id` + 有效卡密唤醒。
- **`-14` 防雪崩冷却**：首次或第二次遇到 `errcode -14` 时写入 `cooldown_until = now + 3600s` 并休眠等待，重启网关后仍遵守持久化的冷却时间；连续第 3 次失败才判定为 `token_revoked`。

### 4.2 解耦拉取与消费池

`TenantPoller` 绝不在轮询协程内直接下载大文件或等待慢速下游 Webhook：

```mermaid
flowchart LR
    P["TenantPoller (每租户1协程)"] -->|"写入唯一键"| D[("inbound_dedup")]
    D -->|"首次到达"| Q["asyncio.Queue (maxsize=2000)"]
    Q --> W["MessageConsumerPool (8个worker协程)"]
    W --> E["PipelineEngine (8阶段责任链)"]
    E -->|"处理超1秒"| T["sendtyping 保活 (每5秒刷新)"]
```

- **幂等去重**：入站消息先写入 `inbound_dedup`（主键 `message_id`），冲突时直接跳过，避免网络重传导致重复执行与重复计费。
- **游标内存缓冲**：`CursorBuffer`（`app/channels/wechat_ilink/cursor_buffer.py`）仅在收到真实业务消息、每隔 `5` 分钟定时维护任务或进程优雅退出时将 `get_updates_buf` 刷回数据库，避免空长轮询造成高频 SQLite 写放大。

### 4.3 后台维护任务周期

`TenantPollerManager._maintenance_loop` 每 `60` 秒执行一次 tick：

| 周期 | 任务 | 作用 |
| :--- | :--- | :--- |
| 每 1 分钟 | `reap_expired_holds()` | 释放超过 `billing.hold_ttl_seconds` 仍处于 `held` 状态的悬挂冻结单 |
| 每 5 分钟 | `cursor_buffer.flush_dirty()` | 将脏游标批量刷盘 |
| 每 5 分钟 | `_cleanup_expired_media()` | 删除 `MEDIA_TMP_DIR` 中超过 `max(MEDIA_SIGNING_TTL_SECONDS, 600)` 秒的临时文件 |
| 每 60 分钟 | `_hibernate_inactive_billing_limited()` | 将超期不活跃的欠费租户置为 `hibernated` 并停机 |
| 每 24 小时 | `_cleanup_old_dedup()` | 清理 `7` 天前的 `inbound_dedup` 去重记录 |

## 5. 八阶段计费责任链与原子账务

### 5.1 八阶段执行流程

核心实现位于 `app/pipeline/engine.py`（`PipelineEngine.process`）：

1. **RPM 滑动窗口限流**：内存限流器 `InMemoryRateLimiter` 按租户 `rate_limit_rpm`（默认 `20`）控制 60 秒窗口内请求数；超限直接回复并记为 `blocked`，不扣费。
2. **内置免费系统指令拦截**：命中 `/redeem`、`/balance`、`/web`、`/clear`、`/help` 直接执行并记为 `system`；即使租户处于 `billing_limited` 也始终放行。
3. **业务路由解析**：按优先级匹配目标处理器（见 [扩展开发指南](extensions.md)）。未匹配或账户被禁用时回复提示并记为 `blocked`。
4. **下载大附件前原子预冻结**：先用轻量上下文估算 `freeze_amount`，调用 `create_hold` 完成 `balance -> frozen_balance` 转移；余额不足直接拦截，避免浪费带宽解密大文件。
5. **启动输入中保活**：创建 `run_typing_keepalive` 协程，若处理超过 `1` 秒则发送 `sendtyping`，之后每 `5` 秒刷新一次。
6. **7 模态解密与预处理**：并行提取超链接，流式解密图片/语音/文件/视频，解析文档正文并构建完整 `MessageContext`。
7. **带超时执行处理器**：使用 `asyncio.wait_for(handler.handle(ctx), timeout=handler.timeout_seconds)` 执行业务；超时（`timeout`）或抛异常（`error`）立即调用 `release_hold` 全额解冻。
8. **先投递后结算**：先调用 `_deliver_result` 发送文本分片与加密媒体附件。若任意内容投递全部失败（`delivery_failed`），立即全额解冻；投递成功后调用 `settle_hold` 实扣并退回差额，随后记录 `message_logs` 并按需追加多轮记忆。

> **注意**：`PipelineEngine` 在多附件场景下采用“至少成功发送一条即视为 `delivered`”策略；`reply_text` 与 `media_list` 均为空时视为无需下发并直接进入结算。

### 5.2 三段式预冻结时序与 SQL 原理

```mermaid
sequenceDiagram
    participant C as "客户微信"
    participant P as "PipelineEngine"
    participant B as "BillingService / DB"
    participant H as "下游处理器"
    participant I as "微信 iLink"

    C->>P: "发送指令消息"
    P->>B: "1. create_hold (原子冻结 balance -> frozen_balance)"
    alt "余额不足或重复 hold"
        B-->>P: "HoldResult(ok=False)"
        P-->>C: "返回提示(欠费时置billing_limited)"
    else "预冻结成功"
        B-->>P: "HoldResult(ok=True, hold_id)"
        P->>H: "2. handle(ctx) (带 timeout)"
        alt "超时或异常"
            H-->>P: "Timeout / Exception"
            P->>B: "release_hold (100%解冻退回balance)"
            P-->>C: "返回失败提示(不扣费)"
        else "返回结果"
            H-->>P: "HandlerResult"
            P->>I: "3a. sendmessage (文本分片 + CDN加密媒体)"
            alt "微信投递失败"
                I-->>P: "失败"
                P->>B: "release_hold (100%解冻退回balance)"
            else "投递成功"
                I-->>P: "成功"
                P->>B: "3b. settle_hold (实扣退差 + 写billing_ledger)"
            end
        end
    end
```

三段式关键 SQL 语义（实现位于 `app/billing/service.py`）：

- **预冻结（`create_hold`）**：
  ```sql
  UPDATE users
  SET balance = balance - :amt, frozen_balance = frozen_balance + :amt
  WHERE id = :user_id AND status = 'active' AND balance >= :amt;
  ```
  依赖数据库行级原子更新与 `billing_holds.hold_id = "hold:{message_id}"` 唯一约束；若 `rowcount != 1`，则并发请求无法穿透扣成负数。活跃包期订阅用户（`plan_type == "subscription"` 且 `expire_at > now`）写入 `frozen_amount = 0` 的冻结单，跳过扣点。
- **结算与多退少补（`settle_hold`）**：
  ```sql
  -- 1. 抢占冻结单终态，防止重复结算
  UPDATE billing_holds SET status = 'settled', actual_amount = :charged
  WHERE hold_id = :hold_id AND status = 'held';
  -- 2. 从 frozen_balance 扣除整笔预冻结，并将差额退回 balance
  UPDATE users
  SET frozen_balance = frozen_balance - :frozen, balance = balance + (:frozen - :charged)
  WHERE id = :user_id AND frozen_balance >= :frozen;
  ```
  其中 `charged = min(max(actual_cost, 0), frozen_amount)`，确保实扣绝不超过预冻结上限。实扣大于 0 时写入 `billing_ledger`（幂等键 `msg:{message_id}`）。
- **解冻（`release_hold`）**：与结算同样先用 `WHERE status = 'held'` 抢占更新为 `released`，再全额退回 `frozen_balance -> balance`，保证解冻与结算互斥且幂等。
- **卡密防双花（`redeem_cdk`）**：
  ```sql
  UPDATE cdk_codes
  SET status = 'used', used_by = :user_id, used_at = :now
  WHERE code = :code AND status = 'unused' AND (expires_at IS NULL OR expires_at > :now);
  ```
  同一卡密并发提交时仅有一条请求 `rowcount == 1` 成功核销，其余自动回滚。

## 6. 七模态媒体加解密与解析机制

核心实现位于 `app/channels/wechat_ilink/cdn_crypto.py` 与 `app/channels/wechat_ilink/media_processor.py`。

### 6.1 入站兼容与流式解密

- **双格式 `aes_key` 兼容**：`parse_aes_key` 同时支持微信下发的原始 16 字节 Base64，以及 32 字符 ASCII 十六进制字符串的 Base64。
- **流式解密防 OOM**：`stream_decrypt_to_file` 按 `65536` 字节分块从 CDN 响应流边解密边落盘（AES-128-ECB + PKCS7），实时累计写入字节数，一旦超出配置阈值立即关闭并删除半成品文件。
- **各模态解析方式**：
  - 文本与引用（`type=1` + `ref_msg`）：拼接正文与被引用消息标题/正文。
  - 超链接：正则提取 URL 去重；当 `security.fetch_link_preview: true` 时使用带 SSRF 防护的 GET 抓取 HTML `<title>` 与前 `400` 字摘要。
  - 图片（`type=2`）：解密后读取魔数识别 `png`/`jpeg`/`gif`/`webp` 修正后缀。
  - 语音（`type=3`）：提取微信侧 `voice_item.text` ASR 转写正文；下载解密 `.silk` 后，若环境安装可选依赖 `pilk`，自动在线程池中解码为单声道 WAV。
  - 文档（`type=4`）：支持 `.docx`（`python-docx` 段落+表格转 Markdown）、`.doc`（调用系统 `antiword`，超时 10s）、`.xlsx`（`openpyxl` 只读模式前 10 个工作表、每表前 200 行）、`.xls`（`xlrd` 前 10 个工作表）、`.csv`（依次尝试 `utf-8-sig`/`utf-8`/`gb18030`）。`.docx` 与 `.xlsx` 解析前强制执行 `check_zip_bomb` 检查未压缩总体积。
  - 视频（`type=5`）：流式解密 `.mp4`，并尝试解密可选封面图 `thumb_media`。

### 6.2 出站加密上传与降级

- 文本按 `1800` 字符切片（优先在段落 `\n\n` 或换行 `\n` 处断开）；出站 `links` 以“相关链接：”清单拼接在正文后。
- 出站媒体生成随机 16 字节 AES 密钥，执行 AES-128-ECB + PKCS7 加密后：
  1. 调用 `getuploadurl` 申请上传地址（`media_type`: `1=image`, `2=video`, `3=file`），`aeskey` 传 32 位十六进制字符串。
  2. 向 `upload_full_url`（或拼装 `upload_param` + `filekey`）执行 `POST` 上传密文，从响应头 `x-encrypted-param` 读取密文句柄。
  3. 组装 `media_ref` 时将 `aes_key` 编码为 `base64(32位十六进制ASCII)` 并标记 `encrypt_type: 1`。
- **出站语音降级**：如果下游返回 `media_type="voice"`，网关自动将其映射为 `file`（`type=4`，上传参数 `media_type=3`）作为音频附件发送，防止 iLink 拒绝原始语音推送。

## 7. 消息日志与敏感信息脱敏

每次消息处理无论走哪条出口（`delivered`、`system`、`blocked`、`timeout`、`error`、`delivery_failed`），`PipelineEngine._write_message_log` 都会向 `message_logs` 表写入一条记录（表结构见 `app/models/message_log.py` 与迁移脚本 `alembic/versions/0002_add_message_logs.py`）。

记录包含入站文本与元数据、命中的路由与处理器、下游 `api_endpoint` / `api_status_code` / `api_request` / `api_response`、微信 `delivery_response`（含每个文本分片与附件发送结果）、最终回复、实扣点数与总耗时（`elapsed_ms`）。

入库前统一经 `sanitize_for_log`（`app/core/log_sanitize.py`）递归清洗：

- 键名命中 `api_key`、`authorization`、`bot_token`、`secret`、`x-admin-token`（不区分大小写）的非空字符串替换为 `[redacted]`。
- 键名命中 `content_base64`、`thumb_base64` 的字符串替换为 `[base64 omitted: <len> chars]`。
- `data:...;base64,...` URI 仅保留 MIME 前缀并省略 Base64 正文。
- 普通超长字符串截断至 `16000` 字符，列表最多保留 `100` 项，递归深度上限 `8` 层。

## 8. 安全架构模型

- **静态凭证加密**：`bot_token` 使用 AES-256-GCM 加密后写入 `wechat_bindings.bot_token_enc`，主密钥由 `MASTER_ENCRYPTION_KEY` 经 Base64 解码（32 字节时直用）或 SHA-256 派生。
- **双端隔离会话与签名**：从主密钥派生独立域子密钥分别签发 JWT、`/web` 魔术链接与临时媒体签名：
  - 管理后台 Cookie：`gw_admin_session`（`HttpOnly`, `SameSite=Lax`），“记住登录”有效期 `7` 天，否则为 `24` 小时会话 Cookie；同时兼容 `X-Admin-Token` 常量时间比对（`hmac.compare_digest`）。
  - 客户自助端 Cookie：`gw_customer_session`（`HttpOnly`, `SameSite=Lax`），有效期 `24` 小时。
  - `/web` 魔术链接：`5` 分钟有效，内存 `_magic_nonces` 校验确保单次消费。
- **Webhook 出站 SSRF 防护**：`validate_outbound_url`（`app/core/ssrf_guard.py`）强制仅允许 `http/https`，先做 DNS 解析并对所有目标 IP 拦截 `private`、`loopback`、`link_local`、`multicast`、`reserved`、`unspecified`（含 IPv4 映射的 IPv6 地址），同时 `follow_redirects=False`。仅 `security.allowed_internal_hosts` 中显式列出的主机名可放行。
- **媒体临时访问防遍历**：`GET /api/media/{token}` 校验 HMAC 与过期时间后，显式拒绝包含 `/`、`\`、`..` 的文件名并二次校验解析路径位于 `MEDIA_TMP_DIR` 内。
- **文档解压炸弹防护**：`check_zip_bomb` 在加载 `.docx`/`.xlsx` 前汇总压缩包全部条目未压缩大小，超过 `media.max_zip_uncompressed_bytes`（默认 100 MB）直接拒绝。
- **Webhook 入站验签**：支持 `X-Gateway-Timestamp` 与 `X-Gateway-Signature`（`HMAC-SHA256(secret, timestamp + "." + raw_body)`），详见 [Webhook 协议规范](hook-protocol.md)。
- **数据库并发安全**：SQLite 默认启用 `WAL`、`synchronous=NORMAL`、`busy_timeout=5000`、`foreign_keys=ON`、`cache_size=-32000`（见 `app/core/database.py`），确保轮询、消费池与管理端查询可安全并行。
