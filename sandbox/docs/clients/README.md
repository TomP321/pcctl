# Using it from a client

[Quick start](../../README.md) · [guides](../README.md)

## From a MacBook, from scratch

Docker Desktop (Settings > Resources: 8 GB of memory or more), then:

```
git clone https://github.com/TomP321/pcctl.git && cd pcctl/sandbox
docker compose -f compose.yaml -f compose.local.yaml up -d --build
docker compose -f compose.yaml -f compose.local.yaml logs init                    # admin password, first API key
docker compose -f compose.yaml -f compose.local.yaml exec api manage key add mac --type mcp   # KEY
docker compose -f compose.yaml -f compose.local.yaml cp proxy:/etc/local_ca/caCert.pem data/local-ca.pem
cat /etc/ssl/cert.pem data/local-ca.pem > data/local-ca-bundle.pem
sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain data/local-ca.pem  # browsers
```

The admin is at `https://localhost/admin/`; the agents log in from its Settings > Accounts. Port 443 taken:
`HTTPS_PORT=8443 docker compose ...` and `localhost:8443` below. `HOST` is `localhost`, `KEY` the key above,
`DIR` the `sandbox` folder.

## Which client reaches what

| Client | Reaches `localhost` | The key goes in |
|---|---|---|
| Claude Code, Codex | yes | a header |
| Claude Desktop, configuration file | yes | a header, through `mcp-remote` |
| claude.ai, Claude Desktop and mobile connectors | no: public address | the connector's request header |
| ChatGPT | no: public address | nowhere: OAuth only (below) |
| Anthropic API, OpenAI API | no: public address | `authorization_token`, `authorization` |

A public address is a VPS with its domain (`deploy.sh`, Let's Encrypt) or, from the Mac, a tunnel:
`cloudflared tunnel --url https://localhost --no-tls-verify` prints `https://....trycloudflare.com`, the `HOST`
while it runs. The admin is public too then, behind its password.

## Claude Code and Codex

```
NODE_EXTRA_CA_CERTS=DIR/data/local-ca.pem claude mcp add --transport http sandbox https://HOST/mcp --header "Authorization: Bearer KEY"
SANDBOX_API_KEY=KEY codex mcp add sandbox --url https://HOST/mcp --bearer-token-env-var SANDBOX_API_KEY
```

Start them with the same CA: `NODE_EXTRA_CA_CERTS=DIR/data/local-ca.pem claude`,
`SSL_CERT_FILE=DIR/data/local-ca-bundle.pem SANDBOX_API_KEY=KEY codex`; neither is needed with a public
certificate. For `codex exec` add `default_tools_approval_mode = "approve"` under `[mcp_servers.sandbox]` in
`~/.codex/config.toml`. A `sandboxctl` deployment prints these filled in: `sandboxctl connect DIR --show`.

## Claude Desktop

From the configuration file it reaches `localhost` (Settings > Developer > Edit Config, Node.js installed), then
restart the app:

```json
{"mcpServers": {"sandbox": {
  "command": "/opt/homebrew/bin/npx",
  "args": ["-y", "mcp-remote@0.16.6", "https://localhost/mcp", "--header", "Authorization:${SANDBOX_AUTH}"],
  "env": {"SANDBOX_AUTH": "Bearer KEY", "NODE_EXTRA_CA_CERTS": "/Users/YOU/pcctl/sandbox/data/local-ca.pem"}}}}
```

`command` is the full path of `npx` (`which npx`).

## claude.ai, and connectors in Claude Desktop and mobile

Settings > Connectors > Add custom connector, with the public address:

| Field | Value |
|---|---|
| URL | `https://HOST/mcp` |
| Sign-in | API key `KEY`, sent as `Authorization: Bearer`; or No sign-in and the request header `authorization` = `Bearer KEY` |

They connect from Anthropic's cloud. On Team and Enterprise an Owner adds the connector (Organization settings,
Connectors). [Anthropic's guide](https://claude.com/docs/connectors/custom/remote-mcp).

## ChatGPT

Its custom MCP servers (chatgpt.com/plugins > + > Add custom MCP server) sign in with OAuth or not at all: no
API key header. The sandbox requires a key, so ChatGPT cannot connect to it.
[OpenAI's guide](https://developers.openai.com/api/docs/guides/developer-mode).

## From the Anthropic or OpenAI API

Both call the sandbox from their own cloud: a public address, not the local CA.

```python
import anthropic  # Messages API, MCP connector (beta)

r = anthropic.Anthropic().beta.messages.create(
    model="claude-opus-5-5",
    max_tokens=16000,
    betas=["mcp-client-2025-11-20", "server-side-fallback-2026-07-01"],
    fallbacks="default",
    mcp_servers=[{"type": "url", "name": "sandbox", "url": "https://HOST/mcp", "authorization_token": KEY}],
    tools=[{"type": "mcp_toolset", "mcp_server_name": "sandbox"}],
    messages=[{"role": "user", "content": "Run `uname -a` in the sandbox."}],
)

from openai import OpenAI  # Responses API, remote MCP tool

r = OpenAI().responses.create(
    model="gpt-6.2-sol",
    tools=[
        {
            "type": "mcp",
            "server_label": "sandbox",
            "server_url": "https://HOST/mcp",
            "authorization": KEY,
            "require_approval": "never",
        }
    ],
    input="Run `uname -a` in the sandbox.",
)
```

`authorization_token` and `authorization` reach the sandbox as `Authorization: Bearer KEY`.

## The tools

| Tool | |
|---|---|
| `screenshot` `click` `move` `drag` `scroll` `type` `key` `actions` `clipboard` `windows` `record` | the desktop (not in headless images) |
| `perf` | CPU, memory, GPU, temperatures |
| `shell` | run a command; `background:true` for GUI programs and long jobs |
| `files` | read, write, list files (up to 8 MB inside a result) |
| `log`, `agents` | the activity journal; which agents are running |
| `task` | give a job to the sandbox's own Claude Code or Codex |

```
task action=start agent=claude model=claude-sonnet-5-5 message="..." files=[{name, content}] wait_s=600
task action=result id=t-...        # a job still running after wait_s keeps running: ask again
task action=reply  id=t-... message="..."
task action=list
```

The agent finds the files in `in/` and leaves its own in `out/`: they come back in the answer (up to 8 MB each,
24 MB in all; larger ones as links). Source: [`tasks/`](../../../pcctl/tasks/README.md), [`gateway/`](../../../pcctl/gateway/README.md).

## One container per session and per task

- Every MCP session gets its own container at its first `shell`, `files` or desktop call. It is removed when the
  client ends the session or after 30 minutes without calls.
- Every task gets its own container: its own desktop, home, task folder and network (the internet, not the other
  containers). It is removed 5 minutes after the agent answered; `reply` starts a new one on the same home.
- At the limit (`SANDBOX_MAX_WORKERS`, `SANDBOX_MAX_SESSIONS`) the one idle the longest makes room; one that is
  working never does.

Source: [`sandbox-launcher`](../../image/bin/sandbox-launcher).

## Files over HTTP

```
GET /files/home/<path below /home/agent>      PUT /files/home/<path>      GET /files/home/<folder>/   (listing)
GET /s/<session id>/files/home/<path>         the same in a session's container
```
