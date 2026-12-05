"""Descriptor-relative access to regular files and directories."""

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def valid_component(name: str) -> bool:
    """Recognize a single safely representable path component."""
    return (
        bool(name)
        and name not in (".", "..")
        and "/" not in name
        and "\\" not in name
        and not any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in name)
    )


def components(path: str) -> tuple[str, ...]:
    """Reject unsafe or absolute request paths before interpreting them."""
    parts = tuple(path.removesuffix("/").split("/")) if path else ()
    if not all(valid_component(part) for part in parts):
        raise ValueError("unsafe path")
    return parts


def regular(mode: os.stat_result) -> bool:
    """Recognize regular files and directories."""
    return stat.S_ISDIR(mode.st_mode) or (stat.S_ISREG(mode.st_mode) and mode.st_nlink == 1)


@contextmanager
def open_child(parent: int, name: str) -> Iterator[int]:
    """Open one child without following links or opening special files."""
    if not valid_component(name):
        raise ValueError("unsafe path")
    if not regular(os.stat(name, dir_fd=parent, follow_symlinks=False)):
        raise ValueError("not a regular file or directory")
    pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    try:
        mode = os.fstat(pinned)
        if not regular(mode):
            raise ValueError("not a regular file or directory")
        # The kernel descriptor link pins the checked inode even if its name is replaced.
        fd = os.open(f"/proc/self/fd/{pinned}", os.O_RDONLY | os.O_NONBLOCK)
        try:
            yield fd
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


@contextmanager
def open_path(path: Path) -> Iterator[int]:
    """Walk every component from the filesystem root using pinned directories."""
    absolute = path.absolute()
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in absolute.parts[1:]:
            with open_child(fd, part) as child:
                replacement = os.dup(child)
            os.close(fd)
            fd = replacement
        yield fd
    finally:
        os.close(fd)


def directory(fd: int) -> bool:
    """Check whether an opened descriptor represents a directory."""
    return stat.S_ISDIR(os.fstat(fd).st_mode)


def listing(fd: int) -> Iterator[tuple[str, os.stat_result]]:
    """List ordinary children without dereferencing any links."""
    with os.scandir(fd) as children:
        for child in children:
            if not valid_component(child.name):
                continue
            try:
                mode = child.stat(follow_symlinks=False)
            except OSError:
                continue
            if regular(mode):
                yield child.name, mode


def totals(fd: int) -> tuple[int, int]:
    """Count ordinary files and bytes under a pinned directory."""
    size, files = 0, 0
    for name, mode in listing(fd):
        if stat.S_ISDIR(mode.st_mode):
            try:
                with open_child(fd, name) as child:
                    if directory(child):
                        child_size, child_files = totals(child)
                        size += child_size
                        files += child_files
            except (OSError, ValueError, RecursionError):
                continue
        else:
            size += mode.st_size
            files += 1
    return size, files
