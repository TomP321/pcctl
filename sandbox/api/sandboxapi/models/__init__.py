"""Register the database tables on demand."""


def load_models() -> None:
    """Register model modules using Python's idempotent import cache."""
    from importlib import import_module

    from sqlmodel import SQLModel

    if {
        "api_key",
        "audit",
        "initialization",
        "user",
        "loginsession",
        "loginattempt",
    } <= SQLModel.metadata.tables.keys():
        return

    for name in ("api_key", "audit", "user"):
        import_module(f"{__package__}.{name}")
