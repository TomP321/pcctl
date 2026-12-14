"""Serve one client of the recorder: a CONNECT tunnel, read when it carries HTTP/1.1 over TLS, or a clear request."""

from __future__ import annotations

import contextlib
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial

from .authority import Authority, server_context
from .clients import client_program
from .configuration import Config
from .exchanges import Exchange, Tap, client_bytes, close, server_bytes
from .heads import read_request
from .hello import Hello
from .peek import client_hello, first_head
from .pump import pump
from .records import Client, Journal, Target, append, exchange_line, tunnel_line

CONNECT_TIMEOUT_S = 30
REFUSED_FOR_S = 600
ESTABLISHED = b"HTTP/1.1 200 Connection established\r\n\r\n"
UNREACHABLE = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
BAD_REQUEST = b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


@dataclass(slots=True)
class Trace:
    """The recorder's state: its settings, its authority, its file and the hosts whose clients refused it."""

    config: Config
    authority: Authority
    journal: Journal
    readable: frozenset[str]
    redact: Callable[[str], str]
    refused: dict[str, float] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass(slots=True)
class Counter:
    """The bytes of a tunnel that is not read."""

    sent: int = 0
    received: int = 0


def passes(state: Trace, host: str) -> str | None:
    """Tell why a host's TLS is not read, if it is not.

    Args:
        state: The recorder's state.
        host: The host.

    Returns:
        The reason, or None when it is read.
    """
    if any(host == name or host.endswith("." + name) for name in state.config.passed):
        return "the host is in SANDBOX_HTTP_TRACE_PASS"
    with state.lock:
        since = state.refused.get(host)
        if since is not None and time.monotonic() - since < REFUSED_FOR_S:
            return "a client refused the recorder's certificate for this host"
        state.refused.pop(host, None)
    return None


def opaque(state: Trace, client: socket.socket, server: socket.socket, target: Target, who: Client, why: str) -> None:
    """Carry a tunnel without reading it, and write down its size.

    Args:
        state: The recorder's state.
        client: The client's socket.
        server: The server's socket.
        target: Where the tunnel goes.
        who: The program that asked.
        why: Why it is not read.
    """
    started, counter = time.time(), Counter()

    def count_sent(data: bytes) -> bytes:
        """Count what the client sent."""
        counter.sent += len(data)
        return data

    def count_received(data: bytes) -> bytes:
        """Count what the server sent."""
        counter.received += len(data)
        return b""

    try:
        pump(client, server, count_sent, count_received)
    finally:
        line = tunnel_line(started, time.time(), target, who, counter.sent, counter.received)
        append(state.journal, {**line, "reason": why})


def read_exchanges(state: Trace, client: socket.socket, server: socket.socket, target: Target, who: Client) -> None:
    """Carry a connection that speaks HTTP/1.1 and write down each exchange.

    Args:
        state: The recorder's state.
        client: The client's socket, TLS already answered when the target is https.
        server: The server's socket.
        target: Where the connection goes.
        who: The program that asked.
    """

    def emit(exchange: Exchange, ended: float) -> None:
        """Write the line of a finished exchange."""
        append(state.journal, exchange_line(exchange, ended, target, who))

    tap = Tap(state.config.body_limit, target.scheme == "http", state.readable, emit)
    try:
        pump(client, server, partial(client_bytes, tap), partial(server_bytes, tap))
    finally:
        close(tap)


def decrypted(
    state: Trace, client: socket.socket, server: socket.socket, target: Target, who: Client, hello: Hello
) -> str | None:
    """Stand between a client and a server that speak TLS, and read their HTTP/1.1.

    Args:
        state: The recorder's state.
        client: The client's socket, its hello not yet taken.
        server: A fresh connection to the server.
        target: Where the tunnel goes.
        who: The program that asked.
        hello: The client's hello.

    Returns:
        None when the connection was served; else why the server's side could not be read, the client untouched.
    """
    upstream = ssl.create_default_context()
    upstream.set_alpn_protocols(["http/1.1"])
    try:
        secure = upstream.wrap_socket(server, server_hostname=hello.name or target.host)
    except (ssl.SSLError, OSError) as error:
        return f"the server's TLS could not be checked ({str(error)[:160]})"
    with secure:
        try:
            context = server_context(state.authority, hello.name or target.host)
            client.settimeout(CONNECT_TIMEOUT_S)
            answered = context.wrap_socket(client, server_side=True)
        except (ssl.SSLError, OSError, ValueError, RuntimeError) as error:
            with state.lock:
                state.refused[target.host] = time.monotonic()
            line = tunnel_line(time.time(), time.time(), target, who, 0, 0)
            append(state.journal, {**line, "error": f"the client did not accept the recorder ({str(error)[:160]})"})
            return None
        with answered:
            read_exchanges(state, answered, secure, target, who)
    return None


def tunnel(state: Trace, client: socket.socket, authority: str, who: Client) -> None:
    """Serve a CONNECT: reach the server, then read the tunnel or carry it as it is.

    Args:
        state: The recorder's state.
        client: The client's socket, the CONNECT head already taken.
        authority: The request's target, host:port.
        who: The program that asked.
    """
    host, unused_colon, port = authority.rpartition(":")
    target = Target("https", host.strip("[]").lower(), int(port))
    started = time.time()
    try:
        server = socket.create_connection((target.host, target.port), timeout=CONNECT_TIMEOUT_S)
    except OSError as error:
        client.sendall(UNREACHABLE)
        line = tunnel_line(started, time.time(), target, who, 0, 0)
        return append(state.journal, {**line, "error": f"the server was not reached ({error})"})
    with server:
        client.sendall(ESTABLISHED)
        hello = client_hello(client)
        why = passes(state, target.host)
        if not hello.tls:
            why = "the tunnel does not carry TLS"
        elif hello.protocols and "http/1.1" not in hello.protocols:
            why = f"the client speaks only {', '.join(hello.protocols)}"
        if why is None:
            why = decrypted(state, client, server, target, who, hello)
            if why is None:
                return None
            # the failed handshake used that connection up; the client's hello is still in its socket
            with socket.create_connection((target.host, target.port), timeout=CONNECT_TIMEOUT_S) as again:
                return opaque(state, client, again, target, who, why)
        return opaque(state, client, server, target, who, why)


def clear_request(state: Trace, client: socket.socket, target_text: str, who: Client) -> None:
    """Serve a request made to the recorder in clear: reach its server and read the exchange.

    Args:
        state: The recorder's state.
        client: The client's socket, the request still in it.
        target_text: The request's target, http://host[:port]/path.
        who: The program that asked.
    """
    scheme, unused_separator, rest = target_text.partition("://")
    host, unused_colon, port = rest.split("/")[0].split("?")[0].rpartition("@")[2].partition(":")
    if scheme.lower() != "http" or not host:
        client.sendall(BAD_REQUEST)
        return None
    target = Target("http", host.strip("[]").lower(), int(port or 80))
    try:
        server = socket.create_connection((target.host, target.port), timeout=CONNECT_TIMEOUT_S)
    except OSError as error:
        client.sendall(UNREACHABLE)
        line = tunnel_line(time.time(), time.time(), target, who, 0, 0)
        return append(state.journal, {**line, "error": f"the server was not reached ({error})"})
    with server:
        read_exchanges(state, client, server, target, who)
    return None


def serve_client(state: Trace, client: socket.socket, peer_port: int) -> None:
    """Serve one connection to the recorder until it ends.

    Args:
        state: The recorder's state.
        client: The client's socket.
        peer_port: The port it connected from.
    """
    with client:
        head = first_head(client)
        try:
            request = read_request(head) if head else None
        except ValueError:
            request = None
        if request is None:
            with contextlib.suppress(OSError):
                client.sendall(BAD_REQUEST)
            return None
        who = client_program(peer_port, state.config.listen[1])
        if who.command:
            who = replace(who, command=state.redact(who.command))
        client.settimeout(CONNECT_TIMEOUT_S)
        if request.method != "CONNECT":
            return clear_request(state, client, request.target, who)
        client.recv(len(head))
        return tunnel(state, client, request.target, who)
