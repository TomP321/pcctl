"""Typed records and states."""

from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from ..common import Document
from .docker import Stream


@dataclass(frozen=True, slots=True)
class Worker:
    """A Docker worker listing."""

    task: str | None
    state: str | None
    status: str | None
    document: Document

    @classmethod
    def read(cls, doc: Document) -> "Worker":
        """Read a record or file."""
        return cls(doc["Labels"].get("sandbox.worker.task"), doc.get("State"), doc.get("Status"), doc)

    @property
    def name(self) -> str:
        """Return the container name."""
        return cast(str, self.document["Names"][0])


class LoginState(StrEnum):
    """Where a subscription login started from the admin stands."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class LoginSession:
    """A subscription login running in the sandbox container: its terminal, output and outcome."""

    id: str
    agent: str
    exec_id: str
    stream: Stream
    started: float
    output: str = ""
    url: str | None = None
    code: str | None = None
    state: LoginState = LoginState.RUNNING
    exit: int | None = None
    finished: float | None = None
