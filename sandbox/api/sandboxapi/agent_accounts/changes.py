"""Validate a change to the accounts, apply the selection rules of the login methods and write it."""

from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path
from typing import Any

from .model import (
    AGENT_LOGINS,
    AGENTS,
    API_KEYS,
    BASE_URL,
    BASE_URL_LENGTH,
    CONTEXT_RANGE,
    EFFORTS,
    ENDPOINT_KEY_LENGTH,
    ENDPOINT_KEYS,
    MODEL,
    PATTERNS,
    SECRET_TITLES,
    SECRETS,
    SETTINGS,
    SUBSCRIPTION_SECRETS,
    TITLES,
    AccountChange,
    AccountsError,
    AgentChange,
    Login,
)
from .store import agent_settings, read_document, read_secret, read_settings, write_document, write_secret


def check_secret(name: str, value: str) -> None:
    """Refuse a secret whose format is wrong.

    Args:
        name: The secret's name.
        value: The new value, not empty.
    """
    if name in PATTERNS:
        if not re.fullmatch(PATTERNS[name], value):
            raise AccountsError(f"the {SECRET_TITLES[name]} does not have the expected format")
        return
    if name in ENDPOINT_KEYS.values():
        if len(value) > ENDPOINT_KEY_LENGTH or re.search(r"\s", value):
            limit = f"at most {ENDPOINT_KEY_LENGTH} characters"
            raise AccountsError(f"the {SECRET_TITLES[name]} must be {limit} without whitespace")
        return
    text = value
    if not value.lstrip().startswith("{"):
        try:
            text = base64.b64decode(value, validate=True).decode("utf-8")
        except (binascii.Error, ValueError) as error:
            raise AccountsError("the Codex login is neither JSON nor base64 of JSON") from error
    try:
        parsed = json.loads(text)
    except ValueError as error:
        raise AccountsError("the Codex login does not hold valid JSON") from error
    if not isinstance(parsed, dict):
        raise AccountsError("the Codex login does not hold a JSON object")


def check_agent_change(agent: str, change: AgentChange) -> None:
    """Refuse a change to an agent whose values are not valid.

    Args:
        agent: The agent's name.
        change: The requested change.
    """
    if change.login is not None and change.login.value not in AGENT_LOGINS[agent]:
        raise AccountsError(f"{TITLES[agent]}: the login must be one of {', '.join(AGENT_LOGINS[agent])}")
    if change.model is not None and change.model and not MODEL.fullmatch(change.model):
        raise AccountsError(f"{TITLES[agent]}: the model name has characters that are not allowed")
    if change.effort is not None and change.effort not in EFFORTS:
        raise AccountsError(f"{TITLES[agent]}: the effort must be one of {', '.join(e for e in EFFORTS if e)}")
    check_endpoint_change(agent, change)
    for name, value in change.secrets.items():
        if name not in SECRETS[agent]:
            raise AccountsError(f"{TITLES[agent]} has no secret named {name}")
        if value:
            check_secret(name, value.strip())


def check_endpoint_change(agent: str, change: AgentChange) -> None:
    """Refuse an endpoint given to an agent that has none, or one whose values are not valid.

    Args:
        agent: The agent's name.
        change: The requested change.
    """
    base_url, context = change.base_url, change.context
    if agent not in ENDPOINT_KEYS:
        if base_url is not None or context is not None:
            raise AccountsError(f"{TITLES[agent]} has no base URL and no context window")
        return
    if base_url and (len(base_url) > BASE_URL_LENGTH or not BASE_URL.fullmatch(base_url)):
        limit = f"at most {BASE_URL_LENGTH} characters"
        raise AccountsError(f"{TITLES[agent]}: the base URL must start with http:// or https:// and be {limit}")
    low, high = CONTEXT_RANGE
    if context is not None and (isinstance(context, bool) or not low <= context <= high):
        raise AccountsError(f"{TITLES[agent]}: the context window must be between {low} and {high} tokens")


def selected_secrets(folder: Path, agent: str, login: Login, change: AgentChange) -> dict[str, str]:
    """Apply the selection rules of a login method to the agent's secrets.

    Args:
        folder: The accounts folder.
        agent: The agent's name.
        login: The login method the agent will have.
        change: The requested change, whose secrets overlay the stored ones.

    Returns:
        The value each of the agent's secrets will have.
    """
    values = {name: read_secret(folder, name) for name in SECRETS[agent]}
    given = {name: value.strip() for name, value in change.secrets.items() if value is not None}
    values.update(given)
    kept = {
        Login.SUBSCRIPTION: SUBSCRIPTION_SECRETS.get(agent),
        Login.API_KEY: API_KEYS.get(agent),
        Login.ENDPOINT: ENDPOINT_KEYS.get(agent),
    }.get(login)
    for name in SECRETS[agent]:
        if name == kept:
            continue
        if given.get(name):
            raise AccountsError(f"{TITLES[agent]}: the {SECRET_TITLES[name]} is used only with another login")
        values[name] = ""
    if login is Login.API_KEY and not values[API_KEYS[agent]]:
        raise AccountsError(f"{TITLES[agent]}: the API key login needs an {SECRET_TITLES[API_KEYS[agent]]}")
    return values


def changed_entry(stored: object, login: Login, change: AgentChange) -> dict[str, Any]:
    """Apply a change to an agent's entry of settings.json.

    Args:
        stored: The agent's stored entry.
        login: The login method the agent will have.
        change: The requested change; an empty model or base URL removes the stored one.

    Returns:
        The entry to store.
    """
    entry = dict(stored) if isinstance(stored, dict) else {}
    entry["login"] = login.value
    for name, value in (("model", change.model), ("base_url", change.base_url)):
        if value:
            entry[name] = value
        elif value is not None:
            entry.pop(name, None)
    if change.effort is not None:
        entry["effort"] = change.effort
    if change.context is not None:
        entry["context"] = change.context
    return entry


def update_accounts(folder: Path, change: AccountChange) -> list[str]:
    """Validate a change, apply the selection rules and write the folder.

    Args:
        folder: The accounts folder.
        change: The requested change.

    Returns:
        The names of the fields that changed, such as claude.login or opencode.base_url; never values.
    """
    for agent, agent_change in change.agents.items():
        if agent not in AGENTS:
            raise AccountsError(f"there is no agent named {agent}")
        check_agent_change(agent, agent_change)
    document = read_document(folder)
    current = read_settings(folder)
    updated = dict(document)
    changed: list[str] = []
    if change.autonomous is not None and change.autonomous != current.autonomous:
        changed.append("autonomous")
    if change.autonomous is not None:
        updated["autonomous"] = change.autonomous
    secrets: dict[str, str] = {}
    for agent, agent_change in change.agents.items():
        before = current.agents[agent]
        login = agent_change.login or before.login
        updated[agent] = changed_entry(document.get(agent), login, agent_change)
        after = agent_settings(folder, updated, agent)
        for name, value in (("base URL", after.base_url), ("model", after.model)):
            if after.login is Login.ENDPOINT and not value:
                raise AccountsError(f"{TITLES[agent]}: the endpoint login needs a {name}")
        changed += [
            f"{agent}.{name}"
            for name in ("login", "model", "effort", "base_url", "context")
            if getattr(before, name) != getattr(after, name)
        ]
        for name, value in selected_secrets(folder, agent, login, agent_change).items():
            if value != read_secret(folder, name):
                secrets[name] = value
                changed.append(f"{agent}.{name}")
    if updated != document or not (folder / SETTINGS).exists():
        write_document(folder, updated)
    for name, value in secrets.items():
        write_secret(folder, name, value)
    return changed


def change_from_document(document: object) -> AccountChange:
    """Read a change sent as JSON, such as the body of PUT /api/admin/accounts.

    Args:
        document: The parsed JSON.

    Returns:
        The change it describes.
    """
    if not isinstance(document, dict):
        raise AccountsError("the change must be a JSON object")
    unknown = set(document) - {"autonomous", *AGENTS}
    if unknown:
        raise AccountsError(f"unknown field {sorted(unknown)[0]}")
    autonomous = document.get("autonomous")
    if autonomous is not None and not isinstance(autonomous, bool):
        raise AccountsError("autonomous must be true or false")
    agents: dict[str, AgentChange] = {}
    for agent in AGENTS:
        if document.get(agent) is not None:
            agents[agent] = agent_change_from_document(agent, document[agent])
    return AccountChange(autonomous=autonomous, agents=agents)


def agent_change_from_document(agent: str, entry: object) -> AgentChange:
    """Read the change of one agent sent as JSON.

    Args:
        agent: The agent's name.
        entry: The parsed JSON of that agent.

    Returns:
        The change it describes.
    """
    if not isinstance(entry, dict):
        raise AccountsError(f"{agent} must be a JSON object")
    endpoint = {"base_url", "context"} if agent in ENDPOINT_KEYS else set()
    unknown = set(entry) - {"login", "model", "effort", "secrets"} - endpoint
    if unknown:
        raise AccountsError(f"unknown field {agent}.{sorted(unknown)[0]}")
    login, model, effort = entry.get("login"), entry.get("model"), entry.get("effort")
    base_url, context = entry.get("base_url"), entry.get("context")
    if login is not None and login not in AGENT_LOGINS[agent]:
        raise AccountsError(f"{agent}.login must be one of {', '.join(AGENT_LOGINS[agent])}")
    for name, value in (("model", model), ("effort", effort), ("base_url", base_url)):
        if value is not None and not isinstance(value, str):
            raise AccountsError(f"{agent}.{name} must be a string")
    if context is not None and (isinstance(context, bool) or not isinstance(context, int)):
        raise AccountsError(f"{agent}.context must be a whole number")
    secrets = entry.get("secrets") or {}
    if not isinstance(secrets, dict) or not all(isinstance(v, str) or v is None for v in secrets.values()):
        raise AccountsError(f"{agent}.secrets must map secret names to strings")
    return AgentChange(
        login=Login(login) if login is not None else None,
        model=model.strip() if isinstance(model, str) else None,
        effort=effort.strip() if isinstance(effort, str) else None,
        secrets=secrets,
        base_url=base_url.strip() if isinstance(base_url, str) else None,
        context=context,
    )
