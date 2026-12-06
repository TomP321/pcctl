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
    AGENTS,
    API_KEYS,
    DEFAULT_MODELS,
    EFFORTS,
    LOGINS,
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


def inferred_login(folder: Path, agent: str) -> Login:
    """Choose the login of an agent whose settings do not name one, from the secrets stored.

    Args:
        folder: The accounts folder.
        agent: The agent's name.

    Returns:
        The login the stored secrets imply.
    """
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
    return AgentSettings(
        login=Login(login) if login in LOGINS else inferred_login(folder, agent),
        model=model if isinstance(model, str) and model else DEFAULT_MODELS[agent],
        effort=effort if effort in EFFORTS else "",
    )


def read_settings(folder: Path) -> AccountSettings:
    """Read the accounts folder's settings, with defaults for what is missing.

    Args:
        folder: The accounts folder.

    Returns:
        The settings of both agents.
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
        Whether it is set, and its last four characters except for the Codex login.
    """
    value = read_secret(folder, name)
    if not value:
        return SecretState(stored=False, hint=None)
    return SecretState(stored=True, hint=None if name == "codex_auth_json" else "…" + value[-4:])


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
    for agent in AGENTS:
        for name in SECRETS[agent]:
            write_secret(folder, name, (values.get(name.upper()) or "").strip())
        entry: dict[str, str] = {}
        login = (values.get(f"{agent.upper()}_LOGIN") or "").strip()
        entry["login"] = login if login in LOGINS else inferred_login(folder, agent).value
        model = (values.get(f"SANDBOX_{agent.upper()}_MODEL") or "").strip()
        if model:
            entry["model"] = model
        effort = (values.get(f"SANDBOX_{agent.upper()}_EFFORT") or "").strip()
        if effort and effort in EFFORTS:
            entry["effort"] = effort
        document[agent] = entry
    write_document(folder, document)
