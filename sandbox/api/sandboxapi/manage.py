"""Management commands for deployment administrators."""

import argparse
import sys
import time

from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import col, delete, select

from .audit import record
from .configuration import settings
from .database import database
from .keys_sync import new_key, sync_keys, validate_key
from .models.api_key import ApiKey
from .models.user import LoginAttempt, LoginSession, User
from .security.passwords import hash_password


def main() -> int:
    """Execute an administrative command."""
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("password")
    keys = commands.add_parser("key")
    keys.add_argument("action", choices=["add", "remove", "revoke", "list", "sync"])
    keys.add_argument("name", nargs="?")
    keys.add_argument("--value")
    keys.add_argument("--rotate", action="store_true")
    keys.add_argument("--show", action="store_true")
    args = parser.parse_args()
    config = settings()
    db = database(config)
    try:
        with db.session() as session:
            if args.command == "password":
                user = session.exec(select(User).where(User.username == "admin")).one()
                password = sys.stdin.read().strip()
                if not password or len(password) > 1024:
                    raise ValueError("Invalid password length")
                user.password_hash = hash_password(password)
                user.enabled = True
                attempt = session.get(LoginAttempt, "admin")
                if attempt:
                    session.delete(attempt)
                session.execute(delete(LoginSession).where(col(LoginSession.user_id) == user.id))
                record(session, "manage", "user.changed", "admin", "")
                session.commit()
                return 0
            if args.action == "list":
                for key in session.exec(select(ApiKey).order_by(ApiKey.name)).all():
                    if key.name != "admin-ui":
                        value = key.value if args.show else key.value[:8] + "…" + key.value[-4:]
                        print(f"{key.name:24} {value}" + ("" if key.enabled else " (disabled)"))
                return 0
            name = args.name or "admin"
            if name.lower() == "admin-ui":
                raise ValueError("Protected key")
            existing = session.exec(select(ApiKey).where(func.lower(col(ApiKey.name)) == name.lower())).first()
            if args.action in {"add", "sync"}:
                if existing and not args.rotate and args.action != "sync":
                    raise ValueError("Key already exists")
                key = existing or ApiKey(name=name, value="", created=int(time.time()))
                previous_enabled = key.enabled
                key.value = args.value or new_key()
                key.enabled = True
                validate_key(key)
                session.add(key)
                record(
                    session,
                    "manage",
                    "key.created" if not existing else ("key.changed" if previous_enabled else "key.enabled"),
                    name,
                    "",
                )
                session.commit()
                session.refresh(key)
                sync_keys(config, session)
                print(f"API key '{name}':\n  {key.value}")
            else:
                if not existing:
                    raise ValueError("Unknown key")
                session.delete(existing)
                record(session, "manage", "key.revoked", name, "")
                session.commit()
                sync_keys(config, session)
                print(f"API key '{name}' revoked.")
    except ValueError as error:
        print(f"sandboxapi: {error}", file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError) as error:
        print(f"sandboxapi: administrative operation failed ({type(error).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
