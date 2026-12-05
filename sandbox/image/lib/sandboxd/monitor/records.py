"""Persistent record types and readers."""

import json
import os
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

from ..common import Document, documents
from ..records import SessionRecord, TaskState
from .configuration import (
    BUSY_MAX,
    TASK_ID,
)
from .context import Monitor
from .deletions import deleted_machines
from .workspace_paths import directory, open_path


def all_stores(state: Monitor) -> list[str]:
    """List all mirrored record stores."""
    excluded = deleted_machines(state.deleted)
    try:
        return [state.config.store] + [
            str(Path(state.config.workers_store) / n)
            for n in sorted([entry.name for entry in Path(state.config.workers_store).iterdir()])
            if n not in excluded
        ]
    except OSError:
        return [state.config.store]


def daily_lines(folder: str, name: str, since: float | None) -> Iterator[Document]:
    """Read daily record files within the requested period."""
    try:
        names = sorted(n for n in [entry.name for entry in Path(folder).iterdir()] if n.endswith(".jsonl"))
    except OSError:
        return
    first = time.strftime(f"{name}-%Y%m%d.jsonl", time.localtime(since - 86400)) if since else ""
    for n in names:
        if n < first:
            continue
        try:
            with (Path(folder) / n).open(encoding="utf-8", errors="replace") as f:
                for e in documents(f):
                    if isinstance(e.get("t"), (int, float)):
                        yield e
        except FileNotFoundError:
            continue


def stored_lines(
    state: Monitor, name: str, since: float | None = None, stores: Sequence[str] | None = None
) -> Iterator[Document]:
    """Read merged stored records in timestamp order."""
    excluded_machines = deleted_machines(state.deleted)
    excluded = {str(Path(state.config.workers_store) / name) for name in excluded_machines}
    stores = all_stores(state) if stores is None else [store for store in stores if store not in excluded]
    if len(stores) == 1:
        entries = daily_lines(str(Path(stores[0]) / name), name, since)
    else:
        entries = iter(
            sorted((e for st in stores for e in daily_lines(str(Path(st) / name), name, since)), key=lambda e: e["t"])
        )
    yield from (entry for entry in entries if str(entry.get("task")) not in excluded_machines)


def worker_state(state: Monitor, tid: str) -> TaskState:
    """Read the persistent worker state."""
    try:
        with (Path(state.config.workers_src) / ".launcher" / (tid + ".json")).open(encoding="utf-8") as f:
            return TaskState.read(json.load(f))
    except (OSError, ValueError, TypeError, AttributeError):
        return TaskState.read({})


def referenced_tasks(folder: Path, *, strict: bool = False) -> list[str]:
    """Find task IDs from task calls, not arbitrary message or listing text."""
    try:
        transcript = folder / "log/transcript.jsonl"
        with open_path(transcript) as fd, os.fdopen(os.dup(fd), encoding="utf-8", errors="replace") as stream:
            if directory(fd):
                raise ValueError("unsafe transcript path")
            result: list[str] = []
            for entry in documents(stream):
                if entry.get("tool") != "task" and entry.get("name") != "task":
                    continue
                args = entry.get("args") or {}
                if not isinstance(args, dict):
                    continue
                action = args.get("action")
                if action in ("reply", "result") and TASK_ID.fullmatch(str(args.get("id", ""))):
                    result.append(str(args["id"]))
                if action in ("start", None) and not entry.get("error") and not entry.get("isError"):
                    blocks = entry.get("result")
                    first = (
                        blocks[0].get("text")
                        if isinstance(blocks, list) and blocks and isinstance(blocks[0], dict)
                        else blocks
                    )
                    words = first.split() if isinstance(first, str) else []
                    if words and words[0] == "Task":
                        words = words[1:]
                    if words and TASK_ID.fullmatch(words[0]):
                        result.append(words[0])
            return list(dict.fromkeys(result))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RuntimeError):
        if strict:
            raise
        return []


def session_tasks(state: Monitor, d: str, *, include_workspace: bool = False) -> list[str]:
    """Find existing, non-deleted task stores for a session."""
    if Path(d).name in state.deleted:
        return []
    excluded = deleted_machines(state.deleted)
    roots = [Path(state.config.workers_store), Path(state.config.workers_src)]
    if include_workspace:
        roots.append(state.config.tasks)
    return [t for t in referenced_tasks(Path(d)) if t not in excluded if any((root / t).is_dir() for root in roots)]


def busy_now(meta: SessionRecord, now: float) -> bool:
    """Tell whether a call of the session may still be running.

    Args:
        meta: The session's record.
        now: The current time.

    Returns:
        True while a call is counted and the session neither ended nor stayed busy longer than any call can.
    """
    # a gateway stopped in the middle of a call never lowers the count
    since = meta.busy_since or meta.last or meta.started or now
    return bool(meta.busy) and not meta.ended and now - since < BUSY_MAX


def session_active(state: Monitor, folder: Path, meta: SessionRecord) -> bool:
    """Check busy calls and live task or session containers."""
    tasks = session_tasks(state, str(folder))
    own = "s-" + folder.name
    if any((Path(root) / own).is_dir() for root in (state.config.workers_src, state.config.workers_store)):
        tasks.append(own)
    return busy_now(meta, time.time()) or any(not worker_state(state, task).removed for task in tasks)
