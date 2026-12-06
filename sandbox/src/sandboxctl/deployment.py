"""Read and write deployment records: the data folder, the API keys and .env."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .bundle import backend_on_path
from .common import CliError, write_file
from .configuration import host_identity

KEY_RE = re.compile(r"^[A-Za-z0-9_-]{24,}$")


NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")


def new_key() -> str:
    """Generate a deployment API key."""
    backend_on_path()
    from sandboxapi.key_files import new_key as generate

    return generate()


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


def data_path(d: Path) -> Path:
    """Name the folder of a deployment's runtime state.

    Args:
        d: The deployment directory.

    Returns:
        DIR/data; DIR itself for a deployment not yet moved to that layout (secrets/ at the top).
    """
    return d if (d / "secrets").is_dir() and not (d / "data").is_dir() else d / "data"


def keys_path(state: Deployment) -> Path:
    """Return the path of the API key list."""
    return data_path(state.path) / "secrets" / "api_keys"


def read_keys(state: Deployment, *, validate: bool = False) -> dict[str, ApiKey]:
    """Read the named deployment API keys."""
    backend_on_path()
    from sandboxapi.key_files import key_lines

    map_path = data_path(state.path) / "nginx/keys/api_keys.map"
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
        for number, name, key in key_lines(keys_path(state).read_text(encoding="utf-8")):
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
    path = data_path(state.path) / "nginx/keys/restrictions.conf"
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
    backend_on_path()
    from sandboxapi.key_files import key_files

    data = data_path(state.path)
    # a key folder made by the bootstrap may be open to the api's account: only a new one gets 0755
    new = [folder for folder in ("secrets/gateway", "nginx/keys") if not (data / folder).exists()]
    preserve_restrictions(state, keys)
    for relative, text in key_files({name: key.value for name, key in keys.items()}).items():
        # the api service imports the clear list as the configured account; secrets/ (0700) keeps it private
        write_file(data / relative, text, 0o644)
    for folder in new:
        (data / folder).chmod(0o755)
    # the proxy's account reads the bind mount, the host's other users cannot reach it through nginx/
    (data / "secrets").chmod(0o700)
    (data / "nginx").chmod(0o700)


def env_value(raw: str) -> tuple[str, str]:
    """Split a setting into its value and optional trailing comment."""
    match = re.fullmatch(r"""(['"])(.*?)\1([ \t]*(?:#.*)?)""", raw.strip())
    if match:
        return match.group(2), match.group(3)
    value, separator, comment = raw.partition(" #")
    return value.strip(), separator + comment


def read_env(state: Deployment) -> dict[str, str]:
    """Read the values written in the deployment's .env, which a folder with compose.yaml may lack."""
    env = {}
    try:
        with (state.path / ".env").open(encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.rstrip("\n").split("=", 1)
                    env[k.strip()] = env_value(v)[0]
    except FileNotFoundError:
        if not (state.path / "compose.yaml").is_file():
            raise CliError(
                f"{state.path} is not a deployment (no .env, no compose.yaml): create it with "
                f"`sandboxctl init {state.path} ...`"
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


def drop_env(state: Deployment, names: list[str]) -> None:
    """Remove settings from the deployment environment file, so that the compose files' defaults apply.

    Args:
        state: The deployment.
        names: The settings.
    """
    path = state.path / ".env"
    if not path.is_file():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if line.partition("=")[0].strip() not in names or "=" not in line]
    if kept != lines:
        write_file(path, "\n".join(kept) + "\n")


def read_accounts(state: Deployment) -> dict[str, str]:
    """Read the former account settings, secrets/accounts.env, for their move to the accounts folder."""
    vals = {}
    try:
        with (data_path(state.path) / "secrets" / "accounts.env").open(encoding="utf-8") as f:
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
    if contents != path.read_text(encoding="utf-8"):
        write_file(path, contents)
