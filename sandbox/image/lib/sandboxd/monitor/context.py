"""Live process state."""

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from ..common import Document
from ..pcctl_api import GatewayAPI, JournalAPI, gateway, journal
from .configuration import Config
from .deletions import Deletion, load_deletions
from .prices import PriceCache
from .stats_records import CachedStart, CachedUsage


@dataclass(init=False)
class Monitor:
    """Live monitor state."""

    config: Config
    gateway: GatewayAPI
    journal: JournalAPI
    state_lock: threading.Lock
    status: Document
    mirror_lock: threading.RLock
    deleted: dict[str, Deletion]
    known_machines: frozenset[str]
    stats_lock: threading.Lock
    price_cache: PriceCache
    stats_cache: dict[Path, CachedUsage]
    stats_starts: dict[Path, CachedStart]

    def __init__(self, config: Config) -> None:
        self.config = config
        self.gateway = gateway(config.pcctl_root)
        self.journal = journal(config.pcctl_root)
        self.state_lock = threading.Lock()
        self.stats_lock = threading.Lock()
        self.price_cache = PriceCache()
        self.stats_cache = {}
        self.stats_starts = {}
        self.mirror_lock = threading.RLock()
        self.deleted = load_deletions(config)
        self.known_machines = frozenset()
        self.status: Document = {
            "started": time.time(),
            "sources": {},
            "videos": 0,
            "recording": (
                {
                    "alive": None,
                    "last_frame": None,
                    "headless": True,
                    "note": "no desktop: no screen to record; tasks are recorded as terminal sessions",
                }
                if config.headless
                else {"alive": None, "last_frame": None}
            ),
        }


def event(state: Monitor, kind: str, **detail: object) -> None:
    """Append and print a monitor event."""
    e = {"t": round(time.time(), 3), "time": time.strftime("%Y-%m-%d %H:%M:%S"), "event": kind, **detail}
    with (Path(state.config.store) / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
    say(f"EVENT {kind} {json.dumps(detail, ensure_ascii=False)}")


def say(msg: str) -> None:
    """Write a service log message."""
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)
