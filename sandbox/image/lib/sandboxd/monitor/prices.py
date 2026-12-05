"""Cache a consistent price table, digest and update time."""

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ..common import Document


@dataclass(frozen=True, slots=True)
class PriceSnapshot:
    """The contents and identity of one version of the price file."""

    digest: str
    updated: str
    models: dict[str, Document]


@dataclass(slots=True)
class PriceCache:
    """The last price snapshot, shared by the mirror and HTTP threads."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    signature: tuple[int, int, int] | None = None
    snapshot: PriceSnapshot | None = None


def signature(stat: os.stat_result) -> tuple[int, int, int]:
    """Identify a file version, even after an atomic replacement."""
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


def current_prices(cache: PriceCache, path: Path) -> PriceSnapshot | None:
    """Read and hash the file only when its stat changes."""
    with cache.lock:
        try:
            if cache.signature == signature(path.stat()):
                return cache.snapshot
            with path.open("rb") as stream:
                raw = stream.read()
                stat = os.fstat(stream.fileno())
            doc = json.loads(raw)
            if not isinstance(doc, dict):
                raise ValueError("expected a price table")
            date = re.search(r"\b(?:updated|as of) (\d{4}-\d{2}-\d{2})\b", str(doc.get("_about", "")))
            updated = date.group(1) if date else datetime.fromtimestamp(stat.st_mtime, UTC).isoformat()
            snapshot = PriceSnapshot(
                hashlib.sha256(raw).hexdigest(), updated, {k: v for k, v in doc.items() if isinstance(v, dict)}
            )
            cache.signature = signature(stat)
            cache.snapshot = snapshot
        except (OSError, ValueError, UnicodeError):
            return cache.snapshot
        return snapshot
