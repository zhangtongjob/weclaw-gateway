# Stage 0: install @openai/codex CLI
FROM node:22-bookworm AS codex-cli
RUN npm install -g @openai/codex

# Stage 1: build Python dependency environment with uv
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS py-builder
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
COPY sdk/python ./sdk/python
RUN uv sync --frozen --no-install-project --no-dev \
    && uv pip install --python /app/.venv/bin/python pillow

# Stage 2: lean runtime image with codex CLI + Python office deps
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        libstdc++6 \
        libatomic1 \
        fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*

COPY --from=codex-cli /usr/local/bin/node /usr/local/bin/node
COPY --from=codex-cli /usr/local/lib/node_modules/@openai/codex /usr/local/lib/node_modules/@openai/codex
RUN ln -sf /usr/local/lib/node_modules/@openai/codex/bin/codex.js /usr/local/bin/codex \
    && groupadd -r codex \
    && useradd -r -g codex -m -d /home/codex codex

WORKDIR /app

COPY --from=py-builder /app/.venv /app/.venv
COPY sdk/python ./sdk/python
COPY demos/codex_webhook ./demos/codex_webhook
COPY demos/codex_webhook/docker-entrypoint.sh /app/docker-entrypoint.sh

RUN chmod +x /app/docker-entrypoint.sh \
    && chown -R codex:codex /app

ENV PATH="/app/.venv/bin:/usr/local/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app" \
    CODEX_HOME="/tmp/codex-home"

RUN codex --version

USER codex
EXPOSE 9001

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["uvicorn", "demos.codex_webhook.server:app", "--host", "0.0.0.0", "--port", "9001", "--workers", "1"]
