"""Follow the HTTP/1.1 exchanges of one connection as its bytes go by."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

from .framing import Body, Framing, framing_of, take_body
from .heads import METHOD, read_request, read_response, rewritten_request

HEAD_LIMIT = 256 * 1024
BODILESS = frozenset((204, 304))


class Mode(Enum):
    """What the tap does with the bytes: reads messages, counts them after an upgrade, or lets them by."""

    LIVE = "live"
    TUNNEL = "tunnel"
    DEAD = "dead"


@dataclass(slots=True)
class Exchange:
    """One request and what answered it."""

    started: float
    method: str
    target: str
    request_headers: list[tuple[str, str]]
    request_body: Body | None = None
    status: int | None = None
    response_headers: list[tuple[str, str]] = field(default_factory=list)
    response_body: Body | None = None
    upgraded: str | None = None
    sent: int = 0
    received: int = 0
    error: str | None = None


@dataclass(slots=True)
class Tap:
    """The state of one connection: the heads being collected and the exchanges not yet answered."""

    limit: int
    origin_form: bool
    readable: frozenset[str]
    emit: Callable[[Exchange, float], None]
    mode: Mode = Mode.LIVE
    request_head: bytearray = field(default_factory=bytearray)
    response_head: bytearray = field(default_factory=bytearray)
    sending: Exchange | None = None
    receiving: Exchange | None = None
    upgraded: Exchange | None = None
    waiting: deque[Exchange] = field(default_factory=deque)
    stopped: str | None = None


def stop(tap: Tap, why: str) -> bytes:
    """Stop reading messages on a connection: its bytes go by untouched from now on.

    Args:
        tap: The connection's state.
        why: What was not understood.

    Returns:
        The client's bytes held back so far, to send on.
    """
    held = bytes(tap.request_head)
    tap.request_head.clear()
    tap.mode, tap.stopped = Mode.DEAD, why
    return held


def is_request_start(head: bytearray) -> bool:
    """Tell whether the first bytes a client sent can open an HTTP/1.1 request.

    Args:
        head: The bytes held so far.

    Returns:
        False as soon as they cannot: a protocol that is not HTTP must not wait for an empty line.
    """
    start = bytes(head[:17])
    if b" " in start or len(start) == 17:
        return METHOD.match(start) is not None
    return all(byte == 45 or 65 <= byte <= 90 for byte in start)


def open_request(tap: Tap, raw: bytes) -> bytes:
    """Read a request's head and queue its exchange.

    Args:
        tap: The connection's state.
        raw: The head, ending with an empty line.

    Returns:
        The head to send to the server.
    """
    head = read_request(raw)
    framing, length = framing_of(head.headers, response=False)
    exchange = Exchange(time.time(), head.method, head.target, head.headers)
    if framing is not Framing.NONE:
        exchange.request_body = Body(framing, tap.limit, remaining=length)
        tap.sending = exchange
    tap.waiting.append(exchange)
    return rewritten_request(raw, origin_form=tap.origin_form, readable=tap.readable)


def client_bytes(tap: Tap, data: bytes) -> bytes:
    """Take bytes the client sent and give the bytes to send to the server.

    Args:
        tap: The connection's state.
        data: What the client sent.

    Returns:
        What the server gets: the same bytes, but for a rewritten head, and a head is held until it is whole.
    """
    out = bytearray()
    try:
        while data:
            if tap.mode is not Mode.LIVE:
                if tap.upgraded is not None:
                    tap.upgraded.sent += len(data)
                return bytes(out + data)
            if tap.sending is not None and tap.sending.request_body is not None:
                used = take_body(tap.sending.request_body, data)
                out += data[:used]
                data = data[used:]
                if tap.sending.request_body.done:
                    tap.sending = None
                continue
            tap.request_head += data
            data = b""
            end = tap.request_head.find(b"\r\n\r\n")
            if end < 0:
                if len(tap.request_head) > HEAD_LIMIT or not is_request_start(tap.request_head):
                    out += stop(tap, "what the client sent is not an HTTP/1.1 request")
                break
            raw, data = bytes(tap.request_head[: end + 4]), bytes(tap.request_head[end + 4 :])
            tap.request_head.clear()
            try:
                out += open_request(tap, raw)
            except ValueError as error:
                out += raw
                raise ValueError(f"a request head was not understood ({error})") from error
    except ValueError as error:
        out += stop(tap, str(error)) + data
    return bytes(out)


def finish(tap: Tap, exchange: Exchange) -> None:
    """Hand a finished exchange to Tap.emit.

    Args:
        tap: The connection's state.
        exchange: The exchange.
    """
    tap.emit(exchange, time.time())


def open_response(tap: Tap, raw: bytes) -> None:
    """Read a response's head and attach it to the oldest request waiting.

    Args:
        tap: The connection's state.
        raw: The head, ending with an empty line.
    """
    head = read_response(raw)
    if 100 <= head.status < 200 and head.status != 101:
        return None
    if not tap.waiting:
        raise ValueError("a response came with no request waiting")
    exchange = tap.waiting.popleft()
    exchange.status, exchange.response_headers = head.status, head.headers
    if head.status == 101:
        exchange.upgraded = dict(head.headers).get("upgrade", "")
        tap.mode, tap.upgraded = Mode.TUNNEL, exchange
        return None
    framing, length = framing_of(head.headers, response=True)
    if exchange.method == "HEAD" or head.status in BODILESS:
        framing = Framing.NONE
    if framing is Framing.NONE:
        return finish(tap, exchange)
    exchange.response_body = Body(framing, tap.limit, remaining=length)
    tap.receiving = exchange
    return None


def server_bytes(tap: Tap, data: bytes) -> bytes:
    """Read bytes the server sent, which go to the client as they are.

    Args:
        tap: The connection's state.
        data: What the server sent.

    Returns:
        Client bytes that were held back and must now go to the server: only after the tap stops or an upgrade.
    """
    try:
        while data and tap.mode is Mode.LIVE:
            if tap.receiving is not None and tap.receiving.response_body is not None:
                data = data[take_body(tap.receiving.response_body, data) :]
                if tap.receiving.response_body.done:
                    finish(tap, tap.receiving)
                    tap.receiving = None
                continue
            tap.response_head += data
            end = tap.response_head.find(b"\r\n\r\n")
            if end < 0:
                if len(tap.response_head) > HEAD_LIMIT:
                    raise ValueError("a response head has no end")
                return b""
            raw, data = bytes(tap.response_head[: end + 4]), bytes(tap.response_head[end + 4 :])
            tap.response_head.clear()
            open_response(tap, raw)
    except ValueError as error:
        return stop(tap, f"a response was not understood ({error})")
    if tap.upgraded is not None:
        tap.upgraded.received += len(data)
        held = bytes(tap.request_head)
        tap.request_head.clear()
        return held
    return b""


def close(tap: Tap) -> None:
    """Emit what a closed connection leaves unfinished.

    Args:
        tap: The connection's state.
    """
    if tap.receiving is not None and tap.receiving.response_body is not None:
        if tap.receiving.response_body.framing is not Framing.CLOSE:
            tap.receiving.error = "the connection closed before the end of the response"
        finish(tap, tap.receiving)
    if tap.upgraded is not None:
        finish(tap, tap.upgraded)
    for exchange in tap.waiting:
        exchange.error = tap.stopped or "the connection closed before a response"
        finish(tap, exchange)
    tap.receiving = tap.upgraded = None
    tap.waiting.clear()
