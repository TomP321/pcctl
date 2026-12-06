# Deploying

The proxy serves the browser admin at `https://<host>[:port]/admin/`. Sign in as `admin` with the
initial password printed by init. **Settings → API keys** and **Settings → Users** in the sidebar create,
disable and revoke program keys and users; the same operations exist as management commands.
Program keys are not browser login credentials. The admin uses a signed, revocable session cookie;
monitor downloads and media go through `/api/monitor/`. Recorded HTML opens in an isolated browser
origin. The static bundle and API build context are refreshed on init, start and upgrade.

[Quick start](../../README.md) · [guides](../README.md)

```
bash setup.sh root@VPS                 # prepare the VPS once (optional --env .env)
bash deploy.sh agent@VPS             # writes ~/sandbox/.env and exits 1
# On the VPS as agent: edit ~/sandbox/.env
bash deploy.sh agent@VPS             # init, start, checks
# Or on the VPS as agent: bash deploy.sh (same flow)
sandboxctl init DIR                    # by hand: write .env, fill it, then run init DIR --start
sandboxctl init DIR --local            # this computer only, https://localhost
```

Set `SERVER_NAME` to the public hostname and `CERTBOT_EMAIL` to your contact address.
For an IP or private hostname without public DNS, set `NGINX_USE_LOCAL_CA=1` instead; clients must trust
the local CA. `NGINX_STAGING=1` selects Let's Encrypt's staging server. All deployment settings are in
`.env`; edit `SERVER_NAME` and run `sandboxctl start DIR` (or deploy again) to change the domain.

A public domain needs: the name pointing to the host, ports 80 and 443 reachable (Let's Encrypt).
The command-line options of `init` override `.env` when creating a deployment: `--cuda`, `--headless`, `--image`, `--name`, `--https-port`, `--bind`, `--claude`, `--codex` (`--help`).

Download both scripts. Run [`setup.sh`](../../../scripts/setup.sh) as root once (Docker, user and group
`agent` with UID/GID 10001, root's SSH keys, the firewall open to SSH, 80 and 443).
Then run [`deploy.sh`](../../../scripts/deploy.sh) as `agent`, from your computer or on the VPS, to deploy
in `/home/agent/sandbox`. The first run creates only `.env` and exits 1; fill it and deploy again.
Neither script calls the other. Deploy refuses root and warns if the user's UID
does not match `SANDBOX_UID`. The image's `agent` user and group have the same numeric IDs, so the host user owns the files
the containers write. Run deploy again to start the sandbox and repeat the checks; it ends with a summary
and exits 1 when a check failed.

| Account setting in `.env` | Default | Meaning |
|---|---|---|
| `SANDBOX_USER` | agent | Host user and proxy user |
| `SANDBOX_GROUP` | agent | Host group and proxy group |
| `SANDBOX_UID` | 10001 | UID of the image's agent user |
| `SANDBOX_GID` | 10001 | GID of the image's agent group |

Missing keys use these defaults. Names must match `^[a-z_][a-z0-9_-]{0,31}$`; IDs must be integers
from 1000 to 65533. Custom IDs require an image built with matching `AGENT_UID` and `AGENT_GID`.
For a customized host, pass a plain account settings file to `bash setup.sh root@VPS --env .env` and
set the same four values in the deployment's `.env`. Deploy as the configured user. Setup refuses
name or ID conflicts, so an existing VPS with the correct IDs but other account names should keep
those names explicitly in its deployment settings rather than creating a second account.

Its options: `bash deploy.sh --help` ([scripts](../../../scripts/README.md)).

## The folder

| | |
|---|---|
| `compose.yaml`, `.env` | the services and their settings (no secrets) |
| `prices.json`, `pricing/` | deployment-owned model price table and its mounted directory |
| `docker/nginx/` | the pinned nginx-certbot image build context, base configuration, server template, routes and log rotation |
| `log/nginx/`, `log/letsencrypt/` | reverse proxy and certificate logs |
| `secrets/api_keys` | legacy initial API keys, in clear, mode 600 |
| `docker/api/`, `docker/postgres/` | administration and PostgreSQL build contexts |
| `secrets/postgres_password`, `secrets/api_secret`, `secrets/admin_password` | random file-mounted secrets, mode 600 |
| `log/api/`, `log/postgres/` | rotated service logs |
| `postgres-data` (volume) | users, keys, sessions and administrative audit |
| `accounts/` | the agents' accounts: `settings.json` and one file per secret, folder 700, files 600 |
| `secrets/control/token` | opens the launcher's account routes to the API only; mode 600, or 644 inside the 700 `secrets/` when `sandboxctl` runs as another user than the services |
| `records/` | the monitor's copies: journal, program starts, usage, tokens, videos |
| `sessions/` | one folder per MCP session |
| `test-results/` | what `sandboxctl test` got |
| `local-ca.pem` | `--local` only: the CA clients must trust (`connect` saves it) |

Configure `SANDBOX_IMAGE` for the image variant (including CUDA or headless), `COMPOSE_FILE` for
the GPU override (`compose.yaml:compose.gpu.yaml`), `SANDBOX_NAME` for the project name,
`BIND_ADDRESS`, `HTTP_PORT`, `HTTPS_PORT`, `SANDBOX_RESOLUTION` and `TZ`.
The generated template describes every default. The agents' accounts are not in `.env`: change them in the
admin (Settings → **Accounts**) or with `sandboxctl login` (see [Accounts](#accounts)).

Compose builds the reverse proxy from `docker/nginx/`; the image runs as the configured user and group (default `agent`, UID/GID 10001).
The upstream image expands only `SERVER_NAME` in the server template and uses that name for certificate
paths. The logs are rotated weekly and the certificate and local CA volumes persist across starts.
On the first start or upgrade of an older deployment, the old proxy configuration is replaced, the three
settings (`SANDBOX_DOMAIN`, `STAGING`, `USE_LOCAL_CA`) are renamed in place, and the certificate volumes
are transferred to the configured IDs when mismatched. The old Compose file is saved as `compose.yaml.before-proxy`.
For existing deployments using the generated proxy build context, start and upgrade update differing
files and the proxy build block, saving originals with the suffix `.before-host-user`.
The monitor's session file downloads need `tasks:/tasks` in its Compose service volumes; the home and
worker home mounts stay read-only. For an existing deployment created before this mount was added,
add it to the monitor service in `compose.yaml` before starting the upgraded image.
The original certificate files are preserved; if their old folder was named for the Compose project
rather than the host, the proxy needs to issue a certificate in the new host-named folder.

Newer images: `sandboxctl upgrade DIR`. When starting a deployment with the new image, `sandboxctl start`
and `upgrade` check the owners of persistent volumes and existing output directories, migrate mismatched
trees from the old UID/GID 1000 (or another owner) to the configured IDs, and update the runtime tmpfs
and launcher environment in Compose.
When the identity changes, the old services and worker containers are stopped before changing ownership.
Worker homes keep their data. Start refuses IDs that do not match the selected image.
Delete everything: `sandboxctl remove DIR`; when the invoking user cannot remove the output files, the
deployment image removes them as root before the directory is deleted.
After an abrupt shutdown, `sandboxctl start DIR` also remakes a local-CA certificate the proxy can no longer
load.

## Model prices

The deployment owns `DIR/pricing/prices.json`, initialized from the image's default table. In the admin,
open Settings → **Prices** and click **Update prices** to refresh the estimated API rates from LiteLLM.
The same update can be run from a terminal against the running deployment:

```sh
sandboxctl prices DIR --dry-run
sandboxctl prices DIR
```

The API performs the update; start the deployment first. The owner can use `manage prices --source URL_OR_FILE`
inside the API container to override the source. The command lists added,
changed and kept models and does no writing on a dry run. Hand-added models that are absent from the source
survive; models present in the list take its published prices. Rates are USD per million tokens and are
estimates, not subscription charges. The monitor sees the atomic update without a restart and recomputes
completed usage records in batches.

On an existing deployment, `start` or `upgrade` installs the missing table and directory mounts (read-only in the monitor, read-write in the API), preserving
existing prices and saving the original Compose file as `compose.yaml.before-prices` when changed.
`DIR/prices.json` links to `DIR/pricing/prices.json`; mounting the containing directory rather than the
file itself ensures the monitor sees atomic replacements. Upgrades never replace deployment prices. The Prices page displays the recomputation progress until all sessions use the current rates.

## Accounts

The admin's Settings → **Accounts** page chooses, for Claude Code and Codex, the login method (subscription,
API key or none), the key or Claude's long-lived token, the model and the effort, and whether the agents act
without asking for permission. **Log in with the browser** runs `claude auth login` or `codex login
--device-auth` in the sandbox container and shows the sign-in link (and Codex's code); for Claude, paste the
code shown after the approval. The page also shows what the sandbox reports about each account.

The same from a terminal:

```
sandboxctl login DIR                  # shows the accounts, asks which to set up again (one or both)
sandboxctl login DIR codex --method api-key
sandboxctl login DIR --status
docker compose exec api manage accounts show
printf %s "$KEY" | docker compose exec -T api manage accounts set --agent claude --login api-key --secret anthropic_api_key=-
```

Everything is written to `DIR/accounts/`:

| In `accounts/` | |
|---|---|
| `settings.json` | `autonomous` and, per agent, `login`, `model`, `effort` (absent: the defaults `claude-opus-5-5`, `gpt-6.2-sol`, the model's effort) |
| `claude_code_oauth_token` | a Claude subscription as a token (`claude setup-token`) |
| `anthropic_api_key`, `openai_api_key` | API keys |
| `codex_auth_json` | a Codex subscription's `auth.json`, as JSON or base64 |

Choosing a method clears the secrets of the others. The folder is mounted read-only in the sandbox (at
`/run/secrets`) and in the launcher, read-write in the API. A change applies to the containers created after
it: new tasks and sessions; containers already running keep the environment they were started with. A
subscription login made in the browser is stored in the sandbox's home and copied to new workers as before.

On the first `start` or `upgrade` of an older deployment, `secrets/accounts.env` and the `CLAUDE_LOGIN` and
`CODEX_LOGIN` lines of `.env` are moved to `accounts/`, the old file is kept as
`secrets/accounts.env.migrated`, `compose.yaml` gets the new mounts (the original is saved as
`compose.yaml.before-accounts`) and `secrets/control/token` is created.

The agents inside can read the login they use: give a sandbox an account you accept to lend them.

## Administration and API keys

```
sandboxctl admin DIR password
sandboxctl admin DIR password --reset
sandboxctl key DIR add laptop [--rotate]
sandboxctl key DIR list [--show]
sandboxctl key DIR revoke laptop
docker compose exec api docker-entrypoint.sh manage user add NAME
docker compose exec api docker-entrypoint.sh manage key add NAME --type api --ip 203.0.113.7
```

The `manage` commands are listed in the [api's README](../../api/README.md#management-commands).

The secret files mounted into the api and postgres are mode 644 inside `secrets/` (mode 700), so the
containers' account reads them while other host users cannot reach them. PostgreSQL 18 uses SCRAM-SHA-256 and is never published outside the Compose network. The API runs
Alembic migrations before serving requests. The owner can reset the recovery administrator using the
management role while the API runs. The password file records the initial or last CLI-reset password;
a password changed in the views is not copied back into that file.

Keys are accepted as `Authorization: Bearer <key>` or `X-API-Key: <key>`. The database is authoritative
after the first API startup, which imports the legacy keys. Each key has a type: `mcp` keys are published to nginx
and the gateway digest file. The proxy enforces optional IP or CIDR lists and reloads changes within
seconds. Disabled and revoked keys are removed; `api` keys open only the versioned API endpoints such as
`GET /api/v1/sessions`. The admin UI's internal key cannot be modified. Keys created in the admin are
displayed in full only at creation. The owner CLI retains `list --show` for program setup.

When the service is running, sandboxctl key operations use the management role. Without a running API,
the legacy file operations remain available, but after database bootstrap the database wins when the
API starts again. Use the running service for permanent key changes. `SANDBOX_API_KEY` can select the
initial key before init; later use `sandboxctl key DIR sync` while the API is running.

Existing deployments: `sandboxctl upgrade DIR` or `sandboxctl start DIR` installs missing contexts,
services, secrets and log directories, keeping the old Compose file as `compose.yaml.before-api`.
No existing database or secret is reset by upgrade. The API's OpenAPI documentation is available at
`/api/docs` to signed-in administrators.

### Admin permissions

`SANDBOX_ADMIN_KEYS=admin,admin-ui` is the default comma-separated list of MCP key names permitted to
delete inactive sessions. Browser requests use the protected internal `admin-ui` key; removing it from
this setting disables session deletion from the browser. An empty list disables all deletion.
See the [backend guide](../../api/README.md) for settings and internals.

## Limits (`.env`, then `sandboxctl start DIR`)

| | Default |
|---|---|
| `SANDBOX_WORKER_MEMORY`, `SANDBOX_WORKER_CPUS` | 8g, no limit: per container of a task or session |
| `SANDBOX_MAX_WORKERS`, `SANDBOX_MAX_SESSIONS` | 6, 6: at once |
| `SANDBOX_WORKER_IDLE_S`, `SANDBOX_SESSION_IDLE_S` | 300, 1800: seconds before an idle one is removed |
| `SANDBOX_RESOLUTION` | 1920x1080 |
| `SANDBOX_WORKER_RUNTIME` | Docker's default. `runsc` runs tasks and sessions under gVisor, away from the host's kernel (the runtime must be installed on the host; not tried with the desktop images yet) |

When Docker has less than 24 GB, `init` writes smaller memory and counts.
