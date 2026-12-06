"""The three files of the API keys a deployment starts with: in clear, for nginx, for the gateway (standard library)."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterator, Mapping

KEY_LIST = "secrets/api_keys"
KEY_MAP = "nginx/keys/api_keys.map"
KEY_DIGESTS = "secrets/gateway/api_keys"


def new_key() -> str:
    """Generate an API key.

    Returns:
        sbx_ and 43 URL-safe characters.
    """
    return "sbx_" + secrets.token_urlsafe(32)


def key_lines(text: str) -> Iterator[tuple[int, str, str]]:
    """Read the records of secrets/api_keys.

    Args:
        text: The file's contents.

    Returns:
        The line number, name and key of each record that is not a comment.
    """
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line and not line.startswith("#"):
            name, unused_separator, key = line.partition(":")
            yield number, name, key


def key_files(keys: Mapping[str, str]) -> dict[str, str]:
    """Render the three views of the API keys: in clear for the api's import, for nginx, for the gateway.

    Args:
        keys: The keys by name.

    Returns:
        The contents of each file by its path under data/.
    """
    names = sorted(keys)
    digests = {name: hashlib.sha256(keys[name].encode()).hexdigest() for name in names}
    return {
        KEY_LIST: "# name:key, managed by `sandboxctl key`. These keys open the sandbox: keep them private.\n"
        + "".join(f"{name}:{keys[name]}\n" for name in names),
        KEY_MAP: "# Written by sandboxctl: do not edit.\n" + "".join(f'"{keys[name]}" "{name}";\n' for name in names),
        KEY_DIGESTS: "# Written by sandboxctl: do not edit.\n"
        + "".join(f"{name}:sha256:{digests[name]}\n" for name in names),
    }
