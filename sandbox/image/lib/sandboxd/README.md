# sandboxd

Programs installed inside the sandbox image, called by the Python launchers in `sandbox/image/bin`.
They attach accounts, supervise the desktop and workers, sample activity and produce records for the monitor.

`sandbox-session` starts the programs used inside each workstation. The launcher and monitor run in their
own containers. The installed pcctl package supplies the gateway, journal and recording APIs.

## Modules

- `__init__`: package marker.
- `configuration`: frozen configuration for account attachment, tracing, recording, usage and limit records.
- `accounts`: account configuration and agent notes.
- `opencode_account`: OpenCode's `opencode.json` for the endpoint set in the admin, and its usage plugin.
- `account_store`: read the accounts folder set in the admin: its settings and secrets as environment variables.
- `account_report`: `sandbox-accounts status --json`: per agent its version, login method and source, whether it
  is logged in, the account, plan and expiry (`claude auth status`, the claims of Codex's `id_token`, read and
  never checked) and the models it offers (`additionalModelOptionsCache` of `~/.claude.json`, Codex's
  `models_cache.json`), with the plain status lines. For OpenCode: whether the endpoint answers
  `GET <base URL>/models`, and the models it lists.
- `exectrace`: program-start datagrams and rotating records.
- `httptrace`: the proxy that records the HTTP requests leaving the container ([README](httptrace/README.md)).
- `recorder`: continuous screen recording and local retention.
- `usage`: resource sample collection and rotation.
- `limits`: normalize subscription limit observations, print Claude's status line, and record what
  `limit_refresh` reads (`sandbox-limits refresh`).
- `limit_refresh`: ask Claude Code (`claude -p /usage`) and Codex (`account/rateLimits/read` of
  `codex app-server`) for their subscription limits now.
- `common`: JSON lines, atomic replacement, timestamps and byte sizes.
- `records`: typed views of gateway, launcher and usage records; historical JSON fields are preserved.
- `pcctl_api`: typed interface to the separately installed pcctl modules.
- [session](session/README.md): workstation startup and supervision.
- [launcher](launcher/README.md): task and session worker lifecycle.
- [monitor](monitor/README.md): outside record copies, reporting, and authorized session names and deletion.

## Settings

| Environment | Default | Meaning |
| --- | --- | --- |
| `PCCTL_ROOT` | `/opt/pcctl` | Installed pcctl package. |
| `SANDBOX_NOTES` | `/usr/local/share/sandbox/AGENT_NOTES.md` (headless: `AGENT_NOTES-headless.md`) | Agent notes source. |
| `SANDBOX_DESKTOP` | `1` | Select desktop or headless notes. |
| `SANDBOX_CLAUDE_MODEL`, `SANDBOX_CODEX_MODEL` | `claude-opus-5-5`, `gpt-6.2-sol` | Agent model preferences. |
| `SANDBOX_CLAUDE_EFFORT`, `SANDBOX_CODEX_EFFORT` | empty | Use model default effort if unset. |
| `SANDBOX_AUTONOMOUS` | false | Existing unattended account setting; `/run/secrets/settings.json` wins over it and the two above. |
| `SANDBOX_OPENCODE_MODEL`, `SANDBOX_OPENCODE_EFFORT` | empty | The model id OpenCode's endpoint serves, and its effort. |
| `SANDBOX_OPENCODE_BASE_URL` | empty | OpenCode's OpenAI-compatible endpoint; empty when its login is none. |
| `SANDBOX_OPENCODE_CONTEXT` | `131072` | The context window of OpenCode's model, in tokens. |
| `SANDBOX_ENV_OUT` | unset | File to receive the attached session environment. |
| `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `CODEX_AUTH_JSON` | unset | Credentials, with /run/secrets taking precedence. |
| `OPENCODE_ENDPOINT_KEY` | unset | The optional API key of OpenCode's endpoint, from the file `opencode_endpoint_key` of the accounts folder. |
| `SANDBOX_EXEC_SOCKET` | `/run/sandbox/exec.sock` | Program-start datagram socket. |
| `SANDBOX_USAGE` | `1` | Enable resource sampling. |
| `SANDBOX_USAGE_INTERVAL_S` | `5` | Sample interval, at least one second. |
| `SANDBOX_USAGE_TOP` | `5` | Top CPU processes per sample. |
| `SANDBOX_WATCH` | `1` | Enable continuous recording. |
| `SANDBOX_WATCH_SEGMENT_S` | `300` | Segment length, at least 30 seconds. |
| `SANDBOX_WATCH_FPS` | `12` | Maximum frames per second. |
| `SANDBOX_WATCH_MAX_SIDE` | `1280` | Video longest side; 0 uses monitor resolution. |
| `SANDBOX_WATCH_FORMAT` | `mp4` | Recording format. |
| `SANDBOX_WATCH_KEEP_GB` | `10` | Local segment retention in decimal GB. |

## Formats and decisions

Malformed numeric environment settings in the recorder, usage sampler, monitor and launcher fall back
to their documented defaults with one log line per invalid setting.

- Account attachment reads secrets, Claude JSON and Codex JSON/TOML, writes agent settings and notes,
  and optionally a mode-0600 key-value environment file without printing credentials. Accounts are attached
  at container creation, not stored in the image; the home volume retains renewed logins. An existing Codex
  renewal takes precedence over the supplied initial login (plain JSON or base64). Model settings are applied
  at each start; an explicitly empty model leaves the agent choice in place. An account failure is logged
  without preventing session startup.
- OpenCode has no account: `sandbox-accounts apply` writes in `~/.config/opencode/opencode.json` the provider
  `sandbox` (`@ai-sdk/openai-compatible`, the base URL, one model with its context and effort) and makes it the
  default model, keeping every other key of the file. The endpoint's key stays out of the file: it names
  `{env:OPENCODE_ENDPOINT_KEY}`, and the key goes to the session environment. In unattended mode `permissions`
  allows everything; that rule is removed only while it is still the one written here. `autoupdate` is off.
  `policies` denies `provider.use` for every provider but `sandbox`, and for all of them when no endpoint is
  set: without that rule OpenCode falls back to the hosted models it ships with, and a task would send its
  prompt and files there. Other policy rules of the file are kept.
  The model is declared with tool calls, reasoning and image input: an endpoint without them fails at use.
- `share/opencode-usage.js` is installed as the plugin `~/.config/opencode/plugins/sandbox-usage.js`: it appends
  one line per model request (`t`, `session`, `message`, `model`, `provider`, `tokens`, `cost`) to
  `~/.local/share/opencode/usage/<session>.jsonl`, which the monitor reads. OpenCode keeps its sessions in a
  database, so there is no transcript to tail.
- The accounts folder (`DIR/accounts/`, written by the admin and `sandboxctl`) is mounted at `/run/secrets`.
  `sandbox-accounts` reads `settings.json` there first: `autonomous`, models and efforts replace the
  environment's; a damaged file is ignored. `account_store` is the image's own reader of that folder (the backend
  has `sandboxapi.agent_accounts`); `tests/test_agent_accounts.py` checks that both read a fixture alike,
  OpenCode's `base_url` (left empty when its login is none) and `context` (131072 when missing or outside 1024 to
  4000000) included. The status says "set in the admin settings" for a token or key found there.
- `~/.local/state/sandbox/exec.jsonl` contains program starts from the dynamically linked executable
  tracing library. Statically linked programs do not announce themselves; dynamic children do. The socket
  accepts program notices from any user. Malformed datagrams are skipped, command text is redacted and limited
  to 4,000 characters, with original length recorded when longer. Rotation at 50 MB retains three old files;
  reopen the output when its inode changes or it vanishes.
- `~/.local/state/sandbox/http.jsonl` contains one line per HTTP request a program of the session made, or per
  connection that was carried unread; its format and what is masked are in [httptrace](httptrace/README.md).
- `~/.local/state/sandbox/usage.jsonl` contains cgroup memory, CPU and I/O, network, processes and optional GPU
  readings. Memory excludes reclaimable cache; CPU count uses quota then affinity, and memory falls back to
  host counters without cgroup v2. Process CPU percentage is relative to one core; keep the top CPU processes
  plus two by RSS. GPU readings cover the full card. Home usage is sampled every 300 seconds; records rotate at 20 MiB.
- `~/.local/state/sandbox/limits.jsonl` contains normalized five-hour and weekly windows, including reset times.
  Fractions and percentage observations are accepted. `sandbox-limits statusline` reads stdin;
  `record JSON` records an observation from the task runner.
- `sandbox-limits refresh [AGENT ...]` asks `claude`, `codex` or both (the default) and prints one JSON line,
  `{"agents": {name: {"windows": {...}, "error": sentence or null}}}`; each answer is one line of `limits.jsonl`
  with `source` `refresh`. Neither question calls a model. Claude Code runs its local `/usage` command in print
  mode as stream-json, with no session saved, no MCP server and no hook (`--no-session-persistence`,
  `--strict-mcp-config`, `disableAllHooks`), so a refresh adds nothing to the journal or to the transcripts; the
  windows are the `session` and `weekly_all` entries of the event's `usage_report.rate_limits.limits`, whose
  `percent` is a percentage also when it is 1, and whose `resets_at` loses its fraction of a second, which
  differs at every reading while the monitor compares reset times for equality. Codex is asked over the
  standard input and output of an app-server started for this (`initialize`, `initialized`, then the
  request); its `primary` and `secondary` windows are named after `windowDurationMins`: `five_hour`,
  `seven_day`, or `<minutes>min` for another length. Each agent has 30 seconds; an agent with no subscription
  logged in gives no window, and its `error` says so.
- `~/Videos/pcctl/watch/` holds segmented watch recordings. Watch recording is independent of an agent's own
  recording. Retention keeps the newest segment even over budget; the outside monitor keeps its own copies.
  Recreate the destination folder when removed, and retry if recording fails or the daemon restarts.
- JSON readers skip malformed/partial lines. Wire documents retain legacy and vendor-specific fields; task state
  preserves unknown and absent optional fields. Atomic JSON writes retain the legacy temporary filename and
  formatting. The caller creates the parent and serializes concurrent writes. The pcctl import adapter uses
  typed protocols rather than importing desktop packages at module import.
