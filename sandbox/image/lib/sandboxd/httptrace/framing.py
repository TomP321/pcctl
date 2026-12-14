"""Find where the body of an HTTP/1.1 message ends in a stream of bytes."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Framing(Enum):
    """How a body's end is known."""

    NONE = "none"
    LENGTH = "length"
    CHUNKED = "chunked"
    CLOSE = "close"


class Phase(Enum):
    """Where a chunked body is."""

    SIZE = "size"
    DATA = "data"
    DATA_END = "data-end"
    TRAILERS = "trailers"


@dataclass(slots=True)
class Body:
    """A body being read: what is left of it, how much went by, and its first bytes."""

    framing: Framing
    limit: int
    remaining: int = 0
    phase: Phase = Phase.SIZE
    line: bytearray = field(default_factory=bytearray)
    size: int = 0
    kept: bytearray = field(default_factory=bytearray)
    done: bool = False


def keep(body: Body, data: bytes) -> None:
    """Count body bytes and keep them up to Body.limit.

    Args:
        body: The body.
        data: Bytes of its content.
    """
    body.size += len(data)
    if len(body.kept) < body.limit:
        body.kept += data[: body.limit - len(body.kept)]


def take_line(body: Body, data: bytes) -> tuple[int, bytes | None]:
    """Collect one line of a chunked body's framing.

    Args:
        body: The body; Body.line holds the part of the line seen before.
        data: The bytes at hand.

    Returns:
        How many bytes were used, and the line without its end when it is complete.
    """
    end = data.find(b"\n")
    if end < 0:
        body.line += data
        return len(data), None
    line = bytes(body.line + data[:end]).rstrip(b"\r")
    body.line.clear()
    return end + 1, line


def take_chunked(body: Body, data: bytes) -> int:
    """Consume bytes of a chunked body.

    Args:
        body: The body.
        data: The bytes at hand.

    Returns:
        How many of them belong to the body.
    """
    used = 0
    while used < len(data) and not body.done:
        if body.phase is Phase.DATA:
            part = data[used : used + body.remaining]
            keep(body, part)
            used += len(part)
            body.remaining -= len(part)
            if body.remaining == 0:
                body.phase = Phase.DATA_END
            continue
        taken, line = take_line(body, data[used:])
        used += taken
        if line is None:
            continue
        if body.phase is Phase.SIZE:
            body.remaining = int(line.split(b";")[0].strip() or b"0", 16)
            body.phase = Phase.DATA if body.remaining else Phase.TRAILERS
        elif body.phase is Phase.DATA_END:
            body.phase = Phase.SIZE
        elif not line:
            body.done = True
    return used


def take_body(body: Body, data: bytes) -> int:
    """Consume the bytes of a body from the front of a stream; Body.done says when it ended.

    Args:
        body: The body.
        data: The bytes at hand.

    Returns:
        How many of them belong to the body.
    """
    if body.framing is Framing.CHUNKED:
        return take_chunked(body, data)
    if body.framing is Framing.CLOSE:
        keep(body, data)
        return len(data)
    part = data[: body.remaining]
    keep(body, part)
    body.remaining -= len(part)
    body.done = body.remaining == 0
    return len(part)


def framing_of(headers: list[tuple[str, str]], *, response: bool) -> tuple[Framing, int]:
    """Read how a message's body is delimited from its headers.

    Args:
        headers: The headers, names in lower case.
        response: A response without a length runs to the end of the connection; a request has no body.

    Returns:
        The framing, and the length when it is LENGTH.
    """
    values = dict(headers)
    if "chunked" in values.get("transfer-encoding", "").lower():
        return Framing.CHUNKED, 0
    if "content-length" in values:
        length = int(values["content-length"].split(",")[0].strip())
        return (Framing.LENGTH, length) if length > 0 else (Framing.NONE, 0)
    return (Framing.CLOSE, 0) if response else (Framing.NONE, 0)
