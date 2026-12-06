"""What init prints at the end: the files written, the accounts, how to start and reach the sandbox."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import TYPE_CHECKING

from .account_folder import stored_login
from .accounts import AGENTS
from .common import out
from .compose_files import LIST, command_line, deployment_settings, listed_files
from .connect import base_url
from .deployment import deployment_from_dir
from .options import InitOptions

if TYPE_CHECKING:
    from sandboxapi.bootstrap import Created


def report(args: InitOptions, d: Path, created: Created, pending: list[str]) -> None:
    """Print what init wrote and what comes next.

    Args:
        args: The resolved options of init.
        d: The deployment directory.
        created: The admin password and API key the bootstrap made, shown once.
        pending: The agents whose subscription login happens once the sandbox runs.
    """
    if not args.gpu:
        out(
            "Graphics card: not used (the default). Desktop and 3D are drawn by the CPU; add --gpu to give the "
            "sandbox the host's NVIDIA card."
            + (
                " The CUDA toolkit is there, but without --gpu it has no card to run on."
                if "cuda" in str(args.image).rpartition(":")[2]
                else ""
            )
        )
    if args.gpu and "cuda" not in str(args.image).rpartition(":")[2]:
        out(
            f"Note: --gpu with {args.image}: the card will be used by Blender and video encoding; for work that "
            "needs the CUDA toolkit use the -cuda image."
        )
    out(
        f"Deployment written to {d}\n"
        f"  {' + '.join(listed_files(d))} (listed in data/{LIST}), .env, docker/ and api/ (build contexts),\n"
        "  data/: secrets, keys, prices, accounts/, records/ (the monitor's copies, videos included), sessions/ (one\n"
        "  folder per MCP session) and log/ (service logs)\n"
    )
    env_now = deployment_settings(deployment_from_dir(str(d)))
    logins = {ag: stored_login(d, ag) or "" for ag in AGENTS}
    if any(logins.values()):
        out(
            "1. Accounts: "
            + ", ".join(f"{AGENTS[ag].title} {m or 'not chosen'}" for ag, m in logins.items())
            + (
                f" (the subscription login{'s' if len(pending) > 1 else ''} happen{'' if len(pending) > 1 else 's'} "
                "once the sandbox runs)"
                if pending
                else ""
            )
        )
    else:
        out(
            f"1. Accounts: none chosen yet; `sandboxctl login {shlex.quote(args.dir)}` asks how Claude Code and "
            "Codex log in (subscription or API key)."
        )
    if args.local_ca:
        where = "this machine only" if str(args.bind).startswith("127.") else f"{args.bind}"
        out(
            f"2. Test setup: https://{args.domain}"
            + ("" if args.https_port == 443 else f":{args.https_port}")
            + f", reachable from {where}; certificate from a local CA\n"
            "   (after the start, `sandboxctl connect` saves it as local-ca.pem and shows how clients trust it)."
        )
    else:
        out(
            f"2. DNS: point {args.domain} to this host; ports {args.http_port} and {args.https_port} must be "
            "reachable from the internet\n   (Let's Encrypt checks port 80)."
        )
    out(
        f"3. Start: cd {shlex.quote(str(d))} && {command_line(d)} up -d"
        + (f", then `sandboxctl login {shlex.quote(args.dir)}` for the subscription logins" if pending else "")
    )
    out(f"MCP: {base_url(env_now)}/mcp\nAdmin: {base_url(env_now)}/admin/")
    if created.api_key:
        out(
            f"\nAPI key 'admin' (shown once more with `sandboxctl key {shlex.quote(args.dir)} list --show`):\n"
            f"  {created.api_key}"
        )
    if created.admin_password:
        out(f"Admin username: admin\nPassword: {created.admin_password}")
    out(f"\nThen `sandboxctl connect {shlex.quote(args.dir)}` prints the commands for Claude Code and Codex.")
