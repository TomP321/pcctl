# Sandbox API

FastAPI administration service for a sandbox deployment. It stores administrative users, program keys,
revocable browser sessions and audit events in PostgreSQL, and publishes the enabled MCP credentials to
the existing nginx and gateway consumers. The service runs in its own container; it does not run agent tools.

## Modules

- `app.py`: application factory, routers, the `AdminError` answer, no-store response middleware and lifespan, including key-file reconciliation.
- `configuration.py`: frozen settings read at process startup; passwords and signing keys from files.
- `database.py`: synchronous and asynchronous SQLAlchemy engines and session factories.
- `context.py`: application state and proxy-resolved request IP.
- `models/`: SQLModel metadata, user/session/failure tables, key table and audit table.
- `security/`: Argon2 passwords, signed session identifiers, the admin dependency and the API-key dependency by key type.
- `routers/auth.py`: browser JSON login, logout and current identity.
- `routers/health.py`: database readiness.
- `routers/admin/`: the JSON endpoints of the React admin, one module per resource (`keys.py`, `users.py`, `audit.py`, `prices.py`, `accounts.py`, `updates.py`, `sessions.py`), signed-in users only.
- `routers/v1/sessions.py`: read-only session listing for `api` keys; add another module with a router() function for each resource; the v1 package registers it.
- `credentials.py`: create, change, revoke API keys; the internal key and name rules.
- `accounts.py`: create, enable, disable, delete users and set passwords; the last-enabled-user and self rules.
- `errors.py`: `AdminError`, a refused change with its HTTP status, raised by the two modules above.
- `audit.py`: append events within the accompanying transaction.
- `keys_sync.py`: first bootstrap and atomic consumer projections.
- `monitor_proxy.py`: cookie authentication, CSRF and streamed monitor requests.
- `pricing.py`: standard-library price source selection, merge, report and atomic publication.
- `price_updates.py`: shared administrative price refresh and audit records.
- [`agent_accounts/`](sandboxapi/agent_accounts/README.md): the accounts folder of Claude Code, Codex and OpenCode, standard library only, shared with sandboxctl.
- `account_updates.py`: the accounts as the admin shows them, and a change with its audit row.
- `launcher_control.py`: calls to the launcher's account and session-stop routes with the control token.
- `software_updates/`: `upstream.py` reads what is published (Claude Code's `stable` and `latest` channels, Codex's
  latest GitHub release, the releases of `sst/opencode` tagged `vMAJOR.MINOR.PATCH` that are neither drafts nor
  prereleases, the Docker Hub tags of the running image's repository) and caches it in the context for
  6 hours, 10 minutes after a source failed, since GitHub limits unauthenticated clients; `advice.py` compares it
  with the sandbox's report and turns each newer version into a suggestion with its command, the image first
  (the newest tag of the same variant, `1.9.0-cpu` for `1.8.0-cpu`); OpenCode is compared with the newest
  release of its installed major version, since two major versions are published side by side; model suggestions
  are the extra models Claude Code's account offers and the Codex models ranked above the one in use, none for
  OpenCode, whose models are whatever its endpoint serves; `dismissed.py` keeps the dismissed ones in
  `dismissed-models.json` of the accounts folder.
- `manage.py`: the owner's commands for users, keys, accounts and prices (below), on the same functions as the admin.
- `bootstrap.py`: the `init` service's role and `sandboxctl init`'s: create what a deployment's `data/` lacks (secrets, tokens, the first API key and its three key files, `restrictions.conf`, the price table, the default accounts), never overwriting, and give it to `SANDBOX_UID:SANDBOX_GID` when run as root. Standard library and Python 3.9 syntax, like `agent_accounts/`, because the zipapp imports it.
- `key_files.py`: the first API key and the three files of the keys (`secrets/api_keys` in clear, `nginx/keys/api_keys.map`, the gateway's digests), shared by the bootstrap and `sandboxctl key`; standard library.
- `migrations/`: Alembic environment; revisions `initial` and `key_type` (the scopes list becomes the `type` enum).

## Settings and storage

The entrypoint dispatches `api` (migrate and start the Uvicorn application factory) or `manage` (CLI).
The API and Postgres are on the default Compose network with no published ports. The proxy, the monitor and the
API join both networks (the API to reach the launcher's account routes); the sandbox and launcher remain on the
inside network.

| Setting or file | Purpose |
|---|---|
| `SANDBOX_SECRETS` (default `/run/sandbox`) | Directory of read-only bind-mounted secrets |
| `postgres_password` | SCRAM database password, database and role both named sandbox |
| `api_secret` | Signs browser session identifiers |
| `admin_password` | Initial admin password and recovery password managed by the CLI |
| `legacy_keys` | First-start clear-text name:key source; never imported after bootstrap |
| `/gateway/api_keys` | Digest-only enabled MCP keys |
| `/nginx/api_keys.map` | Enabled MCP key-to-name map |
| `/nginx/restrictions.conf` | nginx IP allowlists per key |
| `SANDBOX_PRICES` (default `/pricing/prices.json`) | Deployment-owned model rates; directory mounted read-write in the API |
| `SANDBOX_PRICES_SOURCE` (default `https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json`) | HTTP URL or local source file for refresh |
| `SANDBOX_ACCOUNTS` (default `/accounts`) | The deployment's `accounts/` folder, mounted read-write |
| `SANDBOX_LAUNCHER_URL` (default `http://launcher:8767`) | The launcher, for account status and subscription logins |
| `SANDBOX_CONTROL_TOKEN_FILE` (default `/run/sandbox/control_token`) | The token the launcher's account routes accept, reread per call |
| `postgres-data` | Persistent database volume |

The original gateway file holds digests, not usable credentials. Bootstrap reconstructs the old gateway records from their corresponding
clear-text legacy file and nginx map written by sandboxctl, verifies digest matches, registers those keys with type `mcp`, creates the protected
`admin-ui` internal key and hashes the admin password. An initialization row prevents revoked keys from
being imported again. No clear-text user password is stored in the database. The admin endpoints never
return password hashes or full existing keys. A new key's value is in its creation response only.

After a database commit, key publication reads the current database snapshot under a filesystem lock
shared with management commands. Files are rendered in deterministic order, compared by content and
replaced by a temporary file and atomic rename. The gateway and monitor reload their digest list on
change. nginx's watcher reloads its map and IP rules when their checksums change. A periodic reconciliation
repairs interrupted publication. IP rules apply at the HTTPS ingress and in the API dependency; the
private monitor receives only the backend's internal credential. No IP restrictions are inferred from
untrusted client-supplied forwarding headers: nginx replaces them at ingress.

## Endpoints and authorization

- `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`: browser identity.
- `GET|POST /api/admin/keys`, `PATCH|DELETE /api/admin/keys/{id}`: list (value shown as a prefix only), create
  (`{name, type, allowed_ips}`; the value returned once), change (`name`, `type`, `enabled`, `allowed_ips`), revoke.
  The internal `admin-ui` key is not listed and answers 403.
- `GET|POST /api/admin/users`, `PATCH|DELETE /api/admin/users/{id}`: list, create (password of 12 or more
  characters), enable, disable, set the password, delete. Nobody disables or deletes themselves, and one enabled
  user always remains (409).
- `GET /api/admin/prices`: current update date, source and sorted model rates per million tokens; absent rates are null.
- `POST /api/admin/prices`: refresh in a worker thread, returning changed flag, update date, added/kept model names and per-field old/new rates; 409 if busy, 502 if the source cannot be read or parsed.
- `GET /api/admin/accounts`: `autonomous`, per agent `login`, `model`, `effort`, `choices` (the models to choose:
  `{model, label, description, offered}`, those the account offers per the sandbox's report with the ones
  `agent_accounts.KNOWN_MODELS` lists, Codex's in its catalog order) and `secrets` (`{set, hint}`, the
  hint `…` and the last four characters, null for `codex_auth_json` and for a secret shorter than 12
  characters), `status` (the lines of
  `sandbox-accounts status` in the sandbox) and `report` (its JSON report, null from an older image), or
  `status_error`. Secret values are never returned. The agents are `claude`, `codex` and `opencode`; `opencode`
  alone also has `base_url` and `context`, its `login` is `endpoint` or `none`, and its `choices` are only the
  models its endpoint serves per the report (none when the report has no `agents.opencode`, as from an older
  image).
- `PUT /api/admin/accounts`: any of `autonomous` and, per agent, `login`, `model`, `effort` and `secrets`
  (a string sets, `""` clears, null or absent keeps), and for `opencode` `base_url` (`""` removes it) and
  `context` (a whole number); 422 with one sentence when refused; answers the GET document.
- `POST /api/admin/accounts/{agent}/login` (`{id}`), `GET|DELETE /api/admin/accounts/logins/{id}`,
  `POST /api/admin/accounts/logins/{id}/input` (`{text}`, one line): forwarded to the launcher with a 10-second
  timeout; 502 with one sentence when the launcher cannot be reached or refuses the token; its 400, 404 and 409
  become 422, 404 and 409. Only `claude` and `codex` log in with the browser: `opencode` is refused with 422
  before the launcher is called.
- `POST /api/admin/accounts/limits/refresh`: have Claude Code and Codex report their subscription limits now
  (the launcher's `POST /accounts/limits`, waited for 100 seconds) and answer its document,
  `{agents: {name: {windows, error}}}`; `error` is the sentence that says why an agent gave no window. The
  readings then come from `/api/monitor/limits` like the others. Nothing is stored or audited here; a launcher
  without the route, from an older image, answers 409 with that sentence.
- `POST /api/admin/accounts/{agent}/logout`: forget the agent's login and answer the GET document. For `claude`
  and `codex` the launcher first removes the login stored in the sandbox (`POST /accounts/logout`); then, for
  the three agents, the login becomes `none`, which clears the stored secrets by the selection rules (OpenCode
  keeps its `base_url`, `model` and `context`). When the launcher cannot be reached (502) or refuses (409),
  nothing is changed; a launcher without the route, from an older image, answers 409 with that sentence. 422
  for another agent.
- `GET /api/admin/updates?refresh=`: `checked`, `software` (`name`, `installed`, `available`, `update`),
  `suggestions` (`kind` image, agent or model, `title`, `detail`, `agent`, `model`, `command`) and `errors` (one
  sentence per source that did not answer); `refresh=true` reads the sources again.
- `POST /api/admin/updates/dismiss` (`{agent, model}`): stop suggesting that model to `claude` or `codex`;
  answers as the GET.
- `POST /api/admin/sessions/{id}/stop`: have the launcher stop the session's container and those of its tasks
  (`POST /sessions/stop`, waited for 60 seconds) and answer `{session, stopping}`; records `session.stopped`. 409
  when the session has no running container, 422 for an identifier that is not a UUID.
- `GET /api/admin/audit?limit=&before=`: administrative events, newest first.
- `/api/monitor/<path>`: browser-only monitor GET, HEAD, PUT and DELETE; PUT and DELETE require
  `X-Requested-With: sandbox-admin` and record `session.renamed` and `session.deleted`. Range headers and response content stream without buffering.
- `GET /api/v1/sessions`: a key of type `api`.
- `/api/docs`, `/api/openapi.json`: signed-in browser only.
- `/api/health`: database readiness.

Browser sessions use a Secure, HttpOnly, SameSite=Strict cookie, expiring after twelve hours, containing
a signed random identifier. The database checks expiration and enabled user on each request; logout,
password change and disabling a user revoke session rows. Login failures are serialized, delayed and
lock the username for one minute after ten failures. Every change under `/api/admin/` needs the header
`X-Requested-With: sandbox-admin` (CSRF). Program keys support bearer and X-API-Key headers, a type (`mcp` for
the sandbox, `api` for `/api/v1`) and IP/CIDR lists.
The API updates last-used timestamps at most once per minute. The internal key is not editable or
revocable from the admin or the management commands.

## Management commands

Run inside the api container, where `manage` is on the `PATH`: `docker compose -f compose.yaml -f compose.local.yaml exec api manage ...` (`compose.prod.yaml` on a public host). Without
`--password-stdin` a password is generated and printed once. `sandboxctl key DIR ...` and
`sandboxctl admin DIR password` call these when the api runs.

```
manage user add NAME [--password-stdin]      create an enabled user
manage user list
manage user password NAME [--password-stdin]  set a password; the user's logins end
manage user enable|disable|remove NAME
manage key add NAME [--type mcp|api] [--ip ADDRESS_OR_NETWORK ...] [--value VALUE]
manage key add NAME --rotate                  a new value for an existing key
manage key list [--show]
manage key enable|disable|revoke NAME
manage accounts show                          the accounts, without secret values
manage accounts set [--agent claude|codex|opencode] [--login subscription|api-key|endpoint|none] [--model M]
    [--effort default|low|medium|high|xhigh|max] [--autonomous on|off] [--secret NAME=- | NAME=]
    [--base-url URL] [--context TOKENS]
                                              a secret from standard input (one per call); NAME= clears it;
                                              --base-url and --context are OpenCode's endpoint and context window
manage prices [--dry-run] [--source URL_OR_FILE]  refresh estimated prices
manage password                               the password of the user admin, from standard input
```

Price updates from the UI and manage take a nonblocking filesystem lock on the mounted directory,
so a concurrent update is rejected rather than overwriting a newer table. The source download has a
60-second timeout. Only changed tables are atomically replaced, with mode 0644; hand-added models
absent from the source survive. Every attempted refresh (except a busy refusal) records a
`prices.updated` audit event with counts or failure in its target field. The monitor independently
detects the new table and recomputes stale sessions. `make prices SOURCE=...` refreshes the image
default using the same standard-library module.

Accounts are written through `agent_accounts` (atomic replacement, files 0600), the same module `sandboxctl`
uses. Each change records `accounts.updated` whose target lists the fields that changed (`claude.login,
claude.anthropic_api_key`, `opencode.base_url`), never values; `accounts.login_started` records the agent, and
`accounts.login_finished` the agent and its final state, once, the first time the API sees it (the identifiers
already recorded are kept in memory). A logout records `accounts.logged_out` with the agent, then the
`accounts.updated` of its change. The control token is not the gateway's: the launcher accepts it only on
its account routes, so neither token opens the other's routes. A change reaches containers created after it.

Administrative events store the UTC epoch time, actor, action, target and originating IP, not credentials.
The service is built from this directory copied by sandboxctl; no dependencies are added to sandboxctl
or the desktop image. Tests use SQLite and mock monitor transport, never an external service.
Run `make api-check` from the checkout (Python 3.14 development environment).
