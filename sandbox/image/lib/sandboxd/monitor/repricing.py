"""Refresh completed session usage reports in bounded batches."""

from pathlib import Path

from ..common import atomic_json
from .context import Monitor, say
from .prices import PriceSnapshot
from .session_usage import session_usage
from .stats import cached_usage, completed_start

BATCH_SIZE = 20


def stale_sessions(state: Monitor, snapshot: PriceSnapshot) -> list[Path]:
    """Find completed usage reports that were priced with another table."""
    folders = []
    with state.stats_lock:
        seen = set()
        for folder in sorted(Path(state.config.sessions).iterdir()):
            if folder.name in state.deleted or folder.is_symlink() or not folder.is_dir():
                continue
            seen.add(folder)
            usage = cached_usage(state, folder)
            if (
                usage is not None
                and usage.prices != snapshot.digest
                and completed_start(state, folder, usage) is not None
            ):
                folders.append(folder)
        state.stats_cache = {folder: cached for folder, cached in state.stats_cache.items() if folder in seen}
        state.stats_starts = {folder: cached for folder, cached in state.stats_starts.items() if folder in seen}
    return folders


def reprice_sessions(state: Monitor, snapshot: PriceSnapshot, cursor: str) -> str:
    """Rewrite a batch of stale reports, rotating past failures."""
    folders = stale_sessions(state, snapshot)
    ordered = [folder for folder in folders if folder.name > cursor] + [
        folder for folder in folders if folder.name <= cursor
    ]
    for folder in ordered[:BATCH_SIZE]:
        cursor = folder.name
        try:
            atomic_json(folder / "log/usage.json", session_usage(state, folder, snapshot=snapshot))
        except Exception as error:
            say(f"sessions: {folder.name}: cannot recompute usage: {error}")
    return cursor
