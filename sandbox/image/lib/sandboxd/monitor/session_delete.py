"""Administrative session deletion and retry."""

import json
import os
import shutil
from pathlib import Path

from ..common import Document, documents
from ..records import SessionRecord
from .configuration import SESSIONS_SRC
from .context import Monitor, event, say
from .deletions import Deletion, completed, deletion_paths, record_bytes, save_deletions, valid_session
from .records import referenced_tasks, session_active, session_tasks
from .workspace_paths import directory, open_path


class DeleteError(Exception):
    """An HTTP refusal during session deletion."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def exclusive_tasks(state: Monitor, sid: str, tasks: set[str]) -> tuple[str, ...]:
    """Keep task stores referenced by any other session."""
    for root in (Path(state.config.sessions), Path(state.config.src) / SESSIONS_SRC):
        if not root.exists():
            continue
        for folder in root.iterdir():
            if folder.name != sid and folder.name not in state.deleted and valid_session(folder.name):
                tasks.difference_update(referenced_tasks(folder, strict=True))
    return tuple(sorted(tasks))


def persist(state: Monitor, sid: str, record: Deletion) -> None:
    """Publish an intent only after its atomic write succeeds."""
    deleted = {**state.deleted, sid: record}
    save_deletions(state.config, deleted)
    state.deleted = deleted


def audited(state: Monitor, sid: str) -> bool:
    """Recognize an already written audit event on retry."""
    try:
        with (Path(state.config.store) / "events.jsonl").open(encoding="utf-8") as stream:
            return any(
                entry.get("event") == "session_deleted" and entry.get("session") == sid for entry in documents(stream)
            )
    except FileNotFoundError:
        return False


def finish_deletion(state: Monitor, sid: str, record: Deletion) -> None:
    """Remove the persisted set of stores and audit a completed deletion."""
    for path in deletion_paths(state.config, sid, record.tasks):
        if path.parent == state.config.tasks:
            try:
                with open_path(path.parent) as fd:
                    shutil.rmtree(path.name, dir_fd=fd)
            except FileNotFoundError:
                if path.exists() or path.is_symlink():
                    raise
        elif path.exists():
            shutil.rmtree(path)
    if not audited(state, sid):
        event(state, "session_deleted", session=sid, key=record.key, tasks=len(record.tasks), bytes=record.bytes)
    persist(state, sid, completed(record))


def retry_deletions(state: Monitor) -> None:
    """Retry incomplete removals without restoring their records."""
    for sid, record in state.deleted.items():
        if record.pending:
            try:
                finish_deletion(state, sid, record)
            except (OSError, ValueError, RuntimeError) as error:
                say(f"sessions: cannot finish deleting {sid}: {error}")


def session_metadata(folder: Path) -> SessionRecord:
    """Read the session metadata without opening links or special files."""
    with open_path(folder / "session.json") as fd:
        if directory(fd):
            raise ValueError("unsafe record path")
        with os.fdopen(os.dup(fd), encoding="utf-8") as stream:
            return SessionRecord.read(json.load(stream))


def delete_session(state: Monitor, sid: str, key: str) -> Document:
    """Validate and permanently remove one inactive session's exclusive records."""
    if key not in state.config.admin_keys:
        raise DeleteError(403, "this key cannot delete sessions")
    if not valid_session(sid):
        raise DeleteError(400, "bad session id")
    with state.mirror_lock:
        if sid in state.deleted:
            raise DeleteError(404, "no such session")
        try:
            folder = deletion_paths(state.config, sid, ())[0]
            meta = session_metadata(folder)
            if meta.id is not None and meta.id != sid:
                raise ValueError("session id does not match folder")
            source = Path(state.config.src) / SESSIONS_SRC / sid
            if session_active(state, folder, meta):
                raise DeleteError(409, "the session is active")
            if source.is_symlink() or (source / "session.json").is_symlink():
                raise ValueError("unsafe source record path")
            if source.is_dir():
                current = session_metadata(source)
                if session_active(state, source, current):
                    raise DeleteError(409, "the session is active")
            tasks = exclusive_tasks(
                state,
                sid,
                (set(referenced_tasks(folder, strict=True)) | set(referenced_tasks(source, strict=True)))
                & (
                    set(session_tasks(state, str(folder), include_workspace=True))
                    | set(session_tasks(state, str(source), include_workspace=True))
                ),
            )
            paths = deletion_paths(state.config, sid, tasks)
            size = sum(record_bytes(path) for path in paths)
        except FileNotFoundError as error:
            raise DeleteError(404, "no such session") from error
        except (ValueError, RuntimeError) as error:
            raise DeleteError(400, "unsafe or invalid session record") from error
        except (OSError, TypeError, AttributeError, KeyError) as error:
            raise DeleteError(500, "cannot read session records") from error
        record = Deletion(tasks, key, size)
        try:
            persist(state, sid, record)
            finish_deletion(state, sid, record)
        except (OSError, ValueError, RuntimeError) as error:
            say(f"sessions: cannot delete {sid}: {error}")
            raise DeleteError(500, "cannot finish deleting session records") from error
        return {"deleted": sid, "tasks": list(tasks), "bytes": size}
