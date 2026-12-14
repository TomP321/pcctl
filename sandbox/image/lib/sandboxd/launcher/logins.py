"""Worker account synchronization."""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..common import Document
from .containers import is_session
from .context import Launcher, WorkerState, say

LOGIN_FILES = {"claude": ".claude/.credentials.json", "codex": ".codex/auth.json"}
LOGINS: tuple[tuple[str, Callable[[Document], Any]], ...] = (
    (LOGIN_FILES["claude"], lambda d: (d.get("claudeAiOauth") or {}).get("expiresAt") or 0),
    (LOGIN_FILES["codex"], lambda d: str(d.get("last_refresh") or "")),
)
CLAUDE_ACCOUNT_KEYS = ("oauthAccount", "userID", "hasCompletedOnboarding", "lastOnboardingVersion")


def read_json(path: str | Path) -> Document | None:
    """Read a login JSON file if present."""
    try:
        with Path(path).open(encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def write_owned(state: Launcher, path: Path, contents: bytes, mode: int = 0o600) -> None:
    """Write a file owned by the worker user."""
    path.parent.mkdir(exist_ok=True, parents=True)
    for folder in (path.parent, path.parent.parent):
        try:
            if str(folder).startswith((state.config.workers, state.config.main_home)):
                os.chown(folder, state.config.uid, state.config.gid)
        except OSError:
            pass
    temporary_path = path.with_name(path.name + ".launcher-tmp")
    fd = os.open(temporary_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(contents)
    os.chown(temporary_path, state.config.uid, state.config.gid)
    temporary_path.replace(path)


def homes(state: Launcher) -> list[Path]:
    """List homes with renewable logins."""
    out = [Path(state.config.main_home)] if Path(state.config.main_home).is_dir() else []
    with state.lock:
        running = [tid for tid, st in state.running.items() if st == WorkerState.RUNNING]
    out += [Path(state.config.workers) / tid for tid in running]
    return out


def sync_logins(state: Launcher) -> None:
    """Synchronize renewed logins across worker homes."""
    for rel, newness in LOGINS:
        # forget_login() takes the lock too: a copy read before a logout is not written after it
        with state.lock:
            sync_login(state, rel, newness)


def sync_login(state: Launcher, rel: str, newness: Callable[[Document], Any]) -> None:
    """Take the newest copy of one login file to the homes that hold an older one.

    Args:
        state: The launcher's state.
        rel: The login file, relative to a home.
        newness: Orders two copies of that file.
    """
    copies = []
    for h in homes(state):
        p = h / rel
        doc = read_json(p)
        if doc is not None:
            try:
                with p.open("rb") as f:
                    copies.append((newness(doc), p, f.read()))
            except OSError:
                pass
    if len(copies) < 2:
        return
    best = max(copies, key=lambda c: c[0])
    for key, p, contents in copies:
        if key < best[0] and contents != best[2]:
            try:
                write_owned(state, p, best[2])
                say(
                    f"login {rel}: renewed copy taken to {str(p).split('/')[1] if str(p).startswith(state.config.main_home) else os.path.relpath(p, state.config.workers)}"
                )
            except OSError as e:
                say(f"cannot update {p}: {e}")


def prepare_home(state: Launcher, tid: str) -> Path:
    """Prepare the persistent worker home."""
    home = Path(state.config.workers) / tid
    first = not home.is_dir()
    home.mkdir(exist_ok=True, parents=True)
    owner = home.stat()
    if not first and (owner.st_uid, owner.st_gid) != (state.config.uid, state.config.gid):
        for path in home.rglob("*"):
            os.chown(path, state.config.uid, state.config.gid, follow_symlinks=False)
    os.chown(home, state.config.uid, state.config.gid)
    if not is_session(tid):
        (home / "work" / "tasks" / tid).mkdir(exist_ok=True, parents=True)
        for folder in (
            home / "work",
            home / "work" / "tasks",
            home / "work" / "tasks" / tid,
        ):
            os.chown(folder, state.config.uid, state.config.gid)
    if first:
        for n in [entry.name for entry in Path("/etc/skel").iterdir()]:
            src = Path("/etc/skel") / n
            if src.is_file():
                with src.open("rb") as f:
                    write_owned(state, home / n, f.read(), 0o644)
        main_claude = read_json(Path(state.config.main_home) / ".claude.json") or {}
        account = {k: main_claude[k] for k in CLAUDE_ACCOUNT_KEYS if k in main_claude}
        account["hasCompletedOnboarding"] = True
        write_owned(state, home / ".claude.json", json.dumps(account, indent=2).encode())
    for rel, newness in LOGINS:
        src, dst = Path(state.config.main_home) / rel, home / rel
        with state.lock:
            a, b = read_json(src), read_json(dst)
            if a is not None and (b is None or newness(a) > newness(b)):
                with src.open("rb") as f:
                    write_owned(state, dst, f.read())
    return home


def sync_logins_from(state: Launcher, tid: str) -> None:
    """Copy renewed logins from a departing worker."""
    for rel, newness in LOGINS:
        src, dst = Path(state.config.workers) / tid / rel, Path(state.config.main_home) / rel
        with state.lock:
            a, b = read_json(src), read_json(dst)
            if a is not None and b is not None and newness(a) > newness(b):
                with src.open("rb") as f:
                    write_owned(state, dst, f.read())
                say(f"login {rel}: renewed by {tid}, kept")


def forget_login(state: Launcher, agent: str) -> int:
    """Remove an agent's stored login from the sandbox home and from every worker home.

    Args:
        state: The launcher's state.
        agent: A name of LOGIN_FILES.

    Returns:
        How many copies were removed.
    """
    rel = LOGIN_FILES[agent]
    try:
        worker_homes = sorted(Path(state.config.workers).iterdir())
    except OSError:
        worker_homes = []
    removed, kept = 0, []
    with state.lock:
        for home in (Path(state.config.main_home), *worker_homes):
            try:
                (home / rel).unlink()
                removed += 1
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as e:
                kept.append(home.name)
                say(f"cannot remove {home / rel}: {e}")
    if kept:
        raise RuntimeError(f"the login of {agent} could not be removed from {', '.join(kept)}")
    return removed
