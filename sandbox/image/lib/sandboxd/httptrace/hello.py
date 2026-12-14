"""Read a TLS ClientHello without consuming it."""

from __future__ import annotations

from dataclasses import dataclass

HANDSHAKE, CLIENT_HELLO = 0x16, 0x01
SERVER_NAME, ALPN = 0x0000, 0x0010


@dataclass(frozen=True, slots=True)
class Hello:
    """What a client's first bytes say: whether they open TLS, the name asked for and the protocols offered."""

    tls: bool
    name: str | None = None
    protocols: tuple[str, ...] = ()


def extensions(body: bytes) -> dict[int, bytes]:
    """Split the extensions of a ClientHello body.

    Args:
        body: The handshake message after its four-byte header.

    Returns:
        The extensions by type; empty when the body has none or is cut.
    """
    at = 34
    at += 1 + body[at] if at < len(body) else 1
    at += 2 + int.from_bytes(body[at : at + 2], "big")
    at += 1 + body[at] if at < len(body) else 1
    end = at + 2 + int.from_bytes(body[at : at + 2], "big")
    at += 2
    found = {}
    while at + 4 <= min(end, len(body)):
        kind, length = int.from_bytes(body[at : at + 2], "big"), int.from_bytes(body[at + 2 : at + 4], "big")
        found[kind] = body[at + 4 : at + 4 + length]
        at += 4 + length
    return found


def read_hello(first: bytes) -> Hello | None:
    """Read the first bytes a client sent.

    Args:
        first: The bytes peeked so far.

    Returns:
        The hello, or None when more bytes are needed to tell.
    """
    if len(first) < 6:
        return None
    if first[0] != HANDSHAKE or first[1] != 3 or first[5] != CLIENT_HELLO:
        return Hello(tls=False)
    length = int.from_bytes(first[3:5], "big")
    if len(first) < 5 + length and len(first) < 16384:
        return None
    found = extensions(first[9 : 5 + length])
    name, protocols = None, []
    names = found.get(SERVER_NAME, b"")
    if len(names) >= 5 and names[2] == 0:
        name = names[5 : 5 + int.from_bytes(names[3:5], "big")].decode("ascii", "replace").lower()
    offered = found.get(ALPN, b"")[2:]
    while offered:
        protocols.append(offered[1 : 1 + offered[0]].decode("ascii", "replace"))
        offered = offered[1 + offered[0] :]
    return Hello(tls=True, name=name, protocols=tuple(protocols))
