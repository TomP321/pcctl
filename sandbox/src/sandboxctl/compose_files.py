"""The compose files a deployment runs with (data/compose-files) and the settings they give defaults to."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .common import write_file
from .deployment import Deployment, data_path, deployment_from_dir, read_env

BASE = "compose.yaml"
LOCAL = "compose.local.yaml"
PROD = "compose.prod.yaml"
DEV = "compose.dev.yaml"
GPU = "compose.gpu.yaml"
GPU_CDI = "compose.gpu-cdi.yaml"
LIST = "compose-files"
# the settings .env always holds; every other one has its default in the compose files
OWN_SETTINGS = (
    "SANDBOX_USER",
    "SANDBOX_GROUP",
    "SANDBOX_UID",
    "SANDBOX_GID",
    "SERVER_NAME",
    "CERTBOT_EMAIL",
    "NGINX_STAGING",
    "NGINX_USE_LOCAL_CA",
)
REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?)([-?])([^}]*))?\}")


@dataclass(frozen=True)
class Default:
    """How the compose files fill a setting that .env does not give."""

    value: str | None
    empty_is_unset: bool


def compose_defaults(texts: Iterable[str]) -> dict[str, Default]:
    """Read the defaults of the settings the compose files use, later files winning as with -f.

    Args:
        texts: The compose files' contents, in -f order.

    Returns:
        Each setting's default; a None value when it has none or is required (${VAR:?...}).
    """
    defaults: dict[str, Default] = {}
    for text in texts:
        for name, colon, operator, value in REFERENCE.findall(text):
            default = Default(value if operator == "-" else None, colon == ":")
            if name not in defaults or default.value is not None:
                defaults[name] = default
    return defaults


def listed_files(d: Path) -> list[str]:
    """Name the compose files of a deployment.

    Args:
        d: The deployment directory.

    Returns:
        The lines of data/compose-files; else a former COMPOSE_FILE of .env; else compose.yaml and
        compose.local.yaml.
    """
    path = data_path(d) / LIST
    if path.is_file():
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    former = read_env(deployment_from_dir(str(d))).get("COMPOSE_FILE")
    if former:
        return [name for name in former.split(":") if name]
    return [BASE, LOCAL] if (d / LOCAL).is_file() or not (d / BASE).is_file() else [BASE]


def write_compose_files(d: Path, files: Iterable[str]) -> None:
    """Record the compose files of a deployment in data/compose-files.

    Args:
        d: The deployment directory.
        files: Their names, in -f order.
    """
    write_file(d / "data" / LIST, "".join(f"{name}\n" for name in files))


def compose_arguments(d: Path) -> list[str]:
    """Build the -f options of docker compose for a deployment.

    Args:
        d: The deployment directory.

    Returns:
        -f and a file name, for each compose file.
    """
    return [option for name in listed_files(d) for option in ("-f", name)]


def command_line(d: Path) -> str:
    """Spell the docker compose command of a deployment, for the messages that tell what to run.

    Args:
        d: The deployment directory.

    Returns:
        docker compose with its -f options.
    """
    return " ".join(["docker", "compose", *compose_arguments(d)])


def file_defaults(d: Path, files: Iterable[str]) -> dict[str, Default]:
    """Read the defaults of the given compose files of a deployment, those that exist.

    Args:
        d: The deployment directory.
        files: The compose files' names.

    Returns:
        Each setting's default.
    """
    return compose_defaults((d / name).read_text(encoding="utf-8") for name in files if (d / name).is_file())


def deployment_settings(state: Deployment) -> dict[str, str]:
    """Read the settings a deployment runs with: .env over the defaults of its compose files.

    Args:
        state: The deployment.

    Returns:
        Every setting with a value.
    """
    env = read_env(state)
    defaults = file_defaults(state.path, listed_files(state.path))
    values = {name: default.value for name, default in defaults.items() if default.value is not None}
    for name, value in env.items():
        default = defaults.get(name)
        if value or default is None or not default.empty_is_unset or default.value is None:
            values[name] = value
    return values


def differs(name: str, value: str, defaults: Mapping[str, Default], known: Mapping[str, Default]) -> bool:
    """Tell whether .env must hold a setting for the deployment to run with this value.

    Args:
        name: The setting.
        value: Its value.
        defaults: The defaults of the deployment's compose files.
        known: The defaults of every compose file of the folder, the bundle's included.

    Returns:
        False when the compose files give the same value without it, or when none of the deployment's uses it.
    """
    default = defaults.get(name)
    if default is None:
        return name not in known
    if default.value is None:
        return True
    return value != default.value and not (value == "" and default.empty_is_unset)


def known_defaults(d: Path) -> dict[str, Default]:
    """Read the defaults of every compose file of a deployment folder.

    Args:
        d: The deployment directory.

    Returns:
        Each setting's default.
    """
    return file_defaults(d, sorted(path.name for path in d.glob("compose*.yaml")))


def chosen_files(*, loopback: bool, gpu: str | None) -> list[str]:
    """Choose the compose files of a deployment.

    Args:
        loopback: Whether the proxy listens on this machine only (compose.local.yaml) or on every address.
        gpu: nvidia, cdi or None: how Docker hands out the NVIDIA card.

    Returns:
        Their names, in -f order.
    """
    files = [BASE, LOCAL if loopback else PROD]
    if gpu:
        files.append(GPU_CDI if gpu == "cdi" else GPU)
    return files


def is_loopback(address: str) -> bool:
    """Tell whether an address the proxy listens on is this machine's only.

    Args:
        address: BIND_ADDRESS.

    Returns:
        Whether it is a loopback address.
    """
    return address.startswith("127.") or address in ("localhost", "::1")
