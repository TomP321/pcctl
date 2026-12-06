"""The Compose project the launcher belongs to: its main container, and the checkout of SANDBOX_DEV_SOURCE."""

import json
import posixpath
from typing import cast

from ..common import Document
from .context import Launcher, say

# the checkout's folders that SANDBOX_DEV_SOURCE mounts over the image's, and where
DEV_FOLDERS = (("pcctl", "/opt/pcctl/pcctl"), ("sandbox/image/lib/sandboxd", "/opt/sandbox/lib/sandboxd"))


def main_listing(state: Launcher) -> Document | None:
    """Find the main sandbox container in the engine's list of containers.

    Args:
        state: The launcher's state.

    Returns:
        Its entry, with Id and Labels; None when it is not running.
    """
    from urllib.parse import quote

    found = cast(
        list[Document] | None,
        state.docker(
            "GET",
            "/containers/json?filters="
            + quote(
                json.dumps(
                    {
                        "label": [
                            f"com.docker.compose.project={state.config.project}",
                            f"com.docker.compose.service={state.config.main_service}",
                        ]
                    }
                )
            ),
        ),
    )
    return found[0] if found else None


def main_container(state: Launcher) -> str | None:
    """Find the main sandbox container."""
    found = main_listing(state)
    return cast(str, found["Id"]) if found else None


def dev_mounts(state: Launcher) -> list[Document]:
    """Mount the checkout's code read-only over the image's, when SANDBOX_DEV_SOURCE names the checkout.

    Args:
        state: The launcher's state.

    Returns:
        The bind mounts; none when the setting is empty or its folder cannot be found.
    """
    source = state.config.dev_source
    if not source:
        return []
    if not posixpath.isabs(source):
        # a relative path is relative to the Compose project's folder, which Docker records on each container
        found = main_listing(state)
        labels = cast(dict[str, str], (found or {}).get("Labels") or {})
        folder = labels.get("com.docker.compose.project.working_dir")
        if not folder:
            say(f"SANDBOX_DEV_SOURCE={source}: no Compose project folder to resolve it against; code not mounted")
            return []
        source = posixpath.join(folder, source)
    source = posixpath.normpath(source)
    return [
        {"Type": "bind", "Source": posixpath.join(source, relative), "Target": target, "ReadOnly": True}
        for relative, target in DEV_FOLDERS
    ]
