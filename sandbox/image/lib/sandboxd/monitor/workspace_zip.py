"""Streaming archives of pinned session and workspace directories."""

import os
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import quote

from ..pcctl_api import GatewayHandler
from .workspace_paths import directory, open_child, open_path, regular, valid_component

STORED = frozenset(
    (
        ".mp4",
        ".png",
        ".jpg",
        ".jpeg",
        ".webm",
        ".zip",
        ".gz",
        ".blend",
        ".webp",
        ".gif",
        ".avif",
        ".mp3",
        ".m4a",
        ".ogg",
        ".opus",
        ".flac",
        ".mkv",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
    )
)
WINDOWS_RESERVED = frozenset(
    ("CON", "PRN", "AUX", "NUL", *(f"{prefix}{n}" for prefix in ("COM", "LPT") for n in range(1, 10)))
)


def zip_name(name: str) -> bool:
    """Recognize portable, relative ZIP entry components."""
    return (
        valid_component(name)
        and not any(char in name for char in ':*?"<>|')
        and not name.endswith((".", " "))
        and name.split(".")[0].rstrip(" ").upper() not in WINDOWS_RESERVED
    )


def archive_file(archive: zipfile.ZipFile, fd: int, name: str, missing: list[str]) -> None:
    """Copy a file using bounded reads from the opened inode."""
    stat = os.fstat(fd)
    size = stat.st_size
    # ZIP dates start in 1980 and have no time zone: the file's local time, clamped
    member = zipfile.ZipInfo(name, time.localtime(max(stat.st_mtime, 315532800))[:6])
    member.compress_type = zipfile.ZIP_STORED if Path(name).suffix.lower() in STORED else zipfile.ZIP_DEFLATED
    member.file_size = size
    try:
        first = os.read(fd, min(size, 1 << 20))
    except OSError:
        missing.append(name)
        return
    if size and not first:
        missing.append(name)
        return
    with archive.open(member, "w", force_zip64=True) as output:
        output.write(first)
        left = size - len(first)
        while left:
            try:
                chunk = os.read(fd, min(left, 1 << 20))
            except OSError:
                missing.append(name)
                break
            if not chunk:
                missing.append(name)
                break
            output.write(chunk)
            left -= len(chunk)


def archive_directory(archive: zipfile.ZipFile, fd: int, prefix: str, missing: list[str]) -> None:
    """Add an ordinary directory and its descendants to an archive."""
    archive.writestr(prefix + "/", b"")
    try:
        names = os.listdir(fd)
    except OSError:
        missing.append(prefix + "/")
        return
    for name in sorted(names):
        member = prefix + "/" + name
        if not zip_name(name) or len(member.encode("utf-8")) >= 65535:
            missing.append(repr(member))
            continue
        with ExitStack() as stack:
            try:
                mode = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not regular(mode):
                    continue
                child = stack.enter_context(open_child(fd, name))
            except (OSError, ValueError):
                missing.append(member)
                continue
            if directory(child):
                try:
                    archive_directory(archive, child, member, missing)
                except RecursionError:
                    missing.append(member)
            else:
                archive_file(archive, child, member, missing)


def send_zip(handler: GatewayHandler, sources: list[tuple[Path, str]], filename: str) -> None:
    """Write an archive directly to the close-delimited HTTP response."""
    handler.send_response(200)
    handler.send_header("Content-Type", "application/zip")
    fallback = filename.encode("ascii", "replace").decode().replace("?", "_")
    handler.send_header(
        "Content-Disposition", f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"
    )
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Connection", "close")
    handler.close_connection = True
    handler.end_headers()
    if handler.command == "HEAD":
        return
    missing: list[str] = []
    try:
        with zipfile.ZipFile(handler.wfile, "w", allowZip64=True) as archive:
            for path, prefix in sources:
                with ExitStack() as stack:
                    try:
                        fd = stack.enter_context(open_path(path))
                        if not directory(fd):
                            raise ValueError("not a directory")
                    except (OSError, ValueError):
                        missing.append(prefix)
                        continue
                    archive_directory(archive, fd, prefix, missing)
            if missing:
                archive.writestr(
                    "MISSING.txt",
                    ("\n".join(missing) + "\n").encode("utf-8", "backslashreplace"),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
    except OSError:
        return
