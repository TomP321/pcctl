"""Administrative audit records and initialization state."""

from sqlalchemy import BigInteger
from sqlmodel import Field, SQLModel


class Audit(SQLModel, table=True):
    """An administrative event."""

    id: int | None = Field(default=None, primary_key=True)
    time: int = Field(sa_type=BigInteger)
    user: str
    action: str
    target: str
    client_ip: str


class Initialization(SQLModel, table=True):
    """A completed initialization operation."""

    name: str = Field(primary_key=True)
