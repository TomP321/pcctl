"""Connect changes to the agents' accounts to administrative audit events."""

from typing import Any

from sqlmodel import Session

from .agent_accounts import (
    AGENTS,
    ENDPOINT_KEYS,
    KNOWN_MODELS,
    SECRETS,
    AccountChange,
    AccountsError,
    AgentSettings,
    read_settings,
    secret_state,
    update_accounts,
)
from .audit import record
from .configuration import Settings
from .errors import AdminError


def sentence(error: Exception) -> str:
    """Write an account error as the one sentence the admin shows.

    Args:
        error: The error.

    Returns:
        Its message, capitalized and ended by a period.
    """
    text = str(error).rstrip(".")
    return text[:1].upper() + text[1:] + "."


def model_choices(agent: str, stored: str, report: dict[str, Any] | None) -> list[dict[str, Any]]:
    """List the models the admin can choose for an agent: those its account offers, the known ones, the stored one.

    Args:
        agent: The agent's name.
        stored: The model in the settings.
        report: The agent's entry in the sandbox's report, None when there is none.

    Returns:
        [{"model", "label", "description", "offered"}], the offered first in the agent's own order for Codex;
        for an agent with an endpoint only what the endpoint serves.
    """
    offered = [entry for entry in (report or {}).get("models") or [] if isinstance(entry, dict) and entry.get("model")]
    known = [
        {"model": model, "label": label, "description": None, "offered": False} for model, label in KNOWN_MODELS[agent]
    ]
    listed = [
        {
            "model": str(entry["model"]),
            "label": entry.get("label"),
            "description": entry.get("description"),
            "offered": True,
        }
        for entry in offered
    ]
    # Claude Code lists only the extras of the account, such as a 1M context: its known models come first
    choices = listed + known if agent == "codex" else known + listed
    unique: dict[str, dict[str, Any]] = {}
    for choice in choices:
        unique.setdefault(str(choice["model"]), choice)
    if stored and stored not in unique and agent not in ENDPOINT_KEYS:
        unique[stored] = {"model": stored, "label": None, "description": None, "offered": False}
    return list(unique.values())


def agent_document(config: Settings, agent: str, stored: AgentSettings) -> dict[str, Any]:
    """Describe one agent's account without its secrets.

    Args:
        config: The service settings.
        agent: The agent's name.
        stored: The agent's settings.

    Returns:
        The login, model, effort and each secret's state; base_url and context for an agent with an endpoint.
    """
    document: dict[str, Any] = {"login": stored.login.value, "model": stored.model, "effort": stored.effort}
    if agent in ENDPOINT_KEYS:
        document.update(base_url=stored.base_url, context=stored.context)
    document["secrets"] = {
        name: {"set": state.stored, "hint": state.hint}
        for name in SECRETS[agent]
        for state in (secret_state(config.accounts, name),)
    }
    return document


def account_settings(config: Settings) -> dict[str, Any]:
    """Describe the accounts without their secrets.

    Args:
        config: The service settings.

    Returns:
        autonomous and, per agent, the document of agent_document.
    """
    try:
        settings = read_settings(config.accounts)
        agents = {agent: agent_document(config, agent, settings.agents[agent]) for agent in AGENTS}
    except AccountsError as error:
        raise AdminError(500, sentence(error)) from error
    return {"autonomous": settings.autonomous, "agents": agents}


def change_accounts(config: Settings, session: Session, change: AccountChange, actor: str, ip: str) -> list[str]:
    """Apply a change and record which fields it changed.

    Args:
        config: The service settings.
        session: The open database session.
        change: The change.
        actor: Who asked for it.
        ip: From where.

    Returns:
        The names of the fields that changed.
    """
    try:
        changed = update_accounts(config.accounts, change)
    except AccountsError as error:
        raise AdminError(422, sentence(error)) from error
    except OSError as error:
        raise AdminError(500, f"The accounts folder cannot be written ({error.strerror}).") from error
    record(session, actor, "accounts.updated", ", ".join(changed) or "nothing changed", ip)
    session.commit()
    return changed
