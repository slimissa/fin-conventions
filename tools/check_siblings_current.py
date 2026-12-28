#!/usr/bin/env python3
"""Say what a newer release of a sibling registry changes, and fail when it waits for too long.

For each registry in vendor_snapshots.SOURCES, finds the highest vX.Y.Z tag with git ls-remote.
When it is newer than the pinned version, fetches that release, and compares it with the
committed snapshot. Writes nothing. ADR 0003 has the rules and their reasons.

  current    no newer release: exit code 0
  same       the same codes, or the same answer for every day of every calendar, or only new
             calendars: a WARNING with both versions, and exit code 0
  to adopt   the codes differ, or the engine answers something else for at least one day. Lists
             what changed, at most LIMIT lines per registry. Exit code 0 up to and including
             day ADOPT_WITHIN_DAYS after the first release that has a change, and 1 after it
  unusable   a vendored calendar is gone, the file has another major format_version or cannot be
             vendored as it is, or the pinned tag is gone: exit code 1 at once

The answer of the engine for a day is open, closed or refused, with its evidence. So a closure
that is added on a Sunday changes nothing. A release on the way whose file cannot be read counts
as a change. The day of a release is the UTC date of its tag.

Exits 2 when a registry cannot be reached, has no release tag, or publishes a newest file that
cannot be read.

This check runs in the daily workflow and not in `make gate`, because a sibling's release must
not turn a push red. To update a snapshot: change the pin in tools/vendor_snapshots.py, then run
python3 tools/vendor_snapshots.py --write --date YYYY-MM-DD.

Usage:
  python3 tools/check_siblings_current.py
  python3 tools/check_siblings_current.py --today 2027-02-10
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from common import (
    DEFAULT_ROOT,
    CannotRun,
    Report,
    Version,
    argument_parser,
    date_argument,
    load_json,
    parse_version,
    read_bytes,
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

sys.path.append(str(Path(__file__).resolve().parent.parent))

from fin_conventions import (  # noqa: E402
    BusinessCalendar,
    OutOfRange,
    Unpublished,
    load_calendars,
)

LIMIT = 20
ADOPT_WITHIN_DAYS = 30
HOW_TO_UPDATE = (
    "to update, change the pin in tools/vendor_snapshots.py and run "
    "python3 tools/vendor_snapshots.py --write --date YYYY-MM-DD"
)
ONE_DAY = timedelta(days=1)

ListTags = Callable[[Release], str]
TagDay = Callable[[Release], date]


def clone_url(release: Release) -> str:
    return f"https://github.com/slimissa/{release.repository}.git"


def remote_tags(sibling: Release) -> str:
    """What git ls-remote prints for one registry."""
    listing = run_git(["ls-remote", "--tags", clone_url(sibling)], DEFAULT_ROOT)
    return listing.decode("utf-8", "replace")


def day_of_tag(url: str, tag: str) -> date:
    """The UTC date of a tag. Fetches the tag without any file, into a folder that is deleted."""
    ref = f"refs/tags/{tag}"
    with TemporaryDirectory() as folder:
        there = Path(folder)
        run_git(["init", "--quiet", "--bare", "."], there)
        run_git(["fetch", "--quiet", "--depth=1", "--filter=tree:0", url, f"{ref}:{ref}"], there)
        seconds = run_git(["for-each-ref", "--format=%(creatordate:unix)", ref], there).strip()
    if not seconds.isdigit():
        raise CannotRun(f"{url}: {tag}: has no date")
    return datetime.fromtimestamp(int(seconds), timezone.utc).date()


def remote_tag_day(release: Release) -> date:
    return day_of_tag(clone_url(release), f"v{release.version}")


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


@dataclass(frozen=True)
class Answer:
    """What the engine says about one day. open and evidence are None when it refuses the day."""

    open: bool | None = None
    evidence: str | None = None

    def __str__(self) -> str:
        if self.open is None:
            return "refused"
        return f"{'open' if self.open else 'closed'} ({self.evidence})"


@dataclass(frozen=True)
class Run:
    """Days in a row of one calendar, with the same change of the answer."""

    calendar: str
    first: date
    last: date
    was: Answer
    now: Answer

    def __str__(self) -> str:
        days = str(self.first) if self.first == self.last else f"{self.first} to {self.last}"
        return f"{self.calendar}: {days} was {self.was}, is {self.now}"


class Answers:
    """The answers of the engine for one file of settlement-calendar."""

    def __init__(self, raw: bytes) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "calendars.json"
            path.write_bytes(raw)
            self.calendars = load_calendars(path)
        self.ranges = {
            entry["calendar_id"]: tuple(map(date.fromisoformat, entry["generation_range"]))
            for entry in json.loads(raw)["calendars"]
        }

    def ask(self, calendar: BusinessCalendar, day: date) -> Answer:
        try:
            found = calendar.look(day)
        except (OutOfRange, Unpublished):
            return Answer()
        return Answer(found.open, found.evidence)


def calendar_runs(name: str, old: Answers, new: Answers) -> Iterator[Run]:
    """What changed in one calendar, over every day of both ranges together."""
    before, after = old.calendars.joint(name), new.calendars.joint(name)
    first, last = zip(old.ranges[name], new.ranges[name], strict=True)
    day, end = min(first), max(last)
    run: Run | None = None
    while day <= end:
        was, now = old.ask(before, day), new.ask(after, day)
        if run is not None and (run.was, run.now) == (was, now):
            run = replace(run, last=day)
        else:
            if run is not None and run.was != run.now:
                yield run
            run = Run(name, day, day, was, now)
        day += ONE_DAY
    if run is not None and run.was != run.now:
        yield run


@dataclass(frozen=True)
class Compared:
    """One release against the committed snapshot. problems say why it cannot be used at all."""

    problems: list[str]
    changes: list[str]
    same: str

    @property
    def nothing(self) -> bool:
        return not self.problems and not self.changes


def compare_codes(root: Path, release: Sibling, fetch: Fetch) -> Compared:
    report = Report("")
    committed = load_json(root, release.snapshot)["codes"]
    snapshot, _ = build(release, fetch(release.url), "", report)
    changes = differences(committed, json.loads(snapshot)["codes"])
    return Compared(report.problems, changes, "has the same codes as")


def compare_calendars(root: Path, release: WholeFiles, fetch: Fetch) -> Compared:
    report = Report("")
    committed = read_bytes(root / release.snapshot, release.snapshot)
    raw = fetch(release.url)
    if read_whole(release, raw, report) is None:
        return Compared(report.problems, [], "")
    old, new = Answers(committed), Answers(raw)
    names = old.ranges.keys() & new.ranges.keys()
    for name in sorted(old.ranges.keys() - names):
        report.problem(
            release.snapshot, "$.calendars", f"v{release.version} removed the calendar {name}"
        )
    changes = [str(run) for name in sorted(names) for run in calendar_runs(name, old, new)]
    added = ", ".join(sorted(new.ranges.keys() - names))
    same = f"adds {added}, and gives" if added else "gives"
    return Compared(report.problems, changes, f"{same} the same answers as")


def compare(root: Path, release: Sibling | WholeFiles, fetch: Fetch) -> Compared:
    try:
        if isinstance(release, WholeFiles):
            return compare_calendars(root, release, fetch)
        return compare_codes(root, release, fetch)
    except (AttributeError, KeyError, TypeError, ValueError, StopIteration) as error:
        raise CannotRun(
            f"{release.snapshot}: $: unknown structure ({type(error).__name__}: {error})"
        ) from error


def changes_something(root: Path, release: Sibling | WholeFiles, fetch: Fetch) -> bool:
    """For a release on the way. A file that cannot be read counts as a change."""
    try:
        return not compare(root, release, fetch).nothing
    except CannotRun:
        return True


def shown(changes: list[str], version: str) -> list[str]:
    """At most LIMIT changes, and how many more there are."""
    lines = [f"v{version} {change}" for change in changes[:LIMIT]]
    rest = len(changes) - LIMIT
    return lines + ([f"v{version} has {rest} more differences"] if rest > 0 else [])


@dataclass(frozen=True)
class Upstream:
    """How the registries are reached. The tests bring their own."""

    list_tags: ListTags = remote_tags
    fetch: Fetch = fetch_url
    tag_day: TagDay = remote_tag_day


def check(
    root: Path, sibling: Sibling | WholeFiles, upstream: Upstream, today: date, report: Report
) -> str:
    """Compare one registry, and return its newest version."""
    versions = listed_versions(upstream.list_tags(sibling))
    if not versions:
        raise CannotRun(f"{sibling.repository}: $: has no vX.Y.Z tag")
    pinned = parse_version(sibling.version)
    if pinned not in versions:
        report.problem(sibling.repository, "tags", f"the pinned tag v{sibling.version} is gone")
    newer = [
        replace(sibling, version=".".join(map(str, version)))
        for version in sorted(versions)
        if pinned is None or version > pinned
    ]
    if not newer:
        return ".".join(map(str, max(versions)))

    newest = newer[-1]
    found = compare(root, newest, upstream.fetch)
    if found.nothing:
        print(
            f"WARNING: {sibling.repository} v{newest.version} is out and {found.same} the "
            f"pinned v{sibling.version}; {HOW_TO_UPDATE}"
        )
        return newest.version
    where = "$.calendars" if isinstance(sibling, WholeFiles) else "$.codes"
    lines = shown(found.changes, newest.version)
    count = f"{len(found.changes)} differences from the pinned v{sibling.version}"
    if found.problems:
        report.problems += found.problems
        for line in lines:
            report.problem(sibling.snapshot, where, line)
        print(f"{sibling.repository} v{newest.version} cannot be used, and has {count}")
        return newest.version

    first = next(
        release
        for release in newer
        if release is newest or changes_something(root, release, upstream.fetch)
    )
    tagged = upstream.tag_day(first)
    last_day = tagged + timedelta(days=ADOPT_WITHIN_DAYS)
    clock = f"the first release with a change, v{first.version}, is of {tagged}"
    if today > last_day:
        for line in lines:
            report.problem(sibling.snapshot, where, line)
        verdict = f"this check fails since {last_day + ONE_DAY}"
    else:
        for line in lines:
            print(f"{sibling.snapshot}: {where}: {line}")
        verdict = f"this check fails from {last_day + ONE_DAY}"
    print(
        f"TO ADOPT: {sibling.repository} v{newest.version} has {count}. {clock}, so {verdict}; "
        f"{HOW_TO_UPDATE}"
    )
    return newest.version


def main(argv: list[str] | None = None, upstream: Upstream = Upstream()) -> int:
    parser = argument_parser(__doc__)
    parser.add_argument(
        "--today", type=date_argument, default=None, help="check as of this date (default: today)"
    )
    args = parser.parse_args(argv)
    today = date.fromisoformat(args.today) if args.today else date.today()
    report = Report("check_siblings_current")
    newest: list[str] = []
    for sibling in SOURCES:
        try:
            version = check(args.root, sibling, upstream, today, report)
            newest.append(f"{sibling.repository} v{version}")
        except CannotRun as error:
            report.failed(error)
    return report.finish(f"newest: {', '.join(newest)}")


if __name__ == "__main__":
    raise SystemExit(main())
