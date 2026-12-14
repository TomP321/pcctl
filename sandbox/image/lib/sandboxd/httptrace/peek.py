"""Look at what a client sent first without taking it from its socket."""

from __future__ import annotations

import socket
import time

from .hello import Hello, read_hello

HEAD_LIMIT = 65536
HEAD_TIMEOUT_S = 30
HELLO_TIMEOUT_S = 5


def peeked(client: socket.socket, wanted: int, timeout_s: float) -> bytes:
    """Look at the bytes a client sent without taking them.

    Args:
        client: The client's socket.
        wanted: Return as soon as this many are there.
        timeout_s: Or when this long went by.

    Returns:
        The bytes there, possibly none.
    """
    deadline = time.monotonic() + timeout_s
    seen = b""
    while time.monotonic() < deadline:
        client.settimeout(max(0.05, deadline - time.monotonic()))
        try:
            now = client.recv(wanted, socket.MSG_PEEK)
        except (TimeoutError, BlockingIOError):
            break
        if not now or len(now) >= wanted:
            return now
        if len(now) == len(seen):
            time.sleep(0.01)
        seen = now
    return seen


def first_head(client: socket.socket) -> bytes:
    """Look at the head of the client's first request, left in the socket.

    Args:
        client: The client's socket.

    Returns:
        The head, ending with an empty line; empty when none came whole.
    """
    deadline = time.monotonic() + HEAD_TIMEOUT_S
    seen = b""
    while time.monotonic() < deadline and len(seen) < HEAD_LIMIT:
        now = peeked(client, len(seen) + 1, deadline - time.monotonic())
        end = now.find(b"\r\n\r\n")
        if end >= 0:
            return now[: end + 4]
        if len(now) <= len(seen):
            break
        seen = now
    return b""


def client_hello(client: socket.socket) -> Hello:
    """Read what a client sends first in a tunnel, left in the socket.

    Args:
        client: The client's socket.

    Returns:
        Its hello; not TLS when nothing that looks like one came in HELLO_TIMEOUT_S.
    """
    deadline = time.monotonic() + HELLO_TIMEOUT_S
    seen = b""
    while time.monotonic() < deadline:
        now = peeked(client, len(seen) + 1, deadline - time.monotonic())
        hello = read_hello(now)
        if hello is not None:
            return hello
        if len(now) <= len(seen):
            break
        seen = now
    return Hello(tls=False)
