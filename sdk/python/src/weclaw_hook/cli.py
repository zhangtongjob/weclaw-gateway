from __future__ import annotations

import argparse
import json
import os
import sys

from weclaw_hook.registrar import GatewayAdminClient


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="weclaw-hook", description="Manage routes on WeClaw Gateway")
    sub = parser.add_subparsers(dest="action", required=True)

    p_reg = sub.add_parser("register", help="Register or update a webhook route")
    p_reg.add_argument("--gateway", default=os.getenv("WECLAW_GATEWAY_URL", "http://127.0.0.1:8000"))
    p_reg.add_argument("--admin-token", default=os.getenv("ADMIN_SECRET_TOKEN", ""))
    p_reg.add_argument("--command", required=True, help="Command prefix such as /echo or *")
    p_reg.add_argument("--endpoint", required=True, help="Target webhook POST URL")
    p_reg.add_argument("--secret", default=os.getenv("WEBHOOK_SECRET", ""))
    p_reg.add_argument("--timeout", type=float, default=60.0)
    p_reg.add_argument("--freeze", type=int, default=1)
    p_reg.add_argument("--cost", type=int, default=1)
    p_reg.add_argument("--desc", default="")

    p_list = sub.add_parser("list", help="List dynamic routes on the gateway")
    p_list.add_argument("--gateway", default=os.getenv("WECLAW_GATEWAY_URL", "http://127.0.0.1:8000"))
    p_list.add_argument("--admin-token", default=os.getenv("ADMIN_SECRET_TOKEN", ""))

    p_del = sub.add_parser("delete", help="Delete a dynamic route")
    p_del.add_argument("--gateway", default=os.getenv("WECLAW_GATEWAY_URL", "http://127.0.0.1:8000"))
    p_del.add_argument("--admin-token", default=os.getenv("ADMIN_SECRET_TOKEN", ""))
    p_del.add_argument("--command", required=True)

    args = parser.parse_args(argv)
    if not args.admin_token:
        print("Error: --admin-token or ADMIN_SECRET_TOKEN is required", file=sys.stderr)
        return 1

    with GatewayAdminClient(args.gateway, args.admin_token) as client:
        if args.action == "register":
            res = client.register_webhook(
                args.command,
                args.endpoint,
                secret=args.secret,
                timeout_seconds=args.timeout,
                max_freeze_credits=args.freeze,
                fixed_cost=args.cost,
                description=args.desc,
            )
        elif args.action == "list":
            res = client.list_routes()
        else:
            res = client.delete_route(args.command)

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
