"""Install and maintain the administration service build contexts."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

from .common import CliError, out, write_file
from .configuration import HostIdentity, host_identity
from .deployment import deployment_from_dir, edit_env, read_env
from .ownership import output_directory
from .proxy import template

API_SERVICE = re.compile(r"(?m)^  api:\s*$")
RESTRICTIONS = """map $sandbox_client_a $sandbox_allowed_a {
    default 1;
    "" 0;
}
map $sandbox_client_b $sandbox_allowed_b {
    default 1;
    "" 0;
}
"""


# files of docker/api written from the templates, not from the backend's sources
TEMPLATE_FILES = frozenset({"Dockerfile", "logrotate", "docker-entrypoint.sh"})


def checkout_sources(source: Path) -> dict[str, bytes]:
    """Read the backend's sources from a checkout.

    Args:
        source: The checkout's sandbox/api folder.

    Returns:
        The contents of each source file by its relative path.
    """
    files = {}
    for path in source.rglob("*"):
        parts = path.relative_to(source).parts
        skipped = any(
            part.startswith(".") or part in {"__pycache__", "tests", "build"} or part.endswith(".egg-info")
            for part in parts
        )
        if path.is_file() and not skipped:
            files["/".join(parts)] = path.read_bytes()
    return files


def archive_sources() -> dict[str, bytes]:
    """Read the backend's sources from the running zipapp.

    Returns:
        The contents of each source file by its relative path.
    """
    import sys
    import zipfile

    with zipfile.ZipFile(sys.argv[0]) as archive:
        return {
            name[len("api-source/") :]: archive.read(name)
            for name in archive.namelist()
            if name.startswith("api-source/") and not name.endswith("/")
        }


def backend_on_path() -> None:
    """Make the backend's standard-library modules importable, from the checkout or the zipapp's api-source/."""
    import sys

    source = Path(__file__).parents[2] / "api"
    entry = str(source) if source.is_dir() else str(Path(sys.argv[0]) / "api-source")
    if entry not in sys.path:
        sys.path.append(entry)


def sync_sources(files: dict[str, bytes], target: Path) -> bool:
    """Make the build context hold exactly these sources, besides the template files.

    Args:
        files: The contents of each source file by its relative path.
        target: The deployment's docker/api folder.

    Returns:
        Whether a file was written or removed.
    """
    changed = False
    for name, contents in files.items():
        destination = target / name
        if not destination.exists() or destination.read_bytes() != contents:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(contents)
            changed = True
    # a module or migration removed from the sources must not stay in the image
    for path in sorted(target.rglob("*"), reverse=True):
        name = path.relative_to(target).as_posix()
        if path.is_file() and name not in files and name not in TEMPLATE_FILES:
            path.unlink()
            changed = True
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    return changed


def write_api(d: Path, identity: HostIdentity) -> bool:
    """Write missing secrets and synchronize the service contexts."""
    changed = False
    for name in ("postgres_password", "api_secret", "admin_password"):
        path = d / "secrets" / name
        if not path.exists():
            write_file(path, secrets.token_urlsafe(32) + "\n", 0o644)
            if os.getuid() == 0:
                os.chown(path, identity.uid, identity.gid)
            changed = True
        # the services may run as another account than sandboxctl: secrets/ (0700) keeps them private on the host
        path.chmod(0o644)
    for service in ("api", "postgres"):
        folder = d / "log" / service
        if not folder.exists():
            output_directory(folder, identity)
            changed = True
        for name in (
            ("Dockerfile", "logrotate", "docker-entrypoint.sh") if service == "api" else ("Dockerfile", "logrotate")
        ):
            path = d / "docker" / service / name
            contents = template(f"{service}/{name}")
            if not path.exists() or path.read_text() != contents:
                write_file(path, contents)
                changed = True
    source = Path(__file__).parents[2] / "api"
    files = checkout_sources(source) if source.is_dir() else archive_sources()
    changed = sync_sources(files, d / "docker/api") or changed
    restrictions = d / "nginx/keys/restrictions.conf"
    if not restrictions.exists():
        write_file(restrictions, RESTRICTIONS)
        changed = True
    legacy = d / "secrets/api_keys"
    if not legacy.exists():
        write_file(legacy, "", 0o644)
    legacy.chmod(0o644)
    (d / "secrets").chmod(0o700)
    (d / "nginx").chmod(0o700)
    if os.getuid() == 0:
        os.chown(legacy, identity.uid, identity.gid)
    # the api service rewrites the key files in these folders as the configured account
    for folder in (d / "nginx/keys", d / "secrets/gateway"):
        output_directory(folder, identity)
    return changed


def migrate_api(d: Path) -> bool:
    """Add the administration services without replacing unrelated Compose settings."""
    deployment = deployment_from_dir(str(d))
    env = read_env(deployment)
    path = d / "compose.yaml"
    contents = path.read_text()
    if not API_SERVICE.search(contents) and ("  proxy:\n" not in contents or "\nvolumes:\n" not in contents):
        return False
    changed = write_api(d, host_identity(env))
    if not API_SERVICE.search(contents):
        backup = d / "compose.yaml.before-api"
        if not backup.exists():
            write_file(backup, contents)
        reference = template("compose.yaml")
        services = reference[reference.index("  postgres:\n") : reference.index("  proxy:\n")]
        if "  proxy:\n" not in contents or "\nvolumes:\n" not in contents:
            raise CliError("Compose file lacks the generated proxy or volumes block")
        contents = contents.replace("  proxy:\n", services + "  proxy:\n", 1)
        contents = contents.replace("\nvolumes:\n", "\nvolumes:\n  postgres-data:\n", 1)
        for service in ("monitor", "proxy"):
            pattern = re.compile(rf"(?m)^  {service}:\n(?:[ \t]{{4,}}[^\n]*\n|\n(?=[ \t]{{4,}}))*")
            match = pattern.search(contents)
            if match:
                block = match.group().replace("networks: [inside]", "networks: [inside, default]")
                block = block.replace("depends_on: [sandbox, monitor]", "depends_on: [sandbox, monitor, api]")
                block = block.replace("${SANDBOX_ADMIN_KEYS-admin}", "${SANDBOX_ADMIN_KEYS-admin,admin-ui}")
                contents = contents[: match.start()] + block + contents[match.end() :]
        write_file(path, contents)
        changed = True
    if env.get("SANDBOX_ADMIN_KEYS", "admin") == "admin":
        edit_env(deployment, {"SANDBOX_ADMIN_KEYS": "admin,admin-ui"})
        changed = True
    if changed:
        out(f"Installed or updated the administration services in {d}.")
    return changed
