"""The launcher's account status route: what the sandbox reports about the agents' logins, and its deployment."""

import json
from typing import cast

from ..common import Document
from .account_logins import sandbox_container
from .containers import HOME_IN
from .context import Launcher
from .docker import demultiplex
from .login_output import plain_text
from .project import main_listing

COMPOSE_FILES = "com.docker.compose.project.config_files"
COMPOSE_FOLDER = "com.docker.compose.project.working_dir"


def report_of(lines: list[str]) -> Document | None:
    """Find the JSON report among the lines `sandbox-accounts status --json` printed.

    Args:
        lines: Its output; an image older than the report prints only plain lines.

    Returns:
        The report, or None when there is none.
    """
    for line in reversed(lines):
        if line.startswith("{"):
            try:
                found = json.loads(line)
            except ValueError:
                continue
            if isinstance(found, dict):
                return found
    return None


def deployment(state: Launcher) -> Document:
    """Describe how the sandbox runs: its image and the Compose files and folder that started it.

    Args:
        state: The launcher's state.

    Returns:
        {"image", "compose_files", "folder"}, each null when unknown.
    """
    found = main_listing(state) or {}
    labels = cast(dict[str, str], found.get("Labels") or {})
    files = labels.get(COMPOSE_FILES)
    return {
        "image": found.get("Image"),
        "compose_files": files.split(",") if files else None,
        "folder": labels.get(COMPOSE_FOLDER),
    }


def account_status(state: Launcher) -> Document:
    """Run `sandbox-accounts status --json` in the sandbox container.

    Args:
        state: The launcher's state.

    Returns:
        {"lines": [...], "report": {...} or null, "deployment": {...}}.
    """
    created = cast(
        Document,
        state.docker(
            "POST",
            f"/containers/{sandbox_container(state)}/exec",
            {
                "Cmd": ["sandbox-run", "sandbox-accounts", "status", "--json"],
                "User": "agent",
                "AttachStdout": True,
                "AttachStderr": True,
                "WorkingDir": HOME_IN,
            },
        ),
    )
    payload = cast(bytes, state.docker("POST", f"/exec/{created['Id']}/start", {"Detach": False}, timeout=60, raw=True))
    text = plain_text(demultiplex(payload).decode("utf-8", "replace"))
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    report = report_of(lines)
    shown = report.get("lines") if report else None
    return {
        "lines": [str(line) for line in shown] if isinstance(shown, list) else lines,
        "report": report,
        "deployment": deployment(state),
    }
