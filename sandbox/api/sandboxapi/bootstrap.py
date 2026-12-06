"""Create what a deployment's data folder lacks, never overwriting (standard library only)."""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .agent_accounts import AccountChange, update_accounts
from .key_files import KEY_LIST, KEY_MAP, key_files, key_lines, new_key

OUTPUT_FOLDERS = ("records", "sessions", "pricing", "log", "log/api", "log/postgres", "log/nginx", "log/letsencrypt")
SECRETS = ("postgres_password", "api_secret", "admin_password")
RESTRICTIONS = """map $sandbox_client_a $sandbox_allowed_a {
    default 1;
    "" 0;
}
map $sandbox_client_b $sandbox_allowed_b {
    default 1;
    "" 0;
}
"""


@dataclass(frozen=True)
class Owner:
    """The numeric user and group that own the deployment's files: SANDBOX_UID and SANDBOX_GID."""

    uid: int = 10001
    gid: int = 10001


@dataclass(frozen=True)
class Created:
    """What a bootstrap made that is shown once: the admin's password and the first API key."""

    admin_password: str | None
    api_key: str | None


def give(path: Path, owner: Owner) -> None:
    """Give a path to the owner when running as root; otherwise nothing.

    Args:
        path: The file or folder.
        owner: Its new owner.
    """
    if os.getuid() == 0:
        os.chown(path, owner.uid, owner.gid)


def adopt(path: Path) -> bool:
    """Create a folder, or take one that Docker made as root for a missing bind-mount source.

    Args:
        path: The folder.

    Returns:
        Whether it is new to the deployment, so that its owner and mode are to be set.
    """
    if not path.exists():
        path.mkdir(parents=True)
        return True
    return os.getuid() == 0 and path.stat().st_uid == 0


def output_directory(path: Path, owner: Owner, *, shared: bool = True) -> None:
    """Create a folder the services use, theirs to write.

    Args:
        path: The folder.
        owner: The account of the services.
        shared: Whether another account than the owner's may write it when the owner cannot be given it.
    """
    if not adopt(path):
        return
    path.chmod(0o755)
    if os.getuid() == 0:
        give(path, owner)
    elif os.getuid() != owner.uid and shared:
        path.chmod(0o777)


def write_new(path: Path, text: str, mode: int, owner: Owner) -> bool:
    """Write a file that does not exist yet.

    Args:
        path: The file.
        text: Its contents.
        mode: Its permissions.
        owner: Its owner when running as root.

    Returns:
        Whether it was written.
    """
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(text)
    path.chmod(mode)
    give(path, owner)
    return True


def token(path: Path, mode: int, owner: Owner) -> bool:
    """Create a random token file once.

    Args:
        path: The file.
        mode: Its permissions.
        owner: Its owner when running as root.

    Returns:
        Whether it was created.
    """
    return write_new(path, secrets.token_urlsafe(32) + "\n", mode, owner)


def control_token(data: Path, owner: Owner) -> bool:
    """Create the token that opens the launcher's account routes to the api, and to nobody else.

    Args:
        data: The data folder.
        owner: The account of the api, which reads it through a file mount.

    Returns:
        Whether it was created.
    """
    folder = data / "secrets/control"
    if (folder / "token").exists():
        return False
    if adopt(folder):
        folder.chmod(0o700)
        give(folder, owner)
    # without the owner's account the api could not read a private file: secrets/ (0700) still hides it
    return token(folder / "token", 0o600 if os.getuid() in (0, owner.uid) else 0o644, owner)


def initial_keys(data: Path, owner: Owner, admin_key: str | None) -> str | None:
    """Write the key files that are missing, with a first key named admin on a new deployment.

    Args:
        data: The data folder.
        owner: The account of the api, which rewrites the map and the digests.
        admin_key: The value of the first key; None generates one.

    Returns:
        The generated key, or None when none was generated.
    """
    generated = None
    listed = data / KEY_LIST
    if listed.exists():
        keys = {name: key for unused_number, name, key in key_lines(listed.read_text(encoding="utf-8"))}
    elif (data / KEY_MAP).exists():
        keys = {}
    else:
        keys = {"admin": admin_key or new_key()}
        generated = None if admin_key else keys["admin"]
    for relative, text in key_files(keys).items():
        # the api service imports the clear list as the configured account; secrets/ (0700) keeps it private
        write_new(data / relative, text, 0o644, owner)
    return generated


def private_folders(data: Path, owner: Owner) -> None:
    """Give secrets/ and nginx/ the modes that let only the services' mounts in, and make the key folders.

    Args:
        data: The data folder.
        owner: The account of the api, which rewrites the files of nginx/keys and secrets/gateway.
    """
    for folder in ("secrets", "nginx"):
        if adopt(data / folder):
            (data / folder).chmod(0o700)
            give(data / folder, owner)
    for folder in ("nginx/keys", "secrets/gateway"):
        output_directory(data / folder, owner)


def default_accounts(data: Path, owner: Owner) -> bool:
    """Create the accounts folder with its default settings.json.

    Args:
        data: The data folder.
        owner: The host user who owns it.

    Returns:
        Whether settings.json was written.
    """
    folder = data / "accounts"
    # sandboxctl moves a former secrets/accounts.env into the folder first: leave that to it
    if (folder / "settings.json").exists() or (data / "secrets/accounts.env").exists():
        return False
    update_accounts(folder, AccountChange())
    for path in (folder, *folder.iterdir()):
        give(path, owner)
    return True


def bootstrap(data: Path, owner: Owner, default_prices: str, admin_key: str | None = None) -> Created:
    """Create everything the services need that data/ lacks; nothing that exists is changed.

    Args:
        data: The data folder.
        owner: SANDBOX_UID and SANDBOX_GID.
        default_prices: The price table installed when data/pricing/prices.json is missing.
        admin_key: The value of the first API key; None generates one.

    Returns:
        The admin password and the API key when they were created now.
    """
    output_directory(data, owner, shared=False)
    for folder in OUTPUT_FOLDERS:
        output_directory(data / folder, owner)
    private_folders(data, owner)
    password = None
    for name in SECRETS:
        value = secrets.token_urlsafe(32)
        # the services may run as another account than the creator: secrets/ (0700) keeps them private
        if write_new(data / "secrets" / name, value + "\n", 0o644, owner) and name == "admin_password":
            password = value
    key = initial_keys(data, owner, admin_key)
    if adopt(data / "secrets/launcher"):
        (data / "secrets/launcher").chmod(0o755)
        give(data / "secrets/launcher", owner)
    token(data / "secrets/launcher/token", 0o644, owner)
    control_token(data, owner)
    write_new(data / "nginx/keys/restrictions.conf", RESTRICTIONS, 0o644, owner)
    write_new(data / "pricing/prices.json", default_prices, 0o644, owner)
    default_accounts(data, owner)
    return Created(password, key)


def owner_from_environment(environ: Mapping[str, str]) -> Owner:
    """Read SANDBOX_UID and SANDBOX_GID.

    Args:
        environ: The environment.

    Returns:
        The owner; 10001 for a missing value.
    """
    return Owner(int(environ.get("SANDBOX_UID") or 10001), int(environ.get("SANDBOX_GID") or 10001))


def main(argv: list[str] | None = None) -> int:
    """Run the bootstrap of the init service and print what is shown once.

    Args:
        argv: The data folder and --prices FILE.

    Returns:
        The exit status.
    """
    parser = argparse.ArgumentParser(prog="bootstrap", description=main.__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--prices", type=Path, required=True, help="the default price table")
    args = parser.parse_args(argv)
    # the entrypoint's umask is for the api's logs: the data folder takes the host's usual modes
    os.umask(0o022)
    try:
        created = bootstrap(
            args.data, owner_from_environment(os.environ), args.prices.read_text(encoding="utf-8"), None
        )
    except (OSError, ValueError) as error:
        print(f"bootstrap: {args.data}: {error}", file=sys.stderr)
        return 1
    if created.admin_password:
        print(f"Admin username: admin\nPassword: {created.admin_password}")
    if created.api_key:
        print(f"API key 'admin':\n  {created.api_key}")
    print(f"bootstrap: {args.data} is ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
