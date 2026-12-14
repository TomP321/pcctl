"""The backend's logout route: the agent's own logout in the sandbox container, then its login files removed."""

from typing import cast

from ..common import Document
from .account_logins import exit_code, sandbox_container
from .containers import HOME_IN
from .context import Launcher, say
from .docker import DockerError
from .logins import forget_login
from .models import LoginState

LOGOUT_COMMANDS = {
    "claude": ["sandbox-run", "claude", "auth", "logout"],
    "codex": ["sandbox-run", "codex", "logout"],
}
LOGOUT_TIMEOUT_S = 30


def run_logout(state: Launcher, agent: str) -> None:
    """Run the agent's own logout in the sandbox container and wait for its end.

    Args:
        state: The launcher's state.
        agent: A name of LOGOUT_COMMANDS.
    """
    created = cast(
        Document,
        state.docker(
            "POST",
            f"/containers/{sandbox_container(state)}/exec",
            {
                "Cmd": LOGOUT_COMMANDS[agent],
                "User": "agent",
                "AttachStdout": True,
                "AttachStderr": True,
                "WorkingDir": HOME_IN,
            },
        ),
    )
    state.docker("POST", f"/exec/{created['Id']}/start", {"Detach": False}, timeout=LOGOUT_TIMEOUT_S, raw=True)
    code = exit_code(state, created["Id"])
    if code != 0:
        raise RuntimeError(f"exit {code}")


def log_out(state: Launcher, agent: object) -> Document:
    """Forget an agent's subscription login: in the sandbox home and in every worker home.

    Args:
        state: The launcher's state.
        agent: "claude" or "codex".

    Returns:
        {"ok": true}.
    """
    if agent not in LOGOUT_COMMANDS:
        raise ValueError("agent must be claude or codex")
    name = cast(str, agent)
    with state.lock:
        if any(s.agent == name and s.state is LoginState.RUNNING for s in state.logins.values()):
            raise RuntimeError(f"a login of {name} is running")
    try:
        run_logout(state, name)
    except (DockerError, OSError, RuntimeError) as error:
        # forget_login() below removes the files all the same: a stopped sandbox container keeps no login
        say(f"logout {name}: its own logout did not end well in the sandbox container ({error})")
    removed = forget_login(state, name)
    say(f"logout {name}: {removed} stored login files removed")
    return {"ok": True}
