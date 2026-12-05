"""Typed snapshots of completed session usage caches."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from ..common import Document, iso_timestamp


@dataclass(frozen=True, slots=True)
class Tokens:
    """Token counts by billing category."""

    input: int = 0
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0


@dataclass(frozen=True, slots=True)
class Usage:
    """Recorded usage for a session or run."""

    duration_s: float
    requests: int
    tokens: Tokens
    cost_usd: float | None


@dataclass(frozen=True, slots=True)
class Run:
    """One cached run with its model identity."""

    harness: str
    model: str | None
    effort: str
    usage: Usage


@dataclass(frozen=True, slots=True)
class SessionUsage:
    """A completed session report."""

    started: str
    start: float
    total: Usage
    runs: tuple[Run, ...]
    key: str | None
    prices: str | None


@dataclass(frozen=True, slots=True)
class CachedUsage:
    """Parsed usage at the observed file modification time."""

    mtime_ns: int
    usage: SessionUsage | None


@dataclass(frozen=True, slots=True)
class CachedStart:
    """Metadata used for missing or potentially stale usage caches."""

    mtime_ns: int
    started: float | None
    last: float | None
    ended: bool
    busy: bool
    key: str | None


def number(value: object) -> float:
    """Read a finite nonnegative measurement."""
    if not isinstance(value, (float, int)) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid usage measurement")
    return float(value)


def integer(value: object) -> int:
    """Read a nonnegative count."""
    if not isinstance(value, int) or value < 0:
        raise ValueError("invalid usage count")
    return value


def usage_record(doc: Document) -> Usage:
    """Validate a usage total from the cache."""
    tokens = doc["tokens"]
    cost = doc["cost_usd"]
    return Usage(
        number(doc["duration_s"]),
        integer(doc["requests"]),
        Tokens(*(integer(tokens[key]) for key in ("input", "cache_read", "cache_write", "output"))),
        None if cost is None else number(cost),
    )


def run_record(doc: Document) -> Run:
    """Validate the identity and usage of one run."""
    harness, model, effort = doc["harness"], doc["model"], doc.get("effort")
    if not isinstance(harness, str) or (model is not None and not isinstance(model, str)):
        raise ValueError("invalid run identity")
    if effort is not None and not isinstance(effort, str):
        raise ValueError("invalid run effort")
    return Run(harness, model, effort or "unknown", usage_record(doc))


def read_usage(path: Path) -> SessionUsage:
    """Read a completed usage cache without recomputing its reports."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    started = doc["started"]
    if not isinstance(doc["runs"], list):
        raise ValueError("invalid session runs")
    if not isinstance(started, str):
        raise ValueError("invalid session start")
    key = doc.get("key")
    prices = doc.get("prices")
    return SessionUsage(
        started,
        iso_timestamp(started),
        usage_record(doc["total"]),
        tuple(map(run_record, doc["runs"])),
        key if isinstance(key, str) else None,
        prices if isinstance(prices, str) else None,
    )
