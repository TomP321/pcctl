"""Resolve init options from a deployment environment, into the settings init writes."""

from __future__ import annotations

from dataclasses import dataclass

from .accounts import LOGIN_METHODS
from .common import CliError
from .compose_files import GPU, GPU_CDI
from .configuration import HostIdentity
from .options import InitOptions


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
    identity: HostIdentity

    def environment(self) -> dict[str, str]:
        """Render settings as environment variables."""
        return {
            **self.identity.environment(),
            "SERVER_NAME": self.domain,
            "CERTBOT_EMAIL": self.email,
            "NGINX_STAGING": "1" if self.staging else "0",
            "NGINX_USE_LOCAL_CA": "1" if self.local_ca else "0",
            "SANDBOX_NAME": self.name,
            "SANDBOX_IMAGE": self.image,
            "SANDBOX_RESOLUTION": self.resolution,
            "TZ": self.timezone,
            "BIND_ADDRESS": self.bind,
            "HTTP_PORT": str(self.http_port),
            "HTTPS_PORT": str(self.https_port),
        }


def env_port(env: dict[str, str], key: str) -> int | None:
    """Read an optional port with a reported validation error."""
    value = env.get(key)
    if not value:
        return None
    try:
        port = int(value)
    except ValueError:
        raise CliError(f"{key} must be a port number") from None
    if not 1 <= port <= 65535:
        raise CliError(f"{key} must be a port number between 1 and 65535")
    return port


def merge_options(args: InitOptions, env: dict[str, str], files: list[str]) -> None:
    """Fill options not supplied on the command line from .env and the deployment's compose files."""
    args.domain = args.domain or (None if args.local else env.get("SERVER_NAME"))
    args.email = args.email or env.get("CERTBOT_EMAIL")
    args.image = args.image or env.get("SANDBOX_IMAGE")
    args.name = args.name or env.get("SANDBOX_NAME")
    args.gpu = args.gpu or any(name in (GPU, GPU_CDI) for name in [*files, *env.get("COMPOSE_FILE", "").split(":")])
    args.local_ca = args.local_ca or env.get("NGINX_USE_LOCAL_CA") == "1"
    args.staging = args.staging or env.get("NGINX_STAGING") == "1"
    args.resolution = args.resolution or env.get("SANDBOX_RESOLUTION")
    args.tz = args.tz or env.get("TZ")
    args.bind = args.bind or (None if args.local else env.get("BIND_ADDRESS"))
    args.http_port = args.http_port if args.http_port is not None else env_port(env, "HTTP_PORT")
    args.https_port = args.https_port if args.https_port is not None else env_port(env, "HTTPS_PORT")
    for key in ("CLAUDE_LOGIN", "CODEX_LOGIN"):
        if env.get(key) and env[key] not in LOGIN_METHODS:
            raise CliError(f"{key} must be one of {', '.join(LOGIN_METHODS)}")
