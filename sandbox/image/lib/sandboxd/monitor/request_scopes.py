"""Which record stores and periods the request log reads: every container's, or those of one session."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from ..records import SessionRecord
from .context import Monitor
from .records import all_stores, session_active, session_tasks

MAIN = "main"


@dataclass(frozen=True, slots=True)
class Scope:
    """One container's record store and the period of it to read."""

    machine: str
    store: str
    since: float | None
    until: float | None


def all_scopes(state: Monitor, since: float | None, until: float | None, machine: str | None = None) -> list[Scope]:
    """Select every container's store, or one container's.

    Args:
        state: The monitor's state.
        since: The period's start, if any.
        until: Its end, if any.
        machine: Only this machine (MAIN, or a worker's identifier), if given.

    Returns:
        A scope for the sandbox and for each container that was not deleted.
    """
    scopes = []
    for index, store in enumerate(all_stores(state)):
        name = MAIN if index == 0 else Path(store).name
        if not machine or name == machine:
            scopes.append(Scope(name, store, since, until))
    return scopes


def session_scopes(state: Monitor, folder: Path, since: float | None, until: float | None) -> list[Scope]:
    """Select what one session did: its own container and those of its tasks.

    Args:
        state: The monitor's state.
        folder: The session's folder.
        since: The period's start, if any.
        until: Its end, if any.

    Returns:
        The session's container or, for a session without one, the sandbox while it ran; then each task's.

    Raises:
        FileNotFoundError: The session does not exist or was deleted.
        ValueError: Its session.json is not a session's.
    """
    if folder.name in state.deleted or folder.is_symlink():
        raise FileNotFoundError(folder)
    document = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("invalid session metadata")
    meta = SessionRecord.read(document)
    workers = Path(state.config.workers_store)
    tasks = [Scope(task, str(workers / task), since, until) for task in session_tasks(state, str(folder))]
    own = workers / f"s-{meta.id or folder.name}"
    if own.is_dir():
        return [Scope(own.name, str(own), since, until), *tasks]
    started = meta.started or meta.last or time.time()
    running = not meta.ended and session_active(state, folder, meta)
    ended = time.time() if running else (meta.ended or meta.last or started)
    # the sandbox is shared: only what happened in it while the session ran is taken as the session's
    first = started - 2 if since is None else max(since, started - 2)
    last = ended + 2 if until is None else min(until, ended + 2)
    return [Scope(MAIN, state.config.store, first, last), *tasks]
