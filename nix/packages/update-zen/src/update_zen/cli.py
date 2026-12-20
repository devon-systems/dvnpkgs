"""Parse command-line arguments and report the pin update."""

import argparse
import json
import os
from pathlib import Path

import httpx

from update_zen.models import SourcePin
from update_zen.updater import build_report, fetch_next_pin, write_pin


def _run_update(arguments: argparse.Namespace, token: str | None) -> None:
    current = SourcePin.model_validate_json(arguments.sources.read_bytes())
    with httpx.Client(
        timeout=httpx.Timeout(60, connect=10),
        follow_redirects=True,
        headers={"User-Agent": "update-zen"},
    ) as client:
        result = fetch_next_pin(client, current, token)
    updated = result.pin
    if arguments.check:
        print(updated.model_dump_json(by_alias=True, indent=2))
        return
    if updated == current:
        print(f"Zen {current.version} is current")
    else:
        write_pin(arguments.sources, updated)
        print(
            f"Updated Zen {current.version} -> {updated.version}, "
            f"Firefox {updated.firefox_version}"
        )
    if arguments.report is not None:
        arguments.report.write_text(
            json.dumps(build_report(current, updated, result.release)) + "\n",
            encoding="utf-8",
        )


def main() -> None:
    """Validate a release, optionally write its pin, and report failures."""
    parser = argparse.ArgumentParser(description="Update Zen's source pin.")
    parser.add_argument(
        "--sources",
        type=Path,
        default=Path("nix/packages/zen-browser/sources.json"),
        help="Pin file to update, relative to the current directory",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate the next release without changing the pin",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Write pin changes and upstream release notes as JSON",
    )
    arguments = parser.parse_args()
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    try:
        _run_update(arguments, token)
    except (OSError, ValueError, httpx.HTTPError) as error:
        message = str(error) or type(error).__name__
        parser.exit(1, f"update-zen: {message}\n")
