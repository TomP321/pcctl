"""Session usage windows and JSON reports."""

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

from ..common import Document, documents
from ..records import SessionRecord
from .configuration import NOT_DESKTOP, TASK_ID
from .context import Monitor
from .prices import PriceSnapshot, current_prices
from .records import session_active, session_tasks, worker_state
from .task_spans import task_spans
from .tokens import agent_summary

TOKEN_FIELDS = ("input", "cache_read", "cache_write", "output")


@dataclass(frozen=True, slots=True)
class UsageWindow:
    """One session or task container's report interval."""

    task: str | None
    store: str
    started: float
    ended: float
    # what the screen video shows; empty: the whole interval
    spans: tuple[tuple[float, float], ...] = ()


def window_spans(window: UsageWindow) -> tuple[tuple[float, float], ...]:
    """Read the spans of a window's screen video.

    Args:
        window: A session or task window.

    Returns:
        The window's own spans, or its whole interval with two seconds on each side.
    """
    return window.spans or ((window.started - 2, window.ended + 2),)


def windows(state: Monitor, meta: SessionRecord, sid: str, last: float, tasks: Sequence[str]) -> list[UsageWindow]:
    """Select the same intervals and stores for both report formats."""
    start = meta.started or last
    root = Path(state.config.workers_store)
    result = []
    for task in tasks:
        worker = worker_state(state, task)
        first, end = min(worker.starts or [start]), worker.removed or last
        result.append(UsageWindow(task, str(root / task), first, end, task_spans(state.config.tasks, task, first, end)))
    if bool(set(meta.tools or {}) - NOT_DESKTOP) or not tasks:
        own = root / ("s-" + sid)
        result.append(UsageWindow(None, str(own) if own.is_dir() else state.config.store, start, last))
    return result


HARNESSES = MappingProxyType({"claude": "claude-code", "codex": "codex", "opencode": "opencode"})


def timestamp(value: float) -> str:
    """Format an unambiguous timestamp."""
    return datetime.fromtimestamp(value, UTC).isoformat()


def totals(rows: Sequence[Document], duration: float) -> Document:
    """Sum request counts, tokens and estimated prices."""
    return {
        "duration_s": max(0, duration),
        "requests": sum(row["requests"] for row in rows),
        "tokens": {key: sum(row["tokens"][key] for row in rows) for key in TOKEN_FIELDS},
        "cost_usd": None
        if any(row["cost_usd"] is None for row in rows)
        else round(sum(row["cost_usd"] for row in rows), 4),
    }


def run(window: UsageWindow, rows: list[Document]) -> Document:
    """Summarize one agent run using the existing token aggregation."""
    latest = max(rows, key=lambda row: row["last"])
    start = window.started if window.task else min(row["first"] for row in rows)
    # a task container stays up after the answer until it is removed: the run ends at its last request
    end = max(row["last"] for row in rows)
    usage_rows = [{**row, "tokens": {key: row[key] for key in TOKEN_FIELDS}} for row in rows]
    return {
        "task": window.task,
        "harness": HARNESSES.get(latest["agent"], "codex"),
        "model": latest["model"],
        "effort": latest.get("effort"),
        "started": timestamp(start),
        "ended": timestamp(end),
        **totals(usage_rows, end - start),
    }


def task_identities(folder: Path) -> dict[str, Document]:
    """Recover requested task identity from the recorded start call."""
    identities: dict[str, Document] = {}
    try:
        with (folder / "log/transcript.jsonl").open(encoding="utf-8") as stream:
            for entry in documents(stream):
                args = entry.get("args")
                if entry.get("tool") != "task" or not isinstance(args, dict) or args.get("action") != "start":
                    continue
                agent = args.get("agent") or "claude"
                if agent not in HARNESSES:
                    continue
                result = entry.get("result")
                for task in TASK_ID.findall(str(result)):
                    identities.setdefault(task, {"agent": agent, "model": args.get("model")})
    except OSError:
        pass
    return identities


def empty_task_run(window: UsageWindow, identity: Document) -> Document:
    """Describe a task that has not recorded any model requests yet."""
    return {
        "task": window.task,
        "harness": HARNESSES.get(identity["agent"], "codex"),
        "model": identity.get("model"),
        "effort": None,
        "started": timestamp(window.started),
        "ended": timestamp(window.ended),
        **totals([], window.ended - window.started),
    }


def session_usage(
    state: Monitor, folder: Path, last: float | None = None, snapshot: PriceSnapshot | None = None
) -> Document:
    """Compute usage for a mirrored session, including an active one."""
    if folder.name in state.deleted or folder.is_symlink():
        raise FileNotFoundError(folder)
    meta_doc = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    if not isinstance(meta_doc, dict):
        raise ValueError("invalid session metadata")
    meta = SessionRecord.read(meta_doc)
    sid = meta.id or folder.name
    tasks = session_tasks(state, str(folder))
    start = meta.started or meta.last or time.time()
    active = session_active(state, folder, meta)
    if last is None:
        last = meta.ended or meta.last or start
        last = max([last, *(worker_state(state, task).removed or last for task in tasks)])
        if not meta.ended and active:
            last = max(last, time.time())
    if snapshot is None:
        snapshot = current_prices(state.price_cache, Path(state.config.prices))
    prices = snapshot.models if snapshot else {}
    runs = []
    identities = task_identities(folder)
    for window in windows(state, meta, sid, last, tasks):
        rows, unused_limits = agent_summary(
            state, window.started, window.ended, by="run", stores=[window.store], prices=prices
        )
        if window.task:
            if rows:
                runs.append(run(window, rows))
            elif window.task in identities:
                runs.append(empty_task_run(window, identities[window.task]))
        else:
            groups: dict[tuple[object, object], list[Document]] = {}
            for row in rows:
                groups.setdefault((row["agent"], row["session"]), []).append(row)
            runs.extend(run(window, group) for group in groups.values())
    # the containers of finished tasks stay up a while: the session's work ends with its last call or run
    if not active:
        ends = [datetime.fromisoformat(row["ended"]).timestamp() for row in runs]
        last = max([meta.ended or meta.last or start, *ends])
    return {
        "session": sid,
        "prices": snapshot.digest if snapshot else "",
        "client": (meta_doc.get("client") or {}).get("name"),
        "key": meta_doc.get("key"),
        "started": timestamp(start),
        "last": timestamp(last),
        "duration_s": max(0, last - start),
        "calls": meta.tools or {},
        "runs": sorted(runs, key=lambda row: row["started"]),
        "total": totals(runs, last - start),
    }


def list_usage(folder: Path) -> Document:
    """Read only the cached summary for a session listing."""
    try:
        doc = json.loads((folder / "log/usage.json").read_text(encoding="utf-8"))
        runs = list(dict.fromkeys((r["harness"], r["model"], r["effort"]) for r in doc["runs"]))
        return {
            "duration_s": doc["duration_s"],
            "cost_usd": doc["total"]["cost_usd"],
            "runs": [{"harness": harness, "model": model, "effort": effort} for harness, model, effort in runs],
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
