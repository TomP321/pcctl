"""The backend's limits route: Claude Code and Codex asked for their subscription limits in the sandbox container."""

from ..common import Document
from .account_status import report_of
from .context import Launcher
from .login_output import plain_text
from .sandbox_exec import run_in_sandbox

REFRESH_COMMAND = ["sandbox-run", "sandbox-limits", "refresh"]
REFRESH_TIMEOUT_S = 90


def refresh_limits(state: Launcher) -> Document:
    """Run `sandbox-limits refresh` in the sandbox container, which records what the agents answer.

    Args:
        state: The launcher's state.

    Returns:
        {"agents": {name: {"windows": {...}, "error": a sentence or null}}}.
    """
    finished = run_in_sandbox(state, REFRESH_COMMAND, REFRESH_TIMEOUT_S)
    report = report_of([line.strip() for line in plain_text(finished.output).splitlines()])
    if report is None or not isinstance(report.get("agents"), dict):
        raise RuntimeError("sandbox-limits refresh gave no report in the sandbox container")
    return {"agents": report["agents"]}
