# sandboxd monitor

Copy the sandbox's activity, execution, usage and session files to the monitor's own store and serve reports.
The home sources are mounted read-only; the tasks volume is mounted for downloads and authorized inactive-session deletion. The health check is unauthenticated.

`sandbox-monitor` constructs one `Monitor` state. A mirror loop polls the sources; HTTP handlers read the
stored records and a locked snapshot of live status. Gateway and journal functionality come from pcctl.

## Modules

- `__init__`: exports the entry point, state and configuration.
- `configuration`: frozen environment settings and source/retention constants.
- `context`: monitor state, status and mirror locks, events and log messages.
- `deletions`: persistent deletion ledger, safe store paths and byte counts.
- `session_names`: the names given to sessions in the admin, read and written.
- `session_delete`: administrative authorization, exclusive task identification, removal, audit and retry.
- `models`: token records, limit observations and video states.
- `tails`: incremental file copying and saved positions.
- `agent_usage`: incremental model request records.
- `videos`: video copy tracking, health and retention.
- `machines`: per-worker mirrored stores and polling.
- `records`: access to stored records and task/session state.
- `limits`: subscription limit readings and summaries; a line of `limits.jsonl` gives a window under any name
  whose value holds `used_pct`.
- `request_log`: the HTTP requests of the `http` source, listed from the end of the daily files and read back one by one.
- `request_scopes`: which stores and periods the request log reads: every container's, or one session's.
- `prices`: cached price table, content digest and update date.
- `repricing`: bounded recomputation of stale completed usage reports.
- `tokens`: token aggregation and estimated API costs.
- `usage`: resource usage aggregation and text reports.
- `session_usage`: shared session/task report intervals and JSON usage summaries.
- `stats_records`: typed cached usage and legacy start snapshots.
- `stats`: completed session aggregation, rankings and modification-time cache.
- `sessions`: mirror session directories and complete them.
- `session_media`: terminal recordings, shared watch segment selection and screen video assembly.
- `task_spans`: the stretches of a task container's life when a turn was running (its video shows only those).
- `replay`: session journal, program starts, client calls and video time maps.
- `service`: startup, mirror loop and HTTP server.
- `workspace_paths`: descriptor-relative file access, listings and recursive totals.
- `workspace`: session-owned workspace roots and regular-file responses.
- `workspace_http`: workspace and ZIP HTTP routes.
- `workspace_zip`: streaming ZIP archives with a missing-file manifest.
- `http`: review and deletion API routed through the installed gateway handler.

## Settings

| Environment | Default | Meaning |
| --- | --- | --- |
| `SANDBOX_ADMIN_KEYS` | `admin,admin-ui` | Comma-separated names of API keys allowed to rename sessions and delete inactive ones. |
| `SANDBOX_MONITOR_SOURCE` | `/sandbox-home` | Workstation home mount. |
| `SANDBOX_MONITOR_STORE` | `/var/lib/sandbox-monitor` | Outside record store. |
| `SANDBOX_MONITOR_LISTEN` | `0.0.0.0:8766` | HTTP address. |
| `SANDBOX_MONITOR_KEEP_GB` | `50` | Video retention in decimal GB. |
| `SANDBOX_DESKTOP` | `1` | Whether recording is expected. |
| `SANDBOX_MONITOR_SESSIONS` | `<store>/sessions` | Completed session directories. |
| `SANDBOX_MONITOR_TASKS` | `/tasks` | Task folders, read for downloads and removed on session deletion. |
| `SANDBOX_MONITOR_WORKERS` | `/workers` | Worker home mount; copies go to `<store>/workers`. |
| `SANDBOX_MONITOR_SESSION_QUIET_S` | `120` | Session completion quiet period. |
| `SANDBOX_PRICES` | `/usr/local/share/sandbox/prices.json` | Model price table; Compose points to the deployment-owned `/etc/sandbox/pricing/prices.json`, refreshed through the API. |
| `PCCTL_ROOT` | `/opt/pcctl` | Installed pcctl package. |
| `PCCTL_GATEWAY_KEYS`, `PCCTL_GATEWAY_KEY` | unset | Gateway authentication configuration. |

External paths retain their spelling for the historical literal prefix checks in the HTTP API.

## Formats and invariants

- Copy journal, exec, usage, limits and http as daily JSONL files under their source names; events go to
  `events.jsonl`. Tails persist inode and byte position in `.position`; resume only when the inode and size
  agree. Save the byte position after the last complete line, so a buffered partial line is read again
  after a restart. Follow rotations and report unexpected truncation or removal.
- `GET /monitor/requests?since=&until=&limit=&grep=&machine=&session=&format=json` lists the requests the
  [request recorders](../httptrace/README.md) wrote, in time order, the newest `limit` kept: `id`, `machine`
  (`main`, or a container's identifier), `t`, `ms`, `kind`, `method`, `scheme`, `host`, `port`, `path`,
  `status`, `program`, `pid`, `request_size`, `response_size` and, when the line has them, `upgraded`, `sent`,
  `received`, `reason`, `error`. `grep` is looked for in the method, URL, status and program. `session` takes
  the session's own container (`s-<id>`) and the containers of its tasks; a session without a container of
  its own gets what the sandbox recorded while it ran, by anyone. `GET /monitor/requests/<id>` gives the whole
  line with headers and bodies; `id` is `<machine>~<t>~<CRC-32 of the line>`.
- `PUT /monitor/sessions/<id>/name` with `{"name": text}` names a session (one line, 80 characters at most; an
  empty text removes the name) and answers `{"session", "name"}`; 400, 403 and 404 with one sentence. The name is
  `name.json` in the session's folder of the store, so it goes away with the session; the mirror never copies a
  `name.json` from the sandbox over it. `GET /monitor/sessions` has `name` only for the sessions that have one.
- The request log reads a daily file from its end, a block at a time, and stops at the first line whose
  exchange ended before the period: lines are appended when an exchange ends, so none above it belongs to
  the period. A row is parsed from the bytes before the messages, which the recorder writes last; a line in
  another order is parsed whole. The admin asks for the newest 2000 of a session every ten seconds.
- Model transcripts are read incrementally from Claude projects, Codex sessions and the lines of OpenCode's
  usage plugin (`.local/share/opencode/usage`, effort from `opencode.json`); `agents/.state.json`
  saves positions. Deduplicate Claude content blocks for the same request and repeated Codex counters.
  Token records optionally contain `effort`: Codex uses the rollout turn context or `.codex/config.toml` `model_reasoning_effort`, Claude Code uses request
  effort when present or the worker home’s `.claude/settings.json` `effortLevel`. Older records omit it.
  Token estimates use model prices; limit summaries use the last reading before the period as baseline,
  or the latest used percentage if a window reset.
- Mirror every second; poll agents every tenth iteration, sessions every fifth and video every third.
  Poll removed workers one last time and stop following them after the quiet threshold. Usage is considered
  silent after 90 seconds. The status lock protects updates and the snapshot returned to readers.
- Copy growing videos at most every ten seconds, finalize unchanged files after 90 seconds, and retain both
  versions when a final recording changes. Record unexpected removal of a growing video; the recording is
  alive when the newest watch frame is less than 45 seconds old. Copy through a .part file before replacing.
- Session folders retain the gateway metadata and transcript, copied screenshots, logs, and task input and
  output files. The source mirror streams ordinary single-link files through checked descriptors, ignores
  the gateway's unfinished `log/task-copy.part`, and preserves task-output files even with temporary-file
  suffixes. Copies use unique temporary files so a returned filename ending in `.part` is never overwritten
  by a staging copy. Completion waits
  for active calls and the session/task container to finish. Use the exact session span for requests and
  limit observations; subscription windows include usage by other tasks on the same account.
  Both usage formats use the same task/session windows and token pricing at completion. `log/usage.txt`
  remains the completion-time human-readable report. `log/usage.json` is written atomically at completion
  and repriced against the current table; it provides cached duration, cost and distinct run identities
  for session listings. The source mirror does not replace this generated file.
  The session usage endpoint also computes reports for active sessions. A task or transcript run uses its
  latest recorded model and effort if those change; price estimates include every request.
  A run lasts from its container's start to its last model request, and a finished session up to its last
  call or run: a task container that stays up after the answer does not count as work time.
  Create terminal casts, text, and HTML playback, and assemble screen video from continuous segments. A task's
  video keeps each turn, from two seconds before its start to 25 s after its `turn-N.exit` (the terminal window
  lingers 20 s), not the container's idle wait for a reply; the replay's segment maps use the same spans.
  Pending video is retried until available, with a limit of about one hour. Headless sessions have terminal records.
  Replay uses the same window padding, selection, duration probes and rounded concat trim points as assembly.
  Each mapped segment starts at its inpoint and contributes its trimmed duration to the elapsed offset;
  gaps contribute no time. Stream-copy keyframe boundaries can affect actual playback. The read-only endpoint
  reconstructs maps for existing videos without generating files; retention can leave an empty map.
  The completion marker supplies the last time used for the assembled video when available. Replay scans
  the selected task stores and the session's own store within its padded interval (the shared sandbox store
  when there is no own container), uses the journal renderer, bounds detail strings and keeps the latest
  5000 program starts. Client calls without a recorded timestamp cannot be synchronized and are omitted.
- `deleted-sessions.json` in the monitor store atomically persists deleted session IDs, exclusive task IDs, the caller key name, byte count and pending cleanup flag.
  The mirror lock serializes worker and session polling with deletion; the tombstone is written before removal.
  Pending cleanup is retried at the next session poll, including after restart. Tombstoned session and worker IDs
  are excluded from mirroring, completion, cached positions and summaries, replay, listings, and merged usage.
  Task stores are selected from explicit task calls, excluding tasks referenced by any other non-deleted session.
  The corresponding exclusive task folders under `/tasks` are also removed and included in the byte count. The main store and launcher-owned worker homes remain untouched. Removal refuses symlinked store roots and checks
  containment; nested symlinks are unlinked without following them. A successful cleanup writes one
  `session_deleted` event with session ID, caller key name, task count and bytes.
  The active check uses busy calls and task/session container removal state; deletion also checks the source
  metadata to catch activity not yet mirrored. `GET /monitor/status` returns the caller’s `can_delete` flag,
  and session listings include `active`. `DELETE /monitor/sessions/<id>` returns the ID, task IDs and bytes;
  other paths still reject DELETE.
- `GET /monitor/stats?since=<when>&until=<when>&key=<name>` reports completed usage snapshots, using the
  normal period parser and filtering by session start (`until` exclusive). `key` (repeatable or
  comma-separated) keeps the sessions opened with those API key names: the `key` of `log/usage.json`, or of
  `session.json` for sessions without a report, `unknown` when neither says. The answer echoes `since`,
  `until` and `key`, and lists in `keys` every key name of the period with its session count, counted before
  the key filter. Without a period, `since` is null and all dates are included.
  A generated `log/usage.json` is the completion snapshot; a session can be completed again if it
  resumes. If newer session metadata shows resumed activity, its stale report is excluded until completion. Older sessions with a completion marker (`monitor.json`) or explicit end but without a usable
  usage cache count only in `sessions_without_usage`. Stats requests do not recompute usage.
  Each report records `prices`, the SHA-256 of the table used for its costs. A shared snapshot
  is refreshed by file stat and hashed only when the file changes; all runs of one report use
  that snapshot. The session poll rewrites up to 20 completed stale reports atomically, rotating
  past failures. Missing digests are stale too. `prices.updated` is the table's update date from
  `_about` or its UTC file mtime; `prices.pending` counts stale completed reports across all
  periods and keys. Agent usage requests use the current snapshot immediately. Parsed snapshots and
  fallback metadata are memoized by folder and nanosecond mtime, under a dedicated statistics lock.
  The next request drops cached entries for deleted or vanished folders.
  `sessions` counts usable reports; overall duration, requests and tokens come from their totals.
  Costs sum known run prices even when a session's cached total price is null. Per-model groups
  use (harness, model); per-model and per-harness session counts are distinct within that group.
  Average cost per session divides known cost by that group's session count; overall average duration
  divides the sum of session spans by session count, while model average duration divides the sum of
  run durations by run count. Empty means and shares are zero. Model `efforts` counts runs per effort
  (missing effort is `unknown`); `cost_unknown_runs` counts null prices and `share_of_cost` is a
  fraction of the overall known cost. Models are ordered by decreasing cost then run count.
  Days use local time (`TZ`) and the session start date, not the date of individual requests.
  Both rankings contain at most ten sessions, by known cost or full duration, with distinct known model names.
- HTTP endpoints and formats remain those of the existing monitor API: status, log, exec, events, usage,
  limits, agents, recordings and sessions, plus `/monitor/usage/session/<id>`, `/monitor/replay/<id>` and `/monitor/stats`. Sort journal operations by start time, not append time; a long
  operation is written when it ends. The HTTP handler is built on the real gateway base at runtime;
  the typed handler describes its overrides without inheriting stub implementations at runtime. Unlike the
  launcher token API, it reuses the gateway digest-key loading/reload, file/range responses and errors.


## Session workspace downloads

All routes use the existing monitor read authentication and support HEAD:

| Path | Response |
| --- | --- |
| `GET /monitor/sessions/<id>/workspace` | Array of roots with `name`, `kind` (`task` or `session`), absolute `path`, recursive `size` in bytes and `files` count. |
| `GET /monitor/workspace/<id>/<root>/<path>` | Folder listing (`path`, `entries` with `name`, `dir`, `size`) or a file with MIME type and byte ranges. |
| `GET /monitor/zip/<id>` | Whole session under `record/` and `workspace/<root>/`, named `session-<first 8 chars>.zip`. |
| `GET /monitor/zip/<id>/<root>/<path>` | ZIP of a workspace folder, named after that folder. |
| `GET /monitor/zip/<id>/record/<path>` | ZIP of a record folder. |

Only tasks referenced by the session and the session container’s `/workers/s-<id>/work` are exposed;
the container home and login files outside work are not workspace roots. A missing or deleted session,
unknown root or unsafe path returns 404. The monitor does not mount task container homes writable.

Paths are checked component by component using directory descriptors and `O_NOFOLLOW`; on Linux an
`O_PATH` descriptor is inspected before reopening the pinned ordinary inode for reading via
`/proc/self/fd`. Neither symlinks nor special files are opened; multiply-linked regular files are
excluded to keep hardlinks from exposing content outside the workspace. Listings use no-follow stat.
Absolute and parent path components, NUL and names that cannot be safely represented are rejected.
ZIP members are relative; nonportable names are omitted and reported in `MISSING.txt`. Symlinks,
special files and hardlinks are omitted without following them. Deletion validates store paths before
using the standard library's symlink-resistant tree removal; nested links are unlinked, never followed.

The ZIP is generated directly on the close-delimited response stream without a temporary archive or
file-size limit. Compressed media and archives (including Blend files) are stored, other files deflated.
File contents are copied in bounded chunks; ZIP central-directory metadata grows with member count.
An unreadable or vanished file is reported in `MISSING.txt`; if it becomes unreadable after streaming
has started, its partial member is reported there. Downloads are not snapshots of a live workspace.
