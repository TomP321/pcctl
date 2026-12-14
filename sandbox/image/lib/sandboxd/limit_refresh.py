"""Ask Claude Code and Codex for their subscription limits now, without a model call."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import IO

from .common import Document, documents, iso_timestamp

CLAUDE_COMMAND = (
    "claude",
    "-p",
    "/usage",
    "--output-format",
    "stream-json",
    "--verbose",
    "--no-session-persistence",
    "--strict-mcp-config",
    "--settings",
    '{"disableAllHooks":true}',
)
CODEX_COMMAND = ("codex", "app-server")
CLAUDE_WINDOWS = MappingProxyType({"session": "five_hour", "weekly_all": "seven_day"})
TITLES = MappingProxyType({"claude": "Claude Code", "codex": "Codex"})
ANSWER_TIMEOUT_S = 30


@dataclass(frozen=True)
class Reading:
    """What one agent answered: its windows, or the sentence that says why there are none."""

    agent: str
    windows: Document
    error: str | None = None


def claude_windows(lines: Iterable[str], lengths: Mapping[str, int]) -> Document:
    """Read the windows from what `claude -p /usage` printed as stream-json.

    Args:
        lines: Its standard output.
        lengths: The minutes of each window name.

    Returns:
        The windows by name, empty when no event carries a usage_report with rate limits.
    """
    found: Document = {}
    for event in documents(lines):
        report = event.get("usage_report")
        limits = report.get("rate_limits") if isinstance(report, dict) else None
        entries = limits.get("limits") if isinstance(limits, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            name = CLAUDE_WINDOWS.get(str(entry.get("kind"))) if isinstance(entry, dict) else None
            if name is None or not isinstance(entry.get("percent"), int | float):
                continue
            try:
                # /usage adds a fraction that differs at every reading: the monitor compares resets_at for equality
                resets = int(iso_timestamp(entry["resets_at"])) if entry.get("resets_at") else None
            except ValueError:
                resets = None
            found[name] = {"used_pct": float(entry["percent"]), "resets_at": resets, "window_min": lengths[name]}
    return found


def codex_windows(answer: Document, lengths: Mapping[str, int]) -> Document:
    """Read the windows from the result of Codex's account/rateLimits/read.

    Args:
        answer: The result: {"rateLimits": {"primary": {...}, "secondary": {...}}}.
        lengths: The minutes of each window name.

    Returns:
        The windows by name; a window of another length is named after its minutes.
    """
    names = {minutes: name for name, minutes in lengths.items()}
    found: Document = {}
    limits = answer.get("rateLimits")
    for window in (limits.get("primary"), limits.get("secondary")) if isinstance(limits, dict) else ():
        if not isinstance(window, dict) or not isinstance(window.get("usedPercent"), int | float):
            continue
        minutes = window.get("windowDurationMins")
        if not isinstance(minutes, int):
            continue
        found[names.get(minutes, f"{minutes}min")] = {
            "used_pct": float(window["usedPercent"]),
            "resets_at": window.get("resetsAt"),
            "window_min": minutes,
        }
    return found


def exchange(stdin: IO[str], stdout: IO[str], request: int, method: str, params: Document | None = None) -> Document:
    """Send one request to an app-server and wait for its answer among the notifications.

    Args:
        stdin: The app-server's standard input.
        stdout: Its standard output, one JSON document per line.
        request: The request's id.
        method: The method.
        params: Its parameters, if any.

    Returns:
        The result.
    """
    message: Document = {"jsonrpc": "2.0", "id": request, "method": method}
    stdin.write(json.dumps(message if params is None else {**message, "params": params}) + "\n")
    stdin.flush()
    for answer in documents(stdout):
        if answer.get("id") != request:
            continue
        if "error" in answer:
            failure = answer["error"]
            raise RuntimeError(str(failure.get("message") if isinstance(failure, dict) else failure))
        result = answer.get("result")
        return result if isinstance(result, dict) else {}
    raise RuntimeError(f"it ended before answering {method}")


def ask_codex(timeout_s: float = ANSWER_TIMEOUT_S) -> Document:
    """Ask a `codex app-server` started for this for the account's rate limits.

    Args:
        timeout_s: After how long the app-server is killed.

    Returns:
        The result of account/rateLimits/read.
    """
    import subprocess
    import threading

    process = subprocess.Popen(
        CODEX_COMMAND, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
    )
    # kill() closes the app-server's standard output, which ends the reading in exchange()
    timer = threading.Timer(timeout_s, process.kill)
    timer.start()
    try:
        if process.stdin is None or process.stdout is None:
            raise RuntimeError("its pipes are missing")
        client = {"name": "sandbox-limits", "title": "sandbox-limits", "version": "1"}
        exchange(process.stdin, process.stdout, 1, "initialize", {"clientInfo": client})
        process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "initialized"}) + "\n")
        return exchange(process.stdin, process.stdout, 2, "account/rateLimits/read")
    finally:
        timer.cancel()
        process.kill()
        process.wait()


def ask_claude(timeout_s: float = ANSWER_TIMEOUT_S) -> list[str]:
    """Run `claude -p /usage`, a local command that calls no model.

    Args:
        timeout_s: After how long it is killed.

    Returns:
        The lines it printed.
    """
    import subprocess

    done = subprocess.run(
        CLAUDE_COMMAND,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    return done.stdout.splitlines()


def read_limits(agent: str, lengths: Mapping[str, int]) -> Reading:
    """Ask one agent for its subscription limits.

    Args:
        agent: "claude" or "codex".
        lengths: The minutes of each window name.

    Returns:
        The reading; its error is a sentence when the agent gave no windows.
    """
    import subprocess

    try:
        windows = claude_windows(ask_claude(), lengths) if agent == "claude" else codex_windows(ask_codex(), lengths)
    except subprocess.TimeoutExpired:
        return Reading(agent, {}, f"{TITLES[agent]} did not answer in {ANSWER_TIMEOUT_S} s.")
    except (OSError, RuntimeError) as error:
        return Reading(agent, {}, f"{TITLES[agent]} did not give its limits: {str(error).rstrip('.')}.")
    if not windows:
        return Reading(agent, {}, f"{TITLES[agent]} reported no subscription limits.")
    return Reading(agent, windows)
