# sandboxd launcher

Receive gateway requests and manage task and session worker lifecycles through the container engine.
The launcher's HTTP API returns worker and turn state; persistent state and worker homes live in mounted volumes.

`sandbox-launcher` constructs one `Launcher` state from configuration and serves the HTTP handler and reaper.
Functions call the injected Docker client and the persistent record helpers.

## Modules

- `__init__`: exports the entry point, state and configuration.
- `configuration`: frozen environment settings and forwarded worker settings.
- `context`: launcher state, lock, live table, worker phases, token reading and logging.
- `docker`: Docker HTTP transport and request protocol, and the attached exec stream (hijack).
- `models`: typed container listing.
- `containers`: container, exec and network operations.
- `project`: the Compose project's main container, and the read-only mounts of `SANDBOX_DEV_SOURCE`.
- `logins`: prepare homes, synchronize renewed credentials and remove an agent's login from every home.
- `account_logins`: subscription logins run in the sandbox container for the backend.
- `account_logout`: the logout route: the agent's own logout in the sandbox container, then `logins.forget_login`.
- `account_limits`: the limits route: `sandbox-limits refresh` in the sandbox container.
- `sandbox_exec`: run a command as the agent user in the sandbox container and wait for its end.
- `account_status`: the account status route: `sandbox-accounts status --json` in the sandbox container, and the
  image and Compose files that started it (the labels `com.docker.compose.project.config_files` and `working_dir`).
- `login_output`: plain text, link and device code from a login's terminal output.
- `workers`: persistent task state and worker lifecycle.
- `session_stop`: the admin's stop of a session: its container and those of its tasks, for good.
- `service`: startup and periodic reaper.
- `http`: request routing, authentication and response formatting.

## Settings

Let `project` be the configured project name.

| Environment | Default | Meaning |
| --- | --- | --- |
| `SANDBOX_PROJECT` | `sandbox` | Project and worker name prefix. |
| `SANDBOX_IMAGE` | empty | Worker image; required to serve. |
| `SANDBOX_UID`, `SANDBOX_GID` | `10001`, `10001` | The image agent IDs, used for worker ownership and runtime tmpfs. |
| `DOCKER_SOCKET` | `/var/run/docker.sock` | Engine socket. |
| `SANDBOX_LAUNCHER_LISTEN` | `0.0.0.0:8767` | HTTP listen address. |
| `SANDBOX_LAUNCHER_TOKEN_FILE` | `/etc/sandbox/launcher/token` | Gateway authorization token. |
| `SANDBOX_LAUNCHER_CONTROL_TOKEN_FILE` | `/etc/sandbox/control/token` | The backend's token for the account routes and `/sessions/stop`. |
| `SANDBOX_ACCOUNTS_DIR` | `/etc/sandbox/accounts` | The accounts folder set in the admin, read at each container creation. |
| `SANDBOX_TASKS_VOLUME` | `<project>_tasks` | Task folder volume. |
| `SANDBOX_WORKERS_VOLUME` | `<project>_workers` | Worker home volume. |
| `SANDBOX_WORKERS_NETWORK` | `<project>_workers` | Task network. |
| `SANDBOX_LAUNCHER_TASKS` | `/tasks` | Task mount. |
| `SANDBOX_LAUNCHER_WORKERS` | `/workers` | Worker home mount, including .launcher state. |
| `SANDBOX_LAUNCHER_HOME` | `/sandbox-home` | Main workstation home. |
| `SANDBOX_MAX_WORKERS`, `SANDBOX_MAX_SESSIONS` | `6`, `6` | Separate task/session container caps. |
| `SANDBOX_WORKER_IDLE_S`, `SANDBOX_SESSION_IDLE_S` | `300`, `1800` | Idle removal thresholds. |
| `SANDBOX_WORKER_CPUS` | `0` | CPU quota (0 means all). |
| `SANDBOX_WORKER_MEMORY`, `SANDBOX_WORKER_SHM` | `8g`, `2g` | Worker memory/shared memory. |
| `SANDBOX_WORKER_RUNTIME`, `SANDBOX_WORKER_GPU` | empty | Optional runtime and GPU request. |
| `SANDBOX_WORKER_START_S` | `180` | Readiness deadline. |
| `SANDBOX_MAIN_SERVICE` | `sandbox` | Main Compose service. |
| `SANDBOX_DEV_SOURCE` | empty | A checkout whose `pcctl` and `sandbox/image/lib/sandboxd` are mounted read-only over the image's in every new container; a relative path is taken from the Compose project's folder (the main container's `com.docker.compose.project.working_dir`). Set by `compose.dev.yaml`. |

The worker environment forwards only configured entries from `PASS_ENV` in `configuration.py`:
account credentials, unattended mode, agent model/effort, OpenCode's endpoint and watch settings (see [image settings](../README.md#settings)),
resolution, task window, `SANDBOX_OPENCODE_SCREENSHOT` and the request recorder's `SANDBOX_HTTP_TRACE`, `_BODY_KB` and `_PASS` (see [session settings](../session/README.md#settings)), and TZ (inherited time zone).
External paths retain their original spelling for logs, environment and literal checks. The CLI validates
the deployment IDs; invalid numeric launcher ID settings are reported and fall back to the published IDs.

## Formats and invariants

- Docker API v1.45; command output may be a multiplexed binary stream rather than JSON.
  The HTTP API serves `/healthz`, `/workers`, `/task/<id>`, `/turn`, `/session` and `/session/end`.
  Authorization uses the token file, reread per request; startup requires at least 16 characters.
- Account settings come from `SANDBOX_ACCOUNTS_DIR`, read by `account_store` each time a container is created:
  its secrets (only those set), `SANDBOX_AUTONOMOUS`, the models and efforts and OpenCode's endpoint replace the same variables of
  `PASS_ENV`, so an admin change reaches the next task or session without a restart. Containers already running
  keep the environment they were created with. When the folder is missing (a deployment not yet migrated) the
  launcher's own environment is forwarded as before.
- `/accounts/status` (GET → `{"lines", "report", "deployment"}`; `report` is null for an image older than the
  report, `deployment` is `{"image", "compose_files", "folder"}`), `/accounts/login` (POST `{"agent"}` → `{"id"}`), `/accounts/login/<id>` (GET, DELETE)
  `/accounts/login/<id>/input` (POST `{"text"}`), `/accounts/logout` (POST `{"agent"}` → `{"ok": true}`) and
  `/accounts/limits` (POST → `{"agents": {name: {"windows", "error"}}}`) serve the backend only: they accept the control token and
  nothing else, and the task routes refuse the control token, so the gateway's token cannot start logins and the
  backend's cannot run tasks. Errors: 400 for a bad request, 404 for an unknown login, 409 when a login of that
  agent is already running or the sandbox container is not running.
- `POST /sessions/stop` (`{"session"}` → `{"session", "stopping": [ids]}`), control token only, removes the
  session's container and those of the tasks whose last turn it asked for, and answers without waiting: each
  container gets the usual 40 seconds to close its recording before it is killed. 409 when none is running.
  `POST /turn` takes an optional `session`, kept in the task's record: a task started through a gateway that does
  not send it belongs to no session and is not stopped. The stop is written as `refused` in the session's record
  under the launcher's lock, the one held to create a container, and from then on `/session` and `/turn` of that
  session answer 409: the gateway brings a vanished container back at the next call, which would undo the stop.
  Another session may still reply to the task.
- A login is `docker exec` with a TTY in the main container (`claude auth login --claudeai` with `BROWSER=false`,
  `codex login --device-auth`), as the agent user through `sandbox-run`. `POST /exec/<id>/start` with
  `Connection: Upgrade` takes over the socket after `101`; a reader thread keeps the last 64 KiB of output with
  escapes removed (OSC 8 link targets kept) and extracts the first `https://` link and Codex's code. Typed text is
  sent with a carriage return, the Enter of a terminal. One login per agent at a time; the reaper cancels a
  login after 15 minutes and forgets a finished one 10 minutes later. The login's first process writes its id to
  `/tmp/sandbox-login-<id>.pid` in the main container and becomes the login (`exec`), so it leads its own process
  group: cancelling closes the stream and runs `pkill -TERM -g` on that group, then `-KILL` two seconds later
  (the programs do not end on a closed terminal, and the main container's `sh` is dash, whose `kill` takes no
  group). `codex login` deletes the stored login as it starts, so Codex logs in to a fresh `CODEX_HOME` and its
  `auth.json` replaces `~/.codex/auth.json` only on success: a cancelled or failed login keeps the old one.
  A successful login is stored in the sandbox home and reaches new workers through the existing login copies.
- `/accounts/limits` runs `sandbox-run sandbox-limits refresh` in the main container, 90 seconds at most, and
  answers the report it prints; the readings reach the monitor through `limits.jsonl` like any other. 409 when
  the container is not running or prints no report.
- A logout (`claude` or `codex`; 400 for another agent, 409 while a login of that agent runs) runs the agent's
  own logout in the main container (`claude auth logout`, `codex logout`, through `sandbox-run`, 30 seconds at
  most), which also clears the account the agent remembers, then removes the login file
  (`.claude/.credentials.json`, `.codex/auth.json`) from the sandbox home and from every worker home. The files
  are removed also when the command did not run (the main container stopped) or failed: that is logged in one
  sentence. A file that cannot be removed answers 409 with the homes that keep it. `sync_logins`, `prepare_home`
  and `sync_logins_from` read and copy a login under the launcher's lock, and `forget_login` removes under it,
  so a copy read before a logout is never written after it. No home takes a login back afterwards: copies go
  only to homes that hold one, and the sandbox home takes a renewal only while it holds a login. A container
  running at the logout keeps what its agent holds in memory, and may write it again in its own home only.
- `<workers>/.launcher/<id>.json` records starts, turns, current container and removal; task IDs and session
  UUIDs select the existing naming scheme. The task prompt must exist before starting a turn.
- The lock serializes slot checks/creation and phase transitions. `make_room` runs before the locked
  creation section because removal also takes the lock. Set STARTING before container creation, not after:
  a reaper scanning Docker during creation must not remove a newly created container. The caller marks RUNNING
  after recording the turn or session; stop uses STOPPING while removal is in progress.
- An idle worker may give up its slot under the cap; tasks must have finished, sessions must be idle at least
  120 seconds. The reaper checks every 10 seconds and periodically removes orphan session networks.
- Every five minutes the reaper also records as removed the workers whose container is gone without the
  launcher removing it (Docker restarted, deployment rebuilt), so the monitor stops counting their sessions as
  active; a worker started in the last two minutes is left alone.
- Worker homes persist across replies; the first start prepares the task mount and account files. Login copies
  are synchronized using the newest renewable login, including before removal or a later reply. New volumes
  are assigned to the configured agent IDs, matching the VPS host user so the host can manage
  the files. The deployment defaults are `SANDBOX_USER=agent`, `SANDBOX_GROUP=agent`,
  `SANDBOX_UID=10001`, `SANDBOX_GID=10001`. Custom IDs must match the image’s `AGENT_UID` and
  `AGENT_GID`. Run `bash setup.sh root@VPS` (optionally `--env .env`), then `bash deploy.sh agent@VPS`
  by default. Worker tmpfs and
  readiness checks use the configured identity. On start, an existing worker home with a mismatched owner
  is recursively reassigned without following symlinks, retaining its contents.
- Tasks use their shared worker network; sessions use a separate network and their own gateway connection.
  Worker resources and container requests retain the existing format, including CDI or NVIDIA GPU requests.
