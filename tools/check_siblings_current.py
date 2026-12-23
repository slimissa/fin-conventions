#!/usr/bin/env python3
"""Fail when a newer release of a sibling registry has different codes.

For each registry in vendor_snapshots.SIBLINGS, finds the highest vX.Y.Z tag with git ls-remote.
When it is newer than the pinned version, fetches that release, extracts its codes the way
vendor_snapshots.py does, and compares them with the committed snapshot. Writes nothing.

  same codes       prints a WARNING with both versions; exit code 0
  different codes  exits 1, and lists what was added, removed or changed, at most LIMIT per
                   registry, then how many more there are

Also exits 1 when the pinned tag no longer exists upstream. Exits 2 when a registry cannot be
reached, has no release tag, or publishes a file with an unknown structure.

This check runs in the daily workflow and not in `make gate`, because a sibling's release must
not turn a push red. To update a snapshot: change the pin in tools/vendor_snapshots.py, then run
python3 tools/vendor_snapshots.py --write --date YYYY-MM-DD.

Usage:
  python3 tools/check_siblings_current.py
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from common import DEFAULT_ROOT, CannotRun, Report, argument_parser, load_json, run_git
from vendor_snapshots import SIBLINGS, Fetch, Sibling, build, fetch_url

LIMIT = 20
HOW_TO_UPDATE = (
    "to update, change the pin in tools/vendor_snapshots.py and run "
    "python3 tools/vendor_snapshots.py --write --date YYYY-MM-DD"
)

Version = tuple[int, int, int]
ListTags = Callable[[Sibling], str]


def remote_tags(sibling: Sibling) -> str:
    """What git ls-remote prints for one registry."""
    url = f"https://github.com/slimissa/{sibling.repository}.git"
    return run_git(["ls-remote", "--tags", url], DEFAULT_ROOT).decode("utf-8", "replace")


def release_versions(listing: str) -> set[Version]:
    """The vX.Y.Z tags. Other tags, such as wrappers/go/v1.0.0 or v2.0.0-rc1, do not count."""
    found = re.findall(r"\trefs/tags/v(\d+)\.(\d+)\.(\d+)$", listing, flags=re.MULTILINE)
    return {(int(major), int(minor), int(patch)) for major, minor, patch in found}


def by_code(codes: list[Any]) -> dict[str, list[str]]:
    """Each code with its details, such as the status. A code can have several entries."""
    grouped: dict[str, list[str]] = {}
    for entry in codes:
        if isinstance(entry, dict):
            name = next(key for key in ("code", "alpha_2", "mic") if key in entry)
            details = [str(entry[key]) for key in sorted(entry, reverse=True) if key != name]
            grouped.setdefault(entry[name], []).append(", ".join(details))
        else:
            grouped.setdefault(entry, [])
    return {code: sorted(details) for code, details in grouped.items()}


def differences(old: list[Any], new: list[Any]) -> list[str]:
    """One line per code that was added, removed or changed."""
    before, after = by_code(old), by_code(new)

    def shown(code: str, details: list[str]) -> str:
        return f"{code} ({'; '.join(details)})" if details else code

    lines = [f"added {shown(c, after[c])}" for c in sorted(after.keys() - before.keys())]
    lines += [f"removed {shown(c, before[c])}" for c in sorted(before.keys() - after.keys())]
    lines += [
        f"changed {code} from {'; '.join(before[code])} to {'; '.join(after[code])}"
        for code in sorted(before.keys() & after.keys())
        if before[code] != after[code]
    ]
    return lines


def check(
    root: Path, sibling: Sibling, list_tags: ListTags, fetch: Fetch, report: Report
) -> str:
    """Compare one registry, and return its newest version."""
    versions = release_versions(list_tags(sibling))
    if not versions:
        raise CannotRun(f"{sibling.repository}: $: has no vX.Y.Z tag")
    major, minor, patch = (int(part) for part in sibling.version.split("."))
    pinned = (major, minor, patch)
    if pinned not in versions:
        report.problem(sibling.repository, "tags", f"the pinned tag v{sibling.version} is gone")
    newest = ".".join(str(part) for part in max(versions))
    if max(versions) <= pinned:
        return newest

    release = replace(sibling, version=newest)
    try:
        committed = load_json(root, sibling.snapshot)["codes"]
        snapshot, _ = build(release, fetch(release.url), "", report)
        lines = differences(committed, json.loads(snapshot)["codes"])
    except (KeyError, TypeError, StopIteration) as error:
        raise CannotRun(
            f"{sibling.snapshot}: $: unknown structure ({type(error).__name__}: {error})"
        ) from error
    if not lines:
        print(
            f"WARNING: {sibling.repository} v{newest} is out and has the same codes as the "
            f"pinned v{sibling.version}; {HOW_TO_UPDATE}"
        )
        return newest
    for line in lines[:LIMIT]:
        report.problem(sibling.snapshot, "$.codes", f"v{newest} {line}")
    rest = len(lines) - LIMIT
    if rest > 0:
        report.problem(sibling.snapshot, "$.codes", f"v{newest} has {rest} more differences")
    print(
        f"{sibling.repository} v{newest} has {len(lines)} differences from the pinned "
        f"v{sibling.version}; {HOW_TO_UPDATE}"
    )
    return newest


def main(
    argv: list[str] | None = None,
    list_tags: ListTags = remote_tags,
    fetch: Fetch = fetch_url,
) -> int:
    args = argument_parser(__doc__).parse_args(argv)
    report = Report("check_siblings_current")
    newest: list[str] = []
    for sibling in SIBLINGS:
        try:
            version = check(args.root, sibling, list_tags, fetch, report)
            newest.append(f"{sibling.repository} v{version}")
        except CannotRun as error:
            report.failed(error)
    return report.finish(f"newest: {', '.join(newest)}")


if __name__ == "__main__":
    raise SystemExit(main())
