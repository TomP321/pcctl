"""The HTTP requests the containers' request recorders wrote down, listed and read back one by one."""

from __future__ import annotations

import json
import os
import re
import time
import zlib
from collections.abc import Iterator
from pathlib import Path

from ..common import Document
from .context import Monitor
from .request_scopes import Scope, all_scopes

SOURCE = "http"
BLOCK = 1 << 20
MESSAGES = b',"request":{"size":'
MESSAGE_SIZE = re.compile(rb',"(request|response)":\{"size":(\d+)')
ROW_FIELDS = ("t", "ms", "kind", "method", "scheme", "host", "port", "path", "status", "program", "pid")
ROW_SIZES = ("request_size", "response_size")
ROW_NOTES = ("upgraded", "sent", "received", "reason", "error")


def day_files(store: str, since: float | None, until: float | None) -> list[Path]:
    """List a store's daily request files that can hold lines of a period.

    Args:
        store: The record store of the main sandbox or of a worker.
        since: The period's start, if any.
        until: Its end, if any.

    Returns:
        The files, oldest first.
    """
    try:
        names = sorted(entry.name for entry in (Path(store) / SOURCE).iterdir() if entry.name.endswith(".jsonl"))
    except OSError:
        return []
    first = time.strftime(f"{SOURCE}-%Y%m%d.jsonl", time.localtime(since - 86400)) if since else ""
    last = time.strftime(f"{SOURCE}-%Y%m%d.jsonl", time.localtime(until + 86400)) if until else "~"
    return [Path(store) / SOURCE / name for name in names if first <= name <= last]


def newest_lines(path: Path) -> Iterator[bytes]:
    """Read a file's lines from the last to the first, a block at a time.

    Args:
        path: The file.

    Yields:
        Each line that is not empty, without its end.
    """
    try:
        with path.open("rb") as stream:
            position, rest = stream.seek(0, os.SEEK_END), b""
            while position > 0:
                size = min(BLOCK, position)
                position -= size
                stream.seek(position)
                first, *later = (stream.read(size) + rest).split(b"\n")
                rest = first
                yield from (line for line in reversed(later) if line)
            if rest:
                yield rest
    except OSError:
        return


def line_head(raw: bytes) -> Document | None:
    """Parse a line without its messages, which hold most of its bytes.

    Args:
        raw: The line as the recorder wrote it.

    Returns:
        Its fields with "request_size" and "response_size" in place of the messages, or None for what is no line.
    """
    cut = raw.find(MESSAGES)
    try:
        line = json.loads(raw if cut < 0 else raw[:cut] + b"}")
    except ValueError:
        return None
    if not isinstance(line, dict):
        return None
    sizes = {side.decode(): int(size) for side, size in MESSAGE_SIZE.findall(raw[cut:])} if cut >= 0 else {}
    for side in ("request", "response"):
        message = line.pop(side, None)
        whole = message.get("size") if isinstance(message, dict) else None
        line[f"{side}_size"] = sizes.get(side, whole)
    return line


def store_requests(store: str, since: float | None, until: float | None) -> Iterator[tuple[bytes, Document]]:
    """Read the request lines of one store within a period, the newest first.

    Args:
        store: The record store.
        since: The period's start, if any.
        until: Its end, if any.

    Yields:
        A line's bytes and what line_head() gives for it.
    """
    for path in reversed(day_files(store, since, until)):
        for raw in newest_lines(path):
            line = line_head(raw)
            if line is None:
                continue
            moment = line.get("t")
            if not isinstance(moment, int | float):
                continue
            # a line is written when its exchange ends: nothing above one that ended before the period is in it
            if since is not None and moment + float(line.get("ms") or 0) / 1000 < since:
                return
            if (since is None or moment >= since) and (until is None or moment <= until):
                yield raw, line


def request_id(machine: str, raw: bytes, line: Document) -> str:
    """Name a line so that request_detail() finds it again.

    Args:
        machine: The machine it came from.
        raw: Its bytes.
        line: Its document.

    Returns:
        <machine>~<time>~<checksum of the bytes>.
    """
    return f"{machine}~{line['t']}~{zlib.crc32(raw):08x}"


def request_rows(scopes: list[Scope], grep: str, limit: int) -> list[Document]:
    """List the requests of some containers without their headers and bodies.

    Args:
        scopes: The stores and periods to read, as all_scopes() or session_scopes() give.
        grep: Lower-case text the method, URL, status or program must contain; empty for all.
        limit: The most rows, the newest kept.

    Returns:
        The rows in time order: the line's fields of ROW_FIELDS, ROW_SIZES and ROW_NOTES, its id and machine.
    """
    rows: list[Document] = []
    for scope in scopes:
        kept = 0
        for raw, line in store_requests(scope.store, scope.since, scope.until):
            url = f"{line.get('scheme') or ''}://{line.get('host')}:{line.get('port')}{line.get('path') or ''}"
            if grep and grep not in f"{line.get('method')} {url} {line.get('status')} {line.get('program')}".lower():
                continue
            row = {name: line.get(name) for name in ROW_FIELDS + ROW_SIZES}
            row.update({name: line[name] for name in ROW_NOTES if line.get(name) is not None})
            rows.append({"id": request_id(scope.machine, raw, line), "machine": scope.machine, **row})
            kept += 1
            if kept == limit:
                break
    rows.sort(key=lambda row: float(row["t"]))
    return rows[-limit:]


def request_detail(state: Monitor, identifier: str) -> Document | None:
    """Find one request with its headers and bodies.

    Args:
        state: The monitor's state.
        identifier: What request_id() gave.

    Returns:
        The whole line with its id and machine, or None when no line has that identifier.
    """
    machine, unused_separator, rest = identifier.partition("~")
    try:
        moment = float(rest.partition("~")[0])
    except ValueError:
        return None
    for scope in all_scopes(state, moment, moment, machine):
        for raw, line in store_requests(scope.store, scope.since, scope.until):
            if request_id(machine, raw, line) == identifier:
                return {"id": identifier, "machine": machine, **json.loads(raw)}
    return None


def requests_text(rows: list[Document]) -> str:
    """Format request rows as text, one per line.

    Args:
        rows: What request_rows() gave.

    Returns:
        The lines, or a sentence when there are none.
    """
    lines = []
    for row in rows:
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["t"]))
        if row.get("kind") == "tunnel":
            what = f"TUNNEL {row.get('host')}:{row.get('port')}  ({row.get('reason') or row.get('error')})"
        else:
            url = f"{row.get('scheme')}://{row.get('host')}{row.get('path') or ''}"
            what = f"{row.get('method')} {url}  {row.get('status') or row.get('error')}"
        lines.append(f"{when}  {row['machine']}  {row.get('program') or '?'}  {what}  {row.get('ms')} ms\n")
    return "".join(lines) or "No requests recorded match these filters.\n"
