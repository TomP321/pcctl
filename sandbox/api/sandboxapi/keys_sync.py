"""Publish enabled MCP keys for existing consumers."""

import fcntl
import hashlib
import os
import re
import secrets
import tempfile
import time
from ipaddress import ip_network
from pathlib import Path

from sqlmodel import Session, select

from .audit import record
from .configuration import Settings
from .models.api_key import ApiKey
from .models.audit import Initialization
from .models.user import User
from .security.passwords import hash_password

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
KEY = re.compile(r"[A-Za-z0-9_-]{24,}")


def new_key() -> str:
    """Generate a program credential."""
    return "sbx_" + secrets.token_urlsafe(32)


def validate_key(key: ApiKey) -> None:
    """Validate values before publishing them as configuration."""
    if not NAME.fullmatch(key.name) or not KEY.fullmatch(key.value):
        raise ValueError("Invalid key name or value")
    if not isinstance(key.scopes, list) or not key.scopes or set(key.scopes) - {"api", "mcp"}:
        raise ValueError("Scopes must be api or mcp")
    if not isinstance(key.allowed_ips, list) or any(not isinstance(ip, str) for ip in key.allowed_ips):
        raise ValueError("Allowed IPs must be a JSON list of networks")
    key.allowed_ips = sorted({str(ip_network(ip, strict=False)) for ip in key.allowed_ips})


def replace(path: Path, contents: str) -> bool:
    """Replace a file atomically only if its contents changed."""
    if path.exists() and path.read_text() == contents:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(0o644)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def sync_keys(config: Settings, session: Session) -> bool:
    """Publish gateway digests, nginx keys and network restrictions."""
    config.nginx_keys.parent.mkdir(parents=True, exist_ok=True)
    with (config.nginx_keys.parent / "keys.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        session.expire_all()
        return publish_keys(config, session)


def publish_keys(config: Settings, session: Session) -> bool:
    """Render and replace the three consumer files under the publication lock."""
    keys = sorted(
        (key for key in session.exec(select(ApiKey)).all() if key.enabled and "mcp" in key.scopes),
        key=lambda key: key.name,
    )
    for key in keys:
        validate_key(key)
    header = "# Written by sandboxapi: do not edit.\n"
    gateway = header + "".join(f"{key.name}:sha256:{hashlib.sha256(key.value.encode()).hexdigest()}\n" for key in keys)
    nginx = header + "".join(f'"{key.value}" "{key.name}";\n' for key in keys)
    restrictions = header
    entries = []
    for index, key in enumerate(keys):
        if key.allowed_ips:
            variable = f"$sandbox_network_{index}"
            restrictions += f"geo {variable} {{\n    default 0;\n"
            restrictions += "".join(f"    {network} 1;\n" for network in key.allowed_ips) + "}\n"
            entries.append(f"    ~^{re.escape(key.name)}$ {variable};\n")
        else:
            entries.append(f"    ~^{re.escape(key.name)}$ 1;\n")
    for suffix in ("a", "b"):
        restrictions += f"map $sandbox_client_{suffix} $sandbox_allowed_{suffix} {{\n    default 0;\n"
        restrictions += "".join(entries) + "}\n"
    changed = replace(config.gateway_keys, gateway)
    changed = replace(config.nginx_keys.with_name("restrictions.conf"), restrictions) or changed
    return replace(config.nginx_keys, nginx) or changed


def legacy_records(config: Settings) -> dict[str, str]:
    """Recover clear-text keys corresponding to the old gateway records."""
    candidates: dict[str, str] = {}
    if config.legacy_keys.exists():
        for line in config.legacy_keys.read_text().splitlines():
            name, separator, value = line.partition(":")
            if separator and not name.startswith("#"):
                candidates[name] = value
    if config.nginx_keys.exists():
        for line in config.nginx_keys.read_text().splitlines():
            match = re.fullmatch(r'"([A-Za-z0-9_-]+)" "([A-Za-z0-9_.-]+)";', line)
            if match:
                candidates[match.group(2)] = match.group(1)
    if not config.gateway_keys.exists():
        return candidates
    records: dict[str, str] = {}
    for line in config.gateway_keys.read_text().splitlines():
        name, separator, value = line.partition(":")
        if not separator or name.startswith("#"):
            continue
        if value.startswith("sha256:"):
            clear = candidates.get(name, "")
            if not clear or "sha256:" + hashlib.sha256(clear.encode()).hexdigest() != value:
                raise ValueError(f"No matching clear-text credential for gateway key {name}")
            value = clear
        records[name] = value
    return records


def initialize(config: Settings, session: Session) -> None:
    """Import legacy credentials exactly once and provision the initial admin."""
    if session.get(Initialization, "initial") is None:
        now = int(time.time())
        for name, value in legacy_records(config).items():
            if name.lower() == "admin-ui":
                continue
            if session.exec(select(ApiKey).where(ApiKey.name == name)).first() is None:
                key = ApiKey(name=name, value=value, created=now)
                validate_key(key)
                session.add(key)
                record(session, "init", "key.created", name, "")
        if session.exec(select(ApiKey).where(ApiKey.name == "admin-ui")).first() is None:
            session.add(ApiKey(name="admin-ui", value=new_key(), created=now))
            record(session, "init", "key.created", "admin-ui", "")
        if session.exec(select(User).where(User.username == "admin")).first() is None:
            session.add(
                User(
                    username="admin",
                    password_hash=hash_password(config.admin_password.read_text().strip()),
                    created=now,
                )
            )
            record(session, "init", "user.created", "admin", "")
        session.add(Initialization(name="initial"))
        session.commit()
    sync_keys(config, session)
