"""Deployment owner commands for browser administration."""

from __future__ import annotations

import secrets
import subprocess

from .common import CliError, out, write_file
from .configuration import Configuration
from .deployment import deployment_from_dir, read_env
from .engine import discover_engine, engine_command
from .options import AdminOptions


def cmd_admin(configuration: Configuration, args: AdminOptions) -> int:
    """Print or reset the initial administrator password."""
    d = deployment_from_dir(args.dir).path
    read_env(deployment_from_dir(args.dir))
    password = d / "secrets/admin_password"
    if not password.exists():
        raise CliError("administration service not initialized; upgrade the deployment")
    if args.reset:
        value = secrets.token_urlsafe(32)
        command = engine_command(
            discover_engine(configuration), "compose", "exec", "-T", "api", "docker-entrypoint.sh", "manage", "password"
        )
        result = subprocess.run(command, cwd=d, input=value + "\n", text=True, capture_output=True)
        if result.returncode:
            raise CliError("admin password reset failed; ensure the api service is running")
        write_file(password, value + "\n", 0o600)
    out(password.read_text().strip())
    return 0
