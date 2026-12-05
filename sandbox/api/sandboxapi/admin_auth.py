"""SQLAdmin authentication using the shared browser session."""

import asyncio

from fastapi import HTTPException
from sqladmin.authentication import AuthenticationBackend
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from .context import client_ip, context
from .routers.auth import set_cookie
from .security.sessions import COOKIE, authenticate, current_user, logout


class AdminAuth(AuthenticationBackend):
    """Bridge SQLAdmin to the shared session."""

    async def login(self, request: Request) -> Response | bool:
        """Authenticate the SQLAdmin form."""
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return Response("Invalid origin", status_code=403)
        form = await request.form()
        state = context(request)
        token = await run_in_threadpool(
            authenticate, state, str(form.get("username", "")), str(form.get("password", "")), client_ip(request)
        )
        if not token:
            await asyncio.sleep(0.25)
            return False
        response = RedirectResponse(request.url_for("admin:index"), status_code=303)
        set_cookie(response, token, state.settings.session_seconds)
        return response

    async def logout(self, request: Request) -> Response:
        """Revoke the session and redirect to login."""
        logout(request)
        response = RedirectResponse(request.url_for("admin:login"), status_code=303)
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
        return response

    async def authenticate(self, request: Request) -> Response | bool:
        """Validate the cookie before entering a view."""
        try:
            current_user(request)
        except HTTPException:
            return False
        if request.method not in {"GET", "HEAD"} and request.headers.get("origin") != str(request.base_url).rstrip("/"):
            return Response("Invalid origin", status_code=403)
        return True

    async def get_user_id(self, request: Request) -> str:
        """Return the actor's username."""
        return current_user(request).username
