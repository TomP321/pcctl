"""Find the program behind a connection from the same machine."""

from __future__ import annotations

import os
from pathlib import Path

from .records import Client

COMMAND_LIMIT = 300
TABLES = ("/proc/net/tcp", "/proc/net/tcp6")


def socket_inode(client_port: int, listen_port: int) -> str | None:
    """Find the inode of the client's end of a connection in the kernel's TCP tables.

    Args:
        client_port: The port the client connected from.
        listen_port: The recorder's port.

    Returns:
        The inode, or None when the tables do not list the connection.
    """
    wanted = (f":{client_port:04X}", f":{listen_port:04X}")
    for table in TABLES:
        try:
            lines = Path(table).read_text(encoding="ascii").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) > 9 and fields[1].endswith(wanted[0]) and fields[2].endswith(wanted[1]):
                return fields[9]
    return None


def client_program(client_port: int, listen_port: int) -> Client:
    """Find which process holds the client's end of a connection.

    Args:
        client_port: The port the client connected from.
        listen_port: The recorder's port.

    Returns:
        The process, its name and its command line; empty when it is not found or belongs to another user.
    """
    inode = socket_inode(client_port, listen_port)
    if inode is None or inode == "0":
        return Client()
    link = f"socket:[{inode}]"
    own = os.getpid()
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit() or int(entry.name) == own:
            continue
        try:
            if not any(str(Path(descriptor.path).readlink()) == link for descriptor in os.scandir(f"{entry.path}/fd")):
                continue
            # the comm of a runtime is its thread's name: the executable says which program it is
            name = Path(entry.path, "exe").readlink().name.removesuffix(" (deleted)")
            command = Path(entry.path, "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            continue
        return Client(int(entry.name), name, command[:COMMAND_LIMIT])
    return Client()
