# Security

Authentication functions used by the FastAPI routes.

- passwords.py: Argon2 password verification and hashing.
- sessions.py: signed expiring session identifiers, database revocation, login throttling, CSRF and `require_admin` (a signed-in user, and the CSRF header for changes).
- api_keys.py: dual-header credential checking, the key type, CIDR allowlists and rate-limited last-used updates.

The signer reads the secret supplied by the application context; only the application factory reads
the deployment settings. Program credentials never authorize the browser views.
