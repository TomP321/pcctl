# Deploying

The proxy serves the browser admin at `https://<host>[:port]/admin/`. Sign in as `admin` with the
initial password printed once by the `init` service (`docker compose ... logs init`) or by `sandboxctl init`.
**Settings → API keys** and **Settings → Users** in the sidebar create, disable and revoke program keys and
users; the same operations exist as management commands. Program keys are not browser login credentials. The
admin uses a signed, revocable session cookie; monitor downloads and media go through `/api/monitor/`.
Recorded HTML opens in an isolated browser origin.

[Quick start](../../README.md) · [guides](../README.md)

```
cp setup-env.template setup-env        # optional, fill it: the user's SSH key, password, Docker Hub login
bash setup.sh root@VPS                 # prepare the VPS once (optional --env .env)
bash deploy.sh agent@VPS               # clones the latest release into ~/pcctl, writes ~/pcctl/sandbox/.env, exits 1
# On the VPS as agent: fill SERVER_NAME and CERTBOT_EMAIL in ~/pcctl/sandbox/.env
bash deploy.sh agent@VPS               # docker compose up, checks, the admin's commands
bash deploy.sh agent@VPS --gpu         # the same with compose.gpu.yaml; run again later to update to a new release
# Or on the VPS as agent: bash deploy.sh (same flow)
cd ~/pcctl/sandbox && docker compose -f compose.yaml -f compose.prod.yaml up -d --build    # by hand
sandboxctl init DIR                    # a folder of its own: writes .env, fill it, then run init DIR --start
sandboxctl init DIR --local            # this computer only, https://localhost
```

Set `SERVER_NAME` to the public hostname and `CERTBOT_EMAIL` to your contact address.
For an IP or private hostname without public DNS, set `NGINX_USE_LOCAL_CA=1` as well; clients must trust
the local CA. `NGINX_STAGING=1` selects Let's Encrypt's staging server. These four and the four account
settings below are the whole `.env`; every other setting has its default in the compose files and is listed,
commented, in [`env.example`](../../env.example): add a line to `.env` only to change one. Edit
`SERVER_NAME` and run `sandboxctl start DIR` (or deploy again) to change the domain.

A public domain needs: the name pointing to the host, ports 80 and 443 reachable (Let's Encrypt).
The command-line options of `init` override `.env` when creating a deployment: `--cuda`, `--headless`, `--image`, `--name`, `--https-port`, `--bind`, `--claude`, `--codex` (`--help`).

Download the scripts, or use them from a clone. Run [`setup.sh`](../../../scripts/setup.sh) as root once
(Docker, git, user and group `agent` with UID/GID 10001, root's SSH keys, the firewall open to SSH, 80 and 443).
A file `setup-env` beside it, copied from [`setup-env.template`](../../../scripts/setup-env.template), gives the
user what root's keys do not:

| In `setup-env` (all optional) | |
|---|---|
| `SSH_KEY_PUB` | a public key added to the user's `authorized_keys`, beside root's |
| `ADMIN_PASS` | the user's password; with one it joins the sudo group, without one it has neither |
| `DOCKERHUB_USER`, `DOCKERHUB_PASS` | `docker login` as the user, to pull without the anonymous limit |

The file is read as text and never executed, copied to the VPS when `setup.sh` runs from your computer, and
deleted from the VPS at the end. `--setup-env FILE` names another file.

Then run [`deploy.sh`](../../../scripts/deploy.sh) as `agent`, from your computer or on the VPS. It clones the
latest release tag into `~/pcctl` (on later runs it fetches and checks out the newest tag; `--ref` chooses
one), and runs the sandbox from `~/pcctl/sandbox` with `compose.yaml` and `compose.prod.yaml` (and
`compose.gpu.yaml` with `--gpu`), recorded in `data/compose-files` for `sandboxctl`. The first run creates
only `.env` and exits 1; fill it and deploy again. Neither script calls the other. Deploy refuses root, refuses
a checkout with local changes and a project name already used by another folder (an older deployment in
`~/sandbox`: upgrade it in place with `sandboxctl upgrade ~/sandbox`, or give the new one another
`SANDBOX_NAME`), and warns if the user's UID does not match `SANDBOX_UID`. The image's `agent` user and group
have the same numeric IDs, so the host user owns the files the containers write. It waits for the sandbox to be
healthy, checks HTTPS and the containers, runs `sandboxctl test --quick`, prints the admin password (first run)
and the `manage` commands, and ends with a summary; it exits 1 when a check failed.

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

### The host's disk

On the host, as root ([scripts](../../../scripts/README.md#the-hosts-disk)):

```
sudo bash docker_volume_move.sh -s sandbox_workers -d /mnt/data/volumes/sandbox_workers   # a volume to another disk
sudo bash docker_volume_move.sh -s sandbox_workers --restore                              # and back
sudo bash docker_cleanup.sh              # every container, image and build cache; volumes kept; then deploy.sh
sudo bash swap.sh 8                      # 8 GB of swap until the next reboot (off, status)
```

## The folder

The repository's `sandbox/` folder, or a folder written by `sandboxctl init`:

| | |
|---|---|
| `compose.yaml`, `compose.local.yaml`, `compose.prod.yaml`, `compose.dev.yaml`, `compose.gpu*.yaml` | the services, and the override files that choose where they run |
| `.env`, `env.example` | the deployment's eight settings (no secrets); every other setting with its default |
| `docker/nginx/` | the pinned nginx-certbot image build context, base configuration, server template, routes and log rotation |
| `docker/api/`, `docker/postgres/` | administration and PostgreSQL build contexts; the api's sources come from `api/` |
| `data/compose-files` | the `-f` files `sandboxctl` passes to `docker compose`, one per line (without it: `compose.yaml`, `compose.local.yaml`) |
| `data/pricing/` | deployment-owned model price table |
| `data/log/nginx/`, `data/log/letsencrypt/`, `data/log/api/`, `data/log/postgres/` | rotated service logs |
| `data/secrets/api_keys` | legacy initial API keys, in clear, mode 644 inside `secrets/` (700) |
| `data/secrets/postgres_password`, `data/secrets/api_secret`, `data/secrets/admin_password` | random file-mounted secrets, mode 644 inside `secrets/` (700) |
| `data/nginx/keys/`, `data/secrets/gateway/` | the key files the proxy and the gateway read, written by the api |
| `postgres-data` (volume) | users, keys, sessions and administrative audit |
| `data/accounts/` | the agents' accounts: `settings.json` and one file per secret, folder 700, files 600 |
| `data/secrets/control/token` | opens the launcher's account routes to the API only; mode 600, or 644 inside the 700 `secrets/` when it was made by another user than the services |
| `data/records/` | the monitor's copies: journal, program starts, usage, tokens, videos |
| `data/sessions/` | one folder per MCP session |
| `data/test-results/` | what `sandboxctl test` got |
| `local-ca.pem` | local CA only: the CA clients must trust (`connect` saves it) |

The one-shot `init` service (the api's image, as root, without network) runs `bootstrap` before every other
service starts: it creates what `data/` lacks and never changes what exists, then gives what it made to
`SANDBOX_UID:SANDBOX_GID`. `sandboxctl init` runs the same code. So a fresh checkout needs no step before
`docker compose up`, and deleting a secret file makes `init` write a new one on the next start.

Configure `SANDBOX_IMAGE` for the image variant (including CUDA or headless), `SANDBOX_NAME` for the project
name, `BIND_ADDRESS` (`compose.prod.yaml` only; `compose.local.yaml` binds `127.0.0.1`), `HTTP_PORT`,
`HTTPS_PORT`, `SANDBOX_RESOLUTION` and `TZ` in `.env` when their defaults do not suit. The GPU is chosen by
adding `compose.gpu.yaml` or `compose.gpu-cdi.yaml` to the `-f` files. The agents' accounts are not in `.env`:
change them in the admin (Settings → **Accounts**) or with `sandboxctl login` (see [Accounts](#accounts)).

`compose.dev.yaml` mounts the checkout's `pcctl`, `sandboxd` and committed admin bundle read-only over the
image's, and sets `SANDBOX_DEV_SOURCE=..` for the launcher, which mounts the same two folders into the
containers of tasks and sessions (a relative path is taken from the Compose project's folder).

Compose builds the reverse proxy from `docker/nginx/`; the image runs as the configured user and group (default `agent`, UID/GID 10001).
The upstream image expands only `SERVER_NAME` in the server template and uses that name for certificate
paths. The logs are rotated weekly and the certificate and local CA volumes persist across starts.

### An older deployment

`sandboxctl start DIR` and `sandboxctl upgrade DIR` move a folder written by an older `sandboxctl init` to this
layout, once, and never delete data:

1. the proxy's former settings in `.env` (`SANDBOX_DOMAIN`, `STAGING`, `USE_LOCAL_CA`) are renamed;
2. `compose.yaml`, the GPU file, every other compose file the deployment ran with (`COMPOSE_FILE`, else
   `compose.override.yaml`) and any `compose*.yaml` the release replaces are saved with the suffix `.before-layout`;
3. `secrets/`, `nginx/`, `pricing/`, `accounts/`, `records/`, `sessions/`, `log/` and `test-results/` move
   under `data/` (renames: nothing is copied; it stops before moving anything when `data/` already holds one
   of them, or when a folder cannot be moved); the `prices.json` link goes;
4. the other compose files are kept, under `compose.custom-<name>.yaml` when the release has a file of that
   name, with their `./secrets`-style paths turned into `./data/...`;
5. the release's compose files, `env.example`, `docker/` and `api/` are written (stale files of `docker/` and
   `api/` go);
6. `data/compose-files` lists `compose.yaml`, `compose.local.yaml` when `BIND_ADDRESS` was a loopback address
   (else `compose.prod.yaml`), the GPU file the deployment used, then the kept files;
7. `.env` keeps the eight settings, the lines whose value differs from the compose files' defaults, and the
   comments above them; `COMPOSE_FILE` goes; `data/` is added to `.gitignore`;
8. a former `secrets/accounts.env` becomes `data/accounts/`, as below.

When starting a deployment with a new image, `sandboxctl start` and `upgrade` also check the owners of
persistent volumes and existing output directories, and migrate mismatched trees from the old UID/GID 1000
(or another owner) to the configured IDs. When the identity changes, the old services and worker containers
are stopped before changing ownership. Worker homes keep their data. Start refuses IDs that do not match the
selected image. Delete everything: `sandboxctl remove DIR` (of the repository's `sandbox/`, only `data/`);
when the invoking user cannot remove the output files, the deployment image removes them as root first.
After an abrupt shutdown, `sandboxctl start DIR` also remakes a local-CA certificate the proxy can no longer
load.

## Model prices

The deployment owns `DIR/data/pricing/prices.json`, initialized from the image's default table. In the admin,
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

The `pricing/` folder is mounted read-only in the monitor and read-write in the API; mounting the folder
rather than the file itself ensures the monitor sees atomic replacements. Upgrades never replace deployment prices. The Prices page displays the recomputation progress until all sessions use the current rates.

## Accounts

The admin's Settings → **Accounts** page chooses, for Claude Code and Codex, the login method (subscription,
API key or none), the key or Claude's long-lived token, the model and the effort, and whether the agents act
without asking for permission. **Log in with the browser** runs `claude auth login` or `codex login
--device-auth` in the sandbox container and shows the sign-in link (and Codex's code); for Claude, paste the
code shown after the approval. The page also shows what the sandbox reports about each account, with **Log
out** on an account that has a login: the sandbox forgets it (the browser login in its home and in the homes
of its containers, the stored token or key) and the login method becomes None; a container already running
keeps its login until it ends.

OpenCode has no account: it works with a model served at an OpenAI-compatible endpoint (vLLM, llama.cpp,
Ollama, a gateway). Give the page the base URL (`http://HOST:PORT/v1`), the model's name as the endpoint lists
it, its context window, and a key when the endpoint asks for one. The endpoint must be reachable from the
containers of the sandbox, so `localhost` is the container, not the host. OpenCode uses that endpoint and no
other provider: without one it has no model, and a task for it answers with that error.

The same from a terminal:

```
sandboxctl login DIR                  # shows the accounts, asks which to set up again (one or both)
sandboxctl login DIR codex --method api-key
sandboxctl login DIR --status
docker compose -f compose.yaml -f compose.prod.yaml exec api manage accounts show
printf %s "$KEY" | docker compose -f compose.yaml -f compose.prod.yaml exec -T api manage accounts set --agent claude --login api-key --secret anthropic_api_key=-
```

Everything is written to `DIR/data/accounts/`:

| In `accounts/` | |
|---|---|
| `settings.json` | `autonomous` and, per agent, `login`, `model`, `effort` (absent: the defaults `claude-opus-5-5`, `gpt-6.2-sol`, the model's effort); for `opencode` also `base_url` and `context`, with `login` `endpoint` or `none` |
| `claude_code_oauth_token` | a Claude subscription as a token (`claude setup-token`) |
| `anthropic_api_key`, `openai_api_key` | API keys |
| `codex_auth_json` | a Codex subscription's `auth.json`, as JSON or base64 |
| `opencode_endpoint_key` | the key of OpenCode's endpoint, when it asks for one |

Choosing a method clears the secrets of the others. The folder is mounted read-only in the sandbox (at
`/run/secrets`) and in the launcher, read-write in the API. A change applies to the containers created after
it: new tasks and sessions; containers already running keep the environment they were started with. A
subscription login made in the browser is stored in the sandbox's home and copied to new workers as before.

On the first `start` or `upgrade` of an older deployment, `secrets/accounts.env` and the `CLAUDE_LOGIN` and
`CODEX_LOGIN` lines of `.env` are moved to `data/accounts/` and the old file is kept as
`data/secrets/accounts.env.migrated`.

The agents inside can read the login they use: give a sandbox an account you accept to lend them.

## Administration and API keys

```
sandboxctl admin DIR password
sandboxctl admin DIR password --reset
sandboxctl key DIR add laptop [--rotate]
sandboxctl key DIR list [--show]
sandboxctl key DIR revoke laptop
docker compose -f compose.yaml -f compose.prod.yaml exec api manage user add NAME
docker compose -f compose.yaml -f compose.prod.yaml exec api manage key add NAME --type api --ip 203.0.113.7
```

`manage` is on the api image's `PATH`; the commands are listed in the [api's README](../../api/README.md#management-commands).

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

The `init` service and `sandboxctl start` create missing secrets and log directories; no existing database
or secret is reset by an upgrade. The API's OpenAPI documentation is available at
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
| `SANDBOX_OPENCODE_SCREENSHOT` | 0: OpenCode sees the screen when it asks for a screenshot, because a local model pays for every picture again at each turn. 1: every click, key or other desktop action of OpenCode returns the screenshot taken after it, as for Claude Code and Codex. It reaches the containers created after the change |
| `SANDBOX_HTTP_TRACE`, `SANDBOX_HTTP_TRACE_BODY_KB`, `SANDBOX_HTTP_TRACE_PASS` | 1, 32, empty: record the HTTP requests made from the containers (0 turns it off), KiB kept of each body, hosts never decrypted. The log holds what agents send and receive: see [the record](../monitoring/README.md) |
| `SANDBOX_WORKER_RUNTIME` | Docker's default. `runsc` runs tasks and sessions under gVisor, away from the host's kernel (the runtime must be installed on the host; not tried with the desktop images yet) |

When Docker has less than 24 GB, `init` writes smaller memory and counts.
