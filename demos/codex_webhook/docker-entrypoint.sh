#!/bin/sh
set -e

CODEX_HOME="${CODEX_HOME:-/tmp/codex-home}"
mkdir -p "$CODEX_HOME"

if [ -f "/codex-config/config.toml" ]; then
    cp /codex-config/config.toml "$CODEX_HOME/config.toml"
    chmod 600 "$CODEX_HOME/config.toml"
fi

if [ -f "/codex-config/auth.json" ]; then
    cp /codex-config/auth.json "$CODEX_HOME/auth.json"
    chmod 600 "$CODEX_HOME/auth.json"
fi

exec "$@"
