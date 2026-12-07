"""The versions published upstream: Claude Code's channels, Codex's and OpenCode's releases, the image's tags."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from threading import Lock
from typing import cast

import httpx

CLAUDE_RELEASES = "https://downloads.claude.ai/claude-code-releases"
CODEX_RELEASE = "https://api.github.com/repos/openai/codex/releases/latest"
OPENCODE_RELEASES = "https://api.github.com/repos/sst/opencode/releases?per_page=100"
OPENCODE_TAG = re.compile(r"v(\d+\.\d+\.\d+)")
IMAGE_TAGS = "https://hub.docker.com/v2/repositories/{repository}/tags?page_size=100&ordering=last_updated"
VERSION = re.compile(r"\d+(?:\.\d+)+")
MAX_AGE_S = 6 * 3600
RETRY_AFTER_S = 600


@dataclass(frozen=True)
class Upstream:
    """What was published, None where the source did not answer."""

    claude_stable: str | None = None
    claude_latest: str | None = None
    codex: str | None = None
    image_tags: tuple[str, ...] = ()
    errors: tuple[str, ...] = field(default_factory=tuple)
    opencode: tuple[str, ...] = ()


def version_key(text: str | None) -> tuple[int, ...]:
    """Order versions numerically: 2.1.40 after 2.1.4; an unreadable one first."""
    found = VERSION.search(text or "")
    return tuple(int(part) for part in found.group(0).split(".")) if found else ()


def newer(available: str | None, installed: str | None) -> bool:
    """Tell whether a published version is newer than the installed one; unknown ones never are."""
    return bool(available and installed and version_key(available) > version_key(installed))


def reason(error: Exception) -> str:
    """Say in a few words why a source did not answer."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"it answered {error.response.status_code}"
    return type(error).__name__


def plain_version(text: str) -> str | None:
    """Keep a bare version such as 2.1.337, refusing any other answer."""
    text = text.strip()
    return text if re.fullmatch(r"\d+\.\d+\.\d+", text) else None


def stable_versions(releases: object) -> tuple[str, ...]:
    """Keep the versions of the releases tagged vMAJOR.MINOR.PATCH that are neither drafts nor prereleases.

    Args:
        releases: The parsed answer of GitHub's list of releases.

    Returns:
        The versions without their v, in the order of the answer.
    """
    if not isinstance(releases, list):
        raise ValueError("the releases are not a list")
    found: list[str] = []
    for release in releases:
        if not isinstance(release, dict) or release.get("prerelease") or release.get("draft"):
            continue
        tag = OPENCODE_TAG.fullmatch(str(release.get("tag_name")))
        if tag:
            found.append(tag.group(1))
    return tuple(found)


def fetch(client: httpx.Client, image: str | None) -> Upstream:
    """Ask each source for its latest version; a source that fails becomes an error line, not a failure.

    Args:
        client: The HTTP client.
        image: The running image, such as owner/agent-sandbox:1.8.0-cpu, whose repository's tags are read.

    Returns:
        The published versions.
    """
    errors: list[str] = []
    found: dict[str, str | None] = {}
    for channel in ("stable", "latest"):
        try:
            response = client.get(f"{CLAUDE_RELEASES}/{channel}")
            response.raise_for_status()
            found[channel] = plain_version(response.text)
        except httpx.HTTPError as error:
            errors.append(f"Claude Code's {channel} channel did not answer: {reason(error)}.")
    codex = None
    try:
        response = client.get(CODEX_RELEASE, headers={"Accept": "application/vnd.github+json"})
        response.raise_for_status()
        tag = response.json().get("tag_name")
        codex = tag.removeprefix("rust-v") if isinstance(tag, str) else None
    except (httpx.HTTPError, ValueError, AttributeError) as error:
        errors.append(f"Codex's GitHub releases did not answer: {reason(error)}.")
    opencode: tuple[str, ...] = ()
    try:
        response = client.get(OPENCODE_RELEASES, headers={"Accept": "application/vnd.github+json"})
        response.raise_for_status()
        opencode = stable_versions(response.json())
    except (httpx.HTTPError, ValueError) as error:
        errors.append(f"OpenCode's GitHub releases did not answer: {reason(error)}.")
    tags: tuple[str, ...] = ()
    repository = image.split("@")[0].rsplit(":", 1)[0] if image and "/" in image else None
    if repository and repository.count("/") == 1:
        try:
            response = client.get(IMAGE_TAGS.format(repository=repository))
            response.raise_for_status()
            results = response.json().get("results")
            tags = tuple(
                str(entry["name"])
                for entry in results
                if isinstance(entry, dict) and isinstance(entry.get("name"), str)
            )
        except (httpx.HTTPError, ValueError, AttributeError, TypeError) as error:
            errors.append(f"The tags of {repository} on Docker Hub did not answer: {reason(error)}.")
    return Upstream(found.get("stable"), found.get("latest"), codex, tags, tuple(errors), opencode)


@dataclass
class UpstreamCache:
    """The last answer of the sources, kept for hours: GitHub limits unauthenticated clients."""

    upstream: Upstream | None = None
    checked: float = 0.0
    image: str | None = None
    lock: Lock = field(default_factory=Lock)


def cached(cache: UpstreamCache, client: httpx.Client, image: str | None, *, refresh: bool) -> tuple[Upstream, float]:
    """Return the cached answer of the sources, reading them again when it is old, asked, or about another image.

    Args:
        cache: The cache of the running api.
        client: The HTTP client.
        image: The running image.
        refresh: Read the sources even when the cache is fresh.

    Returns:
        What is published, and when it was read in epoch seconds.
    """
    with cache.lock:
        age = RETRY_AFTER_S if cache.upstream is None or cache.upstream.errors else MAX_AGE_S
        stale = time.time() - cache.checked > age
        if refresh or stale or cache.image != image:
            cache.upstream, cache.checked, cache.image = fetch(client, image), time.time(), image
        return cast(Upstream, cache.upstream), cache.checked
