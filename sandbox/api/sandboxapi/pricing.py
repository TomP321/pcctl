"""Refresh the estimated model prices from a public price list."""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SOURCE = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
FIELDS = (
    ("input", "input_cost_per_token"),
    ("output", "output_cost_per_token"),
    ("cache_read", "cache_read_input_token_cost"),
    ("cache_write_5m", "cache_creation_input_token_cost"),
    ("cache_write_1h", "cache_creation_input_token_cost_above_1hr"),
)


def read_source(source: str) -> dict[str, Any]:
    """Read a local or HTTP JSON price list."""
    from http.client import HTTPException
    from urllib.request import urlopen

    try:
        if source.startswith(("https://", "http://")):
            with urlopen(source, timeout=60) as response:
                raw = response.read()
        else:
            raw = Path(source).read_bytes()
        document = json.loads(raw)
        if not isinstance(document, dict):
            raise ValueError("expected a JSON object")
        return document
    except (OSError, ValueError, HTTPException, RecursionError) as error:
        reason = " ".join(str(error).splitlines())
        raise PricingError(f"cannot read prices from {source}: {reason}") from error


def select_prices(source: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Select first-party language models and convert USD per token to USD per million."""
    selected = {}
    for name, entry in source.items():
        if not name.startswith(("claude-", "gpt-")) or "/" in name or not isinstance(entry, dict):
            continue
        if entry.get("litellm_provider") not in ("anthropic", "openai") or entry.get("mode") not in (
            "chat",
            "responses",
        ):
            continue
        prices = {}
        for field, original in FIELDS:
            value = entry.get(original)
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and 0 <= value <= sys.float_info.max / 1e6
            ):
                rate = value * 1e6
                if math.isfinite(rate):
                    prices[field] = round(rate, 6)
        if "input" in prices and "output" in prices:
            selected[name] = prices
    return selected


class PricingError(Exception):
    """A price table could not be refreshed."""


class PricingBusy(PricingError):
    """Another update holds the directory lock."""


@dataclass(frozen=True)
class AddedModel:
    """A model and its new rates."""

    model: str
    prices: dict[str, float]


@dataclass(frozen=True)
class ChangedModel:
    """A model and its changed fields."""

    model: str
    fields: dict[str, tuple[float | None, float | None]]


@dataclass(frozen=True)
class PriceReport:
    """The proposed or applied changes to a price table."""

    changed: bool
    updated: str | None
    added: tuple[AddedModel, ...]
    changed_models: tuple[ChangedModel, ...]
    kept: tuple[str, ...]


def read_table(path: Path) -> dict[str, Any]:
    """Read and validate the deployment price table."""
    table = read_source(str(path))
    for name, prices in table.items():
        if name == "_about":
            continue
        if not isinstance(prices, dict) or any(
            value is not None
            and (not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= sys.float_info.max)
            for value in prices.values()
        ):
            raise PricingError(f"invalid model price table in {path}")
    return table


def updated_date(table: dict[str, Any]) -> str | None:
    """Extract the UTC date from the table's description."""
    match = re.search(r"\b(?:updated|as of) (\d{4}-\d{2}-\d{2})\b", str(table.get("_about", "")))
    return match.group(1) if match else None


def merge_prices(
    old: dict[str, Any], selected: dict[str, dict[str, float]], source: str
) -> tuple[dict[str, Any], PriceReport]:
    """Merge source models, retaining unmatched models and reporting each difference."""
    added = []
    changed = []
    kept = []
    for name in sorted((old.keys() | selected.keys()) - {"_about"}):
        if name not in old:
            added.append(AddedModel(name, selected[name]))
        elif name in selected and old[name] != selected[name]:
            before, after = old[name], selected[name]
            differences = {
                field: (before.get(field), after.get(field))
                for field in sorted(before.keys() | after.keys())
                if before.get(field) != after.get(field)
            }
            changed.append(ChangedModel(name, differences))
        else:
            kept.append(name)
    merged = {**old, **selected}
    source_url = source if source.startswith(("https://", "http://")) else SOURCE
    source_note = f"LiteLLM ({source_url})"
    if merged != old or source_note not in str(old.get("_about", "")) or updated_date(old) is None:
        merged["_about"] = (
            f"USD per million tokens, estimated API rates from {source_note}; updated "
            f"{datetime.now(UTC).date().isoformat()} (UTC). "
            "Models absent from the source retain their previous prices. "
            "A model is matched by the longest key its id starts with."
        )
    return merged, PriceReport(merged != old, updated_date(merged), tuple(added), tuple(changed), tuple(kept))


def atomic_write(path: Path, contents: str) -> None:
    """Replace a price file atomically with mode 0644."""
    path = path.resolve()
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), 0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def refresh(path: Path, source: str, *, dry_run: bool = False) -> PriceReport:
    """Read, merge and publish prices under a lock shared with manage."""
    try:
        directory = os.open(path.resolve().parent, os.O_RDONLY)
        try:
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise PricingBusy("A price update is already running") from error
            old = read_table(path)
            selected = select_prices(read_source(source))
            if not selected:
                raise PricingError(f"no first-party model prices found in {source}")
            merged, report = merge_prices(old, selected, source)
            if report.changed and not dry_run:
                atomic_write(path, json.dumps(merged, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
            return report
        finally:
            os.close(directory)
    except OSError as error:
        raise PricingError(f"cannot update {path}: {error}") from error


def print_report(report: PriceReport, path: Path, *, dry_run: bool) -> None:
    """Print model differences, totals and the file outcome."""
    lines = {model.model: f"Added {model.model}: {model.prices}" for model in report.added}
    for model in report.changed_models:
        differences = ", ".join(f"{field}: {before} → {after}" for field, (before, after) in model.fields.items())
        lines[model.model] = f"Changed {model.model}: {differences}"
    lines.update({name: f"Kept {name}" for name in report.kept})
    for name in sorted(lines):
        print(lines[name])
    print(f"Total: {len(report.added)} added, {len(report.changed_models)} changed, {len(report.kept)} kept.")
    action = "Unchanged:" if not report.changed else "Dry run: would update" if dry_run else "Updated"
    print(f"{action} {path}")


def main() -> int:
    """Refresh the image's default prices without importing API dependencies."""
    parser = argparse.ArgumentParser(description="Refresh model prices")
    parser.add_argument("path", type=Path)
    parser.add_argument("--source", default=SOURCE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        print_report(refresh(args.path, args.source, dry_run=args.dry_run), args.path, dry_run=args.dry_run)
    except PricingError as error:
        print(f"sandboxapi: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
