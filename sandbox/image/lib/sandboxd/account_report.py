"""What the sandbox knows about each agent's login, version and models, as one JSON document for the admin."""

from __future__ import annotations

import base64
import json
import re
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .common import Document
from .configuration import AccountsConfig as Config

# reads a credential the admin set: (config, variable) -> value or None
Secret = Callable[[Config, str], "str | None"]
VERSION = re.compile(r"\d+\.\d+\.\d+[^\s)]*")


def output(command: list[str], timeout: int = 30) -> str:
    """Run a command and return what it printed, or nothing when it cannot run.

    Args:
        command: The command.
        timeout: Seconds before giving up.

    Returns:
        Its standard output, or its error output when the first is empty.
    """
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (done.stdout or done.stderr).strip()


def version(command: str) -> str | None:
    """Read the version a command line tool reports.

    Args:
        command: The program, such as claude.

    Returns:
        Its version, such as 2.1.332, or None when it does not answer.
    """
    found = VERSION.search(output([command, "--version"]))
    return found.group(0) if found else None


def read_json(path: Path) -> Document:
    """Read a JSON object, empty when it is missing or damaged."""
    try:
        with path.open(encoding="utf-8") as stream:
            document = json.load(stream)
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def modified(path: Path) -> str | None:
    """Return when a file last changed, in ISO 8601, or None when it is missing."""
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat()
    except OSError:
        return None


def epoch(value: object) -> str | None:
    """Turn epoch seconds into ISO 8601."""
    return datetime.fromtimestamp(value, UTC).isoformat() if isinstance(value, int | float) and value > 0 else None


def token_claims(token: object) -> Document:
    """Read the claims of a JSON Web Token without checking it: they only describe the login to the admin."""
    if not isinstance(token, str) or token.count(".") != 2:
        return {}
    payload = token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, TypeError):
        return {}
    return claims if isinstance(claims, dict) else {}


def text(value: object) -> str | None:
    """Keep a non-empty string, drop anything else."""
    return value if isinstance(value, str) and value else None


def claude_report(config: Config, secret: Secret) -> Document:
    """Describe Claude Code: how it logs in, as whom, until when, its version and the models it offers.

    Args:
        config: The accounts configuration.
        secret: Reads a credential the admin set.

    Returns:
        The agent's report.
    """
    credentials = config.claude_dir / ".credentials.json"
    if secret(config, "CLAUDE_CODE_OAUTH_TOKEN"):
        method, source = "token", "admin"
    elif secret(config, "ANTHROPIC_API_KEY"):
        method, source = "api-key", "admin"
    elif credentials.exists():
        method, source = "browser", "home"
    else:
        method, source = "none", None
    try:
        status = json.loads(output(["claude", "auth", "status"]) or "{}")
    except ValueError:
        status = {}
    status = status if isinstance(status, dict) else {}
    offered = read_json(config.claude_json).get("additionalModelOptionsCache")
    models = [
        {"model": item["value"], "label": text(item.get("label")), "description": text(item.get("description"))}
        for item in (offered if isinstance(offered, list) else [])
        if isinstance(item, dict) and text(item.get("value"))
    ]
    logged_in = status.get("loggedIn")
    return {
        "version": version("claude"),
        "method": method,
        "source": source,
        "logged_in": logged_in if isinstance(logged_in, bool) else method in ("token", "api-key"),
        "auth": text(status.get("authMethod")),
        "email": text(status.get("email")),
        "organization": text(status.get("orgName")),
        "plan": text(status.get("subscriptionType")) or text(status.get("planTier")),
        "expires": text(status.get("loginExpiresAt")),
        "plan_until": None,
        "logged_in_at": None,
        "stored": modified(credentials) if method == "browser" else None,
        "model": config.claude_model or None,
        "effort": config.claude_effort or None,
        "models": models,
    }


def codex_report(config: Config, secret: Secret) -> Document:
    """Describe Codex: how it logs in, as whom, its plan, its version and the models its account offers.

    Args:
        config: The accounts configuration.
        secret: Reads a credential the admin set.

    Returns:
        The agent's report.
    """
    auth = read_json(config.codex_auth)
    if secret(config, "OPENAI_API_KEY"):
        method, source = "api-key", "admin"
    elif secret(config, "CODEX_AUTH_JSON"):
        method, source = "auth-json", "admin"
    elif auth.get("auth_mode") == "chatgpt" or auth.get("tokens"):
        method, source = "browser", "home"
    elif auth.get("OPENAI_API_KEY"):
        method, source = "api-key", "home"
    else:
        method, source = "none", None
    tokens = auth.get("tokens")
    claims = token_claims(tokens.get("id_token") if isinstance(tokens, dict) else None)
    account = claims.get("https://api.openai.com/auth")
    account = account if isinstance(account, dict) else {}
    lines = output([config.codex_bin, "login", "status"]).splitlines()
    said = lines[-1] if lines else ""
    cache = read_json(config.codex_dir / "models_cache.json").get("models")
    models = sorted(
        (
            {
                "model": item["slug"],
                "label": text(item.get("display_name")),
                "description": text(item.get("description")),
                "priority": item.get("priority") if isinstance(item.get("priority"), int) else None,
            }
            for item in (cache if isinstance(cache, list) else [])
            if isinstance(item, dict) and text(item.get("slug")) and item.get("visibility", "list") == "list"
        ),
        key=lambda model: (model["priority"] is None, model["priority"] or 0),
    )
    return {
        "version": version(config.codex_bin),
        "method": method,
        "source": source,
        "logged_in": said.lower().startswith("logged in") if said else method != "none",
        "auth": said or None,
        "email": text(claims.get("email")),
        "organization": None,
        "plan": text(account.get("chatgpt_plan_type")),
        "expires": None,
        "plan_until": text(account.get("chatgpt_subscription_active_until")),
        "logged_in_at": epoch(claims.get("auth_time")),
        "stored": text(auth.get("last_refresh")),
        "model": config.codex_model or None,
        "effort": config.codex_effort or None,
        "models": models,
    }


def endpoint_models(base_url: str, key: str | None, timeout: int = 5) -> tuple[list[str], str | None]:
    """Ask an OpenAI-compatible endpoint which models it serves.

    Args:
        base_url: The endpoint's base URL, ending in /v1 for most servers.
        key: Its API key, when one is set.
        timeout: Seconds before giving up.

    Returns:
        The model ids and None, or an empty list and why the endpoint did not answer.
    """
    import urllib.error
    import urllib.request

    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        request = urllib.request.Request(base_url.rstrip("/") + "/models", headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            listed = json.load(answer).get("data")
    except urllib.error.HTTPError as error:
        return [], f"HTTP {error.code}"
    except (OSError, ValueError, AttributeError) as error:
        return [], str(getattr(error, "reason", error))[:120] or type(error).__name__
    return [item["id"] for item in listed or [] if isinstance(item, dict) and text(item.get("id"))], None


def opencode_report(config: Config, secret: Secret) -> Document:
    """Describe OpenCode: its endpoint, whether it answers, its version and the models the endpoint serves.

    Args:
        config: The accounts configuration.
        secret: Reads a credential the admin set.

    Returns:
        The agent's report.
    """
    models: list[str] = []
    said = None
    if config.opencode_base_url:
        models, problem = endpoint_models(config.opencode_base_url, secret(config, "OPENCODE_ENDPOINT_KEY"))
        count = f"{len(models)} model{'' if len(models) == 1 else 's'}"
        said = f"the endpoint does not answer ({problem})" if problem else f"the endpoint answers: {count}"
    return {
        "version": version(config.opencode_bin),
        "method": "endpoint" if config.opencode_base_url else "none",
        "source": "admin" if config.opencode_base_url else None,
        "logged_in": bool(config.opencode_base_url) and said is not None and "answers:" in said,
        "auth": said,
        "email": None,
        "organization": None,
        "plan": None,
        "expires": None,
        "plan_until": None,
        "logged_in_at": None,
        "stored": None,
        "model": config.opencode_model or None,
        "effort": config.opencode_effort or None,
        "models": [{"model": model, "label": None, "description": None} for model in models],
        "base_url": config.opencode_base_url or None,
    }


def account_report(config: Config, secret: Secret, lines: list[str]) -> Document:
    """Gather the report of both agents.

    Args:
        config: The accounts configuration.
        secret: Reads a credential the admin set.
        lines: The plain status lines, kept for older admins.

    Returns:
        {"agents": {"claude": ..., "codex": ..., "opencode": ...}, "autonomous": bool, "lines": [...]}.
    """
    return {
        "agents": {
            "claude": claude_report(config, secret),
            "codex": codex_report(config, secret),
            "opencode": opencode_report(config, secret),
        },
        "autonomous": config.autonomous,
        "lines": lines,
        "checked": datetime.now(UTC).isoformat(),
    }
