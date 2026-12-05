"""Read backend settings and secret files."""

import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import URL

from .pricing import SOURCE


@dataclass(frozen=True)
class Settings:
    """Backend settings."""

    database: str | URL
    secret: str
    admin_password: Path
    legacy_keys: Path
    gateway_keys: Path
    nginx_keys: Path
    monitor_url: str = "http://monitor:8766"
    session_seconds: int = 43200
    prices: Path = Path("/pricing/prices.json")
    prices_source: str = SOURCE


def settings() -> Settings:
    """Read the deployment settings once."""
    secrets = Path(os.environ.get("SANDBOX_SECRETS", "/run/sandbox"))
    return Settings(
        URL.create(
            "postgresql+psycopg",
            username="sandbox",
            password=(secrets / "postgres_password").read_text().strip(),
            host="postgres",
            database="sandbox",
        ),
        (secrets / "api_secret").read_text().strip(),
        secrets / "admin_password",
        secrets / "legacy_keys",
        Path("/gateway/api_keys"),
        Path("/nginx/api_keys.map"),
        prices=Path(os.environ.get("SANDBOX_PRICES", "/pricing/prices.json")),
        prices_source=os.environ.get("SANDBOX_PRICES_SOURCE", SOURCE),
    )
