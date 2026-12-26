from __future__ import annotations

import os
import sys
from pathlib import Path

from weclaw_hook import GatewayAdminClient


def _read_env_value(key: str, env_path: Path) -> str:
    val = os.getenv(key, "").strip()
    if val:
        return val
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip()
    return ""


def main() -> int:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    gateway_url = os.getenv("WECLAW_GATEWAY_URL", "http://127.0.0.1:8000")
    hook_base = os.getenv("ECHO_HOOK_BASE_URL", "http://host.docker.internal:9002").rstrip("/")
    admin_token = _read_env_value("ADMIN_SECRET_TOKEN", env_path)
    secret = _read_env_value("WEBHOOK_SECRET", env_path)

    if not admin_token:
        print("Error: ADMIN_SECRET_TOKEN is required", file=sys.stderr)
        return 1

    with GatewayAdminClient(gateway_url, admin_token) as client:
        r1 = client.register_webhook(
            "/echo",
            f"{hook_base}/webhook/echo",
            secret=secret,
            timeout_seconds=30,
            max_freeze_credits=1,
            fixed_cost=1,
            description="Echo 零密钥示例（文本/多模态摘要）",
        )
        r2 = client.register_webhook(
            "/report",
            f"{hook_base}/webhook/report",
            secret=secret,
            timeout_seconds=30,
            max_freeze_credits=1,
            fixed_cost=1,
            description="Office 零密钥示例（生成并返回 Excel 报表）",
        )
        print("Registered:", r1, r2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
