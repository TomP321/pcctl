"""The agents' accounts: login methods, models, secrets, and subscription logins run by the launcher."""

import re
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request

from ...account_updates import account_settings, change_accounts, model_choices, sentence
from ...agent_accounts import (
    SUBSCRIPTION_SECRETS,
    TITLES,
    AccountChange,
    AccountsError,
    AgentChange,
    Login,
    change_from_document,
)
from ...audit import record
from ...context import Context, client_ip, context
from ...errors import AdminError
from ...launcher_control import call_launcher
from ...models.user import User
from ...security.sessions import require_admin

LOGIN_ID = re.compile(r"[0-9a-f]{16}")
FINAL_STATES = frozenset({"succeeded", "failed", "cancelled"})
# the identifiers of finished logins already audited; the launcher forgets them after minutes anyway
REMEMBERED_LOGINS = 1000
# the launcher asks Claude Code and then Codex, each given half a minute
REFRESH_TIMEOUT_S = 100


def account_document(state: Context) -> dict[str, Any]:
    """Describe the accounts and what the sandbox reports about them.

    Args:
        state: The runtime services.

    Returns:
        The settings with the models to choose per agent, the status lines and report of the sandbox (or null) and
        the error that kept them (or null).
    """
    document = account_settings(state.settings)
    try:
        status = call_launcher(state, "GET", "/accounts/status")
        lines, report = status.get("lines"), status.get("report")
        document.update(
            status=[str(line) for line in lines] if isinstance(lines, list) else [],
            report=report if isinstance(report, dict) else None,
            status_error=None,
        )
    except AdminError as error:
        document.update(status=None, report=None, status_error=str(error))
    reported = (document["report"] or {}).get("agents") or {}
    for agent, entry in document["agents"].items():
        entry["choices"] = model_choices(agent, entry["model"], reported.get(agent))
    return document


def forget_sandbox_login(state: Context, agent: str) -> None:
    """Ask the launcher to remove an agent's login from the sandbox home and the worker homes.

    Args:
        state: The runtime services.
        agent: claude or codex.
    """
    try:
        call_launcher(state, "POST", "/accounts/logout", {"agent": agent})
    except AdminError as error:
        if error.status != 404:
            raise
        raise AdminError(409, "The sandbox's launcher has no logout: its image is older than this admin.") from error


def refreshed_limits(state: Context) -> dict[str, Any]:
    """Ask the launcher to have Claude Code and Codex report their subscription limits now.

    Args:
        state: The runtime services.

    Returns:
        {"agents": {name: {"windows": {...}, "error": a sentence or null}}}.
    """
    try:
        return call_launcher(state, "POST", "/accounts/limits", timeout_s=REFRESH_TIMEOUT_S)
    except AdminError as error:
        if error.status != 404:
            raise
        message = "The sandbox's launcher cannot read the limits: its image is older than this admin."
        raise AdminError(409, message) from error


def login_path(login_id: str) -> str:
    """Build the launcher's route of a login, refusing identifiers the launcher never makes.

    Args:
        login_id: The login's identifier.

    Returns:
        /accounts/login/<id>.
    """
    if not LOGIN_ID.fullmatch(login_id):
        raise AdminError(404, f"There is no login {login_id[:40]}.")
    return f"/accounts/login/{login_id}"


def audit_finished(state: Context, login_id: str, view: dict[str, Any], user: User, ip: str) -> None:
    """Record once that a login ended, the first time the api sees its final state.

    Args:
        state: The runtime services.
        login_id: The login's identifier.
        view: The launcher's description of the login.
        user: Who looked.
        ip: From where.
    """
    if view.get("state") not in FINAL_STATES:
        return
    with state.finished_lock:
        if login_id in state.finished_logins:
            return
        if len(state.finished_logins) >= REMEMBERED_LOGINS:
            state.finished_logins.clear()
        state.finished_logins.add(login_id)
    with state.db.session() as session:
        record(session, user.username, "accounts.login_finished", f"{view.get('agent')} {view.get('state')}", ip)
        session.commit()


def router() -> APIRouter:
    """Build the accounts router.

    Returns:
        The router of /admin/accounts.
    """
    routes = APIRouter(prefix="/accounts")

    @routes.get("")
    def show_accounts(request: Request) -> dict[str, Any]:
        """Show the accounts, never a secret's value."""
        return account_document(context(request))

    @routes.put("")
    def edit_accounts(
        request: Request, body: Annotated[dict[str, Any], Body()], user: Annotated[User, Depends(require_admin)]
    ) -> dict[str, Any]:
        """Change the login methods, models, efforts, endpoint, secrets or the unattended mode."""
        state = context(request)
        try:
            change = change_from_document(body)
        except AccountsError as error:
            raise AdminError(422, sentence(error)) from error
        with state.db.session() as session:
            change_accounts(state.settings, session, change, user.username, client_ip(request))
        return account_document(state)

    @routes.post("/limits/refresh")
    def refresh_limits(request: Request, user: Annotated[User, Depends(require_admin)]) -> dict[str, Any]:
        """Read the subscription limits of Claude Code and Codex now; the monitor then reports them."""
        return refreshed_limits(context(request))

    @routes.post("/{agent}/login")
    def start_login(request: Request, agent: str, user: Annotated[User, Depends(require_admin)]) -> dict[str, Any]:
        """Start a subscription login in the sandbox container."""
        if agent not in SUBSCRIPTION_SECRETS and agent in TITLES:
            raise AdminError(422, f"{TITLES[agent]} has no browser login: it uses the endpoint set in its account.")
        if agent not in SUBSCRIPTION_SECRETS:
            raise AdminError(422, "The agent must be claude or codex.")
        state = context(request)
        started = call_launcher(state, "POST", "/accounts/login", {"agent": agent})
        with state.db.session() as session:
            record(session, user.username, "accounts.login_started", agent, client_ip(request))
            session.commit()
        return {"id": started.get("id")}

    @routes.post("/{agent}/logout")
    def log_out(request: Request, agent: str, user: Annotated[User, Depends(require_admin)]) -> dict[str, Any]:
        """Forget an agent's login: the one stored in the sandbox, then the method and secrets stored here."""
        if agent not in TITLES:
            raise AdminError(422, f"The agent must be one of {', '.join(TITLES)}.")
        state = context(request)
        if agent in SUBSCRIPTION_SECRETS:
            forget_sandbox_login(state, agent)
        change = AccountChange(agents={agent: AgentChange(login=Login.NONE)})
        with state.db.session() as session:
            record(session, user.username, "accounts.logged_out", agent, client_ip(request))
            change_accounts(state.settings, session, change, user.username, client_ip(request))
        return account_document(state)

    @routes.get("/logins/{login_id}")
    def show_login(request: Request, login_id: str, user: Annotated[User, Depends(require_admin)]) -> dict[str, Any]:
        """Show a login's state, output, link and code."""
        state = context(request)
        view = call_launcher(state, "GET", login_path(login_id))
        audit_finished(state, login_id, view, user, client_ip(request))
        return view

    @routes.post("/logins/{login_id}/input")
    def type_input(
        request: Request,
        login_id: str,
        text: Annotated[str, Body(embed=True, max_length=4096)],
        user: Annotated[User, Depends(require_admin)],
    ) -> dict[str, Any]:
        """Type a line into a running login: the code Claude shows after the approval."""
        if any(char < " " for char in text):
            raise AdminError(422, "The text must be a single line.")
        return call_launcher(context(request), "POST", login_path(login_id) + "/input", {"text": text.strip()})

    @routes.delete("/logins/{login_id}", status_code=204)
    def cancel_login(request: Request, login_id: str, user: Annotated[User, Depends(require_admin)]) -> None:
        """Cancel a login and close its terminal."""
        state = context(request)
        call_launcher(state, "DELETE", login_path(login_id))
        audit_finished(state, login_id, call_launcher(state, "GET", login_path(login_id)), user, client_ip(request))

    return routes
