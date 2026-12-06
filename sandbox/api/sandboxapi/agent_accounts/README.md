# Agent accounts

The one reader and writer of a deployment's `accounts/` folder: how Claude Code and Codex log in (subscription,
API key or none), their model and effort, and whether they act without asking. Standard library only, and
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
 "codex": {"login": "api-key"}, "autonomous": true}
```

A missing key means the default: models `claude-opus-5-5` and `gpt-6.2-sol`, the model's own effort, autonomous
true; a missing login is taken from the secrets stored (a subscription token or Codex login, else an API key, else
none). The secrets are `claude_code_oauth_token`, `anthropic_api_key`, `openai_api_key` and `codex_auth_json`
(JSON or base64 of JSON); a file absent or empty is not set, and clearing one removes its file.

## Selection rules

- subscription: the API key is cleared; Claude keeps, or sets, its long-lived token; Codex keeps its login JSON.
- api-key: the token or login JSON is cleared, and a key must be stored or given.
- none: both are cleared.

A secret given for another login is refused rather than dropped. Key formats are those `sandboxctl` has always
checked (`sk-ant-…`, `sk-…`, `sk-ant-oat…`). `update_accounts` returns the names of the fields that changed
(`claude.login`, `codex.openai_api_key`), never values: the audit row lists them.

The image cannot import this package: `sandboxd/account_store.py` reads the same folder for the launcher and
`sandbox-accounts`, and a test checks that both read a fixture folder alike.
