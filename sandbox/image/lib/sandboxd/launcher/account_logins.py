"""The backend's account routes: the sandbox's account status and subscription logins run in its container."""

import codecs
import contextlib
import re
import secrets as secrets_mod
import socket
import threading
import time
from functools import partial
from typing import cast

from ..common import Document
from .containers import HOME_IN
from .context import Launcher, say
from .docker import DockerError, attach_exec, demultiplex
from .login_output import device_code, first_url, plain_text
from .models import LoginSession, LoginState
from .project import main_container

# codex login drops the stored login when it starts: log in to a fresh CODEX_HOME, keep the result only on success
CODEX_LOGIN = (
    'home="$HOME/.codex"; fresh="$(mktemp -d)"; trap \'rm -rf "$fresh"; exit 143\' TERM HUP INT; '
    'cp "$home/config.toml" "$fresh/" 2>/dev/null; '
    'CODEX_HOME="$fresh" codex login --device-auth && install -m 600 "$fresh/auth.json" "$home/auth.json"; '
    'code=$?; rm -rf "$fresh"; exit $code'
)
LOGIN_COMMANDS = {
    "claude": (["sandbox-run", "claude", "auth", "login", "--claudeai"], ["BROWSER=false"]),
    "codex": (["sandbox-run", "sh", "-c", CODEX_LOGIN], []),
}
# the login's process records its id, then becomes the login: a cancel signals its whole process group
RECORD_PID = 'echo $$ > "$0"; exec "$@"'
STOP_LOGIN = (
    'pid="$(cat "$0" 2>/dev/null)"; rm -f "$0"; [ -n "$pid" ] || exit 0; '
    'pkill -TERM -g "$pid"; sleep 2; pkill -KILL -g "$pid"; exit 0'
)
FORGET_PID = 'rm -f "$0"'
LOGIN_TIMEOUT_S = 900
FORGET_AFTER_S = 600
OUTPUT_LIMIT = 65536
LOGIN_ID = re.compile(r"[0-9a-f]{16}")


def pid_file(login_id: str) -> str:
    """Name the file, in the sandbox container, where a login's process records its id.

    Args:
        login_id: The login's identifier.

    Returns:
        The path of the file.
    """
    return f"/tmp/sandbox-login-{login_id}.pid"


def run_detached(state: Launcher, script: str, login_id: str) -> None:
    """Run a shell line about a login in the sandbox container, without waiting for it.

    Args:
        state: The launcher's state.
        script: The line; $0 is the login's pid file.
        login_id: The login's identifier.
    """
    try:
        created = cast(
            Document,
            state.docker(
                "POST",
                f"/containers/{sandbox_container(state)}/exec",
                {"Cmd": ["sh", "-c", script, pid_file(login_id)], "User": "agent", "WorkingDir": HOME_IN},
            ),
        )
        state.docker("POST", f"/exec/{created['Id']}/start", {"Detach": True})
    except (DockerError, OSError, RuntimeError) as error:
        say(f"login {login_id}: could not reach the sandbox container to end the login: {error}")


def sandbox_container(state: Launcher) -> str:
    """Find the running container of the sandbox service.

    Args:
        state: The launcher's state.

    Returns:
        The container's ID.
    """
    main = main_container(state)
    if main is None:
        raise RuntimeError(f"the {state.config.main_service} service of {state.config.project} is not running")
    return main


def account_status(state: Launcher) -> Document:
    """Run `sandbox-accounts status` in the sandbox container.

    Args:
        state: The launcher's state.

    Returns:
        {"lines": [...]}, the status lines.
    """
    created = cast(
        Document,
        state.docker(
            "POST",
            f"/containers/{sandbox_container(state)}/exec",
            {
                "Cmd": ["sandbox-run", "sandbox-accounts", "status"],
                "User": "agent",
                "AttachStdout": True,
                "AttachStderr": True,
                "WorkingDir": HOME_IN,
            },
        ),
    )
    payload = cast(bytes, state.docker("POST", f"/exec/{created['Id']}/start", {"Detach": False}, timeout=60, raw=True))
    text = plain_text(demultiplex(payload).decode("utf-8", "replace"))
    return {"lines": [line.rstrip() for line in text.splitlines() if line.strip()]}


def sweep_logins(state: Launcher) -> None:
    """Cancel the logins running too long and forget the ones finished long ago.

    Args:
        state: The launcher's state.
    """
    now = time.time()
    with state.lock:
        late = [s for s in state.logins.values() if s.state is LoginState.RUNNING and now - s.started > LOGIN_TIMEOUT_S]
        for session in list(state.logins.values()):
            if session.finished is not None and now - session.finished > FORGET_AFTER_S:
                del state.logins[session.id]
    for session in late:
        say(f"login {session.id}: {session.agent} not finished within {LOGIN_TIMEOUT_S} s, cancelled")
        cancel(state, session)


def start_login(state: Launcher, agent: object) -> Document:
    """Start a subscription login in the sandbox container, with a terminal the backend reads and writes.

    Args:
        state: The launcher's state.
        agent: "claude" or "codex".

    Returns:
        {"id": ...}, the login's identifier.
    """
    if agent not in LOGIN_COMMANDS:
        raise ValueError("agent must be claude or codex")
    name = cast(str, agent)
    sweep_logins(state)
    with state.lock:
        if any(s.agent == name and s.state is LoginState.RUNNING for s in state.logins.values()):
            raise RuntimeError(f"a login of {name} is already running")
    command, environment = LOGIN_COMMANDS[name]
    login_id = secrets_mod.token_hex(8)
    created = cast(
        Document,
        state.docker(
            "POST",
            f"/containers/{sandbox_container(state)}/exec",
            {
                "Cmd": ["sh", "-c", RECORD_PID, pid_file(login_id), *command],
                "Env": environment,
                "User": "agent",
                "AttachStdin": True,
                "AttachStdout": True,
                "AttachStderr": True,
                "Tty": True,
                "ConsoleSize": [50, 400],
                "WorkingDir": HOME_IN,
            },
        ),
    )
    stream, first = attach_exec(state.config.docker, created["Id"])
    session = LoginSession(login_id, name, created["Id"], stream, time.time())
    with state.lock:
        state.logins[session.id] = session
    threading.Thread(
        target=partial(read_output, state, session, first), daemon=True, name=f"login-{session.id}"
    ).start()
    say(f"login {session.id}: {name} started")
    return {"id": session.id}


def read_output(state: Launcher, session: LoginSession, first: bytes) -> None:
    """Keep what the login writes until its end, then record how it ended.

    Args:
        state: The launcher's state.
        session: The login.
        first: What the program wrote before the stream was handed over.
    """
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    raw, chunk = "", first
    while True:
        if chunk:
            raw = (raw + decoder.decode(chunk))[-4 * OUTPUT_LIMIT :]
            text = plain_text(raw)
            with state.lock:
                session.output = text[-OUTPUT_LIMIT:]
                session.url = session.url or first_url(text)
                if session.agent == "codex":
                    session.code = session.code or device_code(text)
        try:
            chunk = session.stream.recv(4096)
        except OSError:
            break
        if not chunk:
            break
    finish(state, session)


def exit_code(state: Launcher, exec_id: str) -> int | None:
    """Read the exit status of a finished exec.

    Args:
        state: The launcher's state.
        exec_id: The exec.

    Returns:
        The status, or None when Docker does not know it yet.
    """
    for unused_attempt in range(10):
        try:
            inspected = cast(Document, state.docker("GET", f"/exec/{exec_id}/json"))
        except (OSError, DockerError):
            return None
        if not inspected.get("Running"):
            code = inspected.get("ExitCode")
            return code if isinstance(code, int) else None
        time.sleep(0.5)
    return None


def finish(state: Launcher, session: LoginSession) -> None:
    """Record the outcome of a login whose stream ended.

    Args:
        state: The launcher's state.
        session: The login.
    """
    code = exit_code(state, session.exec_id)
    with state.lock:
        session.exit = code
        if session.state is LoginState.RUNNING:
            session.state = LoginState.SUCCEEDED if code == 0 else LoginState.FAILED
            session.finished = time.time()
    close(session)
    run_detached(state, FORGET_PID, session.id)
    say(f"login {session.id}: {session.agent} {session.state} (exit {code})")


def close(session: LoginSession) -> None:
    """Close a login's stream, waking its reader.

    Args:
        session: The login.
    """
    with contextlib.suppress(OSError):
        session.stream.shutdown(socket.SHUT_RDWR)
    session.stream.close()


def cancel(state: Launcher, session: LoginSession) -> None:
    """Mark a running login cancelled and close its stream.

    Args:
        state: The launcher's state.
        session: The login.
    """
    with state.lock:
        if session.state is not LoginState.RUNNING:
            return
        session.state = LoginState.CANCELLED
        session.finished = time.time()
    close(session)
    run_detached(state, STOP_LOGIN, session.id)


def find_login(state: Launcher, login_id: str) -> LoginSession:
    """Find a login the launcher still remembers.

    Args:
        state: The launcher's state.
        login_id: Its identifier.

    Returns:
        The login.
    """
    sweep_logins(state)
    with state.lock:
        session = state.logins.get(login_id) if LOGIN_ID.fullmatch(login_id) else None
    if session is None:
        raise LookupError(f"no login {login_id}")
    return session


def login_view(state: Launcher, login_id: str) -> Document:
    """Describe a login for the backend.

    Args:
        state: The launcher's state.
        login_id: Its identifier.

    Returns:
        Its agent, state, plain output, link, Codex code and exit status.
    """
    session = find_login(state, login_id)
    with state.lock:
        return {
            "agent": session.agent,
            "state": session.state.value,
            "output": session.output,
            "url": session.url,
            "code": session.code,
            "exit": session.exit,
        }


def send_input(state: Launcher, login_id: str, text: object) -> Document:
    """Type a line into a running login, such as the code Claude shows after the approval.

    Args:
        state: The launcher's state.
        login_id: Its identifier.
        text: The line, without its end.

    Returns:
        {"ok": true}.
    """
    if not isinstance(text, str) or len(text) > 4096 or any(char < " " for char in text):
        raise ValueError("text must be one line of at most 4096 characters")
    session = find_login(state, login_id)
    if session.state is not LoginState.RUNNING:
        raise RuntimeError(f"login {login_id} is {session.state}")
    # a terminal's Enter key is a carriage return: programs in raw mode wait for it, not for a line feed
    session.stream.sendall(text.encode() + b"\r")
    return {"ok": True}


def cancel_login(state: Launcher, login_id: str) -> Document:
    """Cancel a login at the backend's request.

    Args:
        state: The launcher's state.
        login_id: Its identifier.

    Returns:
        {"ok": true}.
    """
    session = find_login(state, login_id)
    cancel(state, session)
    say(f"login {login_id}: {session.agent} cancelled")
    return {"ok": True}
