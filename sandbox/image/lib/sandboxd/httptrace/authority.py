"""The container's own certificate authority, and the certificates it signs for the hosts it stands in for."""

from __future__ import annotations

import ipaddress
import re
import secrets
import ssl
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

HOST_NAME = re.compile(r"[a-z0-9]([a-z0-9._-]{0,251}[a-z0-9])?|[0-9a-f:.]{2,45}")
SUBJECT = "/O=Sandbox request log/CN=Sandbox request log"
AUTHORITY_DAYS, HOST_DAYS, RENEW_AFTER_DAYS = 3650, 365, 300
EXTENSIONS = ("basicConstraints=critical,CA:TRUE", "keyUsage=critical,keyCertSign,cRLSign")


@dataclass(slots=True)
class Authority:
    """The authority's files and the server contexts already built, by host."""

    certificate: Path
    key: Path
    host_key: Path
    hosts: Path
    contexts: dict[str, ssl.SSLContext] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


def openssl(arguments: list[str], stdin: bytes | None = None) -> bytes:
    """Run openssl and return what it printed.

    Args:
        arguments: Its arguments.
        stdin: What it reads, if anything.

    Returns:
        Its standard output.
    """
    import subprocess

    done = subprocess.run(["openssl", *arguments], input=stdin, capture_output=True, timeout=30, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"openssl {arguments[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return done.stdout


def ensure_authority(folder: Path) -> Authority:
    """Open the authority in a folder, creating its key and certificate the first time.

    Args:
        folder: Where its files live.

    Returns:
        The authority.
    """
    authority = Authority(folder / "ca.pem", folder / "ca.key", folder / "host.key", folder / "hosts")
    authority.hosts.mkdir(mode=0o700, parents=True, exist_ok=True)
    curve = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]
    if not (authority.certificate.exists() and authority.key.exists()):
        extensions = [part for extension in EXTENSIONS for part in ("-addext", extension)]
        files = ["-keyout", str(authority.key), "-out", str(authority.certificate)]
        openssl(["req", "-x509", *curve, *files, "-days", str(AUTHORITY_DAYS), "-subj", SUBJECT, *extensions])
        authority.key.chmod(0o600)
    if not authority.host_key.exists():
        openssl(
            ["genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-out", str(authority.host_key)]
        )
        authority.host_key.chmod(0o600)
    return authority


def host_certificate(authority: Authority, host: str) -> Path:
    """Sign a certificate for a host, or find the one signed before.

    Args:
        authority: The authority.
        host: A name or an IP address, already checked against HOST_NAME.

    Returns:
        The certificate's file.
    """
    path = authority.hosts / f"{host.replace(':', '_')}.pem"
    try:
        if time.time() - path.stat().st_mtime < RENEW_AFTER_DAYS * 86400:
            return path
    except OSError:
        pass
    try:
        ipaddress.ip_address(host)
        name = f"IP:{host}"
    except ValueError:
        name = f"DNS:{host}"
    extensions = ["-addext", f"subjectAltName={name}", "-addext", "extendedKeyUsage=serverAuth"]
    asked = openssl(["req", "-new", "-key", str(authority.host_key), "-subj", f"/CN={host[:64]}", *extensions])
    signer = ["-CA", str(authority.certificate), "-CAkey", str(authority.key), "-days", str(HOST_DAYS)]
    serial = ["-set_serial", f"0x{secrets.token_hex(16)}", "-copy_extensions", "copy"]
    signed = openssl(["x509", "-req", *signer, *serial], asked)
    temporary = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    temporary.write_bytes(signed)
    temporary.replace(path)
    return path


def server_context(authority: Authority, host: str) -> ssl.SSLContext:
    """Build the TLS context that answers a client as a host, HTTP/1.1 only.

    Args:
        authority: The authority.
        host: The host the client asked for.

    Returns:
        The context, kept for the next connection to that host.
    """
    if not HOST_NAME.fullmatch(host):
        raise ValueError(f"{host[:80]!r} is not a host name")
    with authority.lock:
        found = authority.contexts.get(host)
    if found is not None:
        return found
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(host_certificate(authority, host)), str(authority.host_key))
    context.set_alpn_protocols(["http/1.1"])
    with authority.lock:
        authority.contexts[host] = context
    return context
