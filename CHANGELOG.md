# Changelog

## Unreleased

Added
- Admin: **Rename** gives a session a name, shown as its page's title and in the new Name column of the Sessions table (`PUT /monitor/sessions/<id>/name`, audit action `session.renamed`). An empty name shows the identifier again.
- Admin: **Stop session** on an active session shuts down its container and those of the tasks it started, also while an agent is working, and the launcher does not start them again: the client's next call answers that the session was stopped and that a new one is needed. Records and files remain (`POST /api/admin/sessions/{id}/stop`, the launcher's `POST /sessions/stop`, audit action `session.stopped`). A task started before this version is not linked to its session and is not stopped with it. The Sessions table marks the active sessions.

## 1.15.0

Added
- Admin, session Replay: the list beside the video has a **Network** tab next to Activity. It shows the HTTP requests made from the container of the selected recording in step with the video: the last request started is highlighted, the ones still waiting for their answer at that moment are tinted, a click seeks the video there and a button opens the request's headers and bodies, also in full screen. Follow, a text filter and **Failed only** work as for the activity, and the timeline marks the requests while the tab is open.

## 1.14.0

Added
- `SANDBOX_OPENCODE_SCREENSHOT` in `.env` (default 0): with 1 every desktop action of OpenCode (click, type, key, scroll, drag) returns the screenshot taken after it, as for Claude Code and Codex, instead of one line of text. The session writes it as the pcctl user config key `opencode_feedback_screenshot` (new, default false), which `pcctl ensure` puts in OpenCode's registration as `PCCTL_FEEDBACK_SCREENSHOT`; on a desktop the key is set in `~/.config/pcctl/config.json`. A local model pays for every picture again at each turn, so the default stays off.

## 1.13.0

Added
- Admin, session detail: a **Network** tab with every HTTP request made from the session's container and from those of its tasks, by an agent, a script, `curl` or the browser: time, program, method, host, path, status, duration and size, and for each request its headers and the first part of its bodies. A recorder in every container (`sandbox-httptrace`, a proxy on the loopback that the session points its programs at, with a certificate authority of the container's own) reads HTTP and decrypts HTTPS spoken as HTTP/1.1; a connection it cannot read (HTTP/2 only, a pinned certificate, a host of `SANDBOX_HTTP_TRACE_PASS`) is listed as a tunnel with its byte counts. Secret headers, cookies and credential fields of bodies and addresses are masked before a line is written. `SANDBOX_HTTP_TRACE` (default 1; 0 turns it off), `SANDBOX_HTTP_TRACE_BODY_KB` (32) and `SANDBOX_HTTP_TRACE_PASS` in `.env`; the monitor's `GET /monitor/requests` and `GET /monitor/requests/<id>`, and its new `http` source. Needs the new image: containers of an older image record nothing.

## 1.12.0

Added
- Admin Usage: **Refresh** next to the account limits asks Claude Code and Codex for their subscription limits now, without a model call, instead of waiting for an agent to work. Claude Code answers through its `/usage` command, Codex through its app-server; the toast says which agents answered and why another did not. `sandbox-limits refresh` in the image, the launcher's `POST /accounts/limits`, `POST /api/admin/accounts/limits/refresh`. The monitor keeps a subscription window of any length a reading names.

## 1.11.0

Added
- Admin Settings → Accounts: **Log out** on the login card of Claude Code, Codex and OpenCode when the sandbox reports a login. For Claude Code and Codex the sandbox runs the agent's own logout and removes the login from its home and from the homes of its containers, and the stored token or key is cleared; for OpenCode the endpoint's key is cleared and its base URL and model stay. The login method becomes None. `POST /api/admin/accounts/{agent}/logout`, the launcher's `POST /accounts/logout`, audit action `accounts.logged_out`. Until now a browser login stayed in the sandbox's home also after choosing None.

Changed
- The image ships Claude Code 2.1.346 (was 2.1.337), Codex 0.177.4 (was 0.174.0) and OpenCode 2.5.1 (was 2.4.5).

## 1.10.1

Fixed
- `sandboxctl start` and `upgrade` also give PostgreSQL's volume, `data/pricing`, `data/log`, `data/secrets/gateway`, `data/secrets/control` and `data/nginx/keys` to `SANDBOX_UID` when another user owns them: a deployment made before 1.6.0 by a user other than 10001 no longer stops at the api, the proxy and PostgreSQL after the upgrade.
- `sandboxctl test DIR` runs when `data/accounts` belongs to another host user: it tries Claude Code, or the agent of `--agent`, as with `--url`, and writes the results to `sandbox-test-results/` in the current folder when it cannot write `data/test-results`.

## 1.10.0

Added
- pcctl works with OpenCode 2: `pcctl ensure` registers the MCP server `pc` in `~/.config/opencode/opencode.json`, writes a plugin that reports prompts, tool calls, permission requests and the end of each turn to the journal, and the note in its `AGENTS.md`; `pcctl uninstall` removes them. OpenCode is the agent kind `opencode` in `pcctl agents`, `pcctl log --agent opencode` and the panel, with a green band (`pcctl overlay show opencode`).
- The sandbox image ships OpenCode 2.4.5 as a third agent, for a model served at an OpenAI-compatible endpoint: Settings → Accounts takes the base URL, the model, its context window, the effort and an optional key (`opencode` in `data/accounts/settings.json`, the secret `opencode_endpoint_key`), and `sandbox-accounts` writes the provider in OpenCode's configuration, where it is the only provider allowed (OpenCode's own hosted models are denied, also when no endpoint is set). `task` accepts `agent: "opencode"`, `sandboxctl test --agent opencode` runs the ten jobs with it, and its tokens are counted in Usage and Stats (harness `opencode`). `manifest.json` has its version (`opencode`). `manage accounts set --agent opencode` takes `--base-url` and `--context`, and Settings → Updates compares the image's OpenCode with the releases of its major version.
- `scripts/setup-env.template`: the host's own settings for `setup.sh` (`SSH_KEY_PUB`, `ADMIN_PASS`, `DOCKERHUB_USER`, `DOCKERHUB_PASS`), read from `setup-env` beside it or `--setup-env FILE`, copied to the VPS and deleted there when done. With a password the user joins the sudo group. `setup.sh` also installs rsync and sudo.
- `scripts/docker_volume_move.sh` (a volume to another disk behind a symlink, and back), `scripts/docker_cleanup.sh` (every container, image and build cache; volumes kept) and `scripts/swap.sh` (a swap file until the next reboot), each a release file.

## 1.9.0

Added
- Stats: input, output, cache read and cache write tokens in the cards and the model table, and a table of every session of the period (filter by text, model and harness, sort by any column) in place of the ten most expensive and longest; the Usage table can be filtered and sorted too, its totals following the filters. `/monitor/stats` returns `session_list` instead of `top_sessions`.
- Admin tables (Sessions, Stats sessions, Usage): every column has a filter listing its values with their row counts, searchable, as in spreadsheets; durations, counts, tokens, costs and start times are filtered by ranges (< 30 s, < 1k, Last hour...). A filter lists every value of the table, so a value left out stays there; its count is of the rows the other filters leave.
- Admin Settings → Updates: what the sandbox runs (image, Claude Code, Codex) against what is published (Docker Hub tags, Claude Code's release channel, Codex's GitHub releases), each newer one suggested with the command that takes it, and the models an agent's account offers above the one it uses, to use or dismiss; the sidebar counts the suggestions. `GET /api/admin/updates`, `POST /api/admin/updates/dismiss`.
- Admin Settings → Accounts: the model is chosen from a list (the models the agent's account offers, then the ones this release knows) instead of typed.
- Admin Settings → Accounts shows each agent's login as a card: logged in or not, how (browser subscription login, token, API key), the account, plan, login expiry, last refresh, version and model. `sandbox-accounts status --json` and the launcher's `/accounts/status` (`report`, `deployment`) carry it.
- `scripts/db_utility.sh`: `--dump` and `--restore FILE` of the PostgreSQL database; with `--data`, the same for `data/` and the volumes (homes, tasks, workers, certificates).
- Admin Docs: how to connect a client (Claude Code, Codex, Claude Desktop, claude.ai, the Anthropic and OpenAI APIs), with this sandbox's address and a key filled into the commands.
- Session replay: full screen keeps the timeline and the event list next to the video (button, `f`, double click).
- Admin Settings → Accounts: choose how Claude Code and Codex log in (subscription, API key or none), their model and effort and the unattended mode, and log in to a subscription from the browser; `manage accounts show|set` does the same from a terminal.
- `sandbox/compose.dev.yaml`: the checkout's pcctl, sandboxd and admin bundle mounted read-only in the services and, through the launcher's `SANDBOX_DEV_SOURCE`, in the containers of tasks and sessions.
- `manage` is on the api image's `PATH`: `docker compose ... exec api manage key add laptop --type mcp`.
- A one-shot `init` service (`bootstrap`, in the api image) creates what `data/` lacks before the other services start, and never overwrites; `sandboxctl init` runs the same code.

Changed
- The image ships Claude Code 2.1.337 (was 2.1.332) and Codex 0.174.0 (was 0.172.0).
- The admin sidebar no longer has the Journal, Commands and Recordings pages: the same records are tabs of each session.
- The sandbox runs from the repository with docker compose: `cd sandbox && docker compose -f compose.yaml -f compose.local.yaml up -d --build`, with no `.env` on your own computer (`compose.prod.yaml` on a public host). The compose files, `env.example` and the build contexts (`sandbox/docker/`) left `sandboxctl`'s templates; the runtime state moved to `data/`.
- `.env` holds eight settings (`SANDBOX_USER`, `SANDBOX_GROUP`, `SANDBOX_UID`, `SANDBOX_GID`, `SERVER_NAME`, `CERTBOT_EMAIL`, `NGINX_STAGING`, `NGINX_USE_LOCAL_CA`); the others have their defaults in the compose files, listed commented in `env.example`. No `COMPOSE_FILE`: `sandboxctl` keeps the `-f` files in `data/compose-files`.
- Breaking: `deploy.sh` clones the latest release into `~/pcctl` and runs `docker compose` in `~/pcctl/sandbox` (`--gpu`, `--ref TAG`); `--dir` names the clone. `setup.sh` also installs git.
- `sandboxctl start` and `upgrade` move an older deployment to this layout once: its folders under `data/`, the compose files of the release (the former ones saved as `*.before-layout`, others kept and listed), `.env` reduced; nothing is deleted. They replace the former proxy, api, prices and accounts compose migrations.
- The agents' accounts moved from `secrets/accounts.env` and the `CLAUDE_LOGIN`/`CODEX_LOGIN` lines of `.env` to the folder `accounts/`, read whenever a container is created (no restart); `start` and `upgrade` move them once and update `compose.yaml` (backup `compose.yaml.before-accounts`).
- `sandboxctl login DIR` without an agent shows how each account logs in and asks which to set up again (Claude Code, Codex or both), instead of asking for both in turn.

Fixed
- A task's screen video no longer ends with minutes of an idle desktop: it shows each turn and 25 s after it, not the five minutes its container waits for a reply.
- Admin Usage no longer shows 100% left for a window that reset after the last reading: it says Unknown, since the account may be used outside the sandbox.
- Session records keep the files a task returned also when they travel as links (Output tab in the admin), up to 256 MiB per file and 1 GiB per answer; unchanged files are not copied twice.
- Sessions whose worker container vanished without the launcher removing it no longer stay active (and undeletable) forever: the launcher records those workers as removed.
- A call left counted by a gateway stopped mid-call no longer keeps its session active after three hours, in the session list, deletion and replay alike.

## 1.8.0

Added
- Sessions filters: All, 1 day, 1 week, 1 month and the API key, kept in the address.
- Admin Usage shows what is left of each subscription window now, with its reset time and the reading's age; Copy all buttons on conversations, journals and command logs.
- The admin Prices page and `sandboxctl prices` refresh deployment-owned API price estimates from LiteLLM; the monitor reprices completed session reports in batches and the admin shows progress.
- FastAPI and PostgreSQL administration services with Argon2 users, revocable sessions, program keys typed `mcp` or `api`, IP restrictions and administrative audit; users and keys are managed in the admin's Settings and by `manage` commands.
- Stats filters: date presets, a custom From–To range and the API key; `/monitor/stats` accepts `until` and `key` and lists the keys of the period.
- Deployment owner password recovery and versioned API session listing; init, start and upgrade install the service contexts and secrets.
- Admin Stats page with completed-session cost, model and duration statistics, daily costs and rankings; URL-persisted session sorting by start, duration, cost and calls.
- Session workspace browsing and streamed file, folder and whole-session ZIP downloads in the admin; deletion also removes exclusive task folders.
- Authorized deletion of inactive sessions individually or in bulk from the admin, with persistent deletion records and audit events.
- Synchronized session replay in the admin, with a screen video timeline, seekable filtered audit events and a read-only replay endpoint.
- Browser admin at `/admin/` using username and password, with session records, journal,
  commands, files, media and usage. The monitor adds session usage JSON, cached duration, cost and run
  identities to the session listing, and optional reasoning effort in token records.
- `benchmark/`: the ten jobs of `sandboxctl test` done by the default models (Claude Code with Opus 5.5,
  Codex with GPT-6.2 Sol): time, cost at API prices, a blind quality review, each job as a sped-up GIF, and the
  ten task texts. The README has an architecture map of the sandbox.

Changed
- The host and proxy account now comes from the deployment’s `.env`: `SANDBOX_USER`, `SANDBOX_GROUP`,
  `SANDBOX_UID`, and `SANDBOX_GID` (default agent:agent, 10001:10001); start and upgrade refresh the proxy
  build context and Compose build block with backups, and migrate only mismatched owners.
- The repository is now `TomP321/pcctl` (GitHub redirects the old address).

Fixed
- `pcctl perf --watch` ends quietly on Ctrl+C instead of printing a traceback, and prints each reading at once
  when its output is a pipe.

## 1.7.0

A deployment's settings live in its `.env`; its reverse proxy is an nginx image built in the deployment.

Changed
- Breaking: `deploy.sh` takes no settings any more (`deploy.sh [riskapp@VPS] [--dir DIR] [--no-test]`). Its
  first run writes `DIR/.env` from a commented template and stops; fill it (`SERVER_NAME`, `CERTBOT_EMAIL`, or
  `NGINX_USE_LOCAL_CA=1` with an IP) and run it again. `sandboxctl init DIR` does the same, and reads an
  existing `.env`, keeping its comments; command-line options still override it.
- Breaking: `.env` keys `SANDBOX_DOMAIN`, `STAGING`, `USE_LOCAL_CA` are now `SERVER_NAME`, `NGINX_STAGING`,
  `NGINX_USE_LOCAL_CA`. Changing `SERVER_NAME` and running `sandboxctl start DIR` moves the sandbox to the new
  name with a new certificate.
- Breaking: the proxy is built from `DIR/docker/nginx/` on the pinned `jonasal/nginx-certbot` image: user
  `riskapp` (10001), `nginx.conf` with the API-key maps, `nginx.conf.template` expanded with `SERVER_NAME` at
  start, `routes/*.conf`, `crond` and `logrotate` for the logs in `DIR/log/nginx` and `DIR/log/letsencrypt`.
  The HTTPS server is the default one, so a client that comes by IP address without SNI is served.
  `nginx/user_conf.d/` is gone; the certificate folder is named after `SERVER_NAME`.
- `deploy.sh` also checks `https://SERVER_NAME` (a warning while DNS does not point there yet).
- `sandboxctl start` and `upgrade` move an older deployment to this layout once: the `.env` keys renamed, the
  proxy service of `compose.yaml` replaced (the old file kept as `compose.yaml.before-proxy`), the certificate
  and local-CA volumes given to 10001, so clients keep trusting the same CA.
- `sandboxctl remove` also deletes the proxy image built for the deployment.
- Fixed: the ownership check no longer creates the `workers` volume outside Compose (Compose warned about it
  on every start).

## 1.6.0

One user id on the host and in the containers, and two scripts with one job each. Upgrade an existing
deployment with `sandboxctl upgrade DIR`: it gives its files to the new user id before starting.

Changed
- Breaking: the image's agent user and group now use UID/GID 10001 instead of 1000.
- Breaking: `setup.sh` prepares the VPS as root once (including remote `root@VPS`); `deploy.sh` deploys
  separately as `riskapp`. Neither script starts the other.
- Breaking: the VPS host account and group are named `riskapp` and use UID/GID 10001, matching the
  containers so the host user owns their output files.
- `sandboxctl start` and `upgrade` migrate mismatched persistent volumes and output directories to the
  selected image's UID/GID and update old runtime tmpfs entries before starting; existing worker homes
  retain their contents. `remove` uses the deployment image as root to delete files the caller cannot.

## 1.5.0

The whole repository is rewritten to typed, modular Python that follows [`CLAUDE.md`](CLAUDE.md), with every
interface unchanged: the activity journal, the daemon's socket protocol, the MCP tools, the task and session
folders, the hooks, the HTTP endpoints, the files `sandboxctl init` writes, and every command's output. Golden
files captured from the old code hold them.

Code
- `sandboxctl` is a package of typed modules (`sandbox/src/sandboxctl`), still shipped as one file that runs on
  Python 3.9.
- The eight Python programs in the sandbox image share the typed `sandboxd` package.
- `pcctl` is split into packages (journal, agents, MCP server, HTTP gateway, tasks, desktop, daemon, recorder,
  perf, panel, ensure, cli); `pcctl/config.py` is now `pcctl/configuration.py`.
- A README per package; one formatter and rule set (`pyproject.toml`), `mypy --strict`, and
  `tests/test_rules.py` for the naming and comment rules. `CLAUDE.md` and `AGENTS.md` hold the rules.

Scripts
- `scripts/`: `install.sh` moves here; new `setup.sh` prepares a Debian or Ubuntu VPS as root (Docker, a user
  `sandbox`, the firewall); `deploy.sh` runs it when started as root, deploys as that user, checks the sandbox
  and ends with a summary (exit 1 when a check failed). `bash deploy.sh root@VPS ...` stays one command.

Sandbox
- `sandboxctl start` remakes the proxy's local-CA certificate when an abrupt shutdown left it unusable.
- `task.json` gains `pid_start`, the start time of the agent's process (a `task.json` without it is read as
  before).

Fixed
- The launcher could remove a task or session container between its creation and its start.
- `sandboxctl test` gave up on a proxy still making its first certificate (it now waits up to 300 s), and could
  report the screen recording as stopped before the monitor had seen its first file.
- `sandboxctl init --no-start` works on a machine without Docker again.
- Disabling an agent login clears its stored credentials.
- `sandboxctl key sync` rejects malformed key records and names before writing.
- `sandboxctl audit --platform` selects the requested platform for every inspection.
- The cubic-equation test checks the signs of all three roots.
- The monitor resumes from the last complete journal line.
- A vital service's exit status is propagated by the session.
- Malformed numeric sandbox settings log a warning and use their defaults.
- Recorder pruning tolerates segments disappearing during size checks.
- Usage sampling tolerates missing or malformed memory counters.
- A failed daemon connection closes its socket.
- Malformed HTTP MCP parameters return a JSON-RPC error.
- `pcctl log -f` loses no line when the journal rotates.
- Local task liveness checks the process start time as well as the PID.
- Task terminal casts restore the previous terminal dimensions.
- `pcctl ensure --check` writes nothing.
- `pcctl hook --help` prints the hook usage.
- A failing performance sensor no longer stops the other readings.
- The recorder's bus and the daemon's final overlay update log unexpected errors and go on.

## 1.4.0

Sandbox

- Images for Apple Silicon: `cpu` and `cpu-headless` are built for x86_64 and ARM64.
- Headless images (`cpu-headless`, `cuda-headless`): no desktop; tasks are recorded as terminal sessions.
- Every release has its own image tags that never change (`1.4.0-cpu`, ...); `sandboxctl init` uses them.
- `sandboxctl start`, `stop`, `status`, `logs`, `upgrade`, `remove`.
- `sandboxctl test`: checks a sandbox from outside, then gives ten jobs to the agent inside.
- `sandboxctl init --cuda` and `--headless` choose the image; `--gpu` works with CDI devices.
- `deploy.sh`: one command for a VPS.
- At the limit, the container idle the longest makes room for a new task or session.
- `SANDBOX_WORKER_RUNTIME`: a sandboxed container runtime (gVisor) for tasks and sessions.
- `sandboxctl connect` prints the configuration for Claude Desktop.

pcctl

- `install.sh`: install or update on a GNOME/Wayland desktop with one command.
- `pcctl uninstall`: the reverse of `ensure`; other people's hooks, permissions and notes are left alone.
- `pcctl task-run` keeps its own start-up errors next to the turn.
- The daemon no longer aborts where a GSettings schema is missing.

Repository

- Apache-2.0 license, security policy, CI on both architectures, releases built by GitHub Actions with build
  attestations.

## 1.3.1

- Every MCP session and every task of the sandbox in a container of its own.
