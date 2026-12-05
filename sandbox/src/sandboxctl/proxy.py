"""Render and migrate the deployment's reverse proxy."""

from __future__ import annotations

import re
import shutil
from importlib import resources
from pathlib import Path

from .common import CliError, out, write_file
from .configuration import Configuration, HostIdentity, host_identity
from .deployment import deployment_from_dir, prepare_proxy_keys, read_env, rename_proxy_env
from .ownership import output_directory

PROXY_IMAGE = "jonasal/nginx-certbot:6.2.0-nginx1.31.9-alpine"
PROXY_SERVICE = re.compile(r"(?m)^  proxy:\n(?:[ \t]{4,}[^\n]*\n|\n(?=[ \t]{4,}))*")
PROXY_BUILD = re.compile(r"(?m)^    build:[^\n]*\n(?:[ \t]{6,}[^\n]*\n)*")
PROXY_FILES = (
    "Dockerfile",
    "nginx.conf",
    "nginx.conf.template",
    "routes/sandbox.conf",
    "routes/monitor.conf",
    "routes/admin.conf",
    "routes/api.conf",
    "watch-keys.sh",
    "README.md",
    "logrotate",
)


def template(name: str) -> str:
    """Read a packaged deployment template."""
    resource = resources.files("sandboxctl.templates")
    for part in name.split("/"):
        resource = resource.joinpath(part)
    return resource.read_text(encoding="utf-8")


def proxy_contents(name: str) -> str:
    """Render one proxy build context file."""
    contents = template(f"nginx/{name}")
    return contents % {"proxy_image": PROXY_IMAGE} if name == "Dockerfile" else contents


def refresh_admin(d: Path) -> bool:
    """Synchronize the packaged static bundle without retaining stale assets."""
    target = d / "docker/nginx/admin"
    bundle = resources.files("sandboxctl.templates").joinpath("nginx").joinpath("admin")
    if not bundle.joinpath("index.html").is_file():
        raise CliError("missing admin bundle: run make admin")
    files: dict[str, bytes] = {}
    for entry in bundle.iterdir():
        if entry.is_file():
            files[entry.name] = entry.read_bytes()
        elif entry.name == "assets":
            files.update({"assets/" + asset.name: asset.read_bytes() for asset in entry.iterdir() if asset.is_file()})
    existing = {str(path.relative_to(target)): path.read_bytes() for path in target.rglob("*") if path.is_file()}
    if files == existing:
        return False
    if target.exists():
        shutil.rmtree(target)
    for name, contents in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    return True


def write_proxy(d: Path, identity: HostIdentity) -> None:
    """Write the build context and create the proxy log directories."""
    for name in PROXY_FILES:
        write_file(d / "docker" / "nginx" / name, proxy_contents(name))
    refresh_admin(d)
    create_proxy_logs(d, identity)


def create_proxy_logs(d: Path, identity: HostIdentity) -> None:
    """Create missing proxy log directories without touching existing owners."""
    for folder in ("log/nginx", "log/letsencrypt"):
        if not (d / folder).is_dir():
            output_directory(d / folder, identity)


def replace_with_backup(path: Path, contents: str) -> bool:
    """Update a generated file, retaining the original before migration."""
    if path.exists():
        previous = path.read_text(encoding="utf-8")
        if previous == contents:
            return False
        backup = path.with_name(path.name + ".before-host-user")
        if not backup.exists():
            write_file(backup, previous)
    write_file(path, contents)
    return True


def migrate_host_user(d: Path, contents: str, service: re.Match[str], replacement: str) -> bool:
    """Update a generated proxy context and its Compose build block."""
    build = PROXY_BUILD.search(replacement)
    current = PROXY_BUILD.search(service.group())
    if build is None or current is None:
        raise CliError("missing proxy build block")
    changed = refresh_admin(d)
    for name in PROXY_FILES:
        changed = replace_with_backup(d / "docker/nginx" / name, proxy_contents(name)) or changed
    updated = (
        contents[: service.start() + current.start()] + build.group() + contents[service.start() + current.end() :]
    )
    changed = replace_with_backup(d / "compose.yaml", updated) or changed
    if changed:
        out(f"Migrated the proxy host user in {d} (replaced files saved with .before-host-user).")
    return changed


def migrate_proxy(configuration: Configuration, d: Path) -> bool:
    """Move an old generated proxy service to the current layout."""
    compose_path = d / "compose.yaml"
    contents = compose_path.read_text(encoding="utf-8")
    service = PROXY_SERVICE.search(contents)
    if service is None:
        return False
    replacement = PROXY_SERVICE.search(template("compose.yaml"))
    if replacement is None:
        raise CliError("missing proxy service in template")
    deployment = deployment_from_dir(str(d))
    identity = host_identity(read_env(deployment))
    if "nginx/user_conf.d" not in service.group():
        create_proxy_logs(d, identity)
        return migrate_host_user(d, contents, service, replacement.group())
    backup = d / "compose.yaml.before-proxy"
    if not backup.exists():
        write_file(backup, contents)
    write_proxy(d, identity)
    rename_proxy_env(deployment)
    prepare_proxy_keys(deployment)
    previous_config = d / "nginx" / "user_conf.d"
    if previous_config.exists():
        shutil.rmtree(previous_config)
    ignore = d / ".gitignore"
    patterns = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    if "log/" not in patterns.splitlines():
        write_file(ignore, patterns.rstrip("\n") + ("\n" if patterns else "") + "log/\n")
    write_file(compose_path, contents[: service.start()] + replacement.group() + contents[service.end() :])
    out(f"Migrated the reverse proxy in {d} to docker/nginx (previous Compose file: {backup.name}).")
    return True
