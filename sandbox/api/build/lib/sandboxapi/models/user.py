"""Users, browser sessions and login throttling."""

from sqlalchemy import BigInteger
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    """An administrative user."""

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True)
    password_hash: str
    enabled: bool = True
    created: int = Field(sa_type=BigInteger)
    last_login: int | None = Field(default=None, sa_type=BigInteger)

    def __str__(self) -> str:
        """Identify the row without exposing credentials."""
        return self.username


class LoginSession(SQLModel, table=True):
    """A revocable browser session."""

    id: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    expires: int = Field(sa_type=BigInteger)


class LoginAttempt(SQLModel, table=True):
    """The failure window for a username."""

    username: str = Field(primary_key=True)
    failures: int
    until: int = Field(sa_type=BigInteger)
