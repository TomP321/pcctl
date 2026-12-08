"""The deployment's accounts folder, read and written through the backend's agent_accounts module."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from .bundle import backend_on_path
from .common import CliError
from .configuration import HostIdentity
from .deployment import data_path

if TYPE_CHECKING:
    from sandboxapi.agent_accounts import AccountChange


def accounts_folder(d: Path) -> Path:
    """Name the accounts folder of a deployment.

    Args:
        d: The deployment directory.

    Returns:
        DIR/data/accounts.
    """
    return data_path(d) / "accounts"


def accounts_readable(d: Path) -> bool:
    """Tell whether this user may read the accounts folder, which another host user may own.

    Args:
        d: The deployment directory.

    Returns:
        False when the folder exists and is closed to this user.
    """
    folder = accounts_folder(d)
    return not folder.exists() or os.access(folder, os.R_OK | os.X_OK)


def own_accounts(folder: Path, identity: HostIdentity) -> None:
    """Keep the folder private, and give it with its files to the configured host user when run as root.

    Args:
        folder: The accounts folder.
        identity: The deployment's host user.
    """
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    if os.getuid() == 0:
        for path in (folder, *folder.iterdir()):
            os.chown(path, identity.uid, identity.gid)


def change_accounts(d: Path, identity: HostIdentity, change: AccountChange) -> list[str]:
    """Apply a change with the selection rules of the admin.

    Args:
        d: The deployment directory.
        identity: The deployment's host user.
        change: The change.

    Returns:
        The names of the fields that changed.
    """
    backend_on_path()
    from sandboxapi.agent_accounts import AccountsError, update_accounts

    folder = accounts_folder(d)
    try:
        changed = update_accounts(folder, change)
        own_accounts(folder, identity)
    except AccountsError as error:
        raise CliError(str(error)) from None
    except OSError as error:
        raise CliError(f"cannot write {folder}: {error} (run sandboxctl as SANDBOX_USER or root)") from None
    return changed


def stored_login(d: Path, agent: str) -> str | None:
    """Read the login method settings.json names for an agent.

    Args:
        d: The deployment directory.
        agent: claude or codex.

    Returns:
        subscription, api-key or none; None when not chosen yet.
    """
    backend_on_path()
    from sandboxapi.agent_accounts import LOGINS, AccountsError, read_document

    try:
        entry = read_document(accounts_folder(d)).get(agent)
    except AccountsError as error:
        raise CliError(str(error)) from None
    login = entry.get("login") if isinstance(entry, dict) else None
    return str(login) if login in LOGINS else None
