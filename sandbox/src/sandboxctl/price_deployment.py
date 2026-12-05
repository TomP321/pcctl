"""Install and migrate the deployment-owned model price file."""

from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

from .common import CliError, out, write_file
from .configuration import HostIdentity, host_identity
from .deployment import deployment_from_dir, read_env
from .ownership import output_directory

PRICE_ENV = "      SANDBOX_PRICES: /etc/sandbox/pricing/prices.json\n"
PRICE_MOUNT = "      - ./pricing:/etc/sandbox/pricing:ro\n"
API_MOUNT = "      - ./pricing:/pricing\n"
API = re.compile(r"(?m)^  api:\n(?:[ \t]{4,}[^\n]*\n|\n(?=[ \t]{4,}))*")
MONITOR = re.compile(r"(?m)^  monitor:\n(?:[ \t]{4,}[^\n]*\n|\n(?=[ \t]{4,}))*")


def default_prices() -> str:
    """Read the image price table from the checkout or the zipapp."""
    import zipfile

    if zipfile.is_zipfile(sys.argv[0]):
        with zipfile.ZipFile(sys.argv[0]) as archive:
            return archive.read("prices.json").decode("utf-8")
    return (Path(__file__).resolve().parents[2] / "image/share/prices.json").read_text(encoding="utf-8")


def install_prices(directory: Path, identity: HostIdentity) -> bool:
    """Create the mounted price table and its deployment-root alias if missing."""
    path = directory / "prices.json"
    stored = directory / "pricing/prices.json"
    try:
        output_directory(stored.parent, identity)
        if path.is_symlink() and path.resolve() == stored.resolve() and stored.is_file():
            return False
        contents = (
            path.read_text(encoding="utf-8")
            if path.is_file()
            else (stored.read_text(encoding="utf-8") if stored.is_file() else default_prices())
        )
        if not stored.is_file() or stored.read_text(encoding="utf-8") != contents:
            with tempfile.TemporaryDirectory(dir=stored.parent) as staging:
                candidate = Path(staging) / stored.name
                write_file(candidate, contents)
                candidate.replace(stored)
        alias = directory / "pricing/prices.link"
        alias.unlink(missing_ok=True)
        alias.symlink_to("pricing/prices.json")
        alias.replace(path)
    except OSError as error:
        raise CliError(f"cannot install deployment prices in {directory}: {error}") from error
    return True


def migrate_prices(directory: Path) -> bool:
    """Add the price mounts to the generated services and repair directory ownership."""
    compose = directory / "compose.yaml"
    if not compose.is_file():
        return False
    original = compose.read_text(encoding="utf-8")
    monitor = MONITOR.search(original)
    if monitor is None:
        return False
    service = monitor.group()
    if "    environment:\n" not in service or "    volumes:\n" not in service:
        raise CliError(f"missing monitor environment or volumes in {compose}")
    updated = service
    if PRICE_ENV not in updated:
        updated = re.sub(r"(?m)^      SANDBOX_PRICES:.*\n", "", updated)
        updated = updated.replace("    environment:\n", "    environment:\n" + PRICE_ENV)
    updated = updated.replace("      - ./prices.json:/etc/sandbox/prices.json:ro\n", "")
    if PRICE_MOUNT not in updated:
        updated = updated.replace("    volumes:\n", "    volumes:\n" + PRICE_MOUNT)
    contents = original[: monitor.start()] + updated + original[monitor.end() :]
    api = API.search(contents)
    if api is not None and API_MOUNT not in api.group():
        if "    volumes:\n" not in api.group():
            raise CliError(f"missing API volumes in {compose}")
        block = api.group().replace("    volumes:\n", "    volumes:\n" + API_MOUNT)
        contents = contents[: api.start()] + block + contents[api.end() :]
    identity = host_identity(read_env(deployment_from_dir(str(directory))))
    installed = install_prices(directory, identity)
    if contents != original:
        backup = directory / "compose.yaml.before-prices"
        if not backup.exists():
            write_file(backup, original)
        write_file(compose, contents)
        out(f"Installed deployment prices in {directory} (previous Compose file: {backup.name}).")
        return True
    if installed:
        out(f"Installed deployment prices in {directory}.")
    return installed
