"""The model suggestions the admin dismissed, kept in the accounts folder."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

FILE = "dismissed-models.json"


def read_dismissed(folder: Path) -> dict[str, list[str]]:
    """Read the dismissed models per agent; a missing or damaged file dismisses none."""
    try:
        with (folder / FILE).open(encoding="utf-8") as stream:
            document = json.load(stream)
    except (OSError, ValueError):
        return {}
    if not isinstance(document, dict):
        return {}
    return {
        str(agent): [str(model) for model in models if isinstance(model, str)]
        for agent, models in document.items()
        if isinstance(models, list)
    }


def dismiss(folder: Path, agent: str, model: str) -> dict[str, list[str]]:
    """Add a model to an agent's dismissed ones.

    Args:
        folder: The accounts folder.
        agent: An agent that gets model suggestions.
        model: The model no longer to suggest.

    Returns:
        The dismissed models per agent.
    """
    dismissed = read_dismissed(folder)
    if model not in dismissed.setdefault(agent, []):
        dismissed[agent].append(model)
    folder.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=folder, prefix=".dismissed-")
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(dismissed, stream, indent=2, sort_keys=True)
        stream.write("\n")
    Path(name).chmod(0o644)
    Path(name).replace(folder / FILE)
    return dismissed
