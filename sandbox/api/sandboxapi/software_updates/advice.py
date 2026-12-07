"""Compare what the sandbox runs with what is published, and turn every difference into a suggestion."""

from __future__ import annotations

import shlex
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Any

from ..agent_accounts import DEFAULT_MODELS, TITLES
from .upstream import Upstream, newer, version_key

SUGGESTED_AGENTS = ("claude", "codex")
MANIFEST_KEYS = MappingProxyType(
    {"Claude Code": ("claude_code", "claude"), "Codex": ("codex", "codex"), "OpenCode": ("opencode", "opencode")}
)


@dataclass(frozen=True)
class Suggestion:
    """One update to make: what it is, why, and the command or the model change that makes it."""

    kind: str
    title: str
    detail: str
    agent: str | None = None
    model: str | None = None
    command: str | None = None


@dataclass(frozen=True)
class Component:
    """A piece of software, its installed version and the newest published one."""

    name: str
    installed: str | None
    available: str | None
    update: bool


def image_parts(image: str | None) -> tuple[str, str] | None:
    """Split a tag such as 1.8.0-cpu-headless into its version and its variant."""
    tag = image.split("@")[0].rsplit(":", 1)[1] if image and ":" in image.rsplit("/", 1)[-1] else ""
    version, dash, variant = tag.partition("-")
    return (version, variant) if version_key(version) and dash else None


def newest_image(image: str | None, tags: tuple[str, ...]) -> str | None:
    """Find the newest published tag of the running image's variant, such as 1.9.0-cpu for 1.8.0-cpu."""
    running = image_parts(image)
    if running is None:
        return None
    same = [tag for tag in tags if (parts := image_parts(f"x:{tag}")) and parts[1] == running[1]]
    best = max(same, key=lambda tag: version_key(tag.partition("-")[0]), default=None)
    return best if best and newer(best.partition("-")[0], running[0]) else None


def newest_in_major(versions: tuple[str, ...], installed: str | None) -> str | None:
    """Find the newest published version of the installed one's major version, or of any when none is installed."""
    major = version_key(installed)[:1]
    same = [version for version in versions if not major or version_key(version)[:1] == major]
    return max(same, key=version_key, default=None)


def compose_command(deployment: dict[str, Any], *steps: str) -> str:
    """Write the commands that update the deployment, with the -f files that started it when they are known."""
    folder = deployment.get("folder")
    files = deployment.get("compose_files") or []
    prefix = ["docker", "compose"]
    for path in files:
        name = str(path)
        prefix += ["-f", name.removeprefix(f"{folder}/") if folder else name]
    parts = [f"cd {shlex.quote(str(folder))}"] if folder else []
    parts += ["git pull", *(shlex.join([*prefix, *step.split()]) for step in steps)]
    return " && ".join(parts)


def software(report: dict[str, Any], deployment: dict[str, Any], upstream: Upstream) -> list[Component]:
    """List the image and the agents with their installed and published versions."""
    agents = report.get("agents") or {}
    claude = (agents.get("claude") or {}).get("version")
    codex = (agents.get("codex") or {}).get("version")
    opencode = (agents.get("opencode") or {}).get("version")
    opencode_published = newest_in_major(upstream.opencode, opencode)
    image = deployment.get("image")
    running = image_parts(image)
    published = newest_image(image, upstream.image_tags)
    return [
        Component("Sandbox image", image, published, published is not None),
        Component("Claude Code", claude, upstream.claude_latest, newer(upstream.claude_latest, claude)),
        Component("Codex", codex, upstream.codex, newer(upstream.codex, codex)),
        Component("OpenCode", opencode, opencode_published, newer(opencode_published, opencode)),
    ][0 if running else 1 :]


def model_suggestions(report: dict[str, Any], dismissed: dict[str, list[str]]) -> list[Suggestion]:
    """Suggest the models an agent offers above the one it uses, leaving out those the admin dismissed.

    Args:
        report: The sandbox's account report.
        dismissed: The models dismissed per agent.

    Returns:
        For Claude Code the extra models its account offers; for Codex those its catalog ranks higher;
        none for OpenCode, whose models are whatever its endpoint serves.
    """
    found: list[Suggestion] = []
    for agent, entry in (report.get("agents") or {}).items():
        if agent not in SUGGESTED_AGENTS or not isinstance(entry, dict):
            continue
        current = entry.get("model") or DEFAULT_MODELS[agent]
        offered = [model for model in entry.get("models") or [] if isinstance(model, dict) and model.get("model")]
        if agent == "codex":
            ranks = [model.get("priority") for model in offered if model["model"] == current]
            rank = ranks[0] if ranks and isinstance(ranks[0], int) else None
            offered = [
                model
                for model in offered
                if rank is not None and isinstance(model.get("priority"), int) and model["priority"] < rank
            ]
        for model in offered:
            name = str(model["model"])
            if name == current or name in dismissed.get(agent, []):
                continue
            about = model.get("description") or model.get("label") or name
            found.append(
                Suggestion(
                    "model",
                    f"{TITLES[agent]} offers {name}",
                    f"{about}. It uses {current} now.",
                    agent=agent,
                    model=name,
                )
            )
    return found


def suggestions(
    report: dict[str, Any], deployment: dict[str, Any], upstream: Upstream, dismissed: dict[str, list[str]]
) -> list[Suggestion]:
    """Turn every available update into a suggestion: a newer image first, then newer agents, then models."""
    found: list[Suggestion] = []
    components = software(report, deployment, upstream)
    image = next((item for item in components if item.name == "Sandbox image"), None)
    if image and image.update:
        found.append(
            Suggestion(
                "image",
                f"Sandbox image {image.available} is published",
                f"The sandbox runs {image.installed}. Pull the repository, then the image.",
                command=compose_command(deployment, "pull", "up -d"),
            )
        )
    for item in components:
        if item.name == "Sandbox image" or not item.update:
            continue
        key, agent = MANIFEST_KEYS[item.name]
        detail = (
            f"The sandbox has {item.installed}. A newer sandbox image will include it; to have it now, build the "
            f'image with "{key}": "{item.available}" in manifest.json and set SANDBOX_IMAGE in .env.'
        )
        found.append(
            Suggestion(
                "agent",
                f"{item.name} {item.available} is out",
                detail,
                agent=agent,
                command=f"cd {shlex.quote(str(deployment['folder']))} && python3 sandboxctl build"
                if deployment.get("folder")
                else "python3 sandboxctl build",
            )
        )
    return found + model_suggestions(report, dismissed)


def updates_document(
    report: dict[str, Any] | None,
    deployment: dict[str, Any],
    upstream: Upstream,
    dismissed: dict[str, list[str]],
    checked: str,
) -> dict[str, Any]:
    """Describe the updates for the admin.

    Args:
        report: The sandbox's account report, None when the sandbox did not give one.
        deployment: The image and Compose files of the sandbox.
        upstream: What is published.
        dismissed: The model suggestions dismissed per agent.
        checked: When upstream was read, in ISO 8601.

    Returns:
        {"checked", "software": [...], "suggestions": [...], "errors": [...]}.
    """
    errors = list(upstream.errors)
    if report is None:
        errors.append("The sandbox did not report its versions: is it running an image older than this admin?")
    shown = report or {}
    return {
        "checked": checked,
        "software": [asdict(item) for item in software(shown, deployment, upstream)],
        "suggestions": [asdict(item) for item in suggestions(shown, deployment, upstream, dismissed)],
        "errors": errors,
    }
