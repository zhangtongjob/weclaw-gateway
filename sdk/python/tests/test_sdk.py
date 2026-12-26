from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from weclaw_hook import (
    GatewayAdminClient,
    HookRequest,
    HookResponse,
    OutgoingLink,
    WeClawHookApp,
    collect_output_files,
    file_from_bytes,
    image_from_bytes,
    sign_payload,
    verify_signature,
)


def test_hmac_sign_verify_and_skew():
    body = b'{"raw_text":"hello"}'
    ts = str(int(time.time()))
    sig = sign_payload("my-secret", ts, body)
    assert verify_signature("my-secret", ts, sig, body) is True
    assert verify_signature("my-secret", ts, "bad-sig", body) is False
    old_ts = str(int(time.time()) - 999)
    old_sig = sign_payload("my-secret", old_ts, body)
    assert verify_signature("my-secret", old_ts, old_sig, body, max_skew_seconds=300) is False
    assert verify_signature("", None, None, body) is True


def test_hook_request_helpers_and_media_collect(tmp_path: Path):
    req = HookRequest(
        message_id="m1",
        user_id=1,
        command="/ask",
        args="你好",
        raw_text="/ask 你好",
        media_items=[
            {"media_type": "image", "filename": "a.png"},
            {"media_type": "file", "filename": "b.xlsx", "extracted_text": "row1"},
        ],
    )
    assert req.query == "你好"
    assert len(req.images()) == 1
    assert len(req.files()) == 1
    assert len(req.voices()) == 0

    out_dir = tmp_path / "outputs"
    in_dir = tmp_path / "inputs"
    out_dir.mkdir()
    in_dir.mkdir()
    (in_dir / "skip.png").write_bytes(b"\x89PNGin")
    (out_dir / "pic.png").write_bytes(b"\x89PNGout")
    (out_dir / "sheet.xlsx").write_bytes(b"PK\x03\x04xls")
    (out_dir / "script.py").write_text("print(1)", encoding="utf-8")
    (out_dir / ".dot.png").write_bytes(b"\x89PNGdot")

    items = collect_output_files(tmp_path, output_dir=out_dir, excluded_dirs=[in_dir])
    assert [i.filename for i in items] == ["pic.png", "sheet.xlsx"]
    assert items[0].media_type == "image"
    assert base64.b64decode(items[0].content_base64) == b"\x89PNGout"


def test_weclaw_hook_app_endpoints_and_signature():
    hook = WeClawHookApp(secret="hook-secret", default_cost=2, health_extra={"demo": True})

    @hook.handle("/webhook/text")
    async def handle_text(req: HookRequest) -> str:
        return f"ECHO:{req.query}"

    @hook.handle("/webhook/rich")
    async def handle_rich(req: HookRequest) -> HookResponse:
        return HookResponse(
            reply_text=f"RICH:{req.query}",
            cost_credits=3,
            links=[OutgoingLink(url="https://example.com", title="Example")],
            media_list=[
                image_from_bytes(b"\x89PNGimg", "a.png"),
                file_from_bytes(b"hello", "note.csv"),
            ],
        )

    client = TestClient(hook.fastapi)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "demo": True}

    payload = {
        "message_id": "m_1",
        "user_id": 7,
        "command": "/text",
        "args": "hi",
        "raw_text": "/text hi",
    }
    body = json.dumps(payload).encode("utf-8")
    assert client.post("/webhook/text", content=body, headers={"Content-Type": "application/json"}).status_code == 401

    ts = str(int(time.time()))
    sig = sign_payload("hook-secret", ts, body)
    resp = client.post(
        "/webhook/text",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Gateway-Timestamp": ts,
            "X-Gateway-Signature": sig,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["reply_text"] == "ECHO:hi"
    assert data["billable"] is True
    assert data["cost_credits"] == 2

    resp2 = client.post(
        "/webhook/rich",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Gateway-Timestamp": ts,
            "X-Gateway-Signature": sig,
        },
    )
    assert resp2.status_code == 200
    d2 = resp2.json()
    assert d2["cost_credits"] == 3
    assert len(d2["media_list"]) == 2
    assert d2["links"][0]["url"] == "https://example.com"


def test_gateway_admin_client_register_list_delete():
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        assert request.headers["X-Admin-Token"] == "adm-123"
        if request.method == "POST":
            return httpx.Response(200, json={"ok": True, "command": "/echo"})
        if request.method == "GET":
            return httpx.Response(200, json=[{"command": "/echo", "route_type": "webhook"}])
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    with GatewayAdminClient("http://gw.local:8000", "adm-123", transport=transport) as adm:
        r1 = adm.register_webhook("/echo", "http://hook.local:9002/webhook/echo", secret="s")
        assert r1["ok"] is True
        r2 = adm.list_routes()
        assert len(r2) == 1
        r3 = adm.delete_route("/echo")
        assert r3["ok"] is True

    assert seen == [
        ("POST", "/api/admin/routes"),
        ("GET", "/api/admin/routes"),
        ("DELETE", "/api/admin/routes/echo"),
    ]
