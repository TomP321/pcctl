"""Read session replay events and screen recording time maps."""

import heapq
import json
import math
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

from ..common import Document, documents
from ..records import SessionRecord
from .configuration import TASK_ID
from .context import Monitor, say
from .records import busy_now, session_tasks, stored_lines, worker_state
from .session_media import video_segments
from .session_usage import UsageWindow, windows


def segment_map(window: UsageWindow) -> list[Document]:
    """Map the concat trim points to elapsed video time."""
    segments = video_segments(window.store, window.started - 2, window.ended + 2)
    result: list[Document] = []
    offset = 0.0
    for segment in segments or []:
        trim = segment.inpoint or 0.0
        duration = (segment.outpoint if segment.outpoint is not None else segment.duration) - trim
        if not math.isfinite(duration):
            return []
        if duration > 0:
            result.append({"start": segment.start + trim, "offset": offset, "duration": duration})
            offset += duration
    return result


def limited_detail(value: object) -> object:
    """Limit each string in a recorded detail independently."""
    if isinstance(value, str):
        return value[:2000] + "… [cut]" if len(value) > 2000 else value
    if isinstance(value, dict):
        return {key: limited_detail(item) for key, item in value.items()}
    if isinstance(value, list):
        return [limited_detail(item) for item in value]
    return value


def window_records(state: Monitor, window: UsageWindow, source: str) -> Iterator[Document]:
    """Read only the selected container and interval."""
    since = None if window.task else window.started - 2
    try:
        for entry in stored_lines(state, source, since, [window.store]):
            if not math.isfinite(entry["t"]):
                continue
            if window.task or window.started - 2 <= entry["t"] <= window.ended + 2:
                yield entry
    except OSError as error:
        say(f"replay: {window.store}/{source}: {error}")


def journal_events(state: Monitor, window: UsageWindow) -> Iterator[Document]:
    """Convert journal lines using the journal's own rendering."""
    for entry in window_records(state, window, "journal"):
        if not isinstance(entry.get("op"), str) or not entry["op"]:
            continue
        try:
            text = state.journal.describe(entry)
        except (TypeError, ValueError, KeyError, IndexError, AttributeError) as error:
            say(f"replay: malformed journal operation at {entry['t']}: {error}")
            continue
        yield {
            "t": entry["t"],
            "ms": entry.get("ms"),
            "task": window.task,
            "source": "journal",
            "op": entry["op"],
            "agent": entry.get("agent"),
            "text": text,
            "error": entry.get("err") or None,
            "d": limited_detail(entry.get("d") or {}),
        }


def exec_events(state: Monitor, window: UsageWindow) -> Iterator[Document]:
    """Convert recorded program starts."""
    for entry in window_records(state, window, "exec"):
        yield {
            "t": entry["t"],
            "ms": None,
            "task": window.task,
            "source": "exec",
            "op": "exec",
            "agent": None,
            "text": str(entry.get("cmd") or ""),
            "error": None,
        }


def call_text(tool: str, args: object) -> str:
    """Summarize the main argument of a client call."""
    if not isinstance(args, dict):
        return tool
    action = str(args.get("action") or "")
    main = next(
        (
            args[key]
            for key in ("message", "cmd", "command", "path", "text", "keys", "task", "id", "match")
            if args.get(key)
        ),
        None,
    )
    if main is None:
        main = {key: value for key, value in args.items() if key != "action"}
    argument = " ".join(str(main).split()) if main else ""
    if len(argument) > 200:
        argument = argument[:200] + "…"
    return " ".join(part for part in (tool, action, argument) if part)


def call_error(entry: Document) -> str | None:
    """Recover the recorded failure text when present."""
    error = entry.get("error") or entry.get("isError")
    if not error:
        return None
    if isinstance(error, str):
        return error
    result = entry.get("result")
    if isinstance(result, list):
        for item in result:
            if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"]:
                return str(item["text"])
    return "Call failed"


def call_events(folder: Path) -> Iterator[Document]:
    """Convert the session's client transcript into events."""
    try:
        with (folder / "log/transcript.jsonl").open(encoding="utf-8", errors="replace") as stream:
            for entry in documents(stream):
                tool, stamp = entry.get("tool"), entry.get("t")
                if not isinstance(tool, str) or not isinstance(stamp, (float, int)) or not math.isfinite(stamp):
                    continue
                yield {
                    "t": stamp,
                    "ms": entry.get("ms"),
                    "task": None,
                    "source": "call",
                    "op": tool,
                    "agent": None,
                    "text": call_text(tool, entry.get("args")),
                    "error": call_error(entry),
                }
    except OSError:
        return


def video_maps(folder: Path, report_windows: Sequence[UsageWindow]) -> list[Document]:
    """List existing session videos and recover each time map."""
    by_task = {window.task: window for window in report_windows}
    result = []
    for path in sorted((folder / "video").glob("*.mp4")):
        if not path.is_file() or path.name.endswith(".part.mp4"):
            continue
        task = path.stem.removeprefix("screen-")
        task_id = task if path.stem.startswith("screen-") and TASK_ID.fullmatch(task) else None
        window = by_task.get(task_id) if task_id or path.name == "screen.mp4" else None
        result.append(
            {
                "name": path.name,
                "path": f"video/{path.name}",
                "task": task_id,
                "segments": segment_map(window) if window else [],
            }
        )
    return result


def replay(state: Monitor, folder: Path) -> Document:
    """Read the session's replay without generating new recordings."""
    if folder.name in state.deleted or folder.is_symlink():
        raise FileNotFoundError(folder)
    meta = SessionRecord.read(json.loads((folder / "session.json").read_text(encoding="utf-8")))
    sid = folder.name
    tasks = session_tasks(state, str(folder))
    start = meta.started or meta.last or time.time()
    last = meta.ended or meta.last or start
    last = max([last, *(worker_state(state, task).removed or last for task in tasks)])
    try:
        completed = json.loads((folder / "monitor.json").read_text(encoding="utf-8"))
        video_last = completed.get("for_last", last)
    except (OSError, ValueError):
        video_last = last
    report_windows = windows(state, meta, sid, video_last, tasks)
    if not meta.ended and (busy_now(meta, time.time()) or any(not worker_state(state, task).removed for task in tasks)):
        last = max(last, time.time())
    event_windows = windows(state, meta, sid, last, tasks)
    if not any(window.task is None for window in event_windows):
        own = Path(state.config.workers_store) / ("s-" + sid)
        event_windows.append(UsageWindow(None, str(own) if own.is_dir() else state.config.store, start, last))
    events = [entry for window in event_windows for entry in journal_events(state, window)]
    events.extend(
        heapq.nlargest(
            5000,
            (entry for window in event_windows for entry in exec_events(state, window)),
            key=lambda entry: entry["t"],
        )
    )
    events.extend(call_events(folder))
    return {
        "session": sid,
        "videos": video_maps(folder, report_windows),
        "events": sorted(events, key=lambda entry: entry["t"]),
    }
