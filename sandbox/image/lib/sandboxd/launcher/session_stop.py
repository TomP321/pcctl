"""Stop a session from the admin: its container and those of the tasks it asked for."""

import threading
import time
from functools import partial

from ..common import Document
from .containers import workers
from .context import Launcher
from .workers import SID_RE, load_state, save_state, stop


def stop_session(state: Launcher, sid: object) -> Document:
    """Stop every container of a session and refuse to start them again.

    Args:
        state: The launcher's state.
        sid: The session's identifier.

    Returns:
        The session and the workers being stopped.
    """
    if not isinstance(sid, str) or not SID_RE.match(sid):
        raise ValueError("session must be a session id (uuid)")
    own = "s-" + sid
    with state.lock:
        live = sorted(t for t in workers(state) if t and (t == own or load_state(state, t).session == sid))
        if not live:
            raise RuntimeError(f"the session {sid} has no running container of its own")
        save_state(state, own, load_state(state, own).refused_from(time.time()))
    for tid in live:
        threading.Thread(target=partial(stop, state), args=(tid, "stopped from the admin"), daemon=True).start()
    return {"session": sid, "stopping": live}
