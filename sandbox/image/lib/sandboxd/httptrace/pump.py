"""Carry bytes between a client and a server until one of them closes."""

from __future__ import annotations

import contextlib
import select
import socket
import ssl
from collections.abc import Callable

CHUNK = 65536
HIGH_WATER = 1 << 20
WAIT_MS = 60_000
FLUSH_TIMEOUT_S = 10


def receive(sock: socket.socket) -> bytes | None:
    """Read what a non-blocking socket has.

    Args:
        sock: The socket.

    Returns:
        The bytes, empty when there are none now, None when the other end closed or failed.
    """
    try:
        data = sock.recv(CHUNK)
    except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError, InterruptedError):
        return b""
    except OSError:
        return None
    return data or None


def send(sock: socket.socket, buffer: bytearray) -> bool:
    """Write what a non-blocking socket takes from the front of a buffer.

    Args:
        sock: The socket.
        buffer: The bytes waiting for it.

    Returns:
        False when the other end closed or failed.
    """
    try:
        sent = sock.send(buffer)
    except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError, InterruptedError):
        return True
    except OSError:
        return False
    del buffer[:sent]
    return True


def has_pending(sock: socket.socket) -> bool:
    """Tell whether a TLS socket holds decrypted bytes that poll() cannot see.

    Args:
        sock: The socket.

    Returns:
        True when recv() would give bytes without the socket being readable.
    """
    return isinstance(sock, ssl.SSLSocket) and sock.pending() > 0


def pump(
    client: socket.socket,
    server: socket.socket,
    from_client: Callable[[bytes], bytes],
    from_server: Callable[[bytes], bytes],
) -> None:
    """Relay both ways until the server closes, or the client does and what it sent is delivered.

    Args:
        client: The client's socket.
        server: The server's socket.
        from_client: Takes what the client sent and returns what the server gets.
        from_server: Takes what the server sent, which the client gets as it is, and returns bytes for the server.
    """
    for sock in (client, server):
        sock.settimeout(0)
    to_server, to_client = bytearray(), bytearray()
    client_open, told_server = True, False
    gone = select.POLLERR | select.POLLHUP | select.POLLNVAL
    poller = select.poll()
    poller.register(client, 0)
    poller.register(server, 0)
    while True:
        if not client_open and not to_server and not told_server:
            if isinstance(server, ssl.SSLSocket):
                break
            # a client may stop sending and still wait for the answer: the server is told, and read to its end
            try:
                server.shutdown(socket.SHUT_WR)
            except OSError:
                break
            told_server = True
        read_client = client_open and len(to_server) < HIGH_WATER
        read_server = len(to_client) < HIGH_WATER
        poller.modify(client, (select.POLLIN if read_client else 0) | (select.POLLOUT if to_client else 0))
        poller.modify(server, (select.POLLIN if read_server else 0) | (select.POLLOUT if to_server else 0))
        pending = (read_client and has_pending(client)) or (read_server and has_pending(server))
        ready = dict(poller.poll(0 if pending else WAIT_MS))
        if not client_open and ready.get(client.fileno(), 0) & gone:
            return
        if read_server and (ready.get(server.fileno(), 0) & (select.POLLIN | gone) or has_pending(server)):
            data = receive(server)
            if data is None:
                break
            to_client += data
            to_server += from_server(data) if data else b""
        if read_client and (ready.get(client.fileno(), 0) & (select.POLLIN | gone) or has_pending(client)):
            data = receive(client)
            if data is None:
                client_open = False
            else:
                to_server += from_client(data) if data else b""
        if to_server and not send(server, to_server):
            break
        if to_client and not send(client, to_client):
            return
    client.settimeout(FLUSH_TIMEOUT_S)
    with contextlib.suppress(OSError):
        client.sendall(to_client)
