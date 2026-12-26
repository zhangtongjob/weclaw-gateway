from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import AppConfig, EnvSettings, YamlConfig
from app.core.database import create_engine_and_session
from app.core.ssrf_guard import SSRFBlockedError, validate_outbound_url
from app import main as app_main
from app.main import create_app
from app.models.base import Base


@pytest.mark.asyncio
async def test_ssrf_guard_blocks_internal_and_allows_whitelist():
    for bad in (
        "http://127.0.0.1:8000/hook",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/api",
        "http://192.168.1.10/api",
        "file:///etc/passwd",
    ):
        with pytest.raises(SSRFBlockedError):
            await validate_outbound_url(bad, allowed_internal_hosts=set())

    # Whitelisted internal hostname is explicitly permitted
    await validate_outbound_url(
        "http://my-internal-translator:9001/api/translate",
        allowed_internal_hosts={"my-internal-translator"},
    )


def test_fastapi_routes_static_pages_admin_and_signed_media(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    media_dir = tmp_path / "media_tmp"
    media_dir.mkdir(parents=True, exist_ok=True)
    db_file = tmp_path / "api.db"

    if not (app_main.ADMIN_DIST_DIR / "index.html").is_file():
        fake_dist = tmp_path / "fake_dist"
        fake_dist.mkdir(parents=True, exist_ok=True)
        (fake_dist / "index.html").write_text('<!doctype html><html><body><div id="app"></div></body></html>', encoding="utf-8")
        monkeypatch.setattr(app_main, "ADMIN_DIST_DIR", fake_dist)

    env = EnvSettings(
        MASTER_ENCRYPTION_KEY="test-master-key-32-bytes-minimum!",
        ADMIN_SECRET_TOKEN="super-secret-admin",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_file}",
        MEDIA_TMP_DIR=str(media_dir),
    )
    app = create_app(AppConfig(env=env, yaml_cfg=YamlConfig()), start_background_workers=False)

    # Create tables synchronously via asyncio inside fixture-free sync test
    import asyncio

    async def init_db():
        eng, _ = create_engine_and_session(env.DATABASE_URL)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await eng.dispose()

    asyncio.run(init_db())

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/").status_code == 200
        assert client.get("/account.html").status_code == 200
        redir = client.get("/admin.html", follow_redirects=False)
        assert redir.status_code == 302
        assert redir.headers["location"] == "/admin/"
        spa_root = client.get("/admin/")
        assert spa_root.status_code == 200
        assert '<div id="app"></div>' in spa_root.text
        spa_login = client.get("/admin/login")
        assert spa_login.status_code == 200
        assert '<div id="app"></div>' in spa_login.text
        spa_msgs = client.get("/admin/messages")
        assert spa_msgs.status_code == 200
        assert '<div id="app"></div>' in spa_msgs.text

        # Admin endpoint enforces token or persistent session cookie
        assert client.get("/api/admin/tenants").status_code == 401
        assert client.get("/api/admin/tenants", headers={"X-Admin-Token": "wrong"}).status_code == 401
        assert client.get("/api/admin/tenants", headers={"X-Admin-Token": "super-secret-admin"}).status_code == 200

        # Persistent cookie-based admin login / overview / ledger / logout
        assert client.post("/api/admin/auth/login", json={"token": "wrong", "remember": True}).status_code == 401
        login_resp = client.post(
            "/api/admin/auth/login",
            json={"token": "super-secret-admin", "remember": True},
        )
        assert login_resp.status_code == 200
        assert "gw_admin_session" in login_resp.cookies
        assert client.get("/api/admin/auth/me").status_code == 200
        ov_resp = client.get("/api/admin/overview")
        assert ov_resp.status_code == 200
        assert "registered_commands" in ov_resp.json()
        assert client.get("/api/admin/ledger").status_code == 200

        # Tenant PATCH endpoint
        async def seed_user():
            u, _, _ = await app.state.billing_service.upsert_binding_and_user(
                ilink_user_id="adm_u@im.wechat",
                ilink_bot_id="b1",
                bot_token="tok",
                base_url="https://ilinkai.weixin.qq.com",
            )
            return u.id

        uid = asyncio.run(seed_user())
        patch_resp = client.patch(
            f"/api/admin/tenants/{uid}",
            json={"status": "banned", "rate_limit_rpm": 5},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["rate_limit_rpm"] == 5
        assert client.get(f"/api/admin/tenants/{uid}/ledger").status_code == 200

        # Message logs list & detail endpoints
        async def seed_message_log():
            from app.models.message_log import MessageLog

            async with app.state.session_factory() as session:
                log = MessageLog(
                    message_id="api_msg_1",
                    user_id=uid,
                    ilink_user_id="adm_u@im.wechat",
                    command="/codex",
                    handler_name="webhook:/codex",
                    status="delivered",
                    inbound_text="/codex 测试消息",
                    api_endpoint="http://host.docker.internal:9001/webhook/codex",
                    api_status_code=200,
                    api_request={"raw_text": "/codex 测试消息"},
                    api_response={"reply_text": "收到测试", "billable": True},
                    delivery_response=[{"kind": "text", "chunk": 1, "ok": True, "response": {"ret": 0}}],
                    reply_text="收到测试",
                    charged_credits=1,
                    elapsed_ms=123,
                )
                session.add(log)
                await session.commit()
                await session.refresh(log)
                return log.id

        log_id = asyncio.run(seed_message_log())
        msgs_resp = client.get("/api/admin/messages?q=测试消息&status=delivered")
        assert msgs_resp.status_code == 200
        msgs_data = msgs_resp.json()
        assert msgs_data["total"] == 1
        assert msgs_data["items"][0]["id"] == log_id
        assert msgs_data["items"][0]["has_api_payload"] is True
        detail_resp = client.get(f"/api/admin/messages/{log_id}")
        assert detail_resp.status_code == 200
        detail_data = detail_resp.json()
        assert detail_data["api_response"]["reply_text"] == "收到测试"
        assert client.get("/api/admin/messages/999999").status_code == 404
        assert client.get("/api/admin/overview").json()["message_count"] == 1

        # Logout clears persistent session cookie
        assert client.post("/api/admin/auth/logout").status_code == 200
        assert client.get("/api/admin/auth/me").status_code == 401

        # Admin route creation blocks SSRF URL (using X-Admin-Token header)
        bad_route = client.post(
            "/api/admin/routes",
            headers={"X-Admin-Token": "super-secret-admin"},
            json={
                "command": "/evil",
                "route_type": "webhook",
                "config_json": {"endpoint": "http://169.254.169.254/latest/meta-data/"},
            },
        )
        assert bad_route.status_code == 400

        # Signed temporary media endpoint enforces HMAC token & prevents traversal
        sample_file = media_dir / "demo.txt"
        sample_file.write_text("signed content", encoding="utf-8")
        token = app.state.security.sign_media_token("demo.txt", ttl_seconds=60)
        ok_resp = client.get(f"/api/media/{token}")
        assert ok_resp.status_code == 200
        assert ok_resp.text == "signed content"
        assert client.get("/api/media/bad-token").status_code == 403

        # Onboarding QR SVG generation (mocking upstream iLink call)
        async def fake_qr(bot_type: int = 3):
            return {"qrcode": "qr_123", "qrcode_img_content": "https://liteapp.weixin.qq.com/qr_123"}

        app.state.ilink_client.get_bot_qrcode = fake_qr
        qr_resp = client.post("/api/onboarding/qrcode")
        assert qr_resp.status_code == 200
        qr_json = qr_resp.json()
        assert qr_json["qrcode"] == "qr_123"
        assert "<svg" in qr_json["qr_svg"]
        assert "viewBox=" in qr_json["qr_svg"]
        assert qr_json["qr_data_uri"].startswith("data:image/png;base64,")
        import base64
        png_bytes = base64.b64decode(qr_json["qr_data_uri"].split(",", 1)[1])
        assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_admin_spa_returns_503_when_dist_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    empty_dist = tmp_path / "missing_dist"
    monkeypatch.setattr(app_main, "ADMIN_DIST_DIR", empty_dist)
    env = EnvSettings(
        MASTER_ENCRYPTION_KEY="test-master-key-32-bytes-minimum!",
        ADMIN_SECRET_TOKEN="super-secret-admin",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'empty.db'}",
        MEDIA_TMP_DIR=str(tmp_path / "media_tmp"),
    )
    app = create_app(AppConfig(env=env, yaml_cfg=YamlConfig()), start_background_workers=False)
    with TestClient(app) as client:
        resp = client.get("/admin/")
        assert resp.status_code == 503
        assert "Admin UI not built" in resp.text
