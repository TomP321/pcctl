"""Read and write the files of the accounts folder: settings.json and one file per secret."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .model import (
    AGENT_LOGINS,
    AGENTS,
    API_KEYS,
    CONTEXT_RANGE,
    DEFAULT_CONTEXT,
    DEFAULT_MODELS,
    EFFORTS,
    ENDPOINT_KEYS,
    HINTED_LENGTH,
    SECRETS,
    SETTINGS,
    SUBSCRIPTION_SECRETS,
    AccountsError,
    AccountSettings,
    AgentSettings,
    Login,
    SecretState,
)


def read_document(folder: Path) -> dict[str, Any]:
    """Read settings.json as it is stored.

    Args:
        folder: The accounts folder.

    Returns:
        The stored document, empty when the file is absent.
    """
    try:
        document = json.loads((folder / SETTINGS).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise AccountsError(f"{folder / SETTINGS} cannot be read ({error})") from error
    if not isinstance(document, dict):
        raise AccountsError(f"{folder / SETTINGS} does not hold a JSON object")
    return document


def read_secret(folder: Path, name: str) -> str:
    """Read one secret file.

    Args:
        folder: The accounts folder.
        name: The secret's name, a key of SECRET_TITLES.

    Returns:
        The secret, empty when it is not set.
    """
    try:
        return (folder / name).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    except OSError as error:
        raise AccountsError(f"{folder / name} cannot be read ({error})") from error


def inferred_login(folder: Path, agent: str, base_url: str = "") -> Login:
    """Choose the login of an agent whose settings do not name one, from what is stored.

    Args:
        folder: The accounts folder.
        agent: The agent's name.
        base_url: The stored endpoint of an agent that has one.

    Returns:
        The login the stored secrets imply, or the stored endpoint.
    """
    if agent in ENDPOINT_KEYS:
        return Login.ENDPOINT if base_url else Login.NONE
    if read_secret(folder, SUBSCRIPTION_SECRETS[agent]):
        return Login.SUBSCRIPTION
    return Login.API_KEY if read_secret(folder, API_KEYS[agent]) else Login.NONE


def agent_settings(folder: Path, document: Mapping[str, Any], agent: str) -> AgentSettings:
    """Resolve one agent's stored settings and the defaults.

    Args:
        folder: The accounts folder.
        document: The stored settings.json.
        agent: The agent's name.

    Returns:
        The agent's settings.
    """
    stored = document.get(agent)
    entry: Mapping[str, Any] = stored if isinstance(stored, dict) else {}
    login = entry.get("login")
    model = entry.get("model")
    effort = entry.get("effort")
    base_url = entry.get("base_url")
    endpoint = base_url if agent in ENDPOINT_KEYS and isinstance(base_url, str) else ""
    return AgentSettings(
        login=Login(login) if login in AGENT_LOGINS[agent] else inferred_login(folder, agent, endpoint),
        model=model if isinstance(model, str) and model else DEFAULT_MODELS[agent],
        effort=effort if effort in EFFORTS else "",
        base_url=endpoint,
        context=stored_context(entry.get("context")) if agent in ENDPOINT_KEYS else 0,
    )


def stored_context(context: object) -> int:
    """Read a stored context window.

    Args:
        context: The value of settings.json.

    Returns:
        The window in tokens, DEFAULT_CONTEXT when it is missing or out of CONTEXT_RANGE.
    """
    if isinstance(context, int) and not isinstance(context, bool) and CONTEXT_RANGE[0] <= context <= CONTEXT_RANGE[1]:
        return context
    return DEFAULT_CONTEXT


def read_settings(folder: Path) -> AccountSettings:
    """Read the accounts folder's settings, with defaults for what is missing.

    Args:
        folder: The accounts folder.

    Returns:
        The settings of every agent.
    """
    document = read_document(folder)
    autonomous = document.get("autonomous")
    return AccountSettings(
        autonomous=autonomous if isinstance(autonomous, bool) else True,
        agents=MappingProxyType({agent: agent_settings(folder, document, agent) for agent in AGENTS}),
    )


def secret_state(folder: Path, name: str) -> SecretState:
    """Describe a stored secret without its value.

    Args:
        folder: The accounts folder.
        name: The secret's name.

    Returns:
        Whether it is set, and its last four characters except for the Codex login and a secret too short to hint.
    """
    value = read_secret(folder, name)
    if not value:
        return SecretState(stored=False, hint=None)
    hidden = name == "codex_auth_json" or len(value) < HINTED_LENGTH
    return SecretState(stored=True, hint=None if hidden else "…" + value[-4:])


def write_atomic(folder: Path, name: str, contents: str) -> None:
    """Replace one file of the folder through a temporary file and a rename.

    Args:
        folder: The accounts folder.
        name: The file's name.
        contents: What it holds.
    """
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=f".{name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(contents)
        Path(temporary).chmod(0o600)
        Path(temporary).replace(folder / name)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def write_secret(folder: Path, name: str, value: str) -> None:
    """Store or remove one secret.

    Args:
        folder: The accounts folder.
        name: The secret's name.
        value: The secret; empty removes it.
    """
    if value:
        write_atomic(folder, name, value + "\n")
    else:
        (folder / name).unlink(missing_ok=True)


def write_document(folder: Path, document: Mapping[str, Any]) -> None:
    """Store settings.json.

    Args:
        folder: The accounts folder.
        document: The settings to store.
    """
    write_atomic(folder, SETTINGS, json.dumps(document, indent=2, sort_keys=True) + "\n")


def import_environment(folder: Path, values: Mapping[str, str]) -> None:
    """Write the folder from the variables of the former accounts.env and the login lines of .env.

    Args:
        folder: The accounts folder.
        values: CLAUDE_LOGIN, CODEX_LOGIN, the secrets in upper case, SANDBOX_AUTONOMOUS and the model settings.
    """
    document: dict[str, Any] = {
        "autonomous": (values.get("SANDBOX_AUTONOMOUS") or "").strip().lower() in ("1", "true", "yes", "on")
    }
    # the former accounts.env knew only the agents that log in with a subscription or an API key
    for agent in API_KEYS:
        for name in SECRETS[agent]:
            write_secret(folder, name, (values.get(name.upper()) or "").strip())
        entry: dict[str, str] = {}
        login = (values.get(f"{agent.upper()}_LOGIN") or "").strip()
        entry["login"] = login if login in AGENT_LOGINS[agent] else inferred_login(folder, agent).value
        model = (values.get(f"SANDBOX_{agent.upper()}_MODEL") or "").strip()
        if model:
            entry["model"] = model
        effort = (values.get(f"SANDBOX_{agent.upper()}_EFFORT") or "").strip()
        if effort and effort in EFFORTS:
            entry["effort"] = effort
        document[agent] = entry
    write_document(folder, document)
