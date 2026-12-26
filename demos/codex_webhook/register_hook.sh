#!/bin/sh
set -e

GATEWAY_URL="${GATEWAY_URL:-http://127.0.0.1:8000}"
HOOK_URL="${HOOK_URL:-http://host.docker.internal:9001/webhook/codex}"
ENV_FILE="${ENV_FILE:-$(dirname "$0")/../../.env}"

if [ -f "$ENV_FILE" ]; then
    ADMIN_TOKEN="${ADMIN_TOKEN:-$(grep '^ADMIN_SECRET_TOKEN=' "$ENV_FILE" | cut -d= -f2-)}"
    WEBHOOK_SECRET="${WEBHOOK_SECRET:-$(grep '^WEBHOOK_SECRET=' "$ENV_FILE" | cut -d= -f2-)}"
fi

if [ -z "$ADMIN_TOKEN" ]; then
    echo "Error: ADMIN_TOKEN is empty" >&2
    exit 1
fi

for CMD_NAME in "/codex" "*"; do
    DESC="调用本地 Codex CLI 生成回复"
    if [ "$CMD_NAME" = "*" ]; then
        DESC="默认路由：调用本地 Codex CLI 回复"
    fi
    PAYLOAD=$(python3 - "$CMD_NAME" "$HOOK_URL" "$WEBHOOK_SECRET" "$DESC" <<'PY'
import json, sys
cmd, endpoint, secret, desc = sys.argv[1:5]
print(json.dumps({
    "command": cmd,
    "route_type": "webhook",
    "enabled": True,
    "config_json": {
        "endpoint": endpoint,
        "secret": secret,
        "timeout_seconds": 630,
        "max_freeze_credits": 1,
        "fixed_cost": 1,
        "description": desc,
    },
}, ensure_ascii=False))
PY
)
    echo "Registering route $CMD_NAME -> $HOOK_URL"
    curl -sf -X POST "${GATEWAY_URL}/api/admin/routes" \
        -H "Content-Type: application/json" \
        -H "X-Admin-Token: ${ADMIN_TOKEN}" \
        -d "$PAYLOAD"
    echo ""
done
