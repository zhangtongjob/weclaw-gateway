from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.api.admin import router as admin_router
from app.api.media_temp import router as media_router
from app.api.onboarding import router as onboarding_router
from app.billing.service import BillingService
from app.channels.wechat_ilink.client import WeChatILinkClient
from app.channels.wechat_ilink.consumer import MessageConsumerPool
from app.channels.wechat_ilink.cursor_buffer import CursorBuffer
from app.channels.wechat_ilink.manager import TenantPollerManager
from app.channels.wechat_ilink.media_processor import WeChatMediaProcessor
from app.channels.wechat_ilink.poller import QueuedInboundEnvelope
from app.core.config import AppConfig
from app.core.database import create_engine_and_session
from app.core.http_pool import HttpClientPool
from app.core.limiter import InMemoryRateLimiter
from app.core.security import SecurityManager
from app.extensions.factory import build_handler_from_db_dict, build_handler_from_route_config
from app.extensions.loader import load_static_plugins
from app.extensions.registry import set_route_handlers
from app.memory.store import InMemoryConversationStore
from app.models.route import DynamicRoute
from app.pipeline.engine import PipelineEngine

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"
ADMIN_DIST_DIR = Path(__file__).resolve().parent.parent / "web" / "admin" / "dist"


def create_app(config: AppConfig | None = None, *, start_background_workers: bool = True) -> FastAPI:
    cfg = config or AppConfig()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine, session_factory = create_engine_and_session(cfg.env.DATABASE_URL)
        http_pool = HttpClientPool()
        security = SecurityManager(cfg.env.MASTER_ENCRYPTION_KEY, cfg.env.ADMIN_SECRET_TOKEN)
        limiter = InMemoryRateLimiter()
        memory = InMemoryConversationStore(
            max_turns=cfg.yaml.memory.max_turns,
            ttl_seconds=cfg.yaml.memory.ttl_seconds,
        )
        ilink_client = WeChatILinkClient(http_pool.ilink, default_base_url=cfg.env.ILINK_BASE_URL)
        billing_service = BillingService(session_factory, security, cfg.yaml.billing)
        cursor_buffer = CursorBuffer(session_factory)
        inbound_queue: asyncio.Queue[QueuedInboundEnvelope] = asyncio.Queue(maxsize=2000)

        allowed_hosts = cfg.allowed_internal_hosts()
        media_processor = WeChatMediaProcessor(
            http_client=http_pool.ilink,
            outbound_client=http_pool.outbound,
            ilink_client=ilink_client,
            security=security,
            media_cfg=cfg.yaml.media,
            media_tmp_dir=cfg.env.MEDIA_TMP_DIR,
            public_base_url=cfg.env.PUBLIC_BASE_URL,
            cdn_base_url=cfg.env.ILINK_CDN_BASE_URL,
            media_ttl_seconds=cfg.env.MEDIA_SIGNING_TTL_SECONDS,
            fetch_link_preview=cfg.yaml.security.fetch_link_preview,
            allowed_internal_hosts=allowed_hosts,
        )

        poller_manager = TenantPollerManager(
            session_factory=session_factory,
            ilink_client=ilink_client,
            security=security,
            cursor_buffer=cursor_buffer,
            inbound_queue=inbound_queue,
            billing_service=billing_service,
            media_tmp_dir=cfg.env.MEDIA_TMP_DIR,
            hibernate_inactive_days=cfg.yaml.billing.hibernate_inactive_days,
            media_ttl_seconds=cfg.env.MEDIA_SIGNING_TTL_SECONDS,
        )

        pipeline = PipelineEngine(
            billing=billing_service,
            security=security,
            limiter=limiter,
            memory=memory,
            ilink_client=ilink_client,
            media_processor=media_processor,
            outbound_client=http_pool.outbound,
            billing_cfg=cfg.yaml.billing,
            public_base_url=cfg.env.PUBLIC_BASE_URL,
            session_factory=session_factory,
            on_wake_tenant=poller_manager.wake_tenant_by_user_id,
        )

        consumer_pool = MessageConsumerPool(
            queue=inbound_queue,
            handler=pipeline.process,
            session_factory=session_factory,
            worker_count=8,
        )

        async def reload_routes() -> None:
            handlers = {}
            for rc in cfg.yaml.routes:
                h = build_handler_from_route_config(rc, allowed_hosts)
                if h is not None:
                    handlers[rc.command] = h
            try:
                async with session_factory() as session:
                    db_routes = (
                        await session.execute(
                            select(DynamicRoute).where(DynamicRoute.enabled.is_(True))
                        )
                    ).scalars().all()
                for dr in db_routes:
                    h = build_handler_from_db_dict(dr.command, dr.route_type, dr.config_json, allowed_hosts)
                    if h is not None:
                        handlers[dr.command] = h
            except Exception as exc:
                logger.debug("Skipping DB dynamic routes load (tables may not exist yet): %s", exc)
            set_route_handlers(handlers)

        app.state.config = cfg
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.http_pool = http_pool
        app.state.security = security
        app.state.ilink_client = ilink_client
        app.state.billing_service = billing_service
        app.state.cursor_buffer = cursor_buffer
        app.state.poller_manager = poller_manager
        app.state.pipeline = pipeline
        app.state.reload_routes = reload_routes

        load_static_plugins("plugins")
        await reload_routes()

        if start_background_workers:
            consumer_pool.start()
            try:
                await billing_service.reap_expired_holds()
                await poller_manager.start_all()
            except Exception as exc:
                logger.warning("Background poller startup skipped/deferred: %s", exc)

        yield

        await poller_manager.stop_all()
        await consumer_pool.stop()
        await http_pool.aclose()
        await engine.dispose()

    app = FastAPI(title="WeClaw Gateway", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "active_pollers": app.state.poller_manager.active_count(),
            "cursor_buffer": app.state.cursor_buffer.snapshot(),
        }

    app.include_router(onboarding_router)
    app.include_router(media_router)
    app.include_router(admin_router)

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        async def index_page() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

        @app.get("/account.html")
        async def account_page() -> FileResponse:
            return FileResponse(STATIC_DIR / "account.html")

    # Vue 3 + TypeScript Admin SPA hosting (history mode under /admin/)
    @app.get("/admin.html")
    async def admin_legacy_redirect() -> RedirectResponse:
        return RedirectResponse(url="/admin/", status_code=302)

    @app.get("/admin")
    async def admin_bare_redirect() -> RedirectResponse:
        return RedirectResponse(url="/admin/", status_code=302)

    if (ADMIN_DIST_DIR / "assets").is_dir():
        app.mount(
            "/admin/assets",
            StaticFiles(directory=str(ADMIN_DIST_DIR / "assets")),
            name="admin-assets",
        )

    @app.get("/admin/")
    @app.get("/admin/{full_path:path}")
    async def admin_spa(full_path: str = "") -> Response:
        dist_root = ADMIN_DIST_DIR.resolve()
        if full_path:
            candidate = (dist_root / full_path).resolve()
            if dist_root in candidate.parents and candidate.is_file():
                return FileResponse(candidate)
        index_file = dist_root / "index.html"
        if not index_file.is_file():
            return HTMLResponse(
                "<h3>Admin UI not built</h3><p>Run <code>cd web/admin && npm ci && npm run build</code>.</p>",
                status_code=503,
            )
        return FileResponse(index_file)

    return app


app = create_app()
