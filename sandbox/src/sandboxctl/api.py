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


def copy_sources(source: Path, target: Path) -> bool:
    """Copy backend sources from a checkout."""
    changed = False
    for path in source.rglob("*"):
        if path.is_file() and not any(
            part.startswith(".") or part in {"__pycache__", "tests"} for part in path.relative_to(source).parts
        ):
            destination = target / path.relative_to(source)
            contents = path.read_bytes()
            if not destination.exists() or destination.read_bytes() != contents:
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(contents)
                changed = True
    return changed


def copy_archive(target: Path) -> bool:
    """Copy backend sources from the zipapp."""
    import sys
    import zipfile

    changed = False
    with zipfile.ZipFile(sys.argv[0]) as archive:
        for name in archive.namelist():
            if name.startswith("api-source/") and not name.endswith("/"):
                destination = target / name.removeprefix("api-source/")
                contents = archive.read(name)
                if not destination.exists() or destination.read_bytes() != contents:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(contents)
                    changed = True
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
    if source.is_dir():
        changed = copy_sources(source, d / "docker/api") or changed
    else:
        changed = copy_archive(d / "docker/api") or changed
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
