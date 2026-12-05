"""Record administrative events in the caller's transaction."""

import time

from sqlmodel import Session


def record(session: Session, user: str, action: str, target: str, client_ip: str) -> None:
    """Append an audit record."""
    from .models.audit import Audit

    session.add(Audit(time=int(time.time()), user=user, action=action, target=target, client_ip=client_ip))
