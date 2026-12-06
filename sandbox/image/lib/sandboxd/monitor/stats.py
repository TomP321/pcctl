"""Aggregate completed session statistics from cached usage reports."""

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..common import Document
from .context import Monitor, say
from .prices import current_prices
from .stats_records import CachedStart, CachedUsage, SessionUsage, Tokens, Usage, number, read_usage


@dataclass(slots=True)
class Aggregate:
    """Usage accumulated across distinct sessions and runs."""

    sessions: set[str] = field(default_factory=set)
    runs: int = 0
    requests: int = 0
    duration_s: float = 0
    tokens: Tokens = field(default_factory=Tokens)
    cost_usd: float = 0
    cost_unknown_runs: int = 0
    efforts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SessionRow:
    """One session of the period, as a row of the sessions table."""

    id: str
    started: str
    key: str
    cost_usd: float
    cost_unknown_runs: int
    duration_s: float
    requests: int
    tokens: Tokens
    models: tuple[str, ...]
    harnesses: tuple[str, ...]


@dataclass(slots=True)
class Statistics:
    """Aggregates for the selected period."""

    total: Aggregate = field(default_factory=Aggregate)
    models: dict[tuple[str, str | None], Aggregate] = field(default_factory=dict)
    harnesses: dict[str, Aggregate] = field(default_factory=dict)
    days: dict[str, Aggregate] = field(default_factory=dict)
    rows: list[SessionRow] = field(default_factory=list)
    sessions_without_usage: int = 0
    keys: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Period:
    """The filters of a stats request: start and end times, key names."""

    start: float | None
    end: float | None
    keys: frozenset[str]
    since: str | None
    until: str | None


def cached_usage(state: Monitor, folder: Path) -> SessionUsage | None:
    """Reuse parsed usage until the file changes."""
    path = folder / "log/usage.json"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        state.stats_cache.pop(folder, None)
        return None
    cached = state.stats_cache.get(folder)
    if cached is not None and cached.mtime_ns == mtime:
        return cached.usage
    try:
        usage = read_usage(path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        say(f"stats: cannot read {path}: {error}")
        state.stats_cache[folder] = CachedUsage(mtime, None)
        return None
    state.stats_cache[folder] = CachedUsage(mtime, usage)
    return usage


def cached_start(state: Monitor, folder: Path, mtime: int) -> CachedStart:
    """Reuse session metadata until its file changes."""
    cached = state.stats_starts.get(folder)
    if cached is not None and cached.mtime_ns == mtime:
        return cached
    path = folder / "session.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        started = number(doc["started"])
        last = number(doc.get("ended") or doc.get("last") or started)
        key = doc.get("key")
        cached = CachedStart(
            mtime,
            started,
            last,
            ended=bool(doc.get("ended")),
            busy=bool(doc.get("busy")),
            key=key if isinstance(key, str) else None,
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        say(f"stats: cannot read {path}: {error}")
        cached = CachedStart(mtime, None, None, ended=False, busy=False, key=None)
    state.stats_starts[folder] = cached
    return cached


def completed_start(state: Monitor, folder: Path, usage: SessionUsage | None) -> float | None:
    """Find the completed session start, excluding a report if a session resumed."""
    try:
        mtime = (folder / "session.json").stat().st_mtime_ns
    except OSError:
        state.stats_starts.pop(folder, None)
        return usage.start if usage is not None else None
    if usage is not None and mtime <= state.stats_cache[folder].mtime_ns:
        return usage.start
    meta = cached_start(state, folder, mtime)
    if usage is not None:
        # Mirroring can replace session.json unchanged after a restart, so check the recorded times.
        if (meta.busy and not meta.ended) or (
            meta.last is not None and meta.last > usage.start + usage.total.duration_s + 0.000001
        ):
            return None
        return usage.start
    if meta.ended or (not meta.busy and (folder / "monitor.json").is_file()):
        return meta.started
    return None


def add_usage(aggregate: Aggregate, sid: str, usage: Usage) -> None:
    """Accumulate measurements and count the session once."""
    aggregate.sessions.add(sid)
    aggregate.requests += usage.requests
    aggregate.duration_s += usage.duration_s
    aggregate.cost_usd += usage.cost_usd or 0
    old, new = aggregate.tokens, usage.tokens
    aggregate.tokens = Tokens(
        old.input + new.input,
        old.cache_read + new.cache_read,
        old.cache_write + new.cache_write,
        old.output + new.output,
    )


def add_session(stats: Statistics, sid: str, key: str, usage: SessionUsage) -> None:
    """Accumulate session totals and model and harness runs.

    Args:
        stats: The aggregates of the period.
        sid: The session ID.
        key: The name of the API key that opened the session.
        usage: The session's cached usage report.
    """
    cost = sum(run.usage.cost_usd or 0 for run in usage.runs)
    total = Usage(usage.total.duration_s, usage.total.requests, usage.total.tokens, cost)
    add_usage(stats.total, sid, total)
    day = time.strftime("%Y-%m-%d", time.localtime(usage.start))
    add_usage(stats.days.setdefault(day, Aggregate()), sid, total)
    models = set()
    for run in usage.runs:
        if run.model is not None:
            models.add(run.model)
        for aggregate in (
            stats.models.setdefault((run.harness, run.model), Aggregate()),
            stats.harnesses.setdefault(run.harness, Aggregate()),
        ):
            add_usage(aggregate, sid, run.usage)
            aggregate.runs += 1
            aggregate.cost_unknown_runs += int(run.usage.cost_usd is None)
            aggregate.efforts[run.effort] = aggregate.efforts.get(run.effort, 0) + 1
    stats.rows.append(
        SessionRow(
            sid,
            usage.started,
            key,
            cost,
            sum(run.usage.cost_usd is None for run in usage.runs),
            total.duration_s,
            total.requests,
            total.tokens,
            tuple(sorted(models)),
            tuple(sorted({run.harness for run in usage.runs})),
        )
    )


def average(total: float, count: float) -> float:
    """Return the arithmetic mean or zero for an empty group."""
    return total / count if count else 0


def group_values(aggregate: Aggregate) -> Document:
    """Serialize cost and distinct session count."""
    return {
        "sessions": len(aggregate.sessions),
        "runs": aggregate.runs,
        "cost_usd": round(aggregate.cost_usd, 4),
        "avg_cost_per_session": average(aggregate.cost_usd, len(aggregate.sessions)),
    }


def row_document(row: SessionRow) -> Document:
    """Serialize a session row with its known cost, tokens and names.

    Args:
        row: The session row.

    Returns:
        The row as JSON.
    """
    return {
        **asdict(row),
        "cost_usd": round(row.cost_usd, 4),
        "models": list(row.models),
        "harnesses": list(row.harnesses),
    }


def stats_document(stats: Statistics, period: Period) -> Document:
    """Serialize the selected period in display order.

    Args:
        stats: The aggregates of the selected sessions.
        period: The filters as the caller wrote them.

    Returns:
        The JSON answer of /monitor/stats.
    """
    total = stats.total
    models = [
        {
            "harness": harness,
            "model": model,
            **group_values(aggregate),
            "requests": aggregate.requests,
            "tokens": asdict(aggregate.tokens),
            "avg_duration_s": average(aggregate.duration_s, aggregate.runs),
            "efforts": aggregate.efforts,
            "share_of_cost": average(aggregate.cost_usd, total.cost_usd),
            "cost_unknown_runs": aggregate.cost_unknown_runs,
        }
        for (harness, model), aggregate in sorted(
            stats.models.items(), key=lambda item: (round(item[1].cost_usd, 4), item[1].runs), reverse=True
        )
    ]
    harnesses = [{"harness": harness, **group_values(aggregate)} for harness, aggregate in stats.harnesses.items()]
    return {
        "since": period.since,
        "until": period.until,
        "key": sorted(period.keys) or None,
        "keys": [{"name": name, "sessions": count} for name, count in sorted(stats.keys.items())],
        "sessions": len(total.sessions),
        "sessions_without_usage": stats.sessions_without_usage,
        "total": {
            "cost_usd": round(total.cost_usd, 4),
            "duration_s": total.duration_s,
            "requests": total.requests,
            "tokens": asdict(total.tokens),
            "avg_cost_per_session": average(total.cost_usd, len(total.sessions)),
            "avg_duration_s": average(total.duration_s, len(total.sessions)),
        },
        "models": models,
        "harnesses": sorted(harnesses, key=lambda row: (row["cost_usd"], row["runs"]), reverse=True),
        "days": [
            {
                "date": day,
                "sessions": len(group.sessions),
                "cost_usd": round(group.cost_usd, 4),
                "duration_s": group.duration_s,
            }
            for day, group in sorted(stats.days.items())
        ],
        "session_list": [row_document(row) for row in sorted(stats.rows, key=lambda row: row.started, reverse=True)],
    }


def session_key(state: Monitor, folder: Path, usage: SessionUsage | None) -> str:
    """Name the API key a session was opened with.

    Args:
        state: The monitor state, with the session metadata cache.
        folder: The session folder.
        usage: Its cached usage report, or None.

    Returns:
        The key name, or "unknown" when the record does not say.
    """
    cached = state.stats_starts.get(folder)
    return (usage.key if usage is not None else None) or (cached.key if cached is not None else None) or "unknown"


def session_stats(state: Monitor, period: Period) -> Document:
    """Summarize completed, non-deleted session reports by start time.

    Args:
        state: The monitor state.
        period: The time range and the key names to include.

    Returns:
        The JSON answer of /monitor/stats.
    """
    stats = Statistics()
    snapshot = current_prices(state.price_cache, Path(state.config.prices))
    pending = 0
    with state.stats_lock:
        seen = set()
        try:
            folders = sorted(Path(state.config.sessions).iterdir())
        except OSError:
            folders = []
        for folder in folders:
            if folder.name in state.deleted or folder.is_symlink() or not folder.is_dir():
                continue
            seen.add(folder)
            usage = cached_usage(state, folder)
            start = completed_start(state, folder, usage)
            if start is None or folder.name in state.deleted:
                continue
            if snapshot and usage is not None and usage.prices != snapshot.digest:
                pending += 1
            if (period.start is not None and start < period.start) or (period.end is not None and start >= period.end):
                continue
            key = session_key(state, folder, usage)
            stats.keys[key] = stats.keys.get(key, 0) + 1
            if period.keys and key not in period.keys:
                continue
            if usage is None:
                stats.sessions_without_usage += 1
            else:
                add_session(stats, folder.name, key, usage)
        state.stats_cache = {folder: cached for folder, cached in state.stats_cache.items() if folder in seen}
        state.stats_starts = {folder: cached for folder, cached in state.stats_starts.items() if folder in seen}
    return {
        **stats_document(stats, period),
        "prices": {"updated": snapshot.updated if snapshot else "unknown", "pending": pending},
    }
