"""Connect changes to the agents' accounts to administrative audit events."""

from typing import Any

from sqlmodel import Session

from .agent_accounts import (
    AGENTS,
    SECRETS,
    AccountChange,
    AccountsError,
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


def account_settings(config: Settings) -> dict[str, Any]:
    """Describe the accounts without their secrets.

    Args:
        config: The service settings.

    Returns:
        autonomous and, per agent, the login, model, effort and whether each secret is set with its hint.
    """
    try:
        settings = read_settings(config.accounts)
        agents = {
            agent: {
                "login": settings.agents[agent].login.value,
                "model": settings.agents[agent].model,
                "effort": settings.agents[agent].effort,
                "secrets": {
                    name: {"set": state.stored, "hint": state.hint}
                    for name in SECRETS[agent]
                    for state in (secret_state(config.accounts, name),)
                },
            }
            for agent in AGENTS
        }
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
