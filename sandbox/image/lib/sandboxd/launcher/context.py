"""Live process state."""

import threading
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .configuration import Config
from .docker import DockerAPI, DockerClient
from .models import LoginSession


class WorkerState(StrEnum):
    """Worker state values."""

    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"


@dataclass(init=False)
class Launcher:
    """Live launcher state."""

    config: Config
    docker: DockerAPI
    lock: threading.RLock
    running: dict[str, WorkerState]
    logins: dict[str, LoginSession]

    def __init__(self, config: Config, docker: DockerAPI | None = None) -> None:
        self.config = config
        self.docker = docker if docker is not None else DockerClient(config.docker)
        self.lock = threading.RLock()
        self.running: dict[str, WorkerState] = {}
        self.logins: dict[str, LoginSession] = {}


def say(msg: str) -> None:
    """Write a service log message."""
    print(f"launcher: {msg}", flush=True)


def read_token(path: str) -> str:
    """Read a token file.

    Args:
        path: The file.

    Returns:
        The token, empty when the file cannot be read.
    """
    try:
        with Path(path).open(encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def token(state: Launcher) -> str:
    """Read the launcher authorization token."""
    return read_token(state.config.token_file)


def control_token(state: Launcher) -> str:
    """Read the token of the backend's account routes, which the task token does not open."""
    return read_token(state.config.control_token_file)
