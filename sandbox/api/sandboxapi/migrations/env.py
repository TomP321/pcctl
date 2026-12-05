"""Run Alembic migrations against the configured database."""

from alembic import context
from sqlmodel import SQLModel

from sandboxapi.configuration import settings
from sandboxapi.database import database
from sandboxapi.models import load_models


def run() -> None:
    """Apply migrations using a configured connection."""
    load_models()
    db = database(settings())
    with db.engine.connect() as connection:
        context.configure(connection=connection, target_metadata=SQLModel.metadata)
        with context.begin_transaction():
            context.run_migrations()


run()
