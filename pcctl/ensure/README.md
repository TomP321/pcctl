# Installation and repair

`pcctl ensure`: make the tool permanently available to Claude Code, Codex and OpenCode, and keep it that way.

Idempotent and safe to run any number of times: every step first checks the current state and writes only
when something is missing or different. A systemd path unit re-runs it whenever an agent's configuration file
is created or rewritten (update, reinstall, reset), and a timer re-runs it at login, so the registration heals
itself. All state lives outside ~/.claude, ~/.codex and ~/.config/opencode.

What it manages
  ~/.local/bin/pcctl                      symlink to this checkout
  ~/.config/systemd/user/pcctl*.{service,path,timer}
  ~/.claude.json                          mcpServers.pc            (user scope, via `claude mcp add-json`)
  ~/.claude/settings.json                 permissions.allow += mcp__pc ; hooks that report performance changes
  ~/.claude/CLAUDE.md, ~/.codex/AGENTS.md short managed note
  ~/.codex/config.toml                    [mcp_servers.pc]         (managed block, validated with codex itself)
  ~/.codex/hooks.json                     same hooks as Claude Code
  ~/.config/opencode/opencode.json        mcp.servers.pc           (`opencode.jsonc` when only that exists)
  ~/.config/opencode/plugins/pcctl.js     the plugin, from data/opencode-plugin.js
  ~/.config/opencode/AGENTS.md            the same managed note
  GNOME Shell extension pcctl@local       symlinked and enabled (loads at the next login)

- `configuration`: immutable home, checkout, XDG and agent configuration paths.
- `templates`: historical notes, registration entries, hooks, service units and launcher.
- `files`: atomic mode-preserving file replacement and local command execution.
- `report`: typed ordered command report.
- `hooks`: merge and removal of managed hooks and notes.
- `claude`, `codex`, `opencode`: tool-specific registration and configuration validation.
- `local`: command symlink, systemd units, extension and desktop launcher.
- `command`: repair sequence, backups, write throttling and report.
- `uninstall`: removal of managed entries only.
- `doctor`: health checks including a daemon capture.

Settings are read from the frozen pcctl configuration together with `PATH`, `CODEX_HOME` (default
`~/.codex`), `XDG_CONFIG_HOME` and `XDG_DATA_HOME`. The latter defaults to `~/.local/share`.
Changes to JSON/TOML and notes preserve user-owned entries. Claude CLI registration is attempted
first, with direct JSON editing as the fallback if the config is not locked. Codex TOML is parsed
before writing and rolled back if the CLI rejects it. Explicit Claude deny/ask rules override the
managed permission. A malformed user file is left alone. Writes preserve file modes and use atomic
replacement with a temporary sibling. Original configurations are copied once into
`original-configs/`; timestamps in `ensure-writes.json` throttle quiet repairs to eight per ten
minutes. One bad repair step does not prevent the others. The golden fixture exercises these
writes against a temporary home and fake local executables. The doctor capture requires a live session.

OpenCode has plugins where the others have hooks. The plugin calls `pcctl hook` with the payloads of the
other agents: `session-start` at a session's first prompt, `prompt`, `pre-tool`, `post-tool`, `tool-failed`
(a tool error, or a shell command with a non-zero exit), `notify` when OpenCode asks a permission, `stop`
when an execution ends, with the last text of the model. Decisions the plugin holds:
- one report at a time, in a queue, so the journal keeps the order of the events;
- the reports are detached processes: OpenCode kills its other children when a location shuts down, which
  is right after the turn for `opencode run`; the plugin's cleanup waits for the queue;
- the `pc_*` tools are not reported (the daemon records them), nor is a Code Mode `execute` that called
  tools: each of those calls reports itself;
- the agent is the server process (`opencode serve`), which runs the plugin and the MCP server: `opencode run`
  and the terminal interface are its clients, and `agent.scan` leaves them out.
The registration sets `PCCTL_FEEDBACK_SCREENSHOT=0`: a local model pays for every picture again at each turn,
so OpenCode gets a screenshot when it asks for one. The user config key `opencode_feedback_screenshot` (false)
turns that around: when true the registration sets `1` and every action of OpenCode returns the screenshot
taken after it, as for the other agents. The next `pcctl ensure` rewrites the entry after the key changes, and
OpenCode reads it when it starts. A configuration with comments is not rewritten: the report gives the
`opencode mcp add` command instead.
