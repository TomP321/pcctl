"""Copies of task answer files and their per-session revision index."""

import contextlib
import json
import os
import shutil
import stat
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import unquote

from .common import flat

MIB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class CopyLimits:
    """Byte limits for task answer attachments."""

    file_bytes: int = 256 * MIB
    answer_bytes: int = 1024 * MIB


@dataclass(frozen=True, slots=True)
class TaskFile:
    """One returned file, with its private source path and public URI."""

    task: str
    relative: str
    path: Path
    size: int
    uri: str
    mtime_ns: int | None = None


@dataclass(frozen=True, slots=True)
class Revision:
    """The last successfully recorded revision of a task file."""

    size: int
    mtime_ns: int
    saved_as: str


@dataclass(frozen=True, slots=True)
class Attachment:
    """A recorded file or the reason it was omitted."""

    name: str
    uri: str
    size: int
    saved_as: str | None = None
    reason: str = ""

    def markdown(self) -> str:
        """Render an attachment relative to the output directory."""
        if self.saved_as:
            relative = os.path.relpath(self.saved_as, "output")
            return f"- [{relative}]({relative}) · {self.size} bytes"
        return f"- {safe_relative(self.name)} ({self.size} bytes, not copied: {self.reason}): {self.uri}"


@dataclass
class Copies:
    """The copy budget, inventory and revision index for one answer."""

    root: Path
    number: str
    limits: CopyLimits
    sources: dict[str, TaskFile]
    previous: dict[str, Revision]
    used: int = 0
    changed: bool = False
    attachments: list[Attachment] = field(default_factory=list)


def safe_relative(relative: str) -> str:
    """Keep safe subfolders while discarding traversal components."""
    return "/".join(flat(p) for p in relative.split("/") if p not in ("", ".", "..")) or "file"


def open_copies(root: Path, number: str, limits: CopyLimits, sources: list[TaskFile]) -> Copies:
    """Load the last successful copies from the session's revision index."""
    previous: dict[str, Revision] = {}
    if sources:
        try:
            entries = json.loads((root / "log/task-files.json").read_text(encoding="utf-8"))
            for key, value in entries.items():
                revision = Revision(**value)
                path = Path(revision.saved_as)
                if not path.is_absolute() and path.parts[:1] == ("output",) and ".." not in path.parts:
                    previous[key] = revision
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return Copies(root, number, limits, {file.uri: file for file in sources}, previous)


def save_copies(copies: Copies) -> None:
    """Persist new revisions without exposing a partially written index."""
    if not copies.changed:
        return
    path = copies.root / "log/task-files.json"
    temp = path.with_suffix(".tmp")
    with contextlib.suppress(OSError):
        temp.write_text(json.dumps({key: asdict(value) for key, value in copies.previous.items()}), encoding="utf-8")
        temp.replace(path)


def available_path(path: Path, *, directory: bool) -> Path:
    """Allocate a collision suffix, reusing only existing directories."""
    candidate = path
    suffix = 1
    while candidate.exists() or candidate.is_symlink():
        if directory and candidate.is_dir() and not candidate.is_symlink():
            break
        suffix += 1
        candidate = path.with_name(f"{path.stem}-{suffix}{path.suffix}")
    return candidate


def destination(copies: Copies, relative: str) -> Path:
    """Allocate a safe attachment name without overwriting an earlier file."""
    parent = copies.root / "output" / f"{copies.number}-task"
    parts = Path(safe_relative(relative)).parts
    for component in parts[:-1]:
        parent = available_path(parent / component, directory=True)
    parent.mkdir(parents=True, exist_ok=True)
    return available_path(parent / parts[-1], directory=False)


def copy_attachment(copies: Copies, uri: str, name: str, size: int, content: bytes | None) -> Attachment:
    """Record an inline or linked task file, reusing a prior unchanged copy."""
    source = copies.sources.get(uri)
    relative = source.relative if source else name
    try:
        attachment = store_attachment(copies, source, uri, relative, size, content)
    except FileNotFoundError:
        attachment = Attachment(relative, uri, size, reason="file vanished")
    except OSError as error:
        attachment = Attachment(relative, uri, size, reason=error.strerror or str(error))
    copies.attachments.append(attachment)
    return attachment


def store_attachment(
    copies: Copies, source: TaskFile | None, uri: str, relative: str, size: int, content: bytes | None
) -> Attachment:
    """Check revision and budget, then publish the attachment atomically."""
    key = f"{source.task}/{relative}" if source else ""
    status = None
    if source:
        if content is None:
            status = source.path.stat()
            if not stat.S_ISREG(status.st_mode):
                return Attachment(relative, uri, size, reason="not a regular file")
            size = status.st_size
        else:
            with contextlib.suppress(OSError):
                current = source.path.stat()
                if (current.st_size, current.st_mtime_ns) == (len(content), source.mtime_ns):
                    status = current
    elif content is None:
        return Attachment(relative, uri, size, reason="local path unavailable")
    if content is not None:
        size = len(content)
    revision = copies.previous.get(key)
    if (
        status
        and revision
        and (revision.size, revision.mtime_ns) == (size, status.st_mtime_ns)
        and (copies.root / revision.saved_as).is_file()
    ):
        return Attachment(relative, uri, size, revision.saved_as)
    if size > copies.limits.file_bytes:
        return Attachment(relative, uri, size, reason="per-file limit exceeded")
    if copies.used + size > copies.limits.answer_bytes:
        return Attachment(relative, uri, size, reason="per-answer limit exceeded")
    target = destination(copies, relative)
    part = copies.root / "log/task-copy.part"
    try:
        part.unlink(missing_ok=True)
        if content is not None:
            part.write_bytes(content)
        elif source and status:
            shutil.copyfile(source.path, part)
            after = source.path.stat()
            if (after.st_size, after.st_mtime_ns) != (size, status.st_mtime_ns):
                return Attachment(relative, uri, size, reason="file changed during copying")
        if part.stat().st_size != size:
            return Attachment(relative, uri, size, reason="file changed during copying")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    saved_as = str(target.relative_to(copies.root))
    copies.used += size
    if status:
        copies.previous[key] = Revision(size, status.st_mtime_ns, saved_as)
        copies.changed = True
    return Attachment(relative, uri, size, saved_as)


def resource_name(uri: str) -> str:
    """Recover the historical relative filename for standalone inline records."""
    if "/out/" in uri:
        return unquote(uri.split("/out/", 1)[1])
    return flat(uri.rsplit("/", 1)[-1])
