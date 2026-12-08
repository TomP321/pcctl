# Agent sandbox

[![CI](https://github.com/TomP321/pcctl/actions/workflows/ci.yml/badge.svg)](https://github.com/TomP321/pcctl/actions/workflows/ci.yml) [![Release](https://img.shields.io/github/v/release/TomP321/pcctl)](https://github.com/TomP321/pcctl/releases/latest) [![Docker pulls](https://img.shields.io/docker/pulls/tomp32/agent-sandbox)](https://hub.docker.com/r/tomp32/agent-sandbox) [![License](https://img.shields.io/badge/license-Apache--2.0-blue)](../LICENSE)

A Docker machine where Claude Code, Codex and OpenCode work freely and everything they do is recorded outside their reach.
It runs from this folder of the repository with Docker Compose; no `.env` is needed on your own computer.

```
git clone https://github.com/TomP321/pcctl.git && cd pcctl/sandbox

# this computer, https://localhost with a local CA
docker compose -f compose.yaml -f compose.local.yaml up -d --build
# development: the checkout's pcctl, sandboxd and admin bundle in the containers
docker compose -f compose.yaml -f compose.local.yaml -f compose.dev.yaml up -d --build
# a VPS, from your computer: prepare it once as root, then deploy (fill pcctl/sandbox/.env when asked, run again)
cp ../scripts/setup-env.template ../scripts/setup-env    # optional: the user's SSH key, password, Docker Hub login
bash ../scripts/setup.sh root@VPS
bash ../scripts/deploy.sh agent@VPS
```

Then, with the same `-f` files (on a VPS: `-f compose.yaml -f compose.prod.yaml`):

```
docker compose -f compose.yaml -f compose.local.yaml logs init          # the admin password and the first API key, once
docker compose -f compose.yaml -f compose.local.yaml exec api manage user add NAME
docker compose -f compose.yaml -f compose.local.yaml exec api manage key add laptop --type mcp
docker compose -f compose.yaml -f compose.local.yaml exec api manage key add ci --type api
docker compose -f compose.yaml -f compose.local.yaml exec api manage accounts set --agent claude --login subscription
docker compose -f compose.yaml -f compose.local.yaml cp proxy:/etc/local_ca/caCert.pem data/local-ca.pem   # local CA, for the clients
docker compose -f compose.yaml -f compose.local.yaml down              # stop (data/ and the volumes are kept)
```

From a MacBook to every client (Claude Code, Codex, Claude Desktop, claude.ai, the Anthropic and OpenAI APIs):
[docs/clients](docs/clients/README.md). The admin is at `https://localhost/admin/` (user `admin`); the agents' accounts are set in its Settings >
Accounts or with `manage accounts set`. Add `-f compose.gpu.yaml` (NVIDIA runtime) or `-f compose.gpu-cdi.yaml`
(CDI) for the host's NVIDIA card. Everything the sandbox keeps on the host is in `data/`.

| File | |
|---|---|
| [`compose.yaml`](compose.yaml) | the services; never used alone |
| [`compose.local.yaml`](compose.local.yaml) | this computer: `127.0.0.1`, `localhost`, a local CA |
| [`compose.prod.yaml`](compose.prod.yaml) | a public host: `SERVER_NAME` and `CERTBOT_EMAIL` from `.env`, Let's Encrypt |
| [`compose.dev.yaml`](compose.dev.yaml) | the checkout's code mounted read-only, also in the containers of tasks and sessions |
| [`compose.gpu.yaml`](compose.gpu.yaml), [`compose.gpu-cdi.yaml`](compose.gpu-cdi.yaml) | the NVIDIA card |
| [`env.example`](env.example) | the settings: the eight a deployment's `.env` holds, the others commented with their defaults |
| [`docker/`](docker/nginx/README.md) | build contexts of the proxy, the api (sources from [`api/`](api/README.md)) and PostgreSQL |

`sandboxctl` manages the same deployment, here or in a folder of its own. It needs Python 3:

```
curl -fsSLO https://github.com/TomP321/pcctl/releases/latest/download/sandboxctl
```

Create a deployment folder, in the version for your machine ([details](docs/machines/README.md)):

| Machine | Command |
|---|---|
| MacBook with Apple Silicon | `python3 sandboxctl init ~/sandbox --local` |
| x86_64 | `python3 sandboxctl init ~/sandbox --local` |
| x86_64 with an NVIDIA card (CUDA) | `python3 sandboxctl init ~/sandbox --local --cuda` |
| VPS without a graphics card | `bash deploy.sh agent@VPS` (fill `~/pcctl/sandbox/.env` after the first run, then repeat; [deploy.sh](../scripts/deploy.sh)) |

`init` writes the same compose files, `env.example` and `docker/` into the folder; the list of `-f` files it
chose is in `data/compose-files`. Add `--headless` to the local init commands, or set the headless
`SANDBOX_IMAGE` in `.env`, for the version without the desktop. The deployment's `.env` sets
`SANDBOX_USER=agent`, `SANDBOX_GROUP=agent`, `SANDBOX_UID=10001`, `SANDBOX_GID=10001` by default: the IDs of
the image's `agent` account, so the host user can manage the files the containers write. Custom IDs require an
image built with those `AGENT_UID` and `AGENT_GID`. Then (`.` in place of `~/sandbox` for this folder):

```
python3 sandboxctl stop ~/sandbox               # switch off (data is kept)
python3 sandboxctl start ~/sandbox              # switch on
python3 sandboxctl status ~/sandbox
python3 sandboxctl logs ~/sandbox               # what the containers say
python3 sandboxctl upgrade ~/sandbox            # move it to this sandboxctl's release (data is kept)
python3 sandboxctl remove ~/sandbox             # delete it for good (of this folder, only data/)

python3 sandboxctl key ~/sandbox list --show    # the sandbox's API key
python3 sandboxctl connect ~/sandbox --show     # where that key goes: the lines for Claude Code, Codex, Claude Desktop
python3 sandboxctl login ~/sandbox              # the agents' own accounts (subscription or Anthropic / OpenAI key)

python3 sandboxctl test ~/sandbox --quick       # is it working? 10 seconds, no tokens
python3 sandboxctl test ~/sandbox --agent claude --model claude-sonnet-5-5    # ten real jobs
python3 sandboxctl test ~/sandbox --agent codex --model gpt-6.2-sol
```

The browser admin at `https://<host>[:port]/admin/` reviews sessions, recordings and usage after
username/password login. Administrators can delete inactive sessions and manage program keys. Media and
downloads use the secure backend session cookie through `/api/monitor/`.

## Integration

`python3 sandboxctl connect ~/sandbox --show` prints these with your address and key. `KEY` is the sandbox's key.

**Claude Code**

```
claude mcp add --transport http sandbox https://localhost/mcp --header "Authorization: Bearer KEY"
NODE_EXTRA_CA_CERTS=~/sandbox/local-ca.pem claude          # the variable only for a --local sandbox
```

**Claude Desktop**: Settings > Developer > Edit Config, then restart the app (needs Node.js; `command` is the output of `which npx`):

```json
{"mcpServers": {"sandbox": {
  "command": "/opt/homebrew/bin/npx",
  "args": ["-y", "mcp-remote@0.16.6", "https://localhost/mcp", "--header", "Authorization:${SANDBOX_AUTH}"],
  "env": {"SANDBOX_AUTH": "Bearer KEY", "NODE_EXTRA_CA_CERTS": "/Users/YOU/sandbox/local-ca.pem"}}}}
```

**Anthropic API and OpenAI API**: they call the sandbox from their cloud, so it must be on a public domain
(set `SERVER_NAME` and `CERTBOT_EMAIL` in the deployment’s `.env`), not `--local`.

```python
import anthropic

r = anthropic.Anthropic().beta.messages.create(
    model="claude-opus-5-5",
    max_tokens=16000,
    betas=["mcp-client-2025-11-20", "server-side-fallback-2026-07-01"],
    fallbacks="default",
    mcp_servers=[
        {"type": "url", "name": "sandbox", "url": "https://sandbox.example.org/mcp", "authorization_token": KEY}
    ],
    tools=[{"type": "mcp_toolset", "mcp_server_name": "sandbox"}],
    messages=[{"role": "user", "content": "Run `uname -a` in the sandbox."}],
)

from openai import OpenAI

r = OpenAI().responses.create(
    model="gpt-6.2-sol",
    tools=[
        {
            "type": "mcp",
            "server_label": "sandbox",
            "server_url": "https://sandbox.example.org/mcp",
            "headers": {"Authorization": f"Bearer {KEY}"},
            "require_approval": "never",
        }
    ],
    input="Run `uname -a` in the sandbox.",
)
```

Codex, the tools and `task`: [docs/clients](docs/clients/README.md).

## How it works

| | |
|---|---|
| The parts | [docs](docs/README.md#what-it-is) |
| The three versions, headless | [docs/machines](docs/machines/README.md), [`Dockerfile`](Dockerfile) |
| What is recorded, and why agents cannot alter it | [docs/monitoring](docs/monitoring/README.md), [`sandbox-monitor`](image/bin/sandbox-monitor) |
| One folder per session | [docs/monitoring](docs/monitoring/README.md#one-folder-per-session) |
| One container per session and per task | [docs/clients](docs/clients/README.md#one-container-per-session-and-per-task), [`sandbox-launcher`](image/bin/sandbox-launcher) |
| Connecting clients, MCP tools, jobs with `task`, files | [docs/clients](docs/clients/README.md) |
| Domains, accounts, models, API keys | [docs/deploy](docs/deploy/README.md), [`sandboxctl`](sandboxctl) |
| The ten test jobs | [docs/tests](docs/tests/README.md) |
| What gets into the image, building it | [docs/build](docs/build/README.md#what-gets-into-the-image-and-what-cannot) |
| Security: what is protected and what is not | [SECURITY.md](../SECURITY.md) |
