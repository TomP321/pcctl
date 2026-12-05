"""Session workspace roots and authenticated file responses."""

import os
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ..common import Document
from ..pcctl_api import GatewayHandler
from .context import Monitor
from .deletions import valid_session
from .records import session_tasks
from .workspace_paths import components, directory, listing, open_path, totals


class RootKind(StrEnum):
    """The origin of an accessible workspace."""

    TASK = "task"
    SESSION = "session"


@dataclass(frozen=True, slots=True)
class Root:
    """A session-owned directory."""

    name: str
    kind: RootKind
    path: Path


def record_root(state: Monitor, sid: str) -> Path:
    """Identify a non-deleted session record."""
    if not valid_session(sid) or sid in state.deleted:
        raise FileNotFoundError("no such session")
    folder = Path(state.config.sessions) / sid
    with open_path(folder / "session.json") as fd:
        if directory(fd):
            raise FileNotFoundError("no such session")
    return folder


def roots(state: Monitor, sid: str, record: Path) -> list[Root]:
    """Find task folders and only the work directory of the session's own home."""
    candidates = [
        Root(task, RootKind.TASK, state.config.tasks / task)
        for task in session_tasks(state, str(record), include_workspace=True)
    ]
    candidates.append(Root("session", RootKind.SESSION, Path(state.config.workers_src) / ("s-" + sid) / "work"))
    result = []
    for root in candidates:
        try:
            with open_path(root.path) as fd:
                if directory(fd):
                    result.append(root)
        except (OSError, ValueError):
            continue
    return result


def summary(workspaces: list[Root]) -> list[Document]:
    """Report existing workspace roots and their recursive sizes."""
    result = []
    for root in workspaces:
        try:
            with open_path(root.path) as fd:
                size, files = totals(fd)
        except (OSError, ValueError):
            continue
        result.append({"name": root.name, "kind": root.kind, "path": str(root.path), "size": size, "files": files})
    return result


def target(root: Path, relative: str) -> Path:
    """Join only validated request components to a known root."""
    return root.joinpath(*components(relative))


def send_workspace(handler: GatewayHandler, path: Path, *, record: bool = False) -> None:
    """Serve safe listings or use the gateway's regular-file response."""
    with ExitStack() as stack:
        try:
            fd = stack.enter_context(open_path(path))
            if directory(fd):
                entries = [
                    {
                        "name": name,
                        "dir": stat.S_ISDIR(mode.st_mode),
                        "size": mode.st_size if stat.S_ISREG(mode.st_mode) else None,
                    }
                    for name, mode in sorted(listing(fd))
                ]
                stream = None
            else:
                entries = []
                stream = stack.enter_context(os.fdopen(os.dup(fd), "rb"))
        except (ValueError, FileNotFoundError, NotADirectoryError):
            return handler.refuse(404, "no such session or file")
        except OSError:
            return handler.refuse(403, "cannot read file or folder")
        try:
            if stream is None:
                return handler.answer(200, {"path": str(path), "entries": entries})
            headers = {} if record else {"X-Content-Type-Options": "nosniff"}
            if not record and path.suffix.lower() != ".pdf":
                headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
            return handler.send_open_file(str(path), stream, headers)
        except OSError:
            handler.close_connection = True
