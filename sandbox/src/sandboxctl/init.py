"""Render and initialize a deployment directory."""

from __future__ import annotations

import errno
import re
import socket
from pathlib import Path

from .account_folder import accounts_folder, own_accounts, stored_login
from .account_migration import convert_accounts, drop_login_lines
from .accounts import AGENTS, apply_accounts, choose_login
from .bundle import backend_on_path, bundle_files, default_prices, is_bundle_source, write_bundle
from .common import CliError, ask, interactive, out, write_file
from .compose_files import (
    LIST,
    OWN_SETTINGS,
    chosen_files,
    differs,
    file_defaults,
    is_loopback,
    known_defaults,
    listed_files,
    write_compose_files,
)
from .configuration import Configuration, host_identity
from .deployment import (
    KEY_RE,
    ApiKey,
    Deployment,
    data_path,
    deployment_from_dir,
    drop_env,
    edit_env,
    read_env,
    read_keys,
    write_keys,
)
from .engine import gpu_mode, project_dir, worker_limits
from .images import PUBLIC_IMAGE, pick_image
from .init_report import report
from .init_settings import DeploymentSettings, merge_options
from .layout_migration import migrate_layout
from .options import InitOptions


def host_tz() -> str:
    """Find the host time zone."""
    try:
        with Path("/etc/timezone").open(encoding="utf-8") as f:
            tz = f.read().strip()
        if tz:
            return tz
    except OSError:
        pass
    link = str(Path("/etc/localtime").resolve())
    return link.split("/zoneinfo/", 1)[1] if "/zoneinfo/" in link else "UTC"


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    """Check whether the host port is available."""
    for unused_family, addr in ((socket.AF_INET, host), (socket.AF_INET6, "::1")):
        try:
            with socket.create_connection((addr, port), timeout=0.5):
                return False
        except OSError:
            pass
    for fam, addr in ((socket.AF_INET, host), (socket.AF_INET6, "::1")):
        s = socket.socket(fam, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((addr, port))
        except OSError as e:
            if e.errno == errno.EADDRINUSE:
                return False
            continue
        finally:
            s.close()
    return True


def pick_port(preferred: int, fallback: int, taken: tuple[int, ...] = ()) -> int:
    """Find an available port starting with the preferred port."""
    for p in [preferred, *list(range(fallback, fallback + 100))]:
        if p not in taken and port_free(p):
            return p
    raise CliError(f"no free port found near {fallback}")


def resolve_settings(
    configuration: Configuration, args: InitOptions, d: Path, env: dict[str, str]
) -> DeploymentSettings:
    """Complete the options with .env, the defaults and free ports, and check them.

    Args:
        configuration: The program's settings.
        args: The options of init, completed in place.
        d: The deployment directory.
        env: Its .env.

    Returns:
        The settings of the deployment.
    """
    files = listed_files(d) if (d / "data" / LIST).is_file() else []
    merge_options(args, env, files)
    args.image = pick_image(args.image or PUBLIC_IMAGE, cuda=args.cuda, headless=args.headless)
    args.resolution = args.resolution or "1920x1080"
    args.gpu = args.gpu or args.cuda
    if args.local:
        args.domain = args.domain or "localhost"
        args.local_ca = True
        args.bind = args.bind or "127.0.0.1"
        if args.https_port is None:
            args.https_port = pick_port(443, 8443)
        if args.http_port is None:
            args.http_port = pick_port(80, 8080, taken=(args.https_port,))
    if not args.domain:
        raise CliError("set SERVER_NAME in .env (or use --domain or --local)")
    args.http_port = 80 if args.http_port is None else args.http_port
    args.https_port = 443 if args.https_port is None else args.https_port
    args.bind = args.bind or "0.0.0.0"
    args.tz = args.tz or host_tz()
    if not re.fullmatch(r"[A-Za-z0-9.-]+", args.domain):
        raise CliError("--domain must be a host name, e.g. sandbox.example.org (or localhost with --local-ca)")
    if not args.local_ca and (not args.email or "@" not in args.email):
        raise CliError(
            "set CERTBOT_EMAIL in .env or --email: Let's Encrypt wants a contact address (or use --local-ca for a test without "
            "a public name)"
        )
    name = args.name or (re.sub(r"[^a-z0-9_-]+", "-", d.name.lower()).strip("-_") or "sandbox")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", name):
        raise CliError(
            "--name: lower-case letters, digits, dashes and underscores only (it names the Docker Compose project)"
        )
    other = project_dir(configuration, name)
    if other and other.resolve() != d.resolve():
        raise CliError(f"the name '{name}' is already used by the sandbox in {other}: give this one another --name")
    return DeploymentSettings(
        name=name,
        image=args.image,
        domain=args.domain,
        resolution=args.resolution,
        timezone=args.tz,
        email=args.email or "nobody@example.org",
        staging=args.staging,
        local_ca=args.local_ca,
        bind=args.bind,
        http_port=args.http_port,
        https_port=args.https_port,
        identity=host_identity(env),
    )


def write_settings(deployment: Deployment, values: dict[str, str], files: list[str]) -> None:
    """Write .env: the deployment's own settings, and the others only where they differ from the compose files.

    Args:
        deployment: The deployment.
        values: Every setting init resolved.
        files: The deployment's compose files.
    """
    path = deployment.path / ".env"
    existing = read_env(deployment) if path.is_file() else {}
    defaults, known = file_defaults(deployment.path, files), known_defaults(deployment.path)
    wanted = {
        name: value
        for name, value in values.items()
        if name in OWN_SETTINGS or name in existing or differs(name, value, defaults, known)
    }
    if path.is_file():
        edit_env(deployment, wanted)
        # the list of compose files is in data/compose-files now: a COMPOSE_FILE would only mislead
        drop_env(deployment, ["COMPOSE_FILE"])
        return
    write_file(
        path,
        "# Written by sandboxctl init: settings of this deployment (no secrets here); the others: env.example.\n"
        + "".join(f"{name}={value}\n" for name, value in wanted.items()),
    )


def admin_key(configuration: Configuration, deployment: Deployment, before: dict[str, ApiKey]) -> None:
    """Make the key named admin the one in SANDBOX_API_KEY, when it is set.

    Args:
        configuration: The program's settings.
        deployment: The deployment.
        before: The keys before the bootstrap.
    """
    value = (configuration.environ.get("SANDBOX_API_KEY") or "").strip()
    if not value or before.get("admin") == ApiKey("admin", value):
        return
    keys = read_keys(deployment)
    keys["admin"] = ApiKey("admin", value)
    published = data_path(deployment.path) / "nginx/keys/api_keys.map"
    if not published.read_text(encoding="utf-8").startswith("# Written by sandboxapi:"):
        write_keys(deployment, keys)
    out("API key 'admin': the one in SANDBOX_API_KEY (.env)")


def cmd_init(configuration: Configuration, args: InitOptions) -> int:
    """Initialize the deployment directory."""
    deployment = deployment_from_dir(args.dir)
    d = deployment.path
    made = (d / "data" / LIST).is_file() or ((d / "compose.yaml").is_file() and not is_bundle_source(d))
    if made and not args.force:
        raise CliError(f"{d} already holds a deployment (use --force to rewrite its files; keys and accounts are kept)")
    if not (d / ".env").exists() and not args.local and not args.domain:
        write_file(d / ".env", bundle_files()["env.example"].decode("utf-8"))
        raise CliError(
            f"fill {d}/.env: SERVER_NAME and CERTBOT_EMAIL, or NGINX_USE_LOCAL_CA=1 with an IP or hostname without public DNS; run init again"
        )
    migrate_layout(d)
    env = read_env(deployment) if (d / ".env").exists() else {}
    identity = host_identity(env)
    env_key = (configuration.environ.get("SANDBOX_API_KEY") or "").strip()
    if env_key and not KEY_RE.fullmatch(env_key):
        raise CliError("SANDBOX_API_KEY: at least 24 characters of letters, digits, - and _")
    settings = resolve_settings(configuration, args, d, env)
    mode = gpu_mode(configuration) if args.gpu else None
    if args.gpu and mode is None:
        out(
            "Note: --gpu, but Docker shows no NVIDIA card (no NVIDIA runtime, no CDI device): install the NVIDIA "
            "Container Toolkit, then start the sandbox."
        )
    files = chosen_files(loopback=is_loopback(settings.bind), gpu=(mode or "nvidia") if args.gpu else None)
    d.mkdir(parents=True, exist_ok=True)
    write_bundle(d)
    overrides = {key: value for key, value in worker_limits(configuration).items() if not env.get(key)}
    write_settings(deployment, {**settings.environment(), **overrides}, files)
    write_compose_files(d, files)
    if not is_bundle_source(d):
        write_file(d / ".gitignore", "data/\nlocal-ca*.pem\n")
    before = read_keys(deployment)
    backend_on_path()
    from sandboxapi.bootstrap import Owner, bootstrap

    created = bootstrap(d / "data", Owner(identity.uid, identity.gid), default_prices(), env_key or None)
    admin_key(configuration, deployment, before)
    convert_accounts(d, identity)
    own_accounts(accounts_folder(d), identity)
    # a login already in accounts/ is kept unless --claude or --codex chooses again; an older .env may name one
    methods = {
        "claude": args.claude or (None if stored_login(d, "claude") else env.get("CLAUDE_LOGIN") or None),
        "codex": args.codex or (None if stored_login(d, "codex") else env.get("CODEX_LOGIN") or None),
    }
    chosen = [ag for ag in AGENTS if methods[ag] is not None or stored_login(d, ag) is None]
    pending = [p for p in (choose_login(configuration, deployment, ag, methods[ag]) for ag in chosen) if p]
    drop_login_lines(d)
    report(args, d, created, pending)
    if args.start or (
        interactive()
        and not args.no_start
        and ask("\nStart the sandbox now?", ["yes" + (" and log in" if pending else ""), "no, later"]) == 0
    ):
        return 0 if apply_accounts(configuration, d, pending) else 1
    return 0
