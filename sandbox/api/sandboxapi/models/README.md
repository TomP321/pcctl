# Database models

The FastAPI factory and Alembic environment call load_models to register SQLModel tables.
The metadata records whether they have already been registered; model modules are imported only
as needed. Models use portable JSON lists and UTC integer timestamps.

- user.py: administrators, session identifiers and failure counters.
- api_key.py: named program credentials, their type (`KeyType`: `mcp` or `api`) and network lists.
- audit.py: append-only administrative events and the bootstrap record.

The initial revision must describe the same schema. The bootstrap record prevents importing revoked
legacy credentials on restart.
