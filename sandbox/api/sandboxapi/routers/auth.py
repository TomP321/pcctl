"""Browser login and session endpoints."""

import asyncio

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..context import client_ip, context
from ..security.sessions import COOKIE, authenticate, csrf, current_user, logout


class Credentials(BaseModel):
    """Browser credentials."""

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


def set_cookie(response: Response, token: str, seconds: int) -> None:
    """Set the secure administrative session cookie."""
    response.set_cookie(COOKIE, token, max_age=seconds, httponly=True, secure=True, samesite="strict", path="/")


def router() -> APIRouter:
    """Build the authentication router."""
    routes = APIRouter(prefix="/auth")

    @routes.post("/login")
    async def login(request: Request, response: Response, credentials: Credentials) -> dict[str, str]:
        """Authenticate a browser."""
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "Invalid origin")
        state = context(request)
        token = await run_in_threadpool(
            authenticate, state, credentials.username, credentials.password, client_ip(request)
        )
        if token is None:
            await asyncio.sleep(0.25)
            raise HTTPException(401, "Invalid credentials")
        set_cookie(response, token, state.settings.session_seconds)
        return {"username": credentials.username}

    @routes.post("/logout")
    def sign_out(request: Request, response: Response) -> dict[str, bool]:
        """Revoke the current session."""
        csrf(request)
        logout(request)
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
        return {"ok": True}

    @routes.get("/me")
    def me(request: Request) -> dict[str, str]:
        """Return the logged-in identity."""
        return {"username": current_user(request).username}

    return routes
