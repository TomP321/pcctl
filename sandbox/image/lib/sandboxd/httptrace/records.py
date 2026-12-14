"""The lines of http.jsonl: one per exchange or tunnel."""

from __future__ import annotations

import base64
import json
import threading
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from ..common import Document
from .exchanges import Exchange
from .framing import Body
from .masking import masked, masked_target, masked_text

MAX_BYTES, KEEP = 50_000_000, 3
TEXT_TYPES = ("text/", "json", "xml", "javascript", "x-www-form-urlencoded", "event-stream", "graphql")


@dataclass(frozen=True, slots=True)
class Target:
    """Where a connection goes."""

    scheme: str
    host: str
    port: int


@dataclass(frozen=True, slots=True)
class Client:
    """The program that opened a connection, when it was found."""

    pid: int | None = None
    program: str | None = None
    command: str | None = None


@dataclass(slots=True)
class Journal:
    """The file the lines go to."""

    path: Path
    lock: threading.Lock = field(default_factory=threading.Lock)


def readable_codings() -> frozenset[str]:
    """List the content codings decoded() undoes on this Python.

    Returns:
        gzip and deflate, and zstd where the standard library has it.
    """
    import importlib.util

    plain = ("gzip", "x-gzip", "deflate", "identity")
    try:
        found = importlib.util.find_spec("compression.zstd") is not None
    except ImportError:
        found = False
    return frozenset((*plain, "zstd") if found else plain)


def decoded(kept: bytes, coding: str, limit: int) -> bytes | None:
    """Undo one content coding on the first bytes of a body.

    Args:
        kept: The bytes kept, which may stop before the body's end.
        coding: The coding's name.
        limit: The most bytes to return.

    Returns:
        The decoded bytes, or None when the coding is not one of readable_codings() or the bytes are not in it.
    """
    try:
        if coding in ("gzip", "x-gzip"):
            return zlib.decompressobj(47).decompress(kept, limit)
        if coding == "deflate":
            try:
                return zlib.decompressobj().decompress(kept, limit)
            except zlib.error:
                return zlib.decompressobj(-15).decompress(kept, limit)
        if coding == "zstd":
            import importlib

            decompressor = importlib.import_module("compression.zstd").ZstdDecompressor()
            return bytes(decompressor.decompress(kept, limit))
    except (zlib.error, ImportError, ValueError, OSError, EOFError):
        return None
    return kept if coding in ("", "identity") else None


def body_view(body: Body | None, headers: list[tuple[str, str]]) -> Document:
    """Describe a body for a line: its size and its first bytes, as text when they are text.

    Args:
        body: The body read, if the message had one.
        headers: The message's headers, names in lower case.

    Returns:
        {"size"} with "text" or "base64", "clipped" when bytes are missing and "coding" when it stayed encoded.
    """
    if body is None or body.size == 0:
        return {"size": 0}
    values = dict(headers)
    view: Document = {"size": body.size}
    content = bytes(body.kept)
    for coding in reversed([part.strip().lower() for part in values.get("content-encoding", "").split(",") if part]):
        plain = decoded(content, coding, max(body.limit, 1))
        if plain is None:
            view["coding"] = coding
            break
        content = plain
    if body.size > len(body.kept):
        view["clipped"] = True
    kind = values.get("content-type", "").lower()
    if "coding" not in view and (any(mark in kind for mark in TEXT_TYPES) or not kind):
        try:
            view["text"] = masked_text(content.decode("utf-8", "replace" if kind else "strict"), kind)
            return view
        except UnicodeDecodeError:
            pass
    view["base64"] = base64.b64encode(content).decode("ascii")
    return view


def message_view(headers: list[tuple[str, str]], body: Body | None) -> Document:
    """Describe one message of an exchange.

    Args:
        headers: Its headers, names in lower case.
        body: Its body, if any.

    Returns:
        {"size", "headers": [[name, value]], ...} with what body_view() gives: the size first, for a reader of heads.
    """
    view = body_view(body, headers)
    shown = [[name, masked(name, value)] for name, value in headers]
    return {"size": view.pop("size"), "headers": shown, **view}


def client_fields(client: Client) -> Document:
    """Give the fields that say which program asked.

    Args:
        client: The program, as far as it was found.

    Returns:
        "pid", "program" and "command", each only when known.
    """
    command = None if client.command is None else masked_text(client.command, "")
    found = {"pid": client.pid, "program": client.program, "command": command}
    return {name: value for name, value in found.items() if value is not None}


def exchange_line(exchange: Exchange, ended: float, target: Target, client: Client) -> Document:
    """Build the line of an exchange.

    Args:
        exchange: The exchange.
        ended: When it ended.
        target: Where the connection went.
        client: The program that asked.

    Returns:
        The line's document, kind "http".
    """
    path = exchange.target
    if "://" in path.split("?")[0]:
        path = "/" + path.split("://", 1)[1].partition("/")[2]
    line: Document = {
        "t": round(exchange.started, 3),
        "ms": max(0, round((ended - exchange.started) * 1000)),
        "kind": "http",
        "method": exchange.method,
        "scheme": target.scheme,
        "host": target.host,
        "port": target.port,
        "path": masked_target(path),
        "status": exchange.status,
        **client_fields(client),
    }
    if exchange.upgraded is not None:
        line.update(upgraded=exchange.upgraded, sent=exchange.sent, received=exchange.received)
    if exchange.error:
        line["error"] = exchange.error
    # the messages come last: the monitor's request_log lists a line from what precedes them
    line["request"] = message_view(exchange.request_headers, exchange.request_body)
    line["response"] = message_view(exchange.response_headers, exchange.response_body)
    return line


def tunnel_line(started: float, ended: float, target: Target, client: Client, sent: int, received: int) -> Document:
    """Build the line of a connection that was not read.

    Args:
        started: When it opened.
        ended: When it closed.
        target: Where it went.
        client: The program that asked.
        sent: Bytes to the server.
        received: Bytes from it.

    Returns:
        The line's document, kind "tunnel"; the caller adds "reason" or "error".
    """
    return {
        "t": round(started, 3),
        "ms": max(0, round((ended - started) * 1000)),
        "kind": "tunnel",
        "host": target.host,
        "port": target.port,
        "sent": sent,
        "received": received,
        **client_fields(client),
    }


def append(journal: Journal, line: Document) -> None:
    """Append a line, and rotate the file when it has grown past MAX_BYTES.

    Args:
        journal: The file.
        line: The document.
    """
    text = json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n"
    with journal.lock:
        journal.path.parent.mkdir(parents=True, exist_ok=True)
        with journal.path.open("a", encoding="utf-8") as stream:
            stream.write(text)
            grown = stream.tell() > MAX_BYTES
        if grown:
            for index in range(KEEP - 1, 0, -1):
                older = journal.path.with_name(f"{journal.path.name}.{index}")
                if older.exists():
                    older.replace(journal.path.with_name(f"{journal.path.name}.{index + 1}"))
            journal.path.replace(journal.path.with_name(f"{journal.path.name}.1"))
