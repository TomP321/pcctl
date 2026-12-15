"""Session record mirroring and completion."""

import json
import os
import shutil
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ..common import Document, atomic_json
from ..records import SessionRecord
from .configuration import (
    BUSY_MAX,
    NOT_DESKTOP,
    SESSIONS_SRC,
)
from .context import Monitor, say
from .deletions import deleted_machines
from .limits import limits_summary
from .models import VideoState
from .prices import current_prices
from .records import busy_now, session_tasks, stored_lines, worker_state
from .repricing import reprice_sessions
from .session_delete import retry_deletions
from .session_media import terminal
from .session_media import video as make_video
from .session_names import NAME_FILE
from .session_usage import session_usage, windows
from .task_spans import task_spans
from .tokens import agent_summary
from .usage import usage_summary, usage_text
from .workspace_paths import directory, open_path


@dataclass(init=False)
class Sessions:
    """Positions of mirrored session files."""

    monitor: Monitor
    src: str
    seen: dict[str, tuple[int, int]]
    price_cursor: str

    def __init__(self, monitor: Monitor) -> None:
        self.monitor = monitor
        self.src = str(Path(self.monitor.config.src) / SESSIONS_SRC)
        Path(self.monitor.config.sessions).mkdir(exist_ok=True, parents=True)
        self.seen: dict[str, tuple[int, int]] = {}
        self.price_cursor = ""


def poll_sessions(state: Sessions) -> None:
    """Mirror and complete session records."""
    with state.monitor.mirror_lock:
        retry_deletions(state.monitor)
        mirror_sessions(state)
        snapshot = current_prices(state.monitor.price_cache, Path(state.monitor.config.prices))
        if snapshot:
            state.price_cursor = reprice_sessions(state.monitor, snapshot, state.price_cursor)


def mirror_sessions(state: Sessions) -> None:
    """Copy session files and complete inactive sessions."""
    state.seen = {
        p: key for p, key in state.seen.items() if Path(p).relative_to(state.src).parts[0] not in state.monitor.deleted
    }
    if Path(state.src).is_dir():
        for folder, dirs, names in os.walk(state.src):
            relative = Path(folder).relative_to(state.src)
            if not relative.parts:
                dirs[:] = [name for name in dirs if name not in state.monitor.deleted]
            elif relative.parts[0] in state.monitor.deleted:
                continue
            (Path(state.monitor.config.sessions) / os.path.relpath(folder, state.src)).mkdir(
                exist_ok=True, parents=True
            )
            task_output = (
                len(relative.parts) >= 3 and relative.parts[1] == "output" and relative.parts[2].endswith("-task")
            )
            for n in names:
                if n.endswith(".tmp") and not task_output:
                    continue
                # the name is the admin's: a file of the sandbox must not replace it
                if (
                    (n == "usage.json" and Path(folder).name == "log" and not task_output)
                    or (len(relative.parts) == 2 and relative.parts[1] == "log" and n == "task-copy.part")
                    or (len(relative.parts) == 1 and n == NAME_FILE)
                ):
                    continue
                p = str(Path(folder) / n)
                try:
                    with open_path(Path(p)) as fd:
                        if directory(fd):
                            continue
                        st = os.fstat(fd)
                        key = (st.st_size, st.st_mtime_ns)
                        if state.seen.get(p) == key:
                            continue
                        target = Path(state.monitor.config.sessions) / os.path.relpath(p, state.src)
                        target.parent.mkdir(exist_ok=True, parents=True)
                        copy_session_file(fd, target)
                        state.seen[p] = key
                except ValueError:
                    continue
                except OSError as e:
                    say(f"sessions: cannot copy {p}: {e}")
    for session_folder in Path(state.monitor.config.sessions).iterdir():
        try:
            maybe_complete(state, session_folder)
        except Exception as error:
            say(f"sessions: {session_folder.name}: {type(error).__name__}: {error}")


def copy_session_file(fd: int, target: Path) -> None:
    """Stream a record into an atomic replacement without colliding with returned filenames."""
    part = target.with_name(f".{uuid.uuid4().hex}.part")
    with part.open("xb") as output:
        try:
            with os.fdopen(os.dup(fd), "rb") as stream:
                shutil.copyfileobj(stream, output)
            output.close()
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)


def maybe_complete(state: Sessions, folder: Path) -> None:
    """Complete one quiet session if its report is not current."""
    sid = folder.name
    if folder.is_symlink():
        return
    if sid in state.monitor.deleted:
        return
    d = str(Path(state.monitor.config.sessions) / sid)
    try:
        with (Path(d) / "session.json").open(encoding="utf-8") as f:
            meta = SessionRecord.read(json.load(f))
    except (OSError, ValueError):
        return
    last = meta.ended or meta.last or meta.started
    if not last or time.time() - last < state.monitor.config.session_quiet:
        return
    if busy_now(meta, time.time()):
        return
    tids = session_tasks(state.monitor, d)
    alive = [t for t in tids if not worker_state(state.monitor, t).removed]
    if alive and time.time() - last < BUSY_MAX:
        return
    ends = [worker_state(state.monitor, t).removed or last for t in tids]
    last = max([last, *ends])
    try:
        with (Path(d) / "monitor.json").open(encoding="utf-8") as f:
            done = json.load(f)
    except (OSError, ValueError):
        done = {}
    if (
        done.get("for_last") == last
        and done.get("video") in ("done", "none")
        and (Path(d) / "log/usage.json").is_file()
    ):
        return
    if done.get("for_last") == last and time.time() - done.get("made", 0) < 60:
        return
    complete_session(state, d, meta, last, done, tids)


def complete_session(
    state: Sessions, d: str, meta: SessionRecord, last: float, done: Document, tids: Sequence[str] = ()
) -> None:
    """Complete a session from the mirrored records."""
    start = meta.started or last
    sid = meta.id or Path(d).name
    if sid in state.monitor.deleted:
        return
    excluded = deleted_machines(state.monitor.deleted)
    tids = [tid for tid in tids if tid not in excluded]
    desktop = bool(set(meta.tools or {}) - NOT_DESKTOP) or not tids
    stores = {t: str(Path(state.monitor.config.workers_store) / t) for t in tids}
    own = "s-" + sid
    own_store = (
        str(Path(state.monitor.config.workers_store) / own)
        if (Path(state.monitor.config.workers_store) / own).is_dir()
        else None
    )
    here = [own_store] if own_store else [state.monitor.config.store]

    def fmt(t: float) -> str:
        """Format the report field."""
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))

    if done.get("for_last") != last:
        key = f"remote-{sid[:8]}"
        entries = sorted(
            (
                e
                for e in stored_lines(state.monitor, "journal", start - 60, here)
                if (own_store or str(e.get("key", "")).endswith(key)) and start - 5 <= e["t"] <= last + 60
            ),
            key=lambda e: e["t"],
        )
        text = (
            "\n".join(state.monitor.journal.format_entry(e, date=True) for e in entries) + "\n"
            if entries
            else "No journal entries for this session.\n"
        )
        for t, st in stores.items():
            es = sorted(stored_lines(state.monitor, "journal", start - 60, [st]), key=lambda e: e["t"])
            text += f"\n# task {t}, in its own container\n" + (
                "\n".join(state.monitor.journal.format_entry(e, date=True) for e in es) + "\n"
                if es
                else "(nothing recorded)\n"
            )
        (Path(d) / "log").mkdir(exist_ok=True, parents=True)
        with (Path(d) / "log" / "journal.log").open("w", encoding="utf-8") as f:
            f.write(text)

        def line(e: Document) -> str:
            """Format a report line."""
            return f"{fmt(e['t'])}  pid {e.get('pid')} (parent {e.get('ppid')})  {e.get('cwd')}  $ {e.get('cmd')}\n"

        ex = [e for e in stored_lines(state.monitor, "exec", start - 60, here) if start - 2 <= e["t"] <= last + 2]
        text = (
            "# every program started in the session's own container\n"
            if own_store
            else "# every program started in the sandbox while the session ran (by anyone)\n"
        ) + "".join(map(line, ex))
        for t, st in stores.items():
            text += f"\n# task {t}: every program started in its own container\n" + "".join(
                map(line, sorted(stored_lines(state.monitor, "exec", start - 60, [st]), key=lambda e: e["t"]))
            )
        with (Path(d) / "log" / "exec.log").open("w", encoding="utf-8") as f:
            f.write(text)
        parts = []
        report_windows = windows(state.monitor, meta, sid, last, tids)
        for window in report_windows:
            if window.task is None:
                continue
            t, st = window.task, window.store
            ws = worker_state(state.monitor, t)
            t0, t1 = window.started, window.ended
            u = usage_summary(state.monitor, t0 - 5, t1 + 5, 60, [st])
            u["limits"] = limits_summary(state.monitor, t0, t1, [state.monitor.config.store, st], only_tasks={t})
            rows, lim = agent_summary(state.monitor, t0, t1, by="model", stores=[st])
            u["agents"] = {"by_model": rows, "limits": lim}
            parts.append(
                f"=== Task {t}: its own container {ws.container or ''}, "
                f"{fmt(t0)} -> {fmt(t1)} ===\n" + usage_text(state.monitor, u, t0, t1)
            )
        for window in report_windows:
            if window.task is not None:
                continue
            start, last = window.started, window.ended
            here = [window.store]
            u = usage_summary(state.monitor, start - 5, last + 5, 60, here)
            u["limits"] = limits_summary(state.monitor, start, last, here)
            rows, lim = agent_summary(state.monitor, start, last, by="model", stores=here)
            u["agents"] = {"by_model": rows, "limits": lim}
            title = (
                "=== The session's own container (desktop, shell, files) ===\n"
                if own_store
                else "=== The sandbox's own container (gateway and desktop tools) ===\n"
            )
            parts.append((title if stores or own_store else "") + usage_text(state.monitor, u, start, last))
        with (Path(d) / "log" / "usage.txt").open("w", encoding="utf-8") as f:
            f.write("\n".join(parts))
    if done.get("for_last") != last or not (Path(d) / "log/usage.json").exists():
        atomic_json(Path(d) / "log/usage.json", session_usage(state.monitor, Path(d), last))
    results = []
    if desktop:
        results.append(
            make_video(
                state.monitor,
                d,
                ((start - 2, last + 2),),
                own_store,
                str(Path(state.monitor.config.workers_src) / own) if own_store else None,
            )
        )
    for t, st in stores.items():
        ws = worker_state(state.monitor, t)
        results.append(
            make_video(
                state.monitor,
                d,
                task_spans(state.monitor.config.tasks, t, min(ws.starts or [start]), ws.removed or last),
                st,
                str(Path(state.monitor.config.workers_src) / t),
                f"screen-{t}.mp4",
            )
        )
    for t, st in stores.items():
        try:
            terminal(d, st, t)
        except OSError as e:
            say(f"sessions: {sid}: terminal recordings of {t}: {e}")
    video = (
        VideoState.PENDING
        if VideoState.PENDING in results
        else VideoState.DONE
        if VideoState.DONE in results
        else VideoState.NONE
    )
    attempts = (done.get("attempts", 0) + 1) if done.get("for_last") == last else 1
    if video == "pending" and attempts > 60:
        video = VideoState.NONE
    doc = {"for_last": last, "video": video, "made": time.time(), "attempts": attempts, "tasks": list(stores)}
    atomic_json(Path(d) / "monitor.json", doc)
    if video == "done" and done.get("video") != "done":
        say(f"sessions: {sid}: screen video ready")
