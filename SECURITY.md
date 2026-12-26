# Security Policy

## 支持的版本

| 版本 | 安全更新支持 |
| :--- | :--- |
| `0.1.x` | 支持 |

## 报告安全漏洞

请**不要**在公开 Issue 中直接贴出可利用的漏洞细节、真实密钥或租户凭证。

请通过以下私密渠道提交报告：

- 优先使用 [GitHub Security Advisories](https://github.com/zhangtongjob/weclaw-gateway/security/advisories/new) 创建私密漏洞报告。
- 在提交时附上受影响版本、最小复现步骤及可能的影响范围。

维护者会尽快确认并跟进修复。

## 部署安全建议

- **主密钥保护**：上线前务必替换 `.env` 中的 `MASTER_ENCRYPTION_KEY` 与 `ADMIN_SECRET_TOKEN` 为随机强密钥，切勿提交 `.env` 与 `data/` 到代码仓库。丢失 `MASTER_ENCRYPTION_KEY` 将导致已加密的 `bot_token` 无法解密。
- **SSRF 默认拦截**：Webhook 出站请求默认禁止访问回环、私网与链路本地网段，仅应在 `security.allowed_internal_hosts` 中添加明确可信的主机名。
- **单进程与 HTTPS**：生产环境请保持 `--workers 1`，并通过 Nginx 或 Caddy 启用 HTTPS 反向代理。
- **商用合规提示**：本项目本身为开源技术网关框架。若对外面向公众提供收费的生成式 AI 服务，部署方须自行遵守当地法规（在中国大陆须按《生成式人工智能服务管理暂行办法》履行相应备案或登记义务，并接入合规模型）。
