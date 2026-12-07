"""OpenCode configuration merge and plugin installation."""

import json

from .configuration import EnsureConfiguration
from .files import read_text, which, write_text
from .hooks import ensure_note
from .report import Report, change, note, ok, problem
from .templates import SERVER, Wire, opencode_entry


def plugin_text(settings: EnsureConfiguration) -> str | None:
    """Render the plugin from the checkout's template, or None when the template is missing."""
    template = read_text(settings.base.root / "data" / "opencode-plugin.js")
    return None if template is None else template.replace("__PCCTL__", str(settings.base.bin))


def table(value: object) -> Wire:
    """Keep a JSON object, replace anything else with an empty one."""
    return value if isinstance(value, dict) else {}


def ensure_opencode(settings: EnsureConfiguration, rep: Report) -> None:
    """Merge the OpenCode registration, write its plugin and its note."""
    if which(settings, "opencode") is None and not settings.opencode_dir.is_dir():
        note(rep, "OpenCode: not installed, skipped")
        return
    commented = settings.opencode_json.with_suffix(".jsonc")
    path = commented if commented.exists() and not settings.opencode_json.exists() else settings.opencode_json
    raw = read_text(path)
    try:
        doc = json.loads(raw) if raw and raw.strip() else {}
        if not isinstance(doc, dict):
            raise ValueError("not an object")
    except ValueError as e:  # a .jsonc file with comments is not ours to rewrite
        problem(
            rep,
            f"OpenCode: {path} cannot be read as plain JSON ({e}); left untouched. Register the tools with: "
            f"opencode mcp add --global {SERVER} -- {settings.base.bin} mcp",
        )
        doc = None
    if doc is not None:
        mcp = table(doc.get("mcp"))
        servers = table(mcp.get("servers"))
        have = table(servers.get(SERVER))
        entry = opencode_entry(settings)
        if all(have.get(key) == value for key, value in entry.items()) and not have.get("disabled"):
            ok(rep, "OpenCode: MCP server `pc` registered")
        else:
            change(rep, f"OpenCode: MCP server `pc` registered in {path}")
            if not rep.check:
                servers[SERVER] = {**{key: value for key, value in have.items() if key != "disabled"}, **entry}
                mcp["servers"] = servers
                doc["mcp"] = mcp
                text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
                write_text(path, text, 0o600 if raw is None else None)
    plugin = plugin_text(settings)
    if plugin is None:
        problem(rep, "OpenCode: the plugin template is missing from this checkout (data/opencode-plugin.js)")
    elif read_text(settings.opencode_plugin) == plugin:
        ok(rep, "OpenCode: plugin (activity journal, end-of-turn signal for the band)")
    else:
        change(
            rep,
            f"OpenCode: plugin written to {settings.opencode_plugin} (loaded at the next start of OpenCode, "
            "or now with: opencode reload)",
        )
        if not rep.check:
            write_text(settings.opencode_plugin, plugin, 0o644)
    ensure_note(settings.opencode_md, rep, "OpenCode")
