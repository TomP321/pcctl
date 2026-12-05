"""Management commands for deployment administrators."""

import argparse
import secrets
import sys

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, select

from .accounts import create_user, delete_user, find_user, set_enabled, set_password
from .configuration import Settings, settings
from .credentials import INTERNAL, KeyChanges, change_key, create_key, find_key, revoke_key, set_value
from .database import database
from .errors import AdminError
from .models.api_key import ApiKey, KeyType
from .models.user import User
from .price_updates import update_prices
from .pricing import print_report

ACTOR = "manage"


def parser() -> argparse.ArgumentParser:
    """Describe the commands.

    Returns:
        The argument parser of every command.
    """
    commands = argparse.ArgumentParser(prog="manage", description="Manage the users and API keys of the sandbox.")
    groups = commands.add_subparsers(dest="group", required=True)
    groups.add_parser("password", help="set the password of the user admin, read from standard input")
    users = groups.add_parser("user", help="manage the users of the admin")
    users.add_argument("action", choices=["add", "list", "password", "enable", "disable", "remove"])
    users.add_argument("name", nargs="?")
    users.add_argument("--password-stdin", action="store_true", help="read the password instead of generating one")
    keys = groups.add_parser("key", help="manage the API keys")
    keys.add_argument("action", choices=["add", "list", "enable", "disable", "remove", "revoke", "sync"])
    keys.add_argument("name", nargs="?")
    keys.add_argument("--type", choices=[kind.value for kind in KeyType], default=KeyType.mcp.value)
    keys.add_argument("--ip", action="append", default=[], help="an allowed address or network; repeatable")
    keys.add_argument("--value", help="the key's value instead of a generated one")
    keys.add_argument("--rotate", action="store_true", help="give an existing key a new value")
    keys.add_argument("--show", action="store_true", help="list the full values")
    prices = groups.add_parser("prices", help="refresh estimated model prices")
    prices.add_argument("--dry-run", action="store_true")
    prices.add_argument("--source", metavar="URL_OR_FILE")
    return commands


def new_password(*, read: bool) -> str:
    """Read a password from standard input, or generate one and print it.

    Args:
        read: Whether to read it.

    Returns:
        The password.
    """
    if read:
        return sys.stdin.read().strip()
    password = secrets.token_urlsafe(18)
    print(f"Password: {password}")
    return password


def user_command(session: Session, args: argparse.Namespace) -> None:
    """Run a user command.

    Args:
        session: The open database session.
        args: The parsed command line.
    """
    if args.action == "list":
        for user in session.exec(select(User).order_by(col(User.username))).all():
            print(f"{user.username:24} " + ("enabled" if user.enabled else "disabled"))
        return
    if not args.name:
        raise AdminError(422, f"user {args.action} needs a user name")
    if args.action == "add":
        create_user(session, args.name, new_password(read=args.password_stdin), ACTOR, "")
        print(f"User {args.name} created.")
        return
    user = find_user(session, username=args.name)
    if args.action == "password":
        set_password(session, user, new_password(read=args.password_stdin), None, ACTOR, "")
    elif args.action in {"enable", "disable"}:
        set_enabled(session, user, enabled=args.action == "enable", caller=None, actor=ACTOR, ip="")
    else:
        delete_user(session, user, None, ACTOR, "")
    print(f"User {args.name}: {args.action} done.")


def key_command(config: Settings, session: Session, args: argparse.Namespace) -> None:
    """Run a key command.

    Args:
        config: The service settings.
        session: The open database session.
        args: The parsed command line.
    """
    if args.action == "list":
        for key in session.exec(select(ApiKey).order_by(col(ApiKey.name))).all():
            if key.name != INTERNAL:
                value = key.value if args.show else key.value[:8] + "…" + key.value[-4:]
                print(f"{key.name:24} {key.type:4} {value}" + ("" if key.enabled else " (disabled)"))
        return
    name = args.name or "admin"
    if args.action in {"add", "sync"}:
        existing = session.exec(select(ApiKey).where(ApiKey.name == name)).first()
        if existing is None:
            key = create_key(config, session, name, KeyType(args.type), args.ip, ACTOR, "", args.value)
        elif args.rotate or args.action == "sync":
            key = set_value(config, session, find_key(session, name=name), args.value, ACTOR, "")
        else:
            raise AdminError(409, f"A key named {name} exists: use --rotate for a new value")
        print(f"API key '{name}' ({key.type}):\n  {key.value}")
        return
    key = find_key(session, name=name)
    if args.action in {"enable", "disable"}:
        change_key(config, session, key, KeyChanges(enabled=args.action == "enable"), ACTOR, "")
        print(f"API key '{name}' {args.action}d.")
    else:
        revoke_key(config, session, key, ACTOR, "")
        print(f"API key '{name}' revoked.")


def main() -> int:
    """Run one management command.

    Returns:
        The exit status: 0 on success, 1 on a refused or failed command.
    """
    args = parser().parse_args()
    config = settings()
    db = database(config)
    try:
        with db.session() as session:
            if args.group == "password":
                admin = find_user(session, username="admin")
                set_password(session, admin, sys.stdin.read().strip(), None, ACTOR, "")
                set_enabled(session, admin, enabled=True, caller=None, actor=ACTOR, ip="")
            elif args.group == "user":
                user_command(session, args)
            elif args.group == "prices":
                report = update_prices(config, session, ACTOR, "", source=args.source, dry_run=args.dry_run)
                print_report(report, config.prices, dry_run=args.dry_run)
            else:
                key_command(config, session, args)
    except AdminError as error:
        print(f"sandboxapi: {error}", file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError) as error:
        print(f"sandboxapi: administrative operation failed ({type(error).__name__})", file=sys.stderr)
        return 1
    finally:
        db.engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
