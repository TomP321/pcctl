"""Persistent session deletion intents and safe record removal."""

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from ..common import atomic_json
from .configuration import MACHINE_ID, TASK_ID, Config
from .workspace_paths import directory, open_path, totals


@dataclass(frozen=True, slots=True)
class Deletion:
    """Exclusive task stores and audit details for a deleted session."""

    tasks: tuple[str, ...]
    key: str
    bytes: int
    pending: bool = True


def deletion_file(config: Config) -> Path:
    """Locate the persistent deletion ledger."""
    return Path(config.store) / "deleted-sessions.json"


def valid_session(sid: str) -> bool:
    """Recognize a gateway session identifier."""
    return bool(MACHINE_ID.fullmatch("s-" + sid))


def load_deletions(config: Config) -> dict[str, Deletion]:
    """Restore deletion intents before starting the mirror."""
    try:
        doc = json.loads(deletion_file(config).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    result = {}
    for sid, record in doc.items():
        if not valid_session(sid) or not all(TASK_ID.fullmatch(task) for task in record["tasks"]):
            raise ValueError("invalid deleted session record")
        result[sid] = Deletion(tuple(record["tasks"]), record["key"], record["bytes"], record["pending"])
    return result


def save_deletions(config: Config, deleted: dict[str, Deletion]) -> None:
    """Atomically replace the deletion ledger."""
    atomic_json(deletion_file(config), {sid: asdict(record) for sid, record in deleted.items()})


def deleted_machines(deleted: dict[str, Deletion]) -> set[str]:
    """List the machines whose records must stay hidden."""
    return {"s-" + sid for sid in deleted} | {task for record in deleted.values() for task in record.tasks}


def checked_folder(root: Path, name: str) -> Path:
    """Refuse a store redirected to another location."""
    target = root / name
    if (
        root.is_symlink()
        or target.is_symlink()
        or target.resolve().parent != root.resolve()
        or (target.exists() and not target.is_dir())
    ):
        raise ValueError("unsafe record path")
    return target


def deletion_paths(config: Config, sid: str, tasks: tuple[str, ...]) -> list[Path]:
    """Validate all store paths before removing any."""
    if not valid_session(sid) or not all(TASK_ID.fullmatch(task) for task in tasks):
        raise ValueError("invalid record identifier")
    if Path(config.workers_store).resolve().parent != Path(config.store).resolve():
        raise ValueError("unsafe workers store")
    return [
        checked_folder(Path(config.sessions), sid),
        *(checked_folder(Path(config.workers_store), task) for task in (*tasks, "s-" + sid)),
        *(checked_folder(config.tasks, task) for task in tasks),
    ]


def record_bytes(path: Path) -> int:
    """Count only regular files, without following symlinks."""
    try:
        with open_path(path) as fd:
            return totals(fd)[0] if directory(fd) else 0
    except FileNotFoundError:
        return 0


def completed(record: Deletion) -> Deletion:
    """Mark the removal and audit complete."""
    return replace(record, pending=False)
