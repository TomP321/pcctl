"""OpenCode's configuration for the endpoint the admin set, and the plugin that records its token use."""

import json
from collections.abc import Callable
from pathlib import Path

from .common import Document, atomic_json
from .configuration import AccountsConfig as Config

PROVIDER = "sandbox"
KEY_VARIABLE = "OPENCODE_ENDPOINT_KEY"
ALLOW_ALL = [{"action": "*", "resource": "*", "effect": "allow"}]
USE_PROVIDER = "provider.use"
NO_PROVIDER = {"action": USE_PROVIDER, "resource": "*", "effect": "deny"}
THIS_PROVIDER = {"action": USE_PROVIDER, "resource": PROVIDER, "effect": "allow"}
USAGE_PLUGIN = Path("/usr/local/share/sandbox/opencode-usage.js")
# a local model can take minutes before its first token
WAIT_MS = 3600000


def provider(config: Config, key: str | None) -> Document:
    """Describe the admin's endpoint as an OpenCode provider with its one model.

    Args:
        config: The accounts configuration.
        key: The endpoint's API key, when one is set.

    Returns:
        The entry of `providers` in opencode.json.
    """
    model: Document = {
        "name": config.opencode_model,
        "tool_call": True,
        "reasoning": True,
        "modalities": {"input": ["text", "image"], "output": ["text"]},
        "limit": {"context": config.opencode_context, "output": min(32768, config.opencode_context // 4)},
    }
    if config.opencode_effort:
        model["options"] = {"reasoningEffort": config.opencode_effort}
    settings = {
        "baseURL": config.opencode_base_url,
        "apiKey": f"{{env:{KEY_VARIABLE}}}" if key else "none",
        "timeout": WAIT_MS,
        "headerTimeout": WAIT_MS,
        "chunkTimeout": WAIT_MS,
    }
    return {
        "name": "Sandbox endpoint",
        "package": "@ai-sdk/openai-compatible",
        "settings": settings,
        "models": {config.opencode_model: model},
    }


def configured(document: Document, config: Config, key: str | None) -> Document:
    """Set what the sandbox manages in opencode.json and keep the rest.

    Args:
        document: The stored opencode.json.
        config: The accounts configuration.
        key: The endpoint's API key, when one is set.

    Returns:
        The document to store.
    """
    new: Document = json.loads(json.dumps(document))
    new["autoupdate"] = False
    stored = new.get("providers")
    providers: Document = stored if isinstance(stored, dict) else {}
    if config.opencode_base_url and config.opencode_model:
        providers[PROVIDER] = provider(config, key)
        new["model"] = f"{PROVIDER}/{config.opencode_model}"
    else:
        providers.pop(PROVIDER, None)
        if str(new.get("model") or "").startswith(f"{PROVIDER}/"):
            new.pop("model")
    if providers:
        new["providers"] = providers
    else:
        new.pop("providers", None)
    # without these OpenCode falls back to the hosted models it ships with
    stored_policies = new.get("policies")
    others = [
        rule
        for rule in (stored_policies if isinstance(stored_policies, list) else [])
        if not (isinstance(rule, dict) and rule.get("action") == USE_PROVIDER)
    ]
    new["policies"] = [NO_PROVIDER, *([THIS_PROVIDER] if PROVIDER in providers else []), *others]
    if config.autonomous:
        new["permissions"] = ALLOW_ALL
    elif new.get("permissions") == ALLOW_ALL:
        new.pop("permissions")
    return new


def install_plugin(config: Config) -> None:
    """Write the usage plugin with the folder it records into."""
    try:
        template = USAGE_PLUGIN.read_text(encoding="utf-8")
    except OSError:
        return
    text = template.replace("__FOLDER__", str(config.opencode_data / "usage"))
    path = config.opencode_dir / "plugins" / "sandbox-usage.js"
    try:
        if path.read_text(encoding="utf-8") == text:
            return
    except OSError:
        pass
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(text, encoding="utf-8")


def apply(
    config: Config,
    env: dict[str, str],
    key: str | None,
    load: Callable[[Path], Document | None],
    say: Callable[[str], None],
) -> None:
    """Apply OpenCode's account settings.

    Args:
        config: The accounts configuration.
        env: The session environment being built, which receives the endpoint's key.
        key: The endpoint's API key, when one is set.
        load: Reads a JSON document: empty when absent, None when it cannot be parsed.
        say: Writes a line of the service log.
    """
    path = config.opencode_dir / "opencode.json"
    document = load(path)
    if document is not None:
        new = configured(document, config, key)
        if new != document:
            path.parent.mkdir(exist_ok=True, parents=True)
            atomic_json(path, new, indent=2, ascii=False, newline=True, mode=0o644)
    install_plugin(config)
    if not config.opencode_base_url:
        say("OpenCode: no endpoint attached (set one in the admin's Settings, Accounts)")
    elif not config.opencode_model:
        say("OpenCode: the endpoint has no model chosen (set one in the admin's Settings, Accounts)")
    else:
        if key:
            env[KEY_VARIABLE] = key
        say(f"OpenCode: endpoint {config.opencode_base_url} attached, model {config.opencode_model}")
