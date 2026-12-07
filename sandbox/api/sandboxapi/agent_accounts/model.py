"""The accounts folder's names, defaults and typed values."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType

AGENTS = ("claude", "codex", "opencode")
TITLES = MappingProxyType({"claude": "Claude Code", "codex": "Codex", "opencode": "OpenCode"})
DEFAULT_MODELS = MappingProxyType({"claude": "claude-opus-5-5", "codex": "gpt-6.2-sol", "opencode": ""})
KNOWN_MODELS = MappingProxyType(
    {
        "claude": (
            ("claude-fable-5-2", "Fable 5.2"),
            ("claude-opus-5-5", "Opus 5.5"),
            ("claude-sonnet-5-5", "Sonnet 5.5"),
            ("claude-haiku-5-5", "Haiku 5.5"),
        ),
        "codex": (
            ("gpt-6.2-sol", "GPT-6.2-Sol"),
            ("gpt-6.2-astra", "GPT-6.2-Astra"),
            ("gpt-6.1-terra", "GPT-6.1 Terra"),
            ("gpt-6.1-sol", "GPT-6.1-Sol"),
        ),
        "opencode": (),
    }
)
EFFORTS = ("", "low", "medium", "high", "xhigh", "max")
SETTINGS = "settings.json"
API_KEYS = MappingProxyType({"claude": "anthropic_api_key", "codex": "openai_api_key"})
SUBSCRIPTION_SECRETS = MappingProxyType({"claude": "claude_code_oauth_token", "codex": "codex_auth_json"})
ENDPOINT_KEYS = MappingProxyType({"opencode": "opencode_endpoint_key"})
SECRETS = MappingProxyType(
    {
        **{agent: (SUBSCRIPTION_SECRETS[agent], API_KEYS[agent]) for agent in API_KEYS},
        **{agent: (name,) for agent, name in ENDPOINT_KEYS.items()},
    }
)
SECRET_TITLES = MappingProxyType(
    {
        "claude_code_oauth_token": "Claude subscription token",
        "anthropic_api_key": "Anthropic API key",
        "openai_api_key": "OpenAI API key",
        "codex_auth_json": "Codex login (auth.json)",
        "opencode_endpoint_key": "OpenCode endpoint key",
    }
)
PATTERNS = MappingProxyType(
    {
        "claude_code_oauth_token": r"sk-ant-oat[A-Za-z0-9_-]{20,}",
        "anthropic_api_key": r"sk-ant-[A-Za-z0-9_-]{20,}",
        "openai_api_key": r"sk-[A-Za-z0-9_-]{20,}",
    }
)
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,99}")
BASE_URL = re.compile(r"https?://\S+")
BASE_URL_LENGTH = 300
ENDPOINT_KEY_LENGTH = 500
HINTED_LENGTH = 12
CONTEXT_RANGE = (1024, 4000000)
DEFAULT_CONTEXT = 131072


class AccountsError(ValueError):
    """A refused account change, in one sentence."""


class Login(str, Enum):  # noqa: UP042 - StrEnum needs Python 3.11, sandboxctl runs on 3.9
    """How an agent logs in."""

    SUBSCRIPTION = "subscription"
    API_KEY = "api-key"
    ENDPOINT = "endpoint"
    NONE = "none"


LOGINS = tuple(login.value for login in Login)
AGENT_LOGINS = MappingProxyType(
    {
        **dict.fromkeys(API_KEYS, (Login.SUBSCRIPTION.value, Login.API_KEY.value, Login.NONE.value)),
        **dict.fromkeys(ENDPOINT_KEYS, (Login.ENDPOINT.value, Login.NONE.value)),
    }
)


@dataclass(frozen=True)
class AgentSettings:
    """One agent's login method, model and effort, and the endpoint of an agent that has one."""

    login: Login
    model: str
    effort: str
    base_url: str = ""
    context: int = 0


@dataclass(frozen=True)
class AccountSettings:
    """The settings of every agent and the unattended mode."""

    autonomous: bool
    agents: Mapping[str, AgentSettings]


@dataclass(frozen=True)
class SecretState:
    """Whether a secret is stored, and its last characters when they may be shown."""

    stored: bool
    hint: str | None


@dataclass(frozen=True)
class AgentChange:
    """Changes to one agent; None keeps a value, an empty secret clears it."""

    login: Login | None = None
    model: str | None = None
    effort: str | None = None
    secrets: Mapping[str, str | None] = field(default_factory=dict)
    base_url: str | None = None
    context: int | None = None


@dataclass(frozen=True)
class AccountChange:
    """Changes to the accounts folder; None keeps a value."""

    autonomous: bool | None = None
    agents: Mapping[str, AgentChange] = field(default_factory=dict)
