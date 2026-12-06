"""Move a deployment's accounts from secrets/accounts.env and .env to the accounts folder."""

from __future__ import annotations

import re
from pathlib import Path

from .account_folder import accounts_folder, own_accounts
from .api import backend_on_path
from .common import CliError, out, write_file
from .configuration import HostIdentity, host_identity
from .deployment import control_token, deployment_from_dir, read_accounts, read_env

ENV_FILE = re.compile(r"(?m)^    env_file:\n(?:      - [^\n]*accounts\.env[^\n]*\n)+")
NETWORKS = re.compile(r"(?m)^    networks: \[([^\]\n]*)\]([^\n]*)\n")
MOUNTS = {
    "sandbox": ("./accounts:/run/secrets:ro",),
    "launcher": ("./accounts:/etc/sandbox/accounts:ro", "./secrets/control:/etc/sandbox/control:ro"),
    "api": ("./accounts:/accounts", "./secrets/control/token:/run/sandbox/control_token:ro"),
}
LOGIN_LINES = re.compile(r"(?m)^[ \t]*(?:CLAUDE|CODEX)_LOGIN[ \t]*=[^\n]*\n?")


def service_block(name: str) -> re.Pattern[str]:
    """Match one service of the generated Compose file.

    Args:
        name: The service's name.

    Returns:
        The pattern of its block, from its name to the next line indented less.
    """
    return re.compile(rf"(?m)^  {name}:\n(?:[ \t]{{4,}}[^\n]*\n|\n(?=[ \t]{{4,}}))*")


def updated_service(name: str, block: str) -> str:
    """Give one service the accounts folder and the control token instead of accounts.env.

    Args:
        name: sandbox, launcher or api.
        block: The service's block.

    Returns:
        The updated block.
    """
    updated = ENV_FILE.sub("", block)
    missing = "".join(
        f"      - {mount}\n"
        for mount in MOUNTS[name]
        if not re.search(rf"(?m)^      - {re.escape(mount)}(?:[ \t]|$)", updated)
    )
    if missing and "    volumes:\n" in updated:
        updated = updated.replace("    volumes:\n", "    volumes:\n" + missing, 1)
    elif missing:
        updated += "    volumes:\n" + missing
    if name == "api":
        networks = NETWORKS.search(updated)
        if networks is None:
            updated += "    networks: [inside, default]\n"
        elif "inside" not in networks.group(1):
            updated = updated.replace(
                networks.group(), f"    networks: [inside, {networks.group(1)}]{networks.group(2)}\n"
            )
    return updated


def migrate_compose(d: Path) -> bool:
    """Update the sandbox, launcher and api services of compose.yaml, keeping the previous file once.

    Args:
        d: The deployment directory.

    Returns:
        Whether compose.yaml changed.
    """
    path = d / "compose.yaml"
    original = path.read_text(encoding="utf-8")
    contents = original
    for name in MOUNTS:
        found = service_block(name).search(contents)
        if found is not None:
            contents = contents[: found.start()] + updated_service(name, found.group()) + contents[found.end() :]
    if contents == original:
        return False
    backup = d / "compose.yaml.before-accounts"
    if not backup.exists():
        write_file(backup, original)
    write_file(path, contents)
    return True


def convert_accounts(d: Path, identity: HostIdentity) -> bool:
    """Write the accounts folder from secrets/accounts.env and the login lines of .env, once.

    Args:
        d: The deployment directory.
        identity: The deployment's host user.

    Returns:
        Whether the folder was written.
    """
    deployment = deployment_from_dir(str(d))
    legacy = d / "secrets/accounts.env"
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
    return True


def drop_login_lines(d: Path) -> None:
    """Remove CLAUDE_LOGIN and CODEX_LOGIN from .env: the accounts folder holds the logins now.

    Args:
        d: The deployment directory.
    """
    env = d / ".env"
    contents = env.read_text(encoding="utf-8")
    if LOGIN_LINES.search(contents):
        write_file(env, LOGIN_LINES.sub("", contents))


def migrate_accounts(d: Path) -> bool:
    """Move an older deployment to the accounts folder and the control token; nothing when already done.

    Args:
        d: The deployment directory.

    Returns:
        Whether anything changed.
    """
    if not (d / "compose.yaml").is_file():
        return False
    identity = host_identity(read_env(deployment_from_dir(str(d))))
    converted = convert_accounts(d, identity)
    token = control_token(deployment_from_dir(str(d)), identity)
    composed = migrate_compose(d)
    if converted:
        out(f"Moved the accounts of {d} to accounts/ (the former file: secrets/accounts.env.migrated).")
    if composed:
        out(f"Gave the services of {d} the accounts folder (previous Compose file: compose.yaml.before-accounts).")
    return converted or token or composed
