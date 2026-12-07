# Agent accounts

The one reader and writer of a deployment's `accounts/` folder: how Claude Code and Codex log in (subscription,
API key or none), how OpenCode does (an OpenAI-compatible endpoint or none), their model and effort, and whether
they act without asking. Standard library only, and
Python 3.9 syntax: `sandboxctl` imports it from the backend sources it ships (`sandbox/api` in a checkout,
`api-source/` in the zipapp), the admin endpoints and `manage accounts` from the installed package.

- `model.py`: names, defaults, key formats and the typed values (settings, a change, a secret's state).
- `store.py`: read `settings.json` and the secret files, write them atomically, import a former `accounts.env`.
- `changes.py`: validate a change, apply the selection rules of the login methods, write it; read a change from JSON.

## The folder

`DIR/accounts/` (mode 0700, owned by the deployment's host user) holds `settings.json` and one file per secret,
each 0600 and replaced through a temporary file in the folder and a rename:

```json
{"claude": {"login": "subscription", "model": "claude-opus-5-5", "effort": ""},
 "codex": {"login": "api-key"},
 "opencode": {"login": "endpoint", "model": "fixture-model", "effort": "",
              "base_url": "http://endpoint.example/v1", "context": 131072},
 "autonomous": true}
```

A missing key means the default: models `claude-opus-5-5` and `gpt-6.2-sol`, the model's own effort, autonomous
true; a missing login is taken from the secrets stored (a subscription token or Codex login, else an API key, else
none). The secrets are `claude_code_oauth_token`, `anthropic_api_key`, `openai_api_key`, `codex_auth_json`
(JSON or base64 of JSON) and `opencode_endpoint_key`; a file absent or empty is not set, and clearing one removes
its file.

OpenCode has no default model: `model` is the id its endpoint serves, empty until set. `base_url` is an `http://`
or `https://` URL without whitespace, at most 300 characters; `context` is the model's context window in tokens,
1024 to 4000000, 131072 when missing or out of that range. Its missing login is `endpoint` when a `base_url` is
stored, else `none`; a stored login of another agent (`subscription`, `api-key`) counts as missing. The other
agents have no `base_url` and no `context`: their `AgentSettings` hold `""` and `0`.

## Selection rules

- subscription: the API key is cleared; Claude keeps, or sets, its long-lived token; Codex keeps its login JSON.
- api-key: the token or login JSON is cleared, and a key must be stored or given.
- none: both are cleared; OpenCode's endpoint key is cleared, its `base_url`, `model` and `context` stay.
- endpoint (OpenCode only): a `base_url` and a `model` must be stored or given; the endpoint key is optional and kept.

`AGENT_LOGINS` names the methods of each agent: `endpoint` is refused for Claude Code and Codex, `subscription`
and `api-key` for OpenCode, and so are a `base_url` or a `context` given to an agent that has none.
A secret given for another login is refused rather than dropped. Key formats are those `sandboxctl` has always
checked (`sk-ant-…`, `sk-…`, `sk-ant-oat…`); the endpoint key has no format, only no whitespace and at most 500
characters. `update_accounts` returns the names of the fields that changed (`claude.login`,
`codex.openai_api_key`, `opencode.base_url`, `opencode.context`, `opencode.opencode_endpoint_key`), never values:
the audit row lists them. `secret_state` hints the last four characters of a secret, except for the Codex login
and for a secret shorter than 12 characters, which an endpoint key may be.

`import_environment` writes Claude Code and Codex only: the former `accounts.env` knew no other agent.

The image cannot import this package: `sandboxd/account_store.py` reads the same folder for the launcher and
`sandbox-accounts`, and a test checks that both read a fixture folder alike, OpenCode's endpoint included
(`SANDBOX_OPENCODE_BASE_URL` is empty when its login is none).
