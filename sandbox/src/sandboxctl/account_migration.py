"""Move a deployment's accounts from secrets/accounts.env and .env to the accounts folder."""

from __future__ import annotations

import re
from pathlib import Path

from .account_folder import accounts_folder, own_accounts
from .bundle import backend_on_path
from .common import CliError, out, write_file
from .configuration import HostIdentity
from .deployment import data_path, deployment_from_dir, read_accounts, read_env

LOGIN_LINES = re.compile(r"(?m)^[ \t]*(?:CLAUDE|CODEX)_LOGIN[ \t]*=[^\n]*\n?")


def convert_accounts(d: Path, identity: HostIdentity) -> bool:
    """Write the accounts folder from secrets/accounts.env and the login lines of .env, once.

    Args:
        d: The deployment directory.
        identity: The deployment's host user.

    Returns:
        Whether the folder was written.
    """
    deployment = deployment_from_dir(str(d))
    legacy = data_path(d) / "secrets/accounts.env"
    folder = accounts_folder(d)
    if not legacy.is_file() or (folder / "settings.json").exists():
        return False
    backend_on_path()
    from sandboxapi.agent_accounts import import_environment

    values = {**read_env(deployment), **read_accounts(deployment)}
    try:
        own_accounts(folder, identity)
        import_environment(folder, values)
        own_accounts(folder, identity)
        migrated = legacy.with_name("accounts.env.migrated")
        legacy.replace(migrated)
        migrated.chmod(0o600)
    except OSError as error:
        raise CliError(f"cannot move the accounts of {d} to {folder}: {error}") from None
    drop_login_lines(d)
    out(f"Moved the accounts of {d} to {folder} (the former file: secrets/accounts.env.migrated).")
    return True


def drop_login_lines(d: Path) -> None:
    """Remove CLAUDE_LOGIN and CODEX_LOGIN from .env: the accounts folder holds the logins now.

    Args:
        d: The deployment directory.
    """
    env = d / ".env"
    contents = env.read_text(encoding="utf-8") if env.is_file() else ""
    if LOGIN_LINES.search(contents):
        write_file(env, LOGIN_LINES.sub("", contents))
