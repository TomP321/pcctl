"""Database engines and session factories."""

from dataclasses import dataclass

from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session

from .configuration import Settings


@dataclass(frozen=True)
class Database:
    """Database engines."""

    engine: Engine
    async_engine: AsyncEngine | None

    def session(self) -> Session:
        """Open a synchronous session."""
        return Session(self.engine)

    def async_sessions(self) -> async_sessionmaker[AsyncSession]:
        """Return the asynchronous session factory."""
        if self.async_engine is None:
            raise ValueError("asynchronous database unavailable")
        return async_sessionmaker(self.async_engine, expire_on_commit=False)


def database(config: Settings) -> Database:
    """Construct engines without connecting."""
    if isinstance(config.database, str) and config.database.startswith("sqlite"):
        return Database(
            create_engine(
                config.database, hide_parameters=True, connect_args={"check_same_thread": False}, poolclass=StaticPool
            ),
            None,
        )
    return Database(
        create_engine(config.database, hide_parameters=True, pool_pre_ping=True),
        create_async_engine(config.database, hide_parameters=True, pool_pre_ping=True),
    )
