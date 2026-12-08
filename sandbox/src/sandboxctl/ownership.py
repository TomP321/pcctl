"""Persistent volume ownership and runtime directory migration."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .bundle import is_bundle_source
from .common import CliError, out
from .compose_files import deployment_settings
from .configuration import Configuration, HostIdentity, host_identity
from .deployment import data_path, deployment_from_dir
from .engine import compose, discover_engine, engine_call, engine_capture

# what the services write or read as SANDBOX_UID; secrets/ and nginx/ themselves stay with whoever runs sandboxctl
HOST_FOLDERS = (
    "records",
    "sessions",
    "test-results",
    "accounts",
    "pricing",
    "log",
    "secrets/gateway",
    "secrets/control",
    "nginx/keys",
)
OWNER = re.compile(r"[0-9]+:[0-9]+")
DATABASE = "/ownership-volumes/postgres"


@dataclass(frozen=True)
class OwnershipPlan:
    """The image identity, mounts and persistent trees that need changing."""

    owner: str
    command: tuple[str, ...]
    changed: tuple[str, ...]


def migration_mounts(d: Path, project: str, *, workers: bool, database: bool = False) -> tuple[list[str], list[str]]:
    """Build mounts and their container paths for the ownership check.

    Args:
        d: the deployment directory.
        project: the Compose project name.
        workers: whether the launcher's workers volume exists yet.
        database: whether PostgreSQL's volume exists yet.

    Returns:
        The `--volume` arguments and the container paths to check.
    """
    mounts: list[str] = []
    paths = ["/home/agent", "/home/agent/work/tasks"]
    # mounting a missing volume by name would create it outside Compose, which then warns on every start
    if workers:
        mounts += ["--volume", f"{project}_workers:/workers"]
        paths.append("/workers")
    if database:
        mounts += ["--volume", f"{project}_postgres-data:{DATABASE}"]
        paths.append(DATABASE)
    for folder in HOST_FOLDERS:
        if (data_path(d) / folder).is_dir():
            target = f"/ownership/{folder}"
            mounts += ["--volume", f"{data_path(d) / folder}:{target}"]
            paths.append(target)
    return mounts, paths


def check_ownership(configuration: Configuration, d: Path) -> OwnershipPlan:
    """Check persistent owners for the deployment image."""
    env = deployment_settings(deployment_from_dir(str(d)))
    project = env.get("SANDBOX_NAME", "sandbox")
    engine = discover_engine(configuration)
    workers, database = (
        engine_capture(engine, "volume", "inspect", f"{project}_{volume}").returncode == 0
        for volume in ("workers", "postgres-data")
    )
    mounts, paths = migration_mounts(d, project, workers=workers, database=database)
    command = ["run", "--rm", "--no-deps", "-T", "--user", "root", *mounts]
    result = compose(
        configuration,
        d,
        *command,
        "--entrypoint",
        "sh",
        "sandbox",
        "-ec",
        'printf "%s:%s\\n" "$(id -u agent)" "$(id -g agent)"; stat -c "%u:%g" -- "$@"',
        "ownership",
        *paths,
    )
    owners = result.stdout.splitlines()
    if result.returncode != 0 or len(owners) != len(paths) + 1 or not all(OWNER.fullmatch(o) for o in owners):
        raise CliError(f"cannot check ownership in {d}: {result.stderr.strip() or 'unexpected owner report'}")
    owner = host_identity(env).owner
    if owners[0] != owner:
        raise CliError(f"SANDBOX_UID/SANDBOX_GID ({owner}) must match the image agent IDs ({owners[0]})")
    changed = tuple(path for path, current in zip(paths, owners[1:]) if current != owner)
    return OwnershipPlan(owner, tuple(command), changed)


def migrate_ownership(plan: OwnershipPlan, configuration: Configuration, d: Path) -> None:
    """Apply the ownership plan before starting the services."""
    if plan.changed:
        out(f"Giving persistent sandbox files to {plan.owner}...")
        if (
            compose(
                configuration,
                d,
                *plan.command,
                "--entrypoint",
                "chown",
                "sandbox",
                "-hR",
                plan.owner,
                *plan.changed,
                interactive_io=True,
            )
            != 0
        ):
            raise CliError(f"cannot change sandbox file ownership in {d}")


def remove_directory(configuration: Configuration, d: Path, image: str) -> None:
    """Delete the deployment, using its image for inaccessible files if necessary; of the checkout, only data/."""
    target = d / "data" if is_bundle_source(d) else d
    if not target.exists():
        return
    try:
        shutil.rmtree(target)
        return
    except PermissionError:
        pass
    if not image:
        raise CliError(f"cannot remove files in {target}: SANDBOX_IMAGE is missing")
    out(f"Removing files in {target} that belong to another user...")
    if (
        engine_call(
            discover_engine(configuration),
            "run",
            "--rm",
            "--user",
            "root",
            "--entrypoint",
            "find",
            "--volume",
            f"{target}:/deployment",
            image,
            "/deployment",
            "-mindepth",
            "1",
            "-delete",
        )
        != 0
    ):
        raise CliError(f"cannot remove files in {target}")
    shutil.rmtree(target)


def migrate_proxy_ownership(configuration: Configuration, d: Path, identity: HostIdentity) -> None:
    """Transfer only proxy trees whose numeric owners differ."""
    # the log folders are host folders made by init, owned like records/: only the volumes move
    paths = ("/etc/letsencrypt", "/etc/local_ca")
    command = ("run", "--rm", "--no-deps", "-T", "--user", "root", "--entrypoint")
    result = compose(configuration, d, *command, "stat", "proxy", "-c", "%u:%g", *paths)
    # the first run builds the proxy image and its progress shares stdout with the owners
    owners = [line for line in result.stdout.splitlines() if OWNER.fullmatch(line)][-len(paths) :]
    if result.returncode != 0 or len(owners) != len(paths) or not all(OWNER.fullmatch(o) for o in owners):
        raise CliError(f"cannot check proxy ownership in {d}: {result.stderr.strip() or 'unexpected owner report'}")
    changed = tuple(path for path, current in zip(paths, owners) if current != identity.owner)
    if not changed:
        return
    stopped = compose(configuration, d, "stop", "proxy")
    if stopped.returncode != 0:
        raise CliError(f"cannot stop the old proxy in {d}: {stopped.stderr.strip()}")
    if (
        compose(
            configuration,
            d,
            *command,
            "chown",
            "proxy",
            "-hR",
            identity.owner,
            *changed,
            interactive_io=True,
        )
        != 0
    ):
        raise CliError(f"cannot change proxy file ownership in {d}")
