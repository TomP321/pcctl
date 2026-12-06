"""The files a deployment folder shares with the repository's sandbox/: compose files, build contexts, sources."""

from __future__ import annotations

import sys
from pathlib import Path

# trees of the bundle that hold only generated files: what the bundle lacks is removed from them
SYNCED_TREES = ("docker", "api")


def checkout_folder() -> Path | None:
    """Locate the checkout's sandbox/ folder, the source of the bundle.

    Returns:
        The folder; None in the zipapp.
    """
    source = Path(__file__)
    return source.resolve().parents[2] if source.is_file() else None


def backend_on_path() -> None:
    """Make the backend's standard-library modules importable, from the checkout or the zipapp's api-source/."""
    folder = checkout_folder()
    entry = str(folder / "api") if folder else str(Path(sys.argv[0]) / "api-source")
    if entry not in sys.path:
        sys.path.append(entry)


def source_files(source: Path) -> dict[str, bytes]:
    """Read the backend's sources from a checkout.

    Args:
        source: The checkout's sandbox/api folder.

    Returns:
        The contents of each source file by its relative path.
    """
    files = {}
    for path in source.rglob("*"):
        parts = path.relative_to(source).parts
        skipped = any(
            part.startswith(".") or part in {"__pycache__", "tests", "build"} or part.endswith(".egg-info")
            for part in parts
        )
        if path.is_file() and not skipped:
            files["/".join(parts)] = path.read_bytes()
    return files


def checkout_bundle(folder: Path) -> dict[str, bytes]:
    """Read the bundle from the checkout's sandbox/ folder.

    Args:
        folder: The checkout's sandbox/ folder.

    Returns:
        The contents of each file by its path in a deployment folder.
    """
    files = {path.name: path.read_bytes() for path in sorted(folder.glob("compose*.yaml"))}
    files["env.example"] = (folder / "env.example").read_bytes()
    for path in sorted((folder / "docker").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            files[path.relative_to(folder).as_posix()] = path.read_bytes()
    files.update({"api/" + name: contents for name, contents in source_files(folder / "api").items()})
    files["image/share/prices.json"] = (folder / "image/share/prices.json").read_bytes()
    return files


def archive_bundle() -> dict[str, bytes]:
    """Read the bundle from the running zipapp: bundle/, api-source/ and prices.json.

    Returns:
        The contents of each file by its path in a deployment folder.
    """
    import zipfile

    places = (("bundle/", ""), ("api-source/", "api/"), ("prices.json", "image/share/prices.json"))
    files = {}
    with zipfile.ZipFile(sys.argv[0]) as archive:
        for name in archive.namelist():
            for prefix, target in places:
                if name.startswith(prefix) and not name.endswith("/"):
                    files[target + name[len(prefix) :]] = archive.read(name)
    return files


def bundle_files() -> dict[str, bytes]:
    """Read the bundle from where sandboxctl runs.

    Returns:
        The contents of each file by its path in a deployment folder.
    """
    folder = checkout_folder()
    return checkout_bundle(folder) if folder else archive_bundle()


def default_prices() -> str:
    """Read the image's default price table.

    Returns:
        Its JSON text.
    """
    return bundle_files()["image/share/prices.json"].decode("utf-8")


def is_bundle_source(d: Path) -> bool:
    """Tell whether a deployment folder is the sandbox/ folder of a clone of the repository.

    Args:
        d: The deployment directory.

    Returns:
        Whether d holds its own bundle under git, which sandboxctl must never rewrite or delete; also when the
        zipapp of another release manages the clone that deploy.sh made.
    """
    folder = checkout_folder()
    return (folder is not None and d.resolve() == folder) or (d / "src/sandboxctl/__init__.py").is_file()


def write_bundle(d: Path) -> bool:
    """Make a deployment folder hold the bundle: the same compose files and build contexts as sandbox/.

    Args:
        d: The deployment directory.

    Returns:
        Whether a file was written or removed.
    """
    if is_bundle_source(d):
        return False
    files = bundle_files()
    changed = False
    for name, contents in files.items():
        path = d / name
        if not path.is_file() or path.read_bytes() != contents:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
            changed = True
    for tree in SYNCED_TREES:
        for path in sorted((d / tree).rglob("*"), reverse=True):
            name = path.relative_to(d).as_posix()
            # the backups that former migrations kept next to the files they replaced stay
            if path.is_file() and name not in files and ".before-" not in path.name:
                path.unlink()
                changed = True
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    return changed
