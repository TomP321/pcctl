"""Run price updates in the administration service."""

from __future__ import annotations

import shutil

from .common import CliError
from .compose_files import deployment_settings
from .configuration import Configuration
from .deployment import deployment_from_dir
from .engine import compose
from .options import PricesOptions


def cmd_prices(configuration: Configuration, args: PricesOptions) -> int:
    """Forward the command to manage in the running API container."""
    deployment = deployment_from_dir(args.dir)
    deployment_settings(deployment)
    directory = deployment.path
    if shutil.which("docker") or shutil.which("podman") or configuration.environ.get("SANDBOX_DOCKER"):
        running = compose(configuration, directory, "ps", "--status", "running", "--services", "api")
        if running.returncode == 0 and "api" in running.stdout.split():
            command = ["exec", "-T", "api", "docker-entrypoint.sh", "manage", "prices"]
            if args.dry_run:
                command.append("--dry-run")
            return compose(configuration, directory, *command, interactive_io=True)
    raise CliError("start the deployment first to update prices")
