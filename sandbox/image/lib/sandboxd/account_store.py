"""Read the accounts folder the admin writes, as the environment of the agents' containers."""

import json
from pathlib import Path

from .common import Document

DEFAULT_MODELS = {"claude": "claude-opus-5-5", "codex": "gpt-6.2-sol", "opencode": ""}
EFFORTS = ("", "low", "medium", "high", "xhigh", "max")
CONTEXT_RANGE = (1024, 4000000)
DEFAULT_CONTEXT = 131072
SECRET_VARIABLES = (
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "CODEX_AUTH_JSON",
    "OPENCODE_ENDPOINT_KEY",
)
SETTING_VARIABLES = (
    "SANDBOX_AUTONOMOUS",
    "SANDBOX_CLAUDE_MODEL",
    "SANDBOX_CLAUDE_EFFORT",
    "SANDBOX_CODEX_MODEL",
    "SANDBOX_CODEX_EFFORT",
    "SANDBOX_OPENCODE_MODEL",
    "SANDBOX_OPENCODE_EFFORT",
    "SANDBOX_OPENCODE_BASE_URL",
    "SANDBOX_OPENCODE_CONTEXT",
)
ACCOUNT_VARIABLES = SECRET_VARIABLES + SETTING_VARIABLES


def read_settings(folder: Path) -> Document | None:
    """Read settings.json of the accounts folder.

    Args:
        folder: The accounts folder.

    Returns:
        The stored document, empty when it cannot be parsed, None when the file is absent.
    """
    try:
        with (folder / "settings.json").open(encoding="utf-8") as stream:
            document = json.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}  # a damaged file means the defaults, not a worker that cannot start
    return document if isinstance(document, dict) else {}


def settings_environment(document: Document) -> dict[str, str]:
    """Turn the stored settings into the variables sandbox-accounts reads, with the defaults.

    Args:
        document: The stored settings.json.

    Returns:
        SANDBOX_AUTONOMOUS, the model and effort of each agent and OpenCode's endpoint.
    """
    autonomous = document.get("autonomous")
    environment = {"SANDBOX_AUTONOMOUS": "0" if autonomous is False else "1"}
    for agent, default in DEFAULT_MODELS.items():
        entry = document.get(agent)
        stored: Document = entry if isinstance(entry, dict) else {}
        model, effort = stored.get("model"), stored.get("effort")
        environment[f"SANDBOX_{agent.upper()}_MODEL"] = model if isinstance(model, str) and model else default
        environment[f"SANDBOX_{agent.upper()}_EFFORT"] = effort if effort in EFFORTS else ""
    return {**environment, **endpoint_environment(document.get("opencode"))}


def endpoint_environment(entry: object) -> dict[str, str]:
    """Turn OpenCode's stored endpoint into the variables sandbox-accounts reads.

    Args:
        entry: The opencode object of settings.json.

    Returns:
        SANDBOX_OPENCODE_BASE_URL, empty when the login is none, and SANDBOX_OPENCODE_CONTEXT with its default.
    """
    stored: Document = entry if isinstance(entry, dict) else {}
    base_url, context = stored.get("base_url"), stored.get("context")
    endpoint = base_url if isinstance(base_url, str) and stored.get("login") != "none" else ""
    window = DEFAULT_CONTEXT
    if isinstance(context, int) and not isinstance(context, bool) and CONTEXT_RANGE[0] <= context <= CONTEXT_RANGE[1]:
        window = context
    return {"SANDBOX_OPENCODE_BASE_URL": endpoint, "SANDBOX_OPENCODE_CONTEXT": str(window)}


def secret_environment(folder: Path) -> dict[str, str]:
    """Read the secrets that are set.

    Args:
        folder: The accounts folder.

    Returns:
        Each set secret under its variable name.
    """
    environment = {}
    for variable in SECRET_VARIABLES:
        try:
            value = (folder / variable.lower()).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            environment[variable] = value
    return environment


def worker_environment(folder: Path) -> dict[str, str] | None:
    """Read the account variables a new container gets.

    Args:
        folder: The accounts folder.

    Returns:
        The variables, or None when the folder is absent (a deployment of before the folder).
    """
    if not folder.is_dir():
        return None
    return {**settings_environment(read_settings(folder) or {}), **secret_environment(folder)}
