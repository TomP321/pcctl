# sandboxctl

The standard-library CLI for building, auditing, deploying and testing a sandbox (Python 3.9+).
It reads command-line arguments, the build manifest and deployment files; it writes images, deployment files and reports.

The checkout [launcher](../../sandboxctl) and the zipapp call `__main__.entrypoint`, which calls
`cli.main`. Commands call the container engine, the bundle (the files of `sandbox/` a deployment runs with), the
backend's `sandboxapi.bootstrap` and `agent_accounts`, and the [test client](testing/README.md).

## Modules

- `__init__`: release version, shared with the image tags.
- `__main__`: exit status and broken pipe handling.
- `cli`: parser, command help and command dispatch.
- `configuration`: immutable snapshot of the invoking environment and validated deployment account settings.
- `options`: typed argparse namespaces for each command.
- `common`: output, command execution, prompts and file editing.
- `manifest`: default and checkout build manifest.
- `snapshot`: installed versions, identities and Blender release metadata.
- `images`: image variants and release tags.
- `build`: build matrix and publishing after audit.
- `audit`: image contents, environment and history checks.
- `engine`: engine discovery, invocation, Compose and resource defaults.
- `deployment`: `.env` editing, the `data/` folder, API key records and file operations.
- `bundle`: the compose files, `env.example`, `docker/` and `api/` a deployment runs with, from the checkout or the zipapp.
- `compose_files`: the `-f` list in `data/compose-files`, the compose files' defaults and the effective settings.
- `layout_migration`: move a deployment of an older init under `data/` and to the bundle's compose files, once.
- `init`: port selection and initial deployment.
- `init_report`: what `init` prints at the end.
- `init_settings`: merge deployment environment settings and explicit init options.
- `accounts`: the `login` command: login method selection and interactive subscription logins.
- `account_folder`: write the accounts folder through the backend's `sandboxapi.agent_accounts` and give it to the host user.
- `account_migration`: move `secrets/accounts.env` and the `.env` logins to `data/accounts/`.
- `keys`: API key commands through the running backend, legacy file operations otherwise.
- `admin`: deployment owner password recovery.
- `connect`: client instructions and local certificate retrieval.
- `prices`: forward price updates to manage in the running API service.
- `lifecycle`: start, stop, status, logs, upgrade and removal.
- `ownership`: check and migrate persistent owners (the volumes and the folders of `data/` the services use as
  `SANDBOX_UID`: records, sessions, test results, accounts, prices, logs, key files), and remove inaccessible files.
- `testing`: [remote checks and fixture jobs](testing/README.md).

## Settings

| Environment | Default | Meaning |
| --- | --- | --- |
| `SANDBOX_DOCKER` | first of `docker`, `podman` on PATH | Shell-split engine command prefix. |
| `SANDBOX_API_KEY` | unset | Initial/synced API key, or remote test key. |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | unset | Account API keys offered during login selection. |

The build subprocess receives `DOCKER_BUILDKIT=1`. The environment is captured in `main`;
engine availability and remote resources are checked only when the chosen command needs them.
Deployment settings come from `.env`, then the defaults of the deployment's compose files; explicit init options
override them. `init` writes the eight own settings and only the values that differ from those defaults.
`SANDBOX_ADMIN_KEYS` defaults to `admin,admin-ui` and passes authorized deletion key names to the monitor; an empty value disables deletion.

| Deployment setting | Default | Meaning |
| --- | --- | --- |
| `SANDBOX_USER` | agent | Host and proxy user |
| `SANDBOX_GROUP` | agent | Host and proxy group |
| `SANDBOX_UID` | 10001 | Numeric image and host user ID |
| `SANDBOX_GID` | 10001 | Numeric image and host group ID |

Names match `^[a-z_][a-z0-9_-]{0,31}$`; IDs are integers from 1000 to 65533 and must match the image's
agent IDs (custom images can set `AGENT_UID` and `AGENT_GID`).
When no settings file and no hostname/local option exist, init writes only the commented `.env` template and exits 1; see the [deploy guide](../../docs/deploy/README.md).

## Formats and invariants

- `data/pricing/prices.json` is the deployment-owned estimated USD-per-million-token table. The bootstrap
  installs the image default (also embedded in the zipapp) when it is missing. The directory is mounted read-only
  in the monitor and read-write in the API, because an atomic replacement of a single-file bind mount would not be
  visible to a running container. `sandboxctl prices DIR [--dry-run]` refreshes the first-party
  Claude and GPT prices from LiteLLM through the running API (also available in Settings → Prices),
  retains models absent from the source, reports differences
  and replaces the file only when changed. `make prices SOURCE=...` refreshes the image default.
- The bundle: `sandbox/compose*.yaml`, `env.example`, `docker/**`, the sources of `sandbox/api` and
  `image/share/prices.json`. From a checkout they are read in place; the zipapp carries them under `bundle/`,
  `api-source/` and `prices.json` (`make sandboxctl`). `init`, `start` and `upgrade` write the files that differ
  into the deployment and remove stale files of `docker/` and `api/` (`*.before-*` backups stay); the
  repository's own `sandbox/` is the bundle, so nothing is written there.
- `data/compose-files` lists the `-f` files, one per line, that every `docker compose` call of `sandboxctl` passes
  (`compose.yaml`, then `compose.local.yaml` for a loopback bind or `compose.prod.yaml`, then `compose.gpu.yaml`
  or `compose.gpu-cdi.yaml`, then a migrated deployment's own files). Without it: a former `COMPOSE_FILE`, else
  `compose.yaml` and `compose.local.yaml`, the same as a bare checkout.
- A folder is a deployment when it has `.env` or `compose.yaml`; `.env` may be missing (the checkout). Its
  state is under `data/`, except for a folder that still has `secrets/` at the top and no `data/` (an older
  layout, until `start` moves it).
- `manifest.json`: pinned software versions, build switches and audit deny-list. CUDA packages must match
  the selected toolkit; try the image Ubuntu release first, then earlier releases. Hosts must support that
  toolkit version. The CUDA build shares base layers with the plain image. Multi-platform builds use one tag.
- Image tags identify the release and kind; the default build tag is `agent-sandbox`; default deployment
  uses that release's published CPU tag. An unchanged pinned release does not need pulling.
- The deployment contains `.env`, the compose files, the build contexts and `data/`. Key-value
  edits preserve comments and order, append new keys, and leave unrelated values in place.
- Before API bootstrap, clear API keys are kept in `data/secrets/api_keys` (mode 0644 inside the 0700 `secrets/`); afterwards the database is authoritative and nginx receives the enabled MCP authorization map; its bind-mounted directory and file have modes 0755 and 0644,
  but the host parent `data/nginx/` is private (0700), allowing the configured proxy UID to read the mount
  even with a different host UID. The gateway
  receives digests. `write_keys` sets 0755 only on a key folder it creates, so the 0777 the bootstrap gives one
  for another account than its creator's stays. `key sync` uses the environment key
  and rejects malformed names or values in the source key list before changing any of the files.
- The deployment name is the Compose project name: duplicate names would share containers and volumes.
  Local deployments use loopback and a local CA; preferred ports are 443/80, falling back from 8443/8080.
  Port probes tolerate unavailable IPv6 and unprivileged low ports. Monitor and service log directories are writable by the configured UID.
  On a VPS, run `bash setup.sh root@VPS` (optionally `--env .env`), then `bash deploy.sh agent@VPS` by default, so the host user
  owns the files written by the image user.
- Before Compose starts, a root one-off container of the selected image checks the top-level UID/GID of
  home, tasks, workers, PostgreSQL's volume and existing `data/` records, sessions, test-results, accounts, pricing, log,
  secrets/gateway, secrets/control and nginx/keys directories. A second
  one-off container recursively changes only mismatched trees to the configured image IDs, without following
  symlinks. When the runtime identity changes, stop the old services and worker containers first, so they
  cannot write more files with the previous UID. The proxy is stopped before a mismatched certificate or local
  CA volume is recursively transferred to the configured IDs. The service builds its image from `docker/nginx`;
  the server template expands `SERVER_NAME` on every container start, keeping nginx variables literal.
  The `letsencrypt` and `local_ca` volumes retain their names. Nginx and certificate logs are host mounts,
  with weekly nginx log rotation and a state file in the proxy user's home.
  Removal attempts normal deletion after Compose down; on a permission error the same image deletes the
  remaining files as root. Of the repository's `sandbox/`, removal deletes only `data/`.
- The layout migration (`start`, `upgrade`, `login`, `init`) runs when a moved folder is still at the top,
  `data/compose-files` is missing or `.env` names `COMPOSE_FILE`; never on the checkout. It checks every move
  before the first (a folder already under `data/`, a folder it cannot write), only renames, writes
  `*.before-layout` copies of the compose files it replaces once, and keeps the deployment's other compose files
  (renamed `compose.custom-<name>.yaml` on a clash, `./<folder>` paths rewritten to `./data/<folder>`). The
  steps are in the [deploy guide](../../docs/deploy/README.md#an-older-deployment).
- Worker memory on engines below 24 GiB is half available memory, clamped to 2–8 GiB; the count is the number
  that fits plus one, clamped to 1–6 for tasks and sessions. Above that threshold (or with no available engine),
  omit overrides. Removing or upgrading workers preserves their home volumes unless removing the deployment.
- `data/accounts/` holds `settings.json` (autonomous mode, and per agent the login method, model and effort) and one
  file per secret (`claude_code_oauth_token`, `anthropic_api_key`, `openai_api_key`, `codex_auth_json`,
  `opencode_endpoint_key`); the folder
  is 0700, the files 0600, given to the host user when run as root and by the ownership check of `start`.
  `init`, `login` and the migration write it through `sandboxapi.agent_accounts`, imported from the checkout's
  `sandbox/api` or the zipapp's `api-source`, so the CLI and the admin apply the same rules: a login method
  clears the secrets of the others, `none` clears both, without deleting the agent's home volume. The launcher
  reads the folder whenever it makes a container, so `login` restarts nothing; it only starts a stopped
  deployment before a subscription login, which runs in the sandbox container.
- `init` and the `init` service share `sandboxapi.bootstrap` (standard library, Python 3.9): it creates the
  secrets, tokens, the first API key, the key files, `restrictions.conf`, the price table and the default
  accounts when missing, and never overwrites. `secrets/control/token` is 0600 when made as root or as the
  services' account, otherwise 0644 inside the 0700 `secrets/`, so the API can read it through its file mount.
- When `secrets/accounts.env` exists and `accounts/settings.json` does not, its values and the
  `CLAUDE_LOGIN`/`CODEX_LOGIN` lines of `.env` go to the folder once, the file becomes
  `secrets/accounts.env.migrated` (0600) and the lines are dropped.
- Private-host Claude Desktop connections use the stdio/HTTP bridge because cloud connectors cannot reach them.
  For a local CA, Codex receives a bundle of the local and system CAs rather than replacing public trust.
- A closed stdout pipe ends quietly; SIGPIPE retains Python's exception behavior for other connections.
- `start` repairs a proxy stuck on `key values mismatch` (an abrupt shutdown while it wrote its certificate):
  with a local CA it removes `/etc/letsencrypt/live/<SERVER_NAME>` so the proxy signs a new one with the same CA; with
  Let's Encrypt the folder holds certbot's links, so it only reports the problem.
