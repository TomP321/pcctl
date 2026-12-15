# The record

[Quick start](../../README.md) · [guides](../README.md)

Always on, whether or not anybody asks:

| Record | What |
|---|---|
| activity journal | prompts, commands, file changes, end of turns, every screenshot, click and key press, per agent |
| program starts | every program started in a container, with its command line |
| screen video | the virtual monitor, continuously (MP4, 5-minute segments); headless: each task as a terminal recording |
| resource use | CPU, memory, disk, network, GPU every 5 s |
| agents' tokens | per request: tokens, model, reasoning effort, estimated cost; the subscription's 5-hour and weekly limits |

Agents are root in their container and could alter what is written there. So the `monitor` container mounts the
homes read-only and copies everything to `records/` on the host within seconds. A deleted or rewritten original does not erase its mirrored copy, and tampering is noted as an event.
Only authorized admin keys can remove inactive session records from the mirror. The monitor mounts the `tasks` volume at `/tasks` for downloads, writable only for session deletion; the homes remain read-only.

```
GET /monitor/status                     is it recording, how fresh is each source
GET /monitor/log?since=2h&agent=claude&kinds=shell,file&grep=text
GET /monitor/exec?since=30m&grep=curl
GET /monitor/requests?since=30m&grep=api.example   the HTTP requests made from the containers; &session=<id> for one session
GET /monitor/requests/<id>              one request with its headers and the first part of its bodies
GET /monitor/usage?since=2h             resources and tokens      /monitor/usage/agents?since=1d   per session
GET /monitor/limits?since=1d            the subscription windows (the admin's Usage page can ask the agents for them now)
GET /monitor/recordings/                the videos                /monitor/events   what was tampered with
GET /monitor/sessions/                  the session folders and cached duration, cost and run identities
GET /monitor/usage/session/<id>          session duration, tool calls, agent runs, tokens and estimated cost
GET /monitor/stats?since=30d&until=2026-12-01&key=laptop   completed-session statistics by model, harness and day, rankings, the keys of the period
GET /monitor/replay/<id>                 session video maps and time-ordered journal, program starts and client calls
GET /monitor/sessions/<id>/workspace     workspace roots, sizes and file counts
GET /monitor/workspace/<id>/<root>/<path> folder listing or file (byte ranges supported)
GET /monitor/zip/<id>                    streamed ZIP of the entire session
GET /monitor/zip/<id>/<root>/<path>       ZIP of a workspace folder
GET /monitor/zip/<id>/record/<path>       ZIP of a recorded session folder
DELETE /monitor/sessions/<id>             permanently delete an inactive session and its exclusive worker stores
```

Same address and API key as the sandbox. `&format=json` where it makes sense.

Open `https://<host>[:port]/admin/` and sign in with the administrator username and password.
The browser uses a Secure, HttpOnly session cookie; media and downloads use `/api/monitor/`, which
streams from the monitor using the protected internal key. Browser DELETE requests require the
CSRF header. Program clients still use `/monitor/` with an API-key header, not a cookie.

The comma-separated `SANDBOX_ADMIN_KEYS` setting names the keys that can rename and delete sessions (default
`admin,admin-ui`). Status returns `can_delete` for the current key and each session listing entry has an `active`
flag. DELETE requires header authentication and a UUID session ID. It returns 200 with
`{"deleted":"<id>","tasks":[...],"bytes":N}`, 400 for an invalid ID or unsafe path, 403 for an
unauthorized key, 404 for missing or deleted sessions, and 409 for an active session.
`PUT /monitor/sessions/<id>/name` with `{"name":"..."}` names a session, and an empty name removes it. In the admin
**Stop session** shuts down an active session's container and those of its tasks; that session cannot go on, its
client opens a new one.
The monitor writes an atomic `records/deleted-sessions.json` ledger before removal. This prevents
re-mirroring after a restart and supports retry after a partial failure. It removes the recorded session
folder, exclusive worker stores and their task folders under `/tasks`, not the shared main store or launcher-owned worker homes.
The `session_deleted` event in `records/events.jsonl` records the session ID, key name, task count and bytes.

Session usage JSON uses the launcher task windows and model request records, with UTC timestamps.
Costs are estimated at API prices and are unknown when a model has no price. The monitor reads
`SANDBOX_PRICES` (the deployment's read-only price table at `/etc/sandbox/pricing/prices.json`, or the
image's `/usr/local/share/sandbox/prices.json` by default). A completed `log/usage.json` stores the SHA-256
digest in `prices`. After Settings → **Prices** → **Update prices** (or `sandboxctl prices DIR`) replaces the table, the monitor recomputes up to 20
stale completed JSON reports per session poll, from the original request records, without a restart.
The text `log/usage.txt` remains the report generated at completion.
The live agent usage endpoint uses current prices on each request. Stats includes a global
`prices.updated` date and `prices.pending` count of completed reports awaiting recomputation; the
admin displays both below the KPIs and links to Prices, where the pending count is polled every three seconds until zero. Codex effort comes from
the rollout's `turn_context` or the configured `model_reasoning_effort`; Claude Code uses an explicit request effort or the configured
`~/.claude/settings.json` effort level, otherwise unknown.

Stats JSON returns the requested `since` period (relative periods such as `7d` and `30d`, an ISO date
in the monitor's time zone, or null for all time), `sessions`, `sessions_without_usage`, `total`,
`models`, `harnesses`, `days` and `session_list`: every session of the period, newest first, with its `key`,
`models`, `harnesses`, `duration_s`, `requests`, `tokens` (input, cache read, cache write, output), `cost_usd`
and `cost_unknown_runs`.
Only completed cached usage reports enter the statistics; deleted sessions and older sessions without
usage are excluded from totals and averages. A model is grouped by harness and model name; sessions
are counted once per group even if several runs used that model. Costs sum the known run prices.
The model rows report unknown price counts and effort frequencies. Average cost per session divides
known cost by the number of distinct sessions in the group. Average duration is the average full session
span overall and the average run duration for each model. Days group by session start in local monitor
time. The Stats page offers a period selector, KPIs, sortable model columns, daily costs and rankings.
The Sessions page supports sorting Started, Duration, Cost and Calls, preserving sort order in the URL.

Replay JSON returns `session`, `videos` (file name, relative path, task ID or null, and segment maps)
and `events` (Unix start time, duration in milliseconds, task, source, operation, agent, text, error,
and bounded journal detail). Segment maps give wall-clock start, elapsed video offset and duration in
seconds; gaps are excluded. Original segments are probed rather than re-encoded. If the segments have
been removed, the map is empty and the admin estimates timing from the first event. The endpoint reads
only the session and its task stores, keeps the latest 5000 program starts, and returns 404 for a missing
session or 400 for an invalid session path.

## Workspace files

The admin Files tab exposes the session's task folders and its own container's `work/` folder, never
the rest of the home containing login files. The header ZIP includes both the recorded session and
workspace folders. Each folder can also be downloaded separately. ZIPs stream directly to the browser with
no temporary archive; nginx disables proxy buffering. Workspace paths reject absolute and parent
components and NUL; listings and archives skip links (including multiply-linked regular files) and
special files such as FIFOs, and direct requests refuse them. ZIP entry names are relative and portable.
Unreadable, vanished or nonportable entries are reported in `MISSING.txt`. Files may change during
the download, so an archive is not a snapshot. Deleted sessions return 404.

## One folder per session

`sessions/<session id>/` on the host, for every MCP session:

| | |
|---|---|
| `session.json` | client, key name, start, end, calls per tool |
| `messages/transcript.md` | the conversation, with pictures |
| `input/`, `output/` | what the client sent; the answers and the files the agents returned, including linked files saved by the gateway |
| `screenshot/` | every picture returned |
| `video/` | the screen during the session and during each turn of its tasks (not the wait for a reply) |
| `terminal/` | each task as a terminal recording (`.cast`, `.txt`, `.html`) |
| `log/` | `transcript.jsonl`, `task-files.json` (when task files were copied), `journal.log`, `exec.log`, `usage.txt`, `usage.json` |

Task answers list each returned file, its byte size and a relative link to its saved copy, whether it was
returned inline or by URL. By default the gateway copies up to 256 MiB per file and 1 GiB of new files
per answer (`PCCTL_TASK_RECORD_FILE_MB` and `PCCTL_TASK_RECORD_ANSWER_MB`, in MiB). Unchanged files
reference earlier copies in the session; omitted files have their original URL and the reason in the answer.
The monitor streams these files to its record store and removes them with the session on authorized deletion.

The monitor completes a folder two minutes after the session goes quiet.

## What it does not guarantee

- An agent that is root can stop being recorded from then on. Not unseen: the recorder restarts, and the
  silence shows in `/monitor/events`. What happened before is already outside.
- Statically linked programs do not announce their own start.
- The request log holds what went through the recorder's proxy. A program that ignores `HTTPS_PROXY`, or that
  an agent starts with the proxy variables removed, connects directly and is not listed; its start is still in
  `/monitor/exec`. A connection that speaks only HTTP/2, or whose program pins its certificate, is listed with
  host and byte counts, not with its requests. Bodies are kept up to `SANDBOX_HTTP_TRACE_BODY_KB`.
- The request log is not a place free of secrets: headers and the usual credential fields are masked, a
  password in a field with another name is written as it was sent. Who can read the record can read it.

Source: [`sandbox-monitor`](../../image/bin/sandbox-monitor), [`sandbox-exectrace`](../../image/bin/sandbox-exectrace),
[`sandbox-httptrace`](../../image/bin/sandbox-httptrace), [`sandbox-recorder`](../../image/bin/sandbox-recorder), [`sandbox-usage`](../../image/bin/sandbox-usage),
[`sessionlog/`](../../../pcctl/sessionlog/README.md).
