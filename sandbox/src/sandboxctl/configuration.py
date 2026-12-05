"""Configuration read at the CLI entry point."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .common import CliError


@dataclass(frozen=True)
class Configuration:
    """A snapshot of the invoking process's environment."""

    environ: Mapping[str, str]

    @classmethod
    def from_env(cls) -> Configuration:
        """Read the environment once for the command."""
        return cls(MappingProxyType(dict(os.environ)))


@dataclass(frozen=True)
class HostIdentity:
    """The deployment's host and proxy account and image IDs."""

    user: str = "agent"
    group: str = "agent"
    uid: int = 10001
    gid: int = 10001

    @property
    def owner(self) -> str:
        """Return the numeric owner for chown."""
        return f"{self.uid}:{self.gid}"

    def environment(self) -> dict[str, str]:
        """Render the account settings."""
        return {
            "SANDBOX_USER": self.user,
            "SANDBOX_GROUP": self.group,
            "SANDBOX_UID": str(self.uid),
            "SANDBOX_GID": str(self.gid),
        }


def account_name(env: dict[str, str], key: str) -> str:
    """Validate a host account name."""
    name = env.get(key) or "agent"
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", name):
        raise CliError(f"{key} must be a lower-case account name of at most 32 characters")
    return name


def account_id(env: dict[str, str], key: str) -> int:
    """Validate a host account ID."""
    raw = env.get(key) or "10001"
    if re.fullmatch(r"[1-9][0-9]{3,4}", raw) and 1000 <= int(raw) <= 65533:
        return int(raw)
    raise CliError(f"{key} must be an integer between 1000 and 65533")


def host_identity(env: dict[str, str]) -> HostIdentity:
    """Resolve the deployment's account settings and defaults."""
    return HostIdentity(
        account_name(env, "SANDBOX_USER"),
        account_name(env, "SANDBOX_GROUP"),
        account_id(env, "SANDBOX_UID"),
        account_id(env, "SANDBOX_GID"),
    )
