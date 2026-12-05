"""Construct the FastAPI service and administration views."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

import httpx
from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from sqladmin import Admin
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .configuration import Settings, settings
from .context import Context
from .database import database
from .security.passwords import hash_password


def protect_cache(app: ASGIApp) -> ASGIApp:
    """Prevent browser caches from persisting authenticated responses."""

    async def middleware(scope: Scope, receive: Receive, send: Send) -> None:
        """Set response headers without buffering the body."""

        async def send_response(message: Message) -> None:
            """Mark authenticated response headers as non-cacheable."""
            if (
                message["type"] == "http.response.start"
                and scope["type"] == "http"
                and not scope.get("path", "").startswith("/api/admin/statics/")
            ):
                headers = MutableHeaders(scope=message)
                if "no-store" not in headers.get("cache-control", ""):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await app(scope, receive, send_response)

    return middleware


async def reconcile(state: Context) -> None:
    """Repair consumer files after failed publication or interrupted management."""
    from .keys_sync import sync_keys

    def publish() -> None:
        """Read a fresh snapshot and publish it."""
        with state.db.session() as session:
            sync_keys(state.settings, session)

    while True:
        await asyncio.sleep(2)
        try:
            await asyncio.to_thread(publish)
        except Exception as error:
            logging.getLogger("sandboxapi").warning("Key publication failed: %s", type(error).__name__)


def create_app(config: Settings, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """Build a service with injectable database and monitor settings."""
    from .models import load_models

    load_models()
    from .admin_auth import AdminAuth
    from .keys_sync import initialize
    from .monitor_proxy import router as monitor_router
    from .routers import auth, health, v1
    from .security.sessions import current_user
    from .views import ApiKeyAdmin, AuditAdmin, UserAdmin

    db = database(config)
    state = Context(config, db, hash_password("invalid-password"))

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """Initialize the database projections and monitor client."""
        with db.session() as session:
            initialize(config, session)
        async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(300)) as client:
            application.state.monitor = client
            task = asyncio.create_task(reconcile(state))
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        db.engine.dispose()

    application = FastAPI(title="Sandbox API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    application.state.context = state
    application.add_middleware(protect_cache)
    for routes in (auth.router(), health.router(), monitor_router()):
        application.include_router(routes, prefix="/api")
    application.include_router(v1.router(), prefix="/api")

    @application.get("/api/openapi.json", include_in_schema=False)
    def schema(request: Request) -> JSONResponse:
        """Serve the API schema to authenticated users."""
        current_user(request)
        return JSONResponse(application.openapi())

    @application.get("/api/docs", include_in_schema=False)
    def docs(request: Request) -> HTMLResponse:
        """Serve API documentation to authenticated users."""
        current_user(request)
        return get_swagger_ui_html(openapi_url="/api/openapi.json", title="Sandbox API")

    admin = Admin(
        application,
        db.engine,
        base_url="/api/admin",
        authentication_backend=AdminAuth(config.secret, https_only=True, same_site="strict"),
    )
    admin.admin.state.context = state
    for view in (UserAdmin, ApiKeyAdmin, AuditAdmin):
        admin.add_view(view)
    return application


def app() -> FastAPI:
    """Read settings and create the service."""
    return create_app(settings())
