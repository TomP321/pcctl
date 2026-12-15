# Admin resource routers

JSON resources mounted under `/api/admin/` by the package router. Every resource requires a
signed-in browser session; mutations also require the CSRF header. Each module provides its router.

- `keys.py`: list, create, change and revoke API keys.
- `users.py`: list, create, change and delete administrative users.
- `audit.py`: list audit events in reverse chronological order.
- `prices.py`: list price rates and refresh them in a worker thread through `price_updates.py`.
- `accounts.py`: show and change the agents' accounts, forward the subscription logins of Claude Code and Codex to the launcher, log an agent out, and have the launcher read the subscription limits now.
- `sessions.py`: stop a session's containers through the launcher.

See the [service guide](../../../README.md) for the endpoints, settings and authorization.
