"""Program credentials and their permissions."""

from sqlalchemy import JSON, BigInteger, Column
from sqlmodel import Field, SQLModel


class ApiKey(SQLModel, table=True):
    """A program credential."""

    __tablename__ = "api_key"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    value: str = Field(unique=True)
    enabled: bool = True
    allowed_ips: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    scopes: list[str] = Field(default_factory=lambda: ["mcp"], sa_column=Column(JSON, nullable=False))
    created: int = Field(sa_type=BigInteger)
    last_used: int | None = Field(default=None, sa_type=BigInteger)

    def __str__(self) -> str:
        """Identify the row without exposing credentials."""
        return self.name
