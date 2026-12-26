# Stage 0: build Vue 3 + TypeScript admin SPA
FROM node:22-bookworm AS web-builder
WORKDIR /web/admin
COPY web/admin/package.json web/admin/package-lock.json ./
RUN npm ci
COPY web/admin ./
RUN npm run build

# Stage 1: build Python dependency environment with uv
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
COPY sdk/python ./sdk/python
RUN uv sync --frozen --no-install-project --no-dev

# Stage 2: lean runtime image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends antiword \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -r gateway \
    && useradd -r -g gateway -d /app gateway

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY --from=web-builder /web/admin/dist ./web/admin/dist
COPY sdk/python ./sdk/python
COPY app ./app
COPY plugins ./plugins
COPY alembic ./alembic
COPY alembic.ini config.example.yaml docker-entrypoint.sh ./

RUN chmod +x /app/docker-entrypoint.sh \
    && mkdir -p /app/data /app/data/media_tmp \
    && chown -R gateway:gateway /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app" \
    CONFIG_PATH="/app/data/config.yaml" \
    MEDIA_TMP_DIR="/app/data/media_tmp" \
    DATABASE_URL="sqlite+aiosqlite:////app/data/gateway.db"

USER gateway
EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
