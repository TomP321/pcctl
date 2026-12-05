# Sandbox API

FastAPI administration service for a sandbox deployment. It stores administrative users, program keys,
revocable browser sessions and audit events in PostgreSQL, and publishes the enabled MCP credentials to
the existing nginx and gateway consumers. The service runs in its own container; it does not run agent tools.

## Modules

- `app.py`: application factory, routers, SQLAdmin mount, no-store response middleware and lifespan, including key-file reconciliation.
- `configuration.py`: frozen settings read at process startup; passwords and signing keys from files.
- `database.py`: synchronous and asynchronous SQLAlchemy engines and session factories.
- `context.py`: application state and proxy-resolved request IP.
- `models/`: SQLModel metadata, user/session/failure tables, key table and audit table.
- `security/`: Argon2 passwords, signed session identifiers and scoped API-key dependency.
- `routers/auth.py`: browser JSON login, logout and current identity.
- `routers/health.py`: database readiness.
- `routers/v1/sessions.py`: scoped read-only session listing; add another module with a router() function for each resource; the v1 package registers it.
- `views.py`: SQLAdmin security views, with one-time key disclosure and password-only form input.
- `admin_auth.py`: SQLAdmin login, identity and same-origin form checks.
- `audit.py`: append events within the accompanying transaction.
- `keys_sync.py`: first bootstrap and atomic consumer projections.
- `monitor_proxy.py`: cookie authentication, CSRF and streamed monitor requests.
- `manage.py`: deployment-owner password and key commands.
- `migrations/`: Alembic initial schema and migration environment.

## Settings and storage

The entrypoint dispatches `api` (migrate and start the Uvicorn application factory) or `manage` (CLI).
The API and Postgres are on the default Compose network with no published ports. Only the proxy and monitor
join both networks; the sandbox and launcher remain on the existing inside network.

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
| `postgres-data` | Persistent database volume |

The original gateway file holds digests, not usable credentials. Bootstrap reconstructs the old gateway records from their corresponding
clear-text legacy file and nginx map written by sandboxctl, verifies digest matches, registers those keys with scope `mcp`, creates the protected
`admin-ui` internal key and hashes the admin password. An initialization row prevents revoked keys from
being imported again. No clear-text user password is stored in the database. SQLAdmin never renders
password hashes or full existing keys. The generated key is disclosed in that creation response only.

After a database commit, key publication reads the current database snapshot under a filesystem lock
shared with management commands. Files are rendered in deterministic order, compared by content and
replaced by a temporary file and atomic rename. The gateway and monitor reload their digest list on
change. nginx's watcher reloads its map and IP rules when their checksums change. A periodic reconciliation
repairs interrupted publication. IP rules apply at the HTTPS ingress and in the API dependency; the
private monitor receives only the backend's internal credential. No IP restrictions are inferred from
untrusted client-supplied forwarding headers: nginx replaces them at ingress.

## Endpoints and authorization

- `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`: browser identity.
- `/api/admin/`: SQLAdmin Security views (users, keys, read-only audit).
- `/api/monitor/<path>`: browser-only monitor GET, HEAD and DELETE; DELETE requires
  `X-Requested-With: sandbox-admin`. Range headers and response content stream without buffering.
- `GET /api/v1/sessions`: program key with `api` scope.
- `/api/docs`, `/api/openapi.json`: signed-in browser only.
- `/api/health`: database readiness.

Browser sessions use a Secure, HttpOnly, SameSite=Strict cookie, expiring after twelve hours, containing
a signed random identifier. The database checks expiration and enabled user on each request; logout,
password change and disabling a user revoke session rows. Login failures are serialized, delayed and
lock the username for one minute after ten failures. SQLAdmin form changes require the same browser
origin. Program keys support bearer and X-API-Key headers, `mcp` and `api` scopes and IP/CIDR lists.
The API updates last-used timestamps at most once per minute. The internal key is not editable or
revocable in the views or management CLI.

Administrative events store the UTC epoch time, actor, action, target and originating IP, not credentials.
The service is built from this directory copied by sandboxctl; no dependencies are added to sandboxctl
or the desktop image. Tests use SQLite and mock monitor transport, never an external service.
Run `make api-check` from the checkout (Python 3.14 development environment).
