"""Move a deployment made by an older sandboxctl init to the layout of sandbox/: data/, the bundle's compose files."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

from .account_migration import convert_accounts
from .bundle import bundle_files, is_bundle_source, write_bundle
from .common import CliError, out, write_file
from .compose_files import (
    BASE,
    GPU,
    LIST,
    OWN_SETTINGS,
    Default,
    chosen_files,
    differs,
    file_defaults,
    is_loopback,
    known_defaults,
    write_compose_files,
)
from .configuration import host_identity
from .deployment import deployment_from_dir, env_value, read_env, rename_proxy_env

MOVED = ("secrets", "nginx", "pricing", "accounts", "records", "sessions", "log", "test-results")
BACKUP = ".before-layout"
OLD_PATH = re.compile(
    r"(?<![\w./])\./(secrets|nginx|pricing|accounts|records|sessions|log|test-results)(?=[/:\s\"']|$)"
)
# values that an older init wrote and that the compose files now give by themselves
FORMER_DEFAULTS = {"SANDBOX_ADMIN_KEYS": "admin"}


def needs_migration(d: Path) -> bool:
    """Tell whether a deployment still has the layout of an older sandboxctl init.

    Args:
        d: The deployment directory.

    Returns:
        Whether a folder of data/ is still at the top, data/compose-files is missing or .env names COMPOSE_FILE.
    """
    if is_bundle_source(d) or not (d / BASE).is_file():
        return False
    env = read_env(deployment_from_dir(str(d)))
    return any((d / name).is_dir() for name in MOVED) or not (d / "data" / LIST).is_file() or "COMPOSE_FILE" in env


def previous_files(d: Path, env: Mapping[str, str]) -> list[str]:
    """Name the compose files the deployment ran with.

    Args:
        d: The deployment directory.
        env: Its .env.

    Returns:
        COMPOSE_FILE, else what docker compose reads by itself: compose.yaml and compose.override.yaml.
    """
    if env.get("COMPOSE_FILE"):
        return [name for name in env["COMPOSE_FILE"].split(":") if name]
    return [BASE] + (["compose.override.yaml"] if (d / "compose.override.yaml").is_file() else [])


def kept_name(name: str, bundle: Mapping[str, bytes]) -> str:
    """Name an extra compose file so that it does not collide with one of the bundle.

    Args:
        name: Its name.
        bundle: The bundle's files.

    Returns:
        The name, or compose.custom-<part>.yaml when the bundle has a file of that name.
    """
    return f"compose.custom-{name[len('compose.') : -len('.yaml')]}.yaml" if name in bundle else name


def move_folders(d: Path) -> list[str]:
    """Move the folders of the runtime state under data/, after checking that every move can be made.

    Args:
        d: The deployment directory.

    Returns:
        The names of the folders moved.
    """
    moves = [name for name in MOVED if (d / name).is_dir()]
    for name in moves:
        if (d / "data" / name).exists():
            raise CliError(f"{d}: both {name}/ and data/{name}/ exist; keep one of them, then start again")
        # a folder that moves to another parent must be writable itself
        if not os.access(d / name, os.W_OK):
            raise CliError(f"cannot move {d / name} to data/: run sandboxctl as its owner (SANDBOX_USER) or root")
    (d / "data").mkdir(exist_ok=True)
    for name in moves:
        (d / name).rename(d / "data" / name)
    prices = d / "prices.json"
    if prices.is_symlink():
        prices.unlink()
    elif prices.is_file() and not (d / "data/pricing/prices.json").exists():
        (d / "data/pricing").mkdir(parents=True, exist_ok=True)
        prices.rename(d / "data/pricing/prices.json")
    return moves


def reduced_env(text: str, defaults: Mapping[str, Default], known: Mapping[str, Default]) -> str:
    """Keep in .env the deployment's own settings and those that differ from the compose files' defaults.

    Args:
        text: The .env.
        defaults: The defaults of the deployment's compose files.
        known: The defaults of every compose file of the folder.

    Returns:
        The new .env, with the comments above each line that stays; the own settings it lacked at the end.
    """
    lines: list[str] = []
    comments: list[str] = []
    present = set()
    for line in text.splitlines():
        name, separator, raw = line.partition("=")
        name = name.strip()
        if not separator or not name or name.startswith("#"):
            comments.append(line)
            continue
        value = env_value(raw)[0]
        former = FORMER_DEFAULTS.get(name) == value
        if name in OWN_SETTINGS or (name != "COMPOSE_FILE" and not former and differs(name, value, defaults, known)):
            lines += [*comments, line]
            present.add(name)
        comments = []
    lines += comments
    example = bundle_files()["env.example"].decode("utf-8")
    for line in example.splitlines():
        name, separator, value = line.partition("=")
        if separator and name in OWN_SETTINGS and name not in present:
            lines.append(line)
    return "\n".join(lines) + "\n"


def migrate_layout(d: Path) -> bool:
    """Move an older deployment to data/ and the bundle's compose files; never deletes data, and does nothing twice.

    Args:
        d: The deployment directory.

    Returns:
        Whether anything changed.
    """
    if not needs_migration(d):
        return False
    deployment = deployment_from_dir(str(d))
    if (d / ".env").is_file():
        rename_proxy_env(deployment)
    env = read_env(deployment)
    bundle = bundle_files()
    previous = previous_files(d, env)
    gpu_file = (d / GPU).read_text(encoding="utf-8") if GPU in previous and (d / GPU).is_file() else None
    gpu = None if gpu_file is None else "cdi" if "nvidia.com/gpu=all" in gpu_file else "nvidia"
    extras = [name for name in previous if name not in (BASE, GPU) and (d / name).is_file()]
    # the files in use, and every other one the bundle is about to replace
    replaced = sorted({BASE, GPU, *extras} | {path.name for path in d.glob("compose*.yaml") if path.name in bundle})
    for name in replaced:
        backup = d / (name + BACKUP)
        if (d / name).is_file() and not backup.exists():
            write_file(backup, (d / name).read_text(encoding="utf-8"))
    moved = move_folders(d)
    kept = [kept_name(name, bundle) for name in extras]
    for name, new in zip(extras, kept):
        write_file(d / new, OLD_PATH.sub(r"./data/\1", (d / name).read_text(encoding="utf-8")))
    write_bundle(d)
    files = chosen_files(loopback=is_loopback(env.get("BIND_ADDRESS") or "0.0.0.0"), gpu=gpu) + kept
    write_compose_files(d, files)
    if (d / ".env").is_file():
        text = (d / ".env").read_text(encoding="utf-8")
        write_file(d / ".env", reduced_env(text, file_defaults(d, files), known_defaults(d)))
    ignore = d / ".gitignore"
    if ignore.is_file() and "data/" not in ignore.read_text(encoding="utf-8").splitlines():
        write_file(ignore, ignore.read_text(encoding="utf-8").rstrip("\n") + "\ndata/\n")
    convert_accounts(d, host_identity(read_env(deployment)))
    out(
        f"Moved {d} to the layout of this release: {', '.join(moved) or 'nothing'} under data/, compose files "
        f"{' '.join(files)} (in data/{LIST}; the former ones saved with {BACKUP})."
    )
    return True
