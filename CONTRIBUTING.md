# 参与贡献

感谢对 WeClaw Gateway 的关注与贡献！

## 开发环境

1. 后端依赖：Python 3.12+ 与 `uv`

```bash
uv sync --python 3.12
uv run alembic upgrade head
```

2. 管理后台前端：Node.js 22+

```bash
cd web/admin
npm ci
npm run dev
```

3. 运行测试（同时覆盖网关与 `weclaw-hook` SDK）

```bash
uv run pytest -v
```

## 提交规范

- 保持 PR 聚焦单一改动，新增逻辑请补充对应单元测试。
- 不要提交 `.env`、`data/`、数据库文件或任何真实凭证/本机绝对路径。
- 提交代码即表示您同意以 [Apache License 2.0](LICENSE) 协议授权您的贡献。
