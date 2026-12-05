"""Replace the key scopes list with a key type."""

import json

import sqlalchemy as sa
from alembic import op

revision = "key_type"
down_revision = "initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the type column, fill it from the scopes and drop them."""
    with op.batch_alter_table("api_key") as batch:
        batch.add_column(sa.Column("type", sa.String(16), nullable=False, server_default="mcp"))
    connection = op.get_bind()
    for key_id, scopes in connection.execute(sa.text("SELECT id, scopes FROM api_key")).all():
        values = json.loads(scopes) if isinstance(scopes, str) else scopes or []
        connection.execute(
            sa.text("UPDATE api_key SET type = :type WHERE id = :id"),
            {"type": "mcp" if "mcp" in values else "api", "id": key_id},
        )
    with op.batch_alter_table("api_key") as batch:
        batch.drop_column("scopes")


def downgrade() -> None:
    """Restore the scopes list from the type."""
    with op.batch_alter_table("api_key") as batch:
        batch.add_column(sa.Column("scopes", sa.JSON, nullable=False, server_default='["mcp"]'))
    connection = op.get_bind()
    for key_id, key_type in connection.execute(sa.text("SELECT id, type FROM api_key")).all():
        connection.execute(
            sa.text("UPDATE api_key SET scopes = :scopes WHERE id = :id"),
            {"scopes": json.dumps([key_type]), "id": key_id},
        )
    with op.batch_alter_table("api_key") as batch:
        batch.drop_column("type")
