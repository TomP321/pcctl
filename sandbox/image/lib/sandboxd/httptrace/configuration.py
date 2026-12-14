"""The request recorder's settings."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_LISTEN = "127.0.0.1:8790"
DEFAULT_BODY_KB = 32


def enabled(environ: Mapping[str, str]) -> bool:
    """Tell whether SANDBOX_HTTP_TRACE turns the recorder on.

    Args:
        environ: The environment.

    Returns:
        False only for 0, false, no or off.
    """
    return environ.get("SANDBOX_HTTP_TRACE", "1").strip().lower() not in ("0", "false", "no", "off")


def listen_address(environ: Mapping[str, str]) -> tuple[str, int]:
    """Read SANDBOX_HTTP_TRACE_LISTEN.

    Args:
        environ: The environment.

    Returns:
        The host and port the recorder listens on.
    """
    host, unused_colon, port = (environ.get("SANDBOX_HTTP_TRACE_LISTEN") or DEFAULT_LISTEN).rpartition(":")
    return host or "127.0.0.1", int(port)


@dataclass(frozen=True, slots=True)
class Config:
    """The program configuration snapshot."""

    listen: tuple[str, int]
    folder: Path
    out: Path
    body_limit: int
    passed: tuple[str, ...]
    pcctl_root: str

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Config:
        """Read the program configuration from the environment."""
        env = os.environ if environ is None else environ
        state = Path("~").expanduser() / ".local/state/sandbox"
        try:
            body_kb = max(0, int(env.get("SANDBOX_HTTP_TRACE_BODY_KB") or DEFAULT_BODY_KB))
        except ValueError:
            body_kb = DEFAULT_BODY_KB
        passed = (env.get("SANDBOX_HTTP_TRACE_PASS") or "").replace(",", " ").lower().split()
        return cls(
            listen=listen_address(env),
            folder=state / "httptrace",
            out=state / "http.jsonl",
            body_limit=body_kb * 1024,
            passed=tuple(name.lstrip("*").lstrip(".") for name in passed),
            pcctl_root=env.get("PCCTL_ROOT", "/opt/pcctl"),
        )
