"""Read and write deployment records."""

from __future__ import annotations

import hashlib
import os
import re
import secrets as secrets_mod
from dataclasses import dataclass
from pathlib import Path

from .common import CliError, write_file
from .configuration import HostIdentity, host_identity

KEY_RE = re.compile(r"^[A-Za-z0-9_-]{24,}$")


NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")


def new_key() -> str:
    """Generate a deployment API key."""
    return "sbx_" + secrets_mod.token_urlsafe(32)


@dataclass(frozen=True)
class DeploymentSettings:
    """Settings rendered into a deployment environment."""

    name: str
    image: str
    domain: str
    resolution: str
    timezone: str
    email: str
    staging: bool
    local_ca: bool
    bind: str
    http_port: int
    https_port: int
    gpu: bool
    identity: HostIdentity

    def environment(self) -> dict[str, str]:
        """Render settings as environment variables."""
        files = ["compose.yaml", "compose.gpu.yaml"] if self.gpu else ["compose.yaml"]
        return {
            "SANDBOX_NAME": self.name,
            "SANDBOX_IMAGE": self.image,
            **self.identity.environment(),
            "SERVER_NAME": self.domain,
            "SANDBOX_RESOLUTION": self.resolution,
            "TZ": self.timezone,
            "CERTBOT_EMAIL": self.email,
            "NGINX_STAGING": "1" if self.staging else "0",
            "NGINX_USE_LOCAL_CA": "1" if self.local_ca else "0",
            "BIND_ADDRESS": self.bind,
            "HTTP_PORT": str(self.http_port),
            "HTTPS_PORT": str(self.https_port),
            "COMPOSE_FILE": ":".join(files),
        }


@dataclass(frozen=True)
class ApiKey:
    """A named deployment API key."""

    name: str
    value: str

    @property
    def digest(self) -> str:
        """Return the SHA-256 digest of the key."""
        return hashlib.sha256(self.value.encode()).hexdigest()


@dataclass(frozen=True)
class Deployment:
    """The path of a deployment."""

    path: Path


def deployment_from_dir(directory: str) -> Deployment:
    """Create a deployment value from a directory name."""
    return Deployment(Path(os.path.abspath(directory)))  # noqa: PTH100 - preserve lexical paths, not symlink targets


def keys_path(state: Deployment) -> Path:
    """Return the path of the API key list."""
    return state.path / "secrets" / "api_keys"


def read_keys(state: Deployment, *, validate: bool = False) -> dict[str, ApiKey]:
    """Read the named deployment API keys."""
    map_path = state.path / "nginx/keys/api_keys.map"
    if map_path.is_file():
        lines = map_path.read_text(encoding="utf-8").splitlines()
        if lines and lines[0] == "# Written by sandboxapi: do not edit.":
            keys = {}
            for line in lines[1:]:
                if not line or line.startswith("#"):
                    continue
                match = re.fullmatch(r'"([A-Za-z0-9_-]+)" "([A-Za-z0-9_.-]+)";', line)
                if validate and match is None:
                    raise CliError(f"{map_path}: invalid API key record")
                if match and match.group(2) != "admin-ui":
                    keys[match.group(2)] = ApiKey(match.group(2), match.group(1))
            return keys
    keys = {}
    try:
        with keys_path(state).open(encoding="utf-8") as f:
            for number, line in enumerate(f, 1):
                line = line.strip()
                if line and not line.startswith("#"):
                    name, unused_separator, key = line.partition(":")
                    if validate and (not NAME_RE.fullmatch(name) or not KEY_RE.fullmatch(key)):
                        raise CliError(f"{keys_path(state)}: invalid API key record on line {number}")
                    keys[name] = ApiKey(name, key)
    except FileNotFoundError:
        pass
    except UnicodeError as e:
        if not validate:
            raise
        raise CliError(f"{keys_path(state)}: invalid text") from e
    return keys


def preserve_restrictions(state: Deployment, keys: dict[str, ApiKey]) -> None:
    """Retain published IP rules during legacy offline file operations."""
    path = state.path / "nginx/keys/restrictions.conf"
    if not path.exists():
        return
    contents = path.read_text(encoding="utf-8")
    if not contents.startswith("# Written by sandboxapi:"):
        return
    entries = [
        f"    ~^{re.escape(name)}$ 1;\n" for name in sorted(keys) if f"    ~^{re.escape(name)}$ " not in contents
    ]
    if entries:
        for suffix in ("a", "b"):
            marker = f"map $sandbox_client_{suffix} $sandbox_allowed_{suffix} {{\n    default 0;\n"
            contents = contents.replace(marker, marker + "".join(entries), 1)
        write_file(path, contents)


def write_keys(state: Deployment, keys: dict[str, ApiKey]) -> None:
    """Write the deployment key files."""
    preserve_restrictions(state, keys)
    write_file(
        keys_path(state),
        "# name:key, managed by `sandboxctl key`. These keys open the sandbox: keep them private.\n"
        + "".join(f"{k.name}:{k.value}\n" for unused_name, k in sorted(keys.items())),
        # the api service imports it as the configured account; secrets/ (0700) keeps it private on the host
        0o644,
    )
    (state.path / "nginx").mkdir(parents=True, exist_ok=True)
    (state.path / "nginx").chmod(0o700)
    write_file(
        state.path / "nginx" / "keys" / "api_keys.map",
        "# Written by sandboxctl: do not edit.\n"
        + "".join(f'"{k.value}" "{k.name}";\n' for unused_name, k in sorted(keys.items())),
        0o644,
    )
    write_file(
        state.path / "secrets" / "gateway" / "api_keys",
        "# Written by sandboxctl: do not edit.\n"
        + "".join(f"{k.name}:sha256:{k.digest}\n" for unused_name, k in sorted(keys.items())),
        0o644,
    )
    (state.path / "secrets").chmod(0o700)
    (state.path / "secrets" / "gateway").chmod(0o755)
    prepare_proxy_keys(state)


def prepare_proxy_keys(state: Deployment) -> None:
    """Allow the proxy to read its bind mount without exposing keys on the host."""
    parent = state.path / "nginx"
    parent.chmod(0o700)
    (parent / "keys").chmod(0o755)
    (parent / "keys" / "api_keys.map").chmod(0o644)


def launcher_token(state: Deployment) -> None:
    """Ensure the deployment has a launcher token."""
    path = state.path / "secrets" / "launcher" / "token"
    if not path.exists():
        write_file(path, secrets_mod.token_urlsafe(32) + "\n", 0o644)
    (path.parent).chmod(0o755)


def control_token(state: Deployment, identity: HostIdentity) -> bool:
    """Ensure the token that opens the launcher's account routes to the api, and to nobody else.

    Args:
        state: The deployment.
        identity: The deployment's host user, who owns the token.

    Returns:
        Whether the token was created.
    """
    path = state.path / "secrets" / "control" / "token"
    if path.exists():
        return False
    owned = os.getuid() in (0, identity.uid)
    # without its owner's account the api could not read a private file: secrets/ (0700) still hides it on the host
    write_file(path, secrets_mod.token_urlsafe(32) + "\n", 0o600 if owned else 0o644)
    path.parent.chmod(0o700)
    (state.path / "secrets").chmod(0o700)
    if os.getuid() == 0:
        os.chown(path.parent, identity.uid, identity.gid)
        os.chown(path, identity.uid, identity.gid)
    return True


def env_value(raw: str) -> tuple[str, str]:
    """Split a setting into its value and optional trailing comment."""
    match = re.fullmatch(r"""(['"])(.*?)\1([ \t]*(?:#.*)?)""", raw.strip())
    if match:
        return match.group(2), match.group(3)
    value, separator, comment = raw.partition(" #")
    return value.strip(), separator + comment


def read_env(state: Deployment) -> dict[str, str]:
    """Read the deployment environment file."""
    env = {}
    try:
        with (state.path / ".env").open(encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.rstrip("\n").split("=", 1)
                    env[k.strip()] = env_value(v)[0]
    except FileNotFoundError:
        raise CliError(
            f"{state.path} is not a deployment (no .env): create it with `sandboxctl init {state.path} ...`"
        ) from None
    host_identity(env)
    return env


def edit_env(state: Deployment, values: dict[str, str]) -> None:
    """Update the deployment environment file."""
    path = state.path / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    remaining = dict(values)
    for index, line in enumerate(lines):
        key, separator, raw = line.partition("=")
        if not separator or key.strip() not in values:
            continue
        value = values[key.strip()]
        remaining.pop(key.strip(), None)
        previous, comment = env_value(raw)
        if previous != value:
            if comment.startswith("#"):
                comment = " " + comment
            lines[index] = f"{key.strip()}={value}{comment}"
    lines.extend(f"{key}={value}" for key, value in remaining.items())
    write_file(path, "\n".join(lines) + "\n")


def write_env(state: Deployment, settings: DeploymentSettings, limits: dict[str, str]) -> None:
    """Render the deployment environment file."""
    env = {**settings.environment(), **limits}
    if (state.path / ".env").exists():
        if "SANDBOX_ADMIN_KEYS" not in read_env(state):
            env["SANDBOX_ADMIN_KEYS"] = "admin,admin-ui"
        edit_env(state, env)
        return
    write_file(
        state.path / ".env",
        "# Written by sandboxctl init: settings of this deployment (no secrets here).\n"
        + "".join(f"{k}={v}\n" for k, v in env.items())
        + "SANDBOX_ADMIN_KEYS=admin,admin-ui\n",
    )


def read_accounts(state: Deployment) -> dict[str, str]:
    """Read the former account settings, secrets/accounts.env, for their move to the accounts folder."""
    vals = {}
    try:
        with (state.path / "secrets" / "accounts.env").open(encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.rstrip("\n").split("=", 1)
                    vals[k.strip()] = v.strip()
    except FileNotFoundError:
        pass
    return vals


def rename_proxy_env(state: Deployment) -> None:
    """Rename former proxy settings without disturbing other lines."""
    path = state.path / ".env"
    contents = path.read_text(encoding="utf-8")
    env = read_env(state)
    for old, new in (
        ("SANDBOX_DOMAIN", "SERVER_NAME"),
        ("STAGING", "NGINX_STAGING"),
        ("USE_LOCAL_CA", "NGINX_USE_LOCAL_CA"),
    ):
        if new in env:
            contents = re.sub(rf"(?m)^[ \t]*{old}[ \t]*=[^\n]*\n?", "", contents)
        else:
            contents = re.sub(rf"(?m)^([ \t]*){old}([ \t]*=)", rf"\g<1>{new}\g<2>", contents)
    write_file(path, contents)
