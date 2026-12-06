# sandboxctl

The standard-library CLI for building, auditing, deploying and testing a sandbox (Python 3.9+).
It reads command-line arguments, the build manifest and deployment files; it writes images, deployment files and reports.

The checkout [launcher](../../sandboxctl) and the zipapp call `__main__.entrypoint`, which calls
`cli.main`. Commands call the container engine, the templates, and the [test client](testing/README.md).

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
- `deployment`: deployment settings, API key records and file operations.
- `init`: port selection and initial deployment.
- `init_settings`: merge deployment environment settings and explicit init options.
- `proxy`: proxy build context, generated Compose service and migration.
- `accounts`: the `login` command: login method selection and interactive subscription logins.
- `account_folder`: write the accounts folder through the backend's `sandboxapi.agent_accounts` and give it to the host user.
- `account_migration`: move `secrets/accounts.env` and the `.env` logins to `accounts/`, and update Compose.
- `keys`: API key commands through the running backend, legacy file operations otherwise.
- `api`: administration contexts, secret files and idempotent Compose migration.
- `admin`: deployment owner password recovery.
- `connect`: client instructions and local certificate retrieval.
- `prices`: forward price updates to manage in the running API service.
- `price_deployment`: install the default table and migrate both price mounts.
- `lifecycle`: start, stop, status, logs, upgrade and removal.
- `ownership`: check and migrate persistent owners, update the runtime tmpfs, and remove inaccessible files.
- `templates`: resources embedded in the zipapp.
- `testing`: [remote checks and fixture jobs](testing/README.md).

## Settings

| Environment | Default | Meaning |
| --- | --- | --- |
| `SANDBOX_DOCKER` | first of `docker`, `podman` on PATH | Shell-split engine command prefix. |
| `SANDBOX_API_KEY` | unset | Initial/synced API key, or remote test key. |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | unset | Account API keys offered during login selection. |

The build subprocess receives `DOCKER_BUILDKIT=1`. The environment is captured in `main`;
engine availability and remote resources are checked only when the chosen command needs them.
Deployment settings come from `.env` and defaults; explicit init options override them.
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

- `prices.json` is the deployment-owned estimated USD-per-million-token table. Init and
  migration install the image default (also embedded in the zipapp). The root path links to
  `pricing/prices.json`; the directory is mounted read-only in the monitor and read-write in the API, because
  an atomic replacement of a single-file bind mount would not be visible to a running container.
  Start and upgrade add the directory mount once and save the previous Compose file as
  `compose.yaml.before-prices`; they preserve existing prices and make the price directory writable by the API account.
  `sandboxctl prices DIR [--dry-run]` refreshes the first-party
  Claude and GPT prices from LiteLLM through the running API (also available in Settings → Prices),
  retains models absent from the source, reports differences
  and replaces the file only when changed. `make prices SOURCE=...` refreshes the image default.


- `manifest.json`: pinned software versions, build switches and audit deny-list. CUDA packages must match
  the selected toolkit; try the image Ubuntu release first, then earlier releases. Hosts must support that
  toolkit version. The CUDA build shares base layers with the plain image. Multi-platform builds use one tag.
- Image tags identify the release and kind; the default build tag is `agent-sandbox`; default deployment
  uses that release's published CPU tag. An unchanged pinned release does not need pulling.
- The deployment contains `.env`, Compose YAML, nginx configuration and the accounts folder `accounts/`. Key-value
  edits preserve comments and order, append new keys, and leave unrelated values in place.
- Before API bootstrap, clear API keys are kept in `secrets/api_keys` (mode 0600); afterwards the database is authoritative and nginx receives the enabled MCP authorization map; its bind-mounted directory and file have modes 0755 and 0644,
  but the host parent `nginx/` is private (0700), allowing the configured proxy UID to read the mount
  even with a different host UID. The gateway
  receives digests. A launcher token is generated only if missing. `key sync` uses the environment key
  and rejects malformed names or values in the source key list before changing any of the files.
- The deployment name is the Compose project name: duplicate names would share containers and volumes.
  Local deployments use loopback and a local CA; preferred ports are 443/80, falling back from 8443/8080.
  Port probes tolerate unavailable IPv6 and unprivileged low ports. Monitor and service log directories are writable by the configured UID.
  On a VPS, run `bash setup.sh root@VPS` (optionally `--env .env`), then `bash deploy.sh agent@VPS` by default, so the host user
  owns the files written by the image user.
- Before Compose starts, a root one-off container of the selected image checks the top-level UID/GID of
  home, tasks, workers and existing records, sessions and test-results directories. A second one-off container
  recursively changes only mismatched trees to the configured image IDs, without following
  symlinks. When the runtime identity changes, stop the old services and worker containers first, so they
  cannot write more files with the previous UID. Update the old runtime tmpfs and launcher environment to use the deployment settings.
  The proxy is stopped before any mismatched certificate, local CA or log trees are recursively transferred
  to the configured IDs. Migration backs up Compose, replaces just the legacy proxy service, renames legacy
  settings, and removes the old configuration. Existing generated build contexts and proxy build blocks are
  refreshed when different, preserving originals as `.before-host-user`. Static admin assets under
  `docker/nginx/admin/` are refreshed from the packaged bundle without backups; the admin URL is printed
  alongside the MCP address. The new service builds its image from `docker/nginx`; the server
  template expands `SERVER_NAME` on every container start, keeping nginx variables literal.
  The `letsencrypt` and `local_ca` volumes retain their names. Nginx and certificate logs are host mounts,
  with weekly nginx log rotation and a state file in the proxy user’s home.
  Removal attempts normal
  deletion after Compose down; on a permission error the same image deletes the remaining files as root.
- Worker memory on engines below 24 GiB is half available memory, clamped to 2–8 GiB; the count is the number
  that fits plus one, clamped to 1–6 for tasks and sessions. Above that threshold (or with no available engine),
  omit overrides. Removing or upgrading workers preserves their home volumes unless removing the deployment.
- `accounts/` holds `settings.json` (autonomous mode, and per agent the login method, model and effort) and one
  file per secret (`claude_code_oauth_token`, `anthropic_api_key`, `openai_api_key`, `codex_auth_json`); the folder
  is 0700, the files 0600, given to the host user when run as root and by the ownership check of `start`.
  `init`, `login` and the migration write it through `sandboxapi.agent_accounts`, imported from the checkout's
  `sandbox/api` or the zipapp's `api-source`, so the CLI and the admin apply the same rules: a login method
  clears the secrets of the others, `none` clears both, without deleting the agent's home volume. The launcher
  reads the folder whenever it makes a container, so `login` restarts nothing; it only starts a stopped
  deployment before a subscription login, which runs in the sandbox container.
- `start` and `upgrade` run the accounts migration once: when `secrets/accounts.env` exists and
  `accounts/settings.json` does not, its values and the `CLAUDE_LOGIN`/`CODEX_LOGIN` lines of `.env` go to the
  folder, the file becomes `secrets/accounts.env.migrated` (0600) and the lines are dropped. Compose loses the
  `env_file` lines and gains the accounts and control-token mounts, and the API joins the `inside` network of the launcher (the original
  is saved once as `compose.yaml.before-accounts`). `secrets/control/token` is made when missing: 0600 when
  sandboxctl runs as root or as the host user, otherwise 0644 inside the 0700 `secrets/`, so the API can read it
  through its file mount.
- Private-host Claude Desktop connections use the stdio/HTTP bridge because cloud connectors cannot reach them.
  For a local CA, Codex receives a bundle of the local and system CAs rather than replacing public trust.
- A closed stdout pipe ends quietly; SIGPIPE retains Python's exception behavior for other connections.
- `start` repairs a proxy stuck on `key values mismatch` (an abrupt shutdown while it wrote its certificate):
  with a local CA it removes `/etc/letsencrypt/live/<SERVER_NAME>` so the proxy signs a new one with the same CA; with
  Let's Encrypt the folder holds certbot's links, so it only reports the problem.
