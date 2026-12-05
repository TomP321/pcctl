"""Workspace and archive routes of the monitor."""

from ..pcctl_api import GatewayHandler
from .context import Monitor
from .workspace import record_root, roots, send_workspace, summary, target
from .workspace_paths import directory, open_path
from .workspace_zip import send_zip, zip_name


def workspace_request(state: Monitor, handler: GatewayHandler, path: str) -> None:
    """Resolve requested workspace or archive only within a session's roots."""
    route, sid, *parts = path.removeprefix("/monitor/").split("/")
    try:
        record = record_root(state, sid)
        workspaces = roots(state, sid, record)
        if route == "sessions":
            return handler.answer(200, summary(workspaces))
        if route == "zip" and not parts:
            return send_zip(
                handler,
                [(record, "record"), *((root.path, "workspace/" + root.name) for root in workspaces)],
                f"session-{sid[:8]}.zip",
            )
        if not parts:
            raise ValueError("missing root")
        name, *relative = parts
        if route == "zip" and name == "record":
            folder = record
        else:
            folder = next(root.path for root in workspaces if root.name == name)
        selected = target(folder, "/".join(relative))
        if route == "workspace":
            return send_workspace(handler, selected)
        with open_path(selected) as fd:
            if not directory(fd):
                raise ValueError("not a directory")
        label = selected.name if any(relative) else name
        if not zip_name(label) or label.casefold() == "missing.txt":
            label = "folder"
        return send_zip(handler, [(selected, label)], label + ".zip")
    except (OSError, ValueError, StopIteration):
        return handler.refuse(404, "no such session or file")
