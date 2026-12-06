"""Account selection and attachment."""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from .account_folder import change_accounts, stored_login
from .bundle import backend_on_path
from .common import CliError, ask, ask_text, interactive, out
from .compose_files import deployment_settings
from .configuration import Configuration, host_identity
from .deployment import Deployment, deployment_from_dir
from .engine import compose
from .layout_migration import migrate_layout
from .lifecycle import show_status, start
from .options import LoginOptions


@dataclass(frozen=True)
class Agent:
    """An agent and its login options."""

    title: str
    sub: str
    api: str
    key_var: str


AGENTS = MappingProxyType(
    {
        "claude": Agent(
            title="Claude Code",
            sub="Claude subscription (Pro/Max/Team)",
            api="Anthropic API key (billed per use)",
            key_var="ANTHROPIC_API_KEY",
        ),
        "codex": Agent(
            title="Codex",
            sub="ChatGPT subscription (Plus/Pro/Business)",
            api="OpenAI API key (billed per use)",
            key_var="OPENAI_API_KEY",
        ),
    }
)
LOGIN_METHODS = ("subscription", "api-key", "none")
METHOD_TITLES = MappingProxyType({"subscription": "subscription", "api-key": "API key", "none": "no account"})


def account_summary(deployment: Deployment, agent: str) -> str:
    """Describe how an agent logs in, from the deployment's accounts folder.

    Args:
        deployment: The deployment.
        agent: The agent's name, a key of AGENTS.

    Returns:
        The agent's title and its login method.
    """
    method = stored_login(deployment.path, agent) or ""
    return f"{AGENTS[agent].title}: {METHOD_TITLES.get(method, 'not chosen yet')}"


def choose_agents(deployment: Deployment) -> list[str]:
    """Ask which of the agents' accounts to set up again.

    Args:
        deployment: The deployment.

    Returns:
        The names of the agents chosen.
    """
    names = list(AGENTS)
    choice = ask(
        "\nWhich account do you want to set up again?",
        [account_summary(deployment, name) for name in names] + ["both"],
    )
    return names if choice == len(names) else [names[choice]]


def ask_key(configuration: Configuration, agent: str, key: str | None) -> str:
    """Find the API key of an agent: given, in the environment, or typed.

    Args:
        configuration: The program's settings.
        agent: The agent's name.
        key: The key given by the caller, if any.

    Returns:
        The key.
    """
    backend_on_path()
    from sandboxapi.agent_accounts import API_KEYS, PATTERNS

    a = AGENTS[agent]
    env_key = (configuration.environ.get(a.key_var) or "").strip()
    if not key and env_key:
        out(f"  {a.key_var}: taken from the environment (.env)")
        return env_key
    if key:
        return key
    if not interactive():
        raise CliError(f"--{agent} api-key: put the key in ${a.key_var} of this shell")
    return ask_text(f"  {a.key_var} (not shown while typed)", check=PATTERNS[API_KEYS[agent]], secret=True)


def ask_claude_token() -> str:
    """Ask for a long-lived Claude token, or none for a browser login.

    Returns:
        The token, empty for a browser login.
    """
    backend_on_path()
    from sandboxapi.agent_accounts import PATTERNS

    if not interactive():
        return ""
    out(
        "  Log in from the browser once the sandbox has started (a link and a code to paste), or paste\n"
        "  a long-lived token made with `claude setup-token` on a machine where you are logged in."
    )
    return ask_text(
        "  token (Enter: log in from the browser)",
        check=PATTERNS["claude_code_oauth_token"],
        secret=True,
        optional=True,
    )


def choose_login(
    configuration: Configuration, deployment: Deployment, agent: str, method: str | None = None, key: str | None = None
) -> str | None:
    """Choose and save an agent login method.

    Args:
        configuration: The program's settings.
        deployment: The deployment.
        agent: The agent's name.
        method: subscription, api-key or none; asked when None.
        key: The API key, when known.

    Returns:
        The agent when its subscription login is still to be done in the browser, else None.
    """
    backend_on_path()
    from sandboxapi.agent_accounts import API_KEYS, AccountChange, AgentChange, Login

    a = AGENTS[agent]
    if method is None:
        if not interactive():
            return None
        method = LOGIN_METHODS[
            ask(
                f"\n{a.title}: how does it log in?",
                [a.sub, a.api, "no account for it in this sandbox (a stored login is removed)"],
            )
        ]
    login = Login(method)
    secrets: dict[str, str | None] = {}
    pending: str | None = None
    if login is Login.API_KEY:
        secrets[API_KEYS[agent]] = ask_key(configuration, agent, key)
    elif login is Login.SUBSCRIPTION and agent == "claude":
        token = ask_claude_token()
        secrets["claude_code_oauth_token"] = token
        pending = None if token else "claude"
    elif login is Login.SUBSCRIPTION:
        if interactive():
            out("  Codex logs in once the sandbox has started: a link and a one-time code for your browser.")
        pending = "codex"
    change = AccountChange(agents={agent: AgentChange(login=login, secrets=secrets)})
    change_accounts(deployment.path, host_identity(deployment_settings(deployment)), change)
    return pending


def do_login(configuration: Configuration, d: Path, agent: str) -> bool:
    """Run the interactive subscription login."""
    a = AGENTS[agent]
    out(f"\n--- {a.title}: log in with your subscription " + "-" * 40)
    if agent == "claude":
        out("Open the link shown below in your browser, approve, then paste the code here.")
        cmd = ["exec", "-it", "-e", "BROWSER=false", "sandbox", "sandbox-run", "claude", "auth", "login", "--claudeai"]
    else:
        out("Open the link shown below in your browser and enter the code.")
        cmd = ["exec", "-it", "sandbox", "sandbox-run", "codex", "login", "--device-auth"]
    rc = compose(configuration, d, *cmd, interactive_io=True)
    out(
        f"{a.title}: "
        + (
            "logged in."
            if rc == 0
            else f"login not completed. Retry with: sandboxctl login {shlex.quote(str(d))} {agent}"
        )
    )
    return rc == 0


def sandbox_running(configuration: Configuration, d: Path) -> bool:
    """Check whether the sandbox service runs.

    Args:
        configuration: The program's settings.
        d: The deployment directory.

    Returns:
        Whether its container is running.
    """
    running = compose(configuration, d, "ps", "--status", "running", "--services", "sandbox")
    return running.returncode == 0 and "sandbox" in running.stdout.split()


def apply_accounts(configuration: Configuration, d: Path, pending: list[str]) -> bool:
    """Start the deployment, then run the subscription logins still to be done.

    Args:
        configuration: The program's settings.
        d: The deployment directory.
        pending: The agents whose browser login is to be done.

    Returns:
        Whether the deployment started.
    """
    if not start(configuration, d):
        return False
    for agent in pending:
        do_login(configuration, d, agent)
    show_status(configuration, d)
    return True


def cmd_login(configuration: Configuration, args: LoginOptions) -> int:
    """Dispatch the account login command."""
    deployment = deployment_from_dir(args.dir)
    d = deployment.path
    deployment_settings(deployment)
    if args.status:
        show_status(configuration, d)
        return 0
    if not args.method and not interactive():
        raise CliError("give --method subscription|api-key|none (or run it in a terminal to be asked)")
    migrated = migrate_layout(d)
    if args.agent:
        agents = [args.agent]
    elif args.method:
        agents = list(AGENTS)
    else:
        show_status(configuration, d)
        agents = choose_agents(deployment)
    pending = [p for p in (choose_login(configuration, deployment, ag, args.method) for ag in agents) if p]
    # new containers read the folder when they are created: a start is needed only for the Compose file or a login
    if migrated or (pending and not sandbox_running(configuration, d)):
        apply_accounts(configuration, d, pending)
        return 0
    for agent in pending:
        do_login(configuration, d, agent)
    show_status(configuration, d)
    return 0
