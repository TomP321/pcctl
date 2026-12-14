"""Run a command in the sandbox container and wait for its end."""

from dataclasses import dataclass
from typing import cast

from ..common import Document
from .account_logins import sandbox_container
from .containers import HOME_IN
from .context import Launcher
from .docker import demultiplex


@dataclass(frozen=True)
class SandboxOutput:
    """A finished exec: its identifier, which exit_code() takes, and what it wrote."""

    exec_id: str
    output: str


def run_in_sandbox(state: Launcher, command: list[str], timeout_s: float) -> SandboxOutput:
    """Run a command as the agent user in the home of the sandbox container.

    Args:
        state: The launcher's state.
        command: The command and its arguments.
        timeout_s: How long Docker is waited for.

    Returns:
        The exec and its standard output and error, in the order written.
    """
    created = cast(
        Document,
        state.docker(
            "POST",
            f"/containers/{sandbox_container(state)}/exec",
            {"Cmd": command, "User": "agent", "AttachStdout": True, "AttachStderr": True, "WorkingDir": HOME_IN},
        ),
    )
    started = state.docker("POST", f"/exec/{created['Id']}/start", {"Detach": False}, timeout=timeout_s, raw=True)
    return SandboxOutput(created["Id"], demultiplex(cast(bytes, started)).decode("utf-8", "replace"))
