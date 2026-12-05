# Security

Authentication functions used by both FastAPI routes and SQLAdmin views.

- passwords.py: Argon2 password verification and hashing.
- sessions.py: signed expiring session identifiers, database revocation, login throttling and CSRF.
- api_keys.py: dual-header credential checking, scopes, CIDR allowlists and rate-limited last-used updates.

The signer reads the secret supplied by the application context; only the application factory reads
the deployment settings. Program credentials never authorize the browser views.
