"""Docker Engine API over its Unix socket."""

import http.client
import json
import socket
from typing import Protocol

from ..common import Document


class DockerError(Exception):
    """A Docker API failure."""

    def __init__(self, status: int, msg: object) -> None:
        super().__init__(f"Docker {status}: {msg}")
        self.status = status


class UnixConnection(http.client.HTTPConnection):
    """HTTP transport over a Unix socket."""

    def __init__(self, path: str, timeout: float = 60) -> None:
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self) -> None:
        """Connect the HTTP transport to the Unix socket."""
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class DockerAPI(Protocol):
    """The Docker request interface."""

    def __call__(
        self,
        method: str,
        path: str,
        body: Document | None = None,
        timeout: float = 60,
        ok: tuple[int, ...] = (200, 201, 204, 304),
        *,
        raw: bool = False,
    ) -> object:
        """Send a Docker API request."""
        ...


class DockerClient:
    """Client for the Docker Engine API."""

    def __init__(self, socket_path: str) -> None:
        self.socket_path = socket_path

    def __call__(
        self,
        method: str,
        path: str,
        body: Document | None = None,
        timeout: float = 60,
        ok: tuple[int, ...] = (200, 201, 204, 304),
        *,
        raw: bool = False,
    ) -> object:
        """Send a Docker API request."""
        conn = UnixConnection(self.socket_path, timeout)

        try:
            payload_bytes = json.dumps(body).encode() if body is not None else None
            conn.request(
                method, "/v1.45" + path, payload_bytes, {"Content-Type": "application/json"} if payload_bytes else {}
            )
            r = conn.getresponse()
            payload = r.read()
        finally:
            conn.close()
        if r.status not in ok:
            try:
                msg = json.loads(payload).get("message")
            except ValueError:
                msg = payload.decode("utf-8", "replace")[:300]
            raise DockerError(r.status, msg)
        if raw:
            return payload
        return json.loads(payload) if payload.strip() else None


class Stream(Protocol):
    """The raw two-way stream of an attached exec, a socket in production."""

    def recv(self, size: int, /) -> bytes:
        """Read what the program wrote; empty at its end."""
        ...

    def sendall(self, data: bytes, /) -> None:
        """Write to the program's standard input."""
        ...

    def shutdown(self, how: int, /) -> None:
        """Stop both directions, waking a reader blocked in recv()."""
        ...

    def close(self) -> None:
        """Release the stream."""
        ...


def attach_exec(socket_path: str, exec_id: str, timeout: float = 60) -> tuple[socket.socket, bytes]:
    """Start an exec created with a TTY and take over its connection as the program's terminal.

    Args:
        socket_path: The Docker socket.
        exec_id: The exec created with AttachStdin, AttachStdout and Tty.
        timeout: Seconds to wait for Docker's answer.

    Returns:
        The connection, now the raw stream of the terminal, and what the program wrote with the answer.
    """
    body = json.dumps({"Detach": False, "Tty": True}).encode()
    head = (
        f"POST /v1.45/exec/{exec_id}/start HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
        f"Connection: Upgrade\r\nUpgrade: tcp\r\nContent-Length: {len(body)}\r\n\r\n"
    ).encode()
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.settimeout(timeout)
        connection.connect(socket_path)
        connection.sendall(head + body)
        received = b""
        while b"\r\n\r\n" not in received:
            chunk = connection.recv(4096)
            if not chunk or len(received) > 65536:
                raise DockerError(502, f"exec {exec_id[:12]}: no complete answer to the attach request")
            received += chunk
        header, unused_separator, rest = received.partition(b"\r\n\r\n")
        words = header.split(b"\r\n", 1)[0].split()
        status = int(words[1]) if len(words) > 1 and words[1].isdigit() else 0
        # 101 switches protocols; an engine that answers 200 also hands over the raw stream
        if status not in (101, 200):
            raise DockerError(status, rest.decode("utf-8", "replace")[:300])
        connection.settimeout(None)
    except BaseException:
        connection.close()
        raise
    return connection, rest


def demultiplex(payload: bytes) -> bytes:
    """Join the frames of an exec's output attached without a TTY.

    Args:
        payload: Frames of an 8-byte header (stream, three zero bytes, big-endian length) and their bytes.

    Returns:
        The standard output and error, in the order written.
    """
    output = b""
    while len(payload) >= 8:
        length = int.from_bytes(payload[4:8], "big")
        output += payload[8 : 8 + length]
        payload = payload[8 + length :]
    return output
