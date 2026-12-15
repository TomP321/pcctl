"""The names given to sessions in the admin, one file in each session's folder."""

import json
import os
from pathlib import Path

from ..common import Document, atomic_json
from .context import Monitor
from .deletions import valid_session
from .models import SessionRefusal
from .workspace_paths import directory, open_path

NAME_FILE = "name.json"
NAME_MAX = 80
BODY_MAX = 4096


def session_name(folder: Path) -> Document:
    """Read a session's name as a field of its listing, absent when it has none."""
    try:
        with open_path(folder / NAME_FILE) as fd:
            if directory(fd):
                return {}
            with os.fdopen(os.dup(fd), encoding="utf-8") as stream:
                name = json.loads(stream.read(BODY_MAX))["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return {"name": name} if isinstance(name, str) and name else {}


def rename_session(state: Monitor, sid: str, key: str, body: bytes) -> Document:
    """Give a session a name, or take it away.

    Args:
        state: The monitor's state.
        sid: The session's identifier.
        key: The name of the API key that asks.
        body: The JSON document `{"name": text}`; an empty text removes the name.

    Returns:
        The session and its name, null without one.
    """
    if key not in state.config.admin_keys:
        raise SessionRefusal(403, "this key cannot rename sessions")
    if not valid_session(sid):
        raise SessionRefusal(400, "bad session id")
    try:
        doc = json.loads(body)
    except ValueError as error:
        raise SessionRefusal(400, "the body must be a JSON object") from error
    given = doc.get("name") if isinstance(doc, dict) else None
    if not isinstance(given, str):
        raise SessionRefusal(400, "the name must be a text")
    name = given.strip()
    if len(name) > NAME_MAX or not name.isprintable():
        raise SessionRefusal(400, f"the name must be one line of at most {NAME_MAX} characters")
    folder = Path(state.config.sessions) / sid
    if sid in state.deleted or folder.is_symlink() or not (folder / "session.json").is_file():
        raise SessionRefusal(404, "no such session")
    try:
        if name:
            atomic_json(folder / NAME_FILE, {"name": name})
        else:
            (folder / NAME_FILE).unlink(missing_ok=True)
    except OSError as error:
        raise SessionRefusal(500, f"cannot write the session's name ({error.strerror})") from error
    return {"session": sid, "name": name or None}
