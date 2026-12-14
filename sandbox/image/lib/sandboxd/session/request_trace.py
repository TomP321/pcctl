"""Send the session's programs through the request recorder and make them trust its authority."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..httptrace.authority import ensure_authority
from ..httptrace.configuration import Config as TraceConfig
from ..httptrace.configuration import enabled
from .context import Session, say

TRUSTED = Path("/usr/local/share/ca-certificates/sandbox-httptrace.crt")
BUNDLE = "/etc/ssl/certs/ca-certificates.crt"
FIREFOX_POLICIES = Path("/etc/firefox/policies/policies.json")
LOCAL = ("localhost", "127.0.0.1", "::1")
BUNDLE_VARIABLES = ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "AWS_CA_BUNDLE")
SUDO_TIMEOUT_S = 120


def as_root(arguments: list[str]) -> bool:
    """Run a command as root without asking for a password.

    Args:
        arguments: The command.

    Returns:
        True when it ran and ended well.
    """
    try:
        done = subprocess.run(["sudo", "-n", *arguments], capture_output=True, timeout=SUDO_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def trust(certificate: Path) -> bool:
    """Add the recorder's authority to the system's trusted certificates.

    Args:
        certificate: The authority's certificate.

    Returns:
        True when the system bundle holds it.
    """
    try:
        if TRUSTED.read_bytes() == certificate.read_bytes() and Path(BUNDLE).stat().st_mtime >= TRUSTED.stat().st_mtime:
            return True
    except OSError:
        pass
    return as_root(["install", "-m", "644", str(certificate), str(TRUSTED)]) and as_root(["update-ca-certificates"])


def set_firefox(certificate: Path, proxy: str) -> bool:
    """Write Firefox's policy: the authority is trusted and pages go through the recorder.

    Args:
        certificate: The authority's certificate.
        proxy: The recorder's host:port.

    Returns:
        True when the policy file holds both.
    """
    try:
        stored = json.loads(FIREFOX_POLICIES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stored = {}
    found = stored.get("policies") if isinstance(stored, dict) else None
    policies: dict[str, Any] = found if isinstance(found, dict) else {}
    wanted = {
        **policies,
        "Certificates": {**(policies.get("Certificates") or {}), "Install": [str(certificate)]},
        "Proxy": {
            "Mode": "manual",
            "HTTPProxy": proxy,
            "UseHTTPProxyForAllProtocols": True,
            "Passthrough": ", ".join(LOCAL),
        },
    }
    if wanted == policies:
        return True
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as temporary:
        json.dump({"policies": wanted}, temporary, indent=2)
        temporary.flush()
        return as_root(["install", "-D", "-m", "644", temporary.name, str(FIREFOX_POLICIES)])


def inside_hosts(environ: dict[str, str]) -> list[str]:
    """List the hosts that must not go through the recorder: this machine and the deployment's own services.

    Args:
        environ: The environment, whose http URLs with a one-word host name those services.

    Returns:
        The names for NO_PROXY.
    """
    names = list(LOCAL)
    for value in environ.values():
        if not value.startswith(("http://", "https://")):
            continue
        host = urlsplit(value).hostname or ""
        if host and "." not in host and host not in names:
            names.append(host)
    return names


def route_requests(state: Session) -> bool:
    """Prepare the recorder's authority and point the session's environment at the recorder.

    Args:
        state: The session's state, whose session_env takes the proxy and certificate variables.

    Returns:
        True when the session's programs go through the recorder, so it must be started.
    """
    if not enabled(os.environ) or shutil.which("sandbox-httptrace") is None:
        return False
    config = TraceConfig.from_env()
    try:
        certificate = ensure_authority(config.folder).certificate
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        say(state, f"requests are not recorded: the recorder's authority could not be made ({error})")
        return False
    if not trust(certificate):
        say(state, f"requests are not recorded: {certificate} could not be added to the system's certificates")
        return False
    proxy = f"{config.listen[0]}:{config.listen[1]}"
    if shutil.which("firefox") and not set_firefox(certificate, proxy):
        say(state, f"Firefox's requests are not recorded: {FIREFOX_POLICIES} could not be written")
    inside = ",".join(inside_hosts(dict(os.environ)))
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        state.session_env[name] = f"http://{proxy}"
    state.session_env.update(
        NO_PROXY=inside, no_proxy=inside, NODE_EXTRA_CA_CERTS=str(certificate), NODE_USE_ENV_PROXY="1"
    )
    state.session_env.update(dict.fromkeys(BUNDLE_VARIABLES, BUNDLE))
    return True
