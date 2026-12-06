# Using it from a client

[Quick start](../../README.md) · [guides](../README.md)

## From a MacBook, from scratch

Docker Desktop with 8 GB of memory or more, then:

```
git clone https://github.com/TomP321/pcctl.git && cd pcctl/sandbox
docker compose -f compose.yaml -f compose.local.yaml up -d --build
docker logs sandbox-init-1                               # password of the user admin
docker exec sandbox-api-1 manage user add NAME           # your user: prints its password
docker exec sandbox-api-1 manage key add mac --type mcp  # your API key: prints KEY, once
docker cp sandbox-proxy-1:/etc/local_ca/caCert.pem data/local-ca.pem
cat /etc/ssl/cert.pem data/local-ca.pem > data/local-ca-bundle.pem
```

Then `https://localhost/admin/`: sign in, Settings > Accounts to log Claude Code and Codex in. Users and keys are
also in Settings > Users and API keys. `DIR` is the `sandbox` folder.

## Where each client connects from

| Client | HOST |
|---|---|
| Claude Code, Codex, Claude Desktop (config file) | `localhost` |
| claude.ai connectors, Anthropic API, OpenAI API | a public address |

Public address: a VPS (`deploy.sh`) or, from the Mac, `cloudflared tunnel --url https://localhost --no-tls-verify`.

## Claude Code and Codex

```
NODE_EXTRA_CA_CERTS=DIR/data/local-ca.pem claude mcp add --transport http sandbox https://HOST/mcp --header "Authorization: Bearer KEY"
SANDBOX_API_KEY=KEY codex mcp add sandbox --url https://HOST/mcp --bearer-token-env-var SANDBOX_API_KEY
```

On `localhost` start them with `NODE_EXTRA_CA_CERTS=DIR/data/local-ca.pem claude` and
`SSL_CERT_FILE=DIR/data/local-ca-bundle.pem codex`. `codex exec`: `default_tools_approval_mode = "approve"` under
`[mcp_servers.sandbox]`. With `sandboxctl`: `sandboxctl connect DIR --show`.

## Claude Desktop

Settings > Developer > Edit Config, then restart:

```json
{"mcpServers": {"sandbox": {
  "command": "/opt/homebrew/bin/npx",
  "args": ["-y", "mcp-remote@0.16.6", "https://HOST/mcp", "--header", "Authorization:${SANDBOX_AUTH}"],
  "env": {"SANDBOX_AUTH": "Bearer KEY", "NODE_EXTRA_CA_CERTS": "DIR/data/local-ca.pem"}}}}
```

## claude.ai connectors

Settings > Connectors > Add custom connector: URL `https://HOST/mcp`, sign-in API key `KEY` sent as
`Authorization: Bearer`. Also in Claude Desktop and mobile.

## ChatGPT

Not supported: ChatGPT's MCP servers sign in only with OAuth, the sandbox wants a key.

## Anthropic API

```python
import anthropic

r = anthropic.Anthropic().beta.messages.create(
    model="claude-opus-5-5",
    max_tokens=16000,
    betas=["mcp-client-2025-11-20"],
    mcp_servers=[{"type": "url", "name": "sandbox", "url": "https://HOST/mcp", "authorization_token": "KEY"}],
    tools=[{"type": "mcp_toolset", "mcp_server_name": "sandbox"}],
    messages=[{"role": "user", "content": "Run `uname -a` in the sandbox."}],
)
```

## OpenAI API

```python
from openai import OpenAI

r = OpenAI().responses.create(
    model="gpt-6.2-sol",
    tools=[
        {
            "type": "mcp",
            "server_label": "sandbox",
            "server_url": "https://HOST/mcp",
            "authorization": "KEY",
            "require_approval": "never",
        }
    ],
    input="Run `uname -a` in the sandbox.",
)
```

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
