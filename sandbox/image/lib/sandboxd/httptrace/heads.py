"""Parse and rewrite the head of an HTTP/1.1 message."""

from __future__ import annotations

import re
from dataclasses import dataclass

METHOD = re.compile(rb"[A-Z][A-Z-]{1,15} ")
REQUEST_LINE = re.compile(r"([A-Z][A-Z-]{1,15}) (\S+) (HTTP/1\.[01])")
STATUS_LINE = re.compile(r"HTTP/1\.[01] ([0-9]{3})(?: (.*))?")
HOP_HEADERS = frozenset(("proxy-connection", "proxy-authorization", "connection"))


@dataclass(frozen=True, slots=True)
class Head:
    """A parsed head: for a request its method and target, for a response its status and reason."""

    method: str
    target: str
    status: int
    reason: str
    headers: list[tuple[str, str]]


def header_lines(raw: bytes) -> tuple[str, list[tuple[bytes, str, str]]]:
    """Split a head into its first line and its header lines.

    Args:
        raw: The head, ending with an empty line.

    Returns:
        The first line, and for each header its bytes, its name in lower case and its value.
    """
    lines = raw[:-4].split(b"\r\n")
    headers = []
    for line in lines[1:]:
        name, colon, value = line.decode("latin-1").partition(":")
        if not colon or not name or name != name.strip():
            raise ValueError("a header line has no name")
        headers.append((line, name.lower(), value.strip()))
    return lines[0].decode("latin-1"), headers


def read_request(raw: bytes) -> Head:
    """Parse a request's head.

    Args:
        raw: The head, ending with an empty line.

    Returns:
        The head, with header names in lower case.
    """
    first, headers = header_lines(raw)
    line = REQUEST_LINE.fullmatch(first)
    if line is None:
        raise ValueError("not an HTTP/1.1 request line")
    return Head(line[1], line[2], 0, "", [(name, value) for unused_line, name, value in headers])


def read_response(raw: bytes) -> Head:
    """Parse a response's head.

    Args:
        raw: The head, ending with an empty line.

    Returns:
        The head, with header names in lower case.
    """
    first, headers = header_lines(raw)
    line = STATUS_LINE.fullmatch(first)
    if line is None:
        raise ValueError("not an HTTP/1.1 status line")
    return Head("", "", int(line[1]), line[2] or "", [(name, value) for unused_line, name, value in headers])


def readable_codings(value: str, readable: frozenset[str]) -> str:
    """Keep the codings of an Accept-Encoding value that the recorder can decode.

    Args:
        value: The header's value.
        readable: The codings it decodes.

    Returns:
        The value without the others; identity when none is left.
    """
    kept = [part.strip() for part in value.split(",") if part.split(";")[0].strip().lower() in readable]
    return ", ".join(kept) or "identity"


def rewritten_request(raw: bytes, *, origin_form: bool, readable: frozenset[str]) -> bytes:
    """Rewrite a request's head for the server: only codings the recorder decodes, and no proxy headers.

    Args:
        raw: The head as the client sent it.
        origin_form: The client spoke to a proxy in clear: send the path alone and close after the answer.
        readable: The content codings the recorder decodes.

    Returns:
        The head to send, every other byte as it came.
    """
    first, headers = header_lines(raw)
    lines = [first.encode("latin-1")]
    if origin_form:
        method, target, version = first.split(" ", 2)
        path = re.sub(r"^[a-z]+://[^/?#]*", "", target, flags=re.IGNORECASE)
        lines[0] = f"{method} {path if path.startswith('/') else '/' + path} {version}".encode("latin-1")
    for line, name, value in headers:
        if origin_form and name in HOP_HEADERS:
            continue
        if name == "accept-encoding":
            line = line.split(b":", 1)[0] + b": " + readable_codings(value, readable).encode("latin-1")
        lines.append(line)
    if origin_form:
        lines.append(b"Connection: close")
    return b"\r\n".join(lines) + b"\r\n\r\n"
