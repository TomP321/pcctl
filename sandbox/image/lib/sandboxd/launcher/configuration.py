"""Frozen configuration snapshots."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ..configuration import numeric

PASS_ENV = (
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "CODEX_AUTH_JSON",
    "OPENCODE_ENDPOINT_KEY",
    "SANDBOX_AUTONOMOUS",
    "SANDBOX_CLAUDE_MODEL",
    "SANDBOX_CODEX_MODEL",
    "SANDBOX_CLAUDE_EFFORT",
    "SANDBOX_CODEX_EFFORT",
    "SANDBOX_OPENCODE_MODEL",
    "SANDBOX_OPENCODE_EFFORT",
    "SANDBOX_OPENCODE_BASE_URL",
    "SANDBOX_OPENCODE_CONTEXT",
    "SANDBOX_OPENCODE_SCREENSHOT",
    "SANDBOX_RESOLUTION",
    "SANDBOX_TASK_WINDOW",
    "SANDBOX_WATCH",
    "SANDBOX_WATCH_FPS",
    "SANDBOX_WATCH_MAX_SIDE",
    "SANDBOX_WATCH_SEGMENT_S",
    "SANDBOX_WATCH_FORMAT",
    "SANDBOX_HTTP_TRACE",
    "SANDBOX_HTTP_TRACE_BODY_KB",
    "SANDBOX_HTTP_TRACE_PASS",
    "TZ",
)


def agent_id(env: Mapping[str, str], key: str) -> int:
    """Read an agent ID, falling back on invalid launcher settings."""
    value = numeric(env, key, 10001, int)
    if 1000 <= value <= 65533:
        return value
    print(f"configuration: {key} is invalid; using 10001", file=sys.stderr, flush=True)
    return 10001


@dataclass(frozen=True, slots=True)
class Config:
    """The program configuration snapshot."""

    project: str
    image: str
    docker: str
    listen: str
    token_file: str
    tasks_volume: str
    workers_volume: str
    network: str
    tasks: str
    workers: str
    main_home: str
    state: str
    max_workers: int
    idle_s: int
    cpus: float
    memory: str
    shm: str
    runtime: str
    gpu: str
    start_timeout: int
    max_sessions: int
    session_idle_s: int
    main_service: str
    sessions_log: str
    accounts: str = "/etc/sandbox/accounts"
    control_token_file: str = "/etc/sandbox/control/token"
    dev_source: str = ""

    uid: int = 10001
    gid: int = 10001
    pass_env: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Config:
        """Read the program configuration from the environment."""
        env = dict(os.environ if environ is None else environ)
        project = env.get("SANDBOX_PROJECT") or "sandbox"
        image = env.get("SANDBOX_IMAGE") or ""
        docker = env.get("DOCKER_SOCKET") or "/var/run/docker.sock"
        listen = env.get("SANDBOX_LAUNCHER_LISTEN") or "0.0.0.0:8767"
        token_file = env.get("SANDBOX_LAUNCHER_TOKEN_FILE") or "/etc/sandbox/launcher/token"
        control_token_file = env.get("SANDBOX_LAUNCHER_CONTROL_TOKEN_FILE") or "/etc/sandbox/control/token"
        accounts = env.get("SANDBOX_ACCOUNTS_DIR") or "/etc/sandbox/accounts"
        tasks_volume = env.get("SANDBOX_TASKS_VOLUME") or f"{project}_tasks"
        workers_volume = env.get("SANDBOX_WORKERS_VOLUME") or f"{project}_workers"
        network = env.get("SANDBOX_WORKERS_NETWORK") or f"{project}_workers"
        tasks = env.get("SANDBOX_LAUNCHER_TASKS") or "/tasks"
        workers = env.get("SANDBOX_LAUNCHER_WORKERS") or "/workers"
        main_home = env.get("SANDBOX_LAUNCHER_HOME") or "/sandbox-home"
        state = str(Path(workers) / ".launcher")
        max_workers = numeric(env, "SANDBOX_MAX_WORKERS", 6, int)
        idle_s = numeric(env, "SANDBOX_WORKER_IDLE_S", 300, int)
        cpus = numeric(env, "SANDBOX_WORKER_CPUS", 0.0, float)
        memory = env.get("SANDBOX_WORKER_MEMORY") or "8g"
        shm = env.get("SANDBOX_WORKER_SHM") or "2g"
        runtime = (env.get("SANDBOX_WORKER_RUNTIME") or "").strip()
        gpu = (env.get("SANDBOX_WORKER_GPU") or "").strip()
        start_timeout = numeric(env, "SANDBOX_WORKER_START_S", 180, int)
        max_sessions = numeric(env, "SANDBOX_MAX_SESSIONS", 6, int)
        session_idle_s = numeric(env, "SANDBOX_SESSION_IDLE_S", 1800, int)
        main_service = env.get("SANDBOX_MAIN_SERVICE") or "sandbox"
        sessions_log = str(Path(main_home) / ".local" / "state" / "pcctl" / "sessions")
        return cls(
            project=project,
            image=image,
            docker=docker,
            listen=listen,
            token_file=token_file,
            tasks_volume=tasks_volume,
            workers_volume=workers_volume,
            network=network,
            tasks=tasks,
            workers=workers,
            main_home=main_home,
            state=state,
            max_workers=max_workers,
            idle_s=idle_s,
            cpus=cpus,
            memory=memory,
            shm=shm,
            runtime=runtime,
            gpu=gpu,
            start_timeout=start_timeout,
            max_sessions=max_sessions,
            session_idle_s=session_idle_s,
            main_service=main_service,
            sessions_log=sessions_log,
            accounts=accounts,
            control_token_file=control_token_file,
            dev_source=(env.get("SANDBOX_DEV_SOURCE") or "").strip(),
            uid=agent_id(env, "SANDBOX_UID"),
            gid=agent_id(env, "SANDBOX_GID"),
            pass_env=tuple(f"{k}={env[k]}" for k in PASS_ENV if env.get(k) is not None),
        )
