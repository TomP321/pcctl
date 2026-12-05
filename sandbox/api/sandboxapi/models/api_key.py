"""Program credentials and their type."""

from enum import StrEnum

from sqlalchemy import JSON, BigInteger, Column, Enum
from sqlmodel import Field, SQLModel


class KeyType(StrEnum):
    """What a key opens."""

    mcp = "mcp"
    api = "api"


class ApiKey(SQLModel, table=True):
    """A program credential."""

    __tablename__ = "api_key"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    value: str = Field(unique=True)
    enabled: bool = True
    allowed_ips: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    type: KeyType = Field(
        default=KeyType.mcp,
        sa_column=Column(Enum(KeyType, native_enum=False, validate_strings=True, length=16), nullable=False),
    )
    created: int = Field(sa_type=BigInteger)
    last_used: int | None = Field(default=None, sa_type=BigInteger)

    def __str__(self) -> str:
        """Identify the row without exposing credentials."""
        return self.name
