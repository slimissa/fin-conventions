#!/usr/bin/env python3
"""Fail when a newer release of a sibling registry changes what this registry uses.

For each registry in vendor_snapshots.SOURCES, finds the highest vX.Y.Z tag with git ls-remote.
When it is newer than the pinned version, fetches that release, extracts its codes the way
vendor_snapshots.py does, and compares them with the committed snapshot. Writes nothing.

  same codes       prints a WARNING with both versions; exit code 0
  different codes  exits 1, and lists what was added, removed or changed, at most LIMIT per
                   registry, then how many more there are

settlement-calendar is compared calendar by calendar, on what the engine reads only: the range,
the weekends, the evidence of each stretch of days, and the date, status and evidence of the
closures, the ad hoc closures and the special openings. Another text, or a new calendar, prints
a WARNING. A change in a calendar that is vendored here, or a calendar that is gone, exits 1. So
does a file with another major format_version, which the engine cannot read.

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
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from common import (
    DEFAULT_ROOT,
    CannotRun,
    Report,
    Version,
    argument_parser,
    load_json,
    release_versions,
    run_git,
)
from vendor_snapshots import (
    SOURCES,
    Fetch,
    Release,
    Sibling,
    WholeFiles,
    build,
    fetch_url,
    read_whole,
)

LIMIT = 20
HOW_TO_UPDATE = (
    "to update, change the pin in tools/vendor_snapshots.py and run "
    "python3 tools/vendor_snapshots.py --write --date YYYY-MM-DD"
)

ListTags = Callable[[Release], str]


def remote_tags(sibling: Release) -> str:
    """What git ls-remote prints for one registry."""
    url = f"https://github.com/slimissa/{sibling.repository}.git"
    return run_git(["ls-remote", "--tags", url], DEFAULT_ROOT).decode("utf-8", "replace")


def listed_versions(listing: str) -> set[Version]:
    """The release versions in what git ls-remote prints."""
    return release_versions(line.partition("\trefs/tags/")[2] for line in listing.splitlines())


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


def what_the_engine_reads(calendar: Any) -> dict[str, str]:
    """One line of text for each thing the engine reads in a calendar, by what it is."""
    first, last = calendar["generation_range"]
    found = {"generation_range": [f"{first} to {last}"]}
    for entry in calendar["weekend"]:
        days = ", ".join(str(day) for day in sorted(entry["weekend_days"])) or "none"
        found.setdefault(f"weekend from {entry['effective_from']}", []).append(days)
    for span in calendar["verification"]["coverage"]["sources"]:
        found.setdefault(f"coverage {span['from']} to {span['to']}", []).append(span["evidence"])
    for kind in ("closures", "ad_hoc_closures", "special_openings"):
        for entry in calendar[kind]:
            known = f"{entry['status']}, {entry['evidence']}"
            found.setdefault(f"{kind} {entry['date']}", []).append(known)
    return {name: "; ".join(sorted(values)) for name, values in found.items()}


def calendar_differences(old: Any, new: Any) -> tuple[list[str], list[str]]:
    """What changed in the calendars of old, and the names of the calendars that only new has."""
    before = {entry["calendar_id"]: entry for entry in old["calendars"]}
    after = {entry["calendar_id"]: entry for entry in new["calendars"]}
    lines: list[str] = []
    for name in sorted(before):
        if name not in after:
            lines.append(f"removed the calendar {name}")
            continue
        was, now = what_the_engine_reads(before[name]), what_the_engine_reads(after[name])
        for what in sorted(was.keys() | now.keys()):
            if what not in was:
                lines.append(f"{name}: added {what} ({now[what]})")
            elif what not in now:
                lines.append(f"{name}: removed {what} ({was[what]})")
            elif was[what] != now[what]:
                lines.append(f"{name}: changed {what} from {was[what]} to {now[what]}")
    return lines, sorted(after.keys() - before.keys())


def compare_codes(
    root: Path, release: Sibling, fetch: Fetch, report: Report
) -> tuple[list[str], str]:
    """The differences in the codes, and what the release has when there are none."""
    committed = load_json(root, release.snapshot)["codes"]
    snapshot, _ = build(release, fetch(release.url), "", report)
    return differences(committed, json.loads(snapshot)["codes"]), "has the same codes as"


def compare_calendars(
    root: Path, release: WholeFiles, fetch: Fetch, report: Report
) -> tuple[list[str], str] | None:
    """The same for the calendars. None after reporting a format the engine cannot read."""
    committed = load_json(root, release.snapshot)
    data = read_whole(release, fetch(release.url), report)
    if data is None:
        return None
    lines, new = calendar_differences(committed, data)
    added = f"adds {', '.join(new)}, and " if new else ""
    return lines, f"{added}says the same as"


def check(
    root: Path,
    sibling: Sibling | WholeFiles,
    list_tags: ListTags,
    fetch: Fetch,
    report: Report,
) -> str:
    """Compare one registry, and return its newest version."""
    versions = listed_versions(list_tags(sibling))
    if not versions:
        raise CannotRun(f"{sibling.repository}: $: has no vX.Y.Z tag")
    major, minor, patch = (int(part) for part in sibling.version.split("."))
    pinned = (major, minor, patch)
    if pinned not in versions:
        report.problem(sibling.repository, "tags", f"the pinned tag v{sibling.version} is gone")
    newest = ".".join(str(part) for part in max(versions))
    if max(versions) <= pinned:
        return newest

    try:
        if isinstance(sibling, WholeFiles):
            where = "$.calendars"
            release = replace(sibling, version=newest)
            compared = compare_calendars(root, release, fetch, report)
            if compared is None:
                return newest
            lines, verdict = compared
        else:
            where = "$.codes"
            lines, verdict = compare_codes(root, replace(sibling, version=newest), fetch, report)
    except (KeyError, TypeError, ValueError, StopIteration) as error:
        raise CannotRun(
            f"{sibling.snapshot}: $: unknown structure ({type(error).__name__}: {error})"
        ) from error
    if not lines:
        print(
            f"WARNING: {sibling.repository} v{newest} is out and {verdict} the "
            f"pinned v{sibling.version}; {HOW_TO_UPDATE}"
        )
        return newest
    for line in lines[:LIMIT]:
        report.problem(sibling.snapshot, where, f"v{newest} {line}")
    rest = len(lines) - LIMIT
    if rest > 0:
        report.problem(sibling.snapshot, where, f"v{newest} has {rest} more differences")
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
    for sibling in SOURCES:
        try:
            version = check(args.root, sibling, list_tags, fetch, report)
            newest.append(f"{sibling.repository} v{version}")
        except CannotRun as error:
            report.failed(error)
    return report.finish(f"newest: {', '.join(newest)}")


if __name__ == "__main__":
    raise SystemExit(main())
