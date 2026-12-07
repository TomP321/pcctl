"""Incremental agent token usage records."""

import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import cast

from ..common import Document, atomic_json, documents, iso_timestamp
from .context import Monitor
from .models import AgentKind, TokenRecord

ROOTS: Mapping[str, str] = MappingProxyType(
    {"claude": ".claude/projects", "codex": ".codex/sessions", "opencode": ".local/share/opencode/usage"}
)


@dataclass(init=False)
class AgentUsage:
    """Incremental positions and records for agent usage."""

    monitor: Monitor
    home: Path
    dir: Path
    state_path: Path
    files: Document
    records: int

    def __init__(self, monitor: Monitor, home: str | Path | None = None, store: str | Path | None = None) -> None:
        self.monitor = monitor
        self.home = Path(home or monitor.config.src)
        self.dir = Path(store or monitor.config.store) / "agents"
        self.dir.mkdir(exist_ok=True, parents=True)
        self.state_path = self.dir / ".state.json"
        try:
            with self.state_path.open(encoding="utf-8") as f:
                self.files = json.load(f)
        except (OSError, ValueError):
            self.files = {}
        self.records = 0


def save_agents(state: AgentUsage) -> None:
    """Save agent transcript positions."""
    atomic_json(state.state_path, state.files)


def emit_agents(state: AgentUsage, recs: list[TokenRecord]) -> None:
    """Append token records to daily record files."""
    if not recs:
        return
    by_day: dict[str, list[TokenRecord]] = {}
    for r in recs:
        by_day.setdefault(time.strftime("agents-%Y%m%d.jsonl", time.localtime(r.t)), []).append(r)
    for name, rs in by_day.items():
        with (state.dir / name).open("a", encoding="utf-8") as f:
            f.write("".join(json.dumps(r.document(), ensure_ascii=False) + "\n" for r in rs))
    state.records += len(recs)


def when(stamp: object, default: float) -> float:
    """Parse an optional timestamp."""
    try:
        return iso_timestamp(stamp)
    except (ValueError, TypeError):
        return default


def effort_value(value: object) -> str | None:
    """Return an explicitly recorded effort level."""
    return value if isinstance(value, str) and value else None


def claude_effort(state: AgentUsage, entry: Document, message: Document) -> str | None:
    """Prefer request effort over the worker's configured setting."""
    for source in (message, entry):
        for name in ("effort", "effortLevel", "reasoning_effort"):
            if effort := effort_value(source.get(name)):
                return effort
        output_config = source.get("output_config")
        if isinstance(output_config, dict) and (effort := effort_value(output_config.get("effort"))):
            return effort
    try:
        settings = json.loads((state.home / ".claude/settings.json").read_text(encoding="utf-8"))
        if isinstance(settings, dict):
            return effort_value(settings.get("effortLevel"))
    except (OSError, ValueError):
        pass
    return None


def claude_line(state: AgentUsage, e: Document, st: Document, rel: str) -> TokenRecord | None:
    """Extract a token record from a Claude transcript line."""
    msg = e.get("message") if isinstance(e, dict) else None
    if e.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
        return None
    mid = msg.get("id") or e.get("requestId")
    seen = st.setdefault("seen", [])
    if mid and mid in seen:
        return None
    if mid:
        seen.append(mid)
        del seen[:-300]
    u = msg["usage"]
    cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
    w1h = int(cc.get("ephemeral_1h_input_tokens") or 0)
    wtot = int(u.get("cache_creation_input_tokens") or 0)
    if msg.get("model") == "<synthetic>":
        return None
    return TokenRecord(
        t=round(when(e.get("timestamp"), time.time()), 3),
        agent=AgentKind.CLAUDE,
        session=e.get("sessionId") or e.get("session_id"),
        model=msg.get("model"),
        input=int(u.get("input_tokens") or 0),
        cache_read=int(u.get("cache_read_input_tokens") or 0),
        cache_write_5m=max(wtot - w1h, 0),
        cache_write_1h=w1h,
        output=int(u.get("output_tokens") or 0),
        file=rel,
        effort=claude_effort(state, e, msg),
    )


def codex_effort(state: AgentUsage) -> str | None:
    """Read the configured Codex effort when the rollout omits it."""
    import tomllib

    try:
        with (state.home / ".codex/config.toml").open("rb") as stream:
            return effort_value(tomllib.load(stream).get("model_reasoning_effort"))
    except (OSError, ValueError):
        return None


def codex_line(state: AgentUsage, e: Document, st: Document, rel: str) -> TokenRecord | None:
    """Extract a token record from a Codex transcript line."""
    p = cast(Document, e["payload"]) if isinstance(e.get("payload"), dict) else {}
    kind = e.get("type")
    if kind == "session_meta":
        st["session"] = p.get("id") or p.get("session_id")
        return None
    if kind == "turn_context":
        if p.get("model"):
            st["model"] = p["model"]
        st["effort"] = effort_value(p.get("effort") or p.get("reasoning_effort")) or codex_effort(state)
        return None
    if p.get("type") != "token_count" or not isinstance(p.get("info"), dict):
        return None
    tot = p["info"].get("total_token_usage") or {}
    last = st.get("total") or {}
    if int(tot.get("total_tokens") or 0) <= int(last.get("total_tokens") or 0):
        return None
    d = {
        k: int(tot.get(k) or 0) - int(last.get(k) or 0)
        for k in (
            "input_tokens",
            "cached_input_tokens",
            "cache_write_input_tokens",
            "output_tokens",
            "reasoning_output_tokens",
        )
    }
    st["total"] = {k: tot.get(k) for k in tot}
    stamp = round(when(e.get("timestamp"), time.time()), 3)
    rl = cast(Document, p["rate_limits"]) if isinstance(p.get("rate_limits"), dict) else {}
    limits = {
        k: {
            "used_pct": v.get("used_percent"),
            "window_min": v.get("window_minutes"),
            "resets_at": v.get("resets_at"),
        }
        for k, v in rl.items()
        if isinstance(v, dict) and v.get("used_percent") is not None
    }
    return TokenRecord(
        t=stamp,
        agent=AgentKind.CODEX,
        session=st.get("session"),
        model=st.get("model"),
        input=max(d["input_tokens"] - d["cached_input_tokens"], 0),
        cache_read=d["cached_input_tokens"],
        cache_write_5m=d["cache_write_input_tokens"],
        cache_write_1h=0,
        output=d["output_tokens"],
        reasoning=d["reasoning_output_tokens"],
        file=rel,
        limits=limits,
        effort=st.get("effort") or codex_effort(state),
    )


def opencode_effort(state: AgentUsage, model: object) -> str | None:
    """Read the effort sandbox-accounts configured for an OpenCode model."""
    try:
        document = json.loads((state.home / ".config/opencode/opencode.json").read_text(encoding="utf-8"))
        entry = document["providers"]["sandbox"]["models"][model]
        return effort_value(entry["options"]["reasoningEffort"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def opencode_line(state: AgentUsage, e: Document, unused_position: Document, rel: str) -> TokenRecord | None:
    """Extract a token record from a line of the sandbox's OpenCode usage plugin."""
    tokens = e.get("tokens")
    if not isinstance(tokens, dict):
        return None
    cache = cast(Document, tokens["cache"]) if isinstance(tokens.get("cache"), dict) else {}
    return TokenRecord(
        t=round(float(e["t"]), 3) if isinstance(e.get("t"), int | float) else round(time.time(), 3),
        agent=AgentKind.OPENCODE,
        session=e.get("session"),
        model=e.get("model"),
        input=int(tokens.get("input") or 0),
        cache_read=int(cache.get("read") or 0),
        cache_write_5m=int(cache.get("write") or 0),
        cache_write_1h=0,
        output=int(tokens.get("output") or 0),
        reasoning=int(tokens.get("reasoning") or 0),
        file=rel,
        effort=opencode_effort(state, e.get("model")),
    )


LineReader = Callable[[AgentUsage, Document, Document, str], TokenRecord | None]
LINE_READERS: Mapping[str, LineReader] = MappingProxyType(
    {"claude": claude_line, "codex": codex_line, "opencode": opencode_line}
)


def poll_agents(state: AgentUsage) -> None:
    """Mirror incremental token records."""
    recs = []
    for agent, sub in ROOTS.items():
        root = state.home / sub
        for folder, unused_dirs, names in os.walk(root):
            for n in names:
                if not n.endswith(".jsonl"):
                    continue
                path = Path(folder) / n
                rel = os.path.relpath(path, state.home)
                try:
                    sz = path.stat()
                except OSError:
                    continue
                st = state.files.get(rel)
                if st is None or st.get("ino") != sz.st_ino or sz.st_size < st.get("pos", 0):
                    st = state.files[rel] = {"ino": sz.st_ino, "pos": 0}
                if sz.st_size == st["pos"]:
                    continue
                try:
                    with path.open("rb") as f:
                        f.seek(st["pos"])
                        contents = f.read()
                except OSError:
                    continue
                end = contents.rfind(b"\n") + 1
                st["pos"] += end
                for e in documents(contents[:end].splitlines()):
                    r = LINE_READERS[agent](state, e, st, rel)
                    if r:
                        recs.append(r)
    emit_agents(state, recs)
    if recs or not state.state_path.exists():
        save_agents(state)
