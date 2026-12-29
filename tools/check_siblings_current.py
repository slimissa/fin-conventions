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
that is added on a Sunday changes nothing. A release on the way that was downloaded and
cannot be read or used counts as a change. The day of a release is the UTC date of its tag.

Exits 2 when a registry cannot be reached, has no release tag, or publishes a newest file that
cannot be read. Also when a release on the way cannot be downloaded: nobody knows then whether it
starts the clock, and a guess could give a wrong day.

With --release, for the gates of a release, the age of a change does not matter. Compared with
the newest release:

  exit code 1  a day that is shipped as open or closed is something else or refused, or has
               weaker evidence, in any vendored calendar. Or a code that a record names is gone,
               or validate.py would refuse it. Or the release is unusable
  exit code 0  anything else. One DEFERRED line for each registry with something to adopt.
               settlement-calendar is shipped as a whole file, so a newer file with the same
               answers gets such a line too: file-only

With --output FILE, appends two lines to FILE, in the form that GitHub reads, unless a registry
could not be read. They hold names, versions and days only, and no text of another registry.

  siblings_checked=true
  siblings=iso3166 v2.0.0 (cannot be used); iso4217 v2.1.0 (fails from 2027-02-14)

siblings= lists what cannot be used first, and then what is to adopt. It is empty when there is
neither.

This check runs in the daily workflow and not in `make gate`, because a sibling's release must
not turn a push red. To update a snapshot: change the pin in tools/vendor_snapshots.py, then run
python3 tools/vendor_snapshots.py --write --date YYYY-MM-DD.

Usage:
  python3 tools/check_siblings_current.py
  python3 tools/check_siblings_current.py --today 2027-02-10
  python3 tools/check_siblings_current.py --release
"""

from __future__ import annotations

import json
import sys
from collections import Counter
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
from validate import Snapshots, check_named_codes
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
from fin_conventions.calendars import weakest  # noqa: E402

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

    @property
    def stops_a_release(self) -> bool:
        """Whether an answer that is shipped was changed or withdrawn, or is known less well."""
        if self.was.open is None:
            return False
        if self.now.open is not self.was.open:
            return True
        known = [str(self.was.evidence), str(self.now.evidence)]
        return known[0] != known[1] == weakest(known)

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
    """One release against the committed snapshot. problems say why it cannot be used at all.

    codes are those of the release, and runs the changes of its calendars. One of them is empty.
    file_only names what differs in a file that is shipped whole and changes no answer.
    """

    problems: list[str]
    changes: list[str]
    same: str
    codes: list[Any]
    runs: list[Run]
    file_only: str = ""

    @property
    def nothing(self) -> bool:
        return not self.problems and not self.changes


def compare_codes(root: Path, release: Sibling, raw: bytes) -> Compared:
    report = Report("")
    committed = load_json(root, release.snapshot)["codes"]
    snapshot, _ = build(release, raw, "", report)
    codes = json.loads(snapshot)["codes"]
    return Compared(
        report.problems, differences(committed, codes), "has the same codes as", codes, []
    )


def differs_in_the_file_only(old: bytes, new: bytes, changed: set[str]) -> str:
    """The calendars that differ without a changed answer. changed names the other ones.

    Names our own calendars and only counts new ones, because the report of a release repeats it.
    """
    before, after = (
        {entry["calendar_id"]: entry for entry in json.loads(raw)["calendars"]}
        for raw in (old, new)
    )
    parts = [
        name
        for name in sorted(before.keys() & after.keys() - changed)
        if before[name] != after[name]
    ]
    added = len(after.keys() - before.keys())
    if added:
        parts.append(f"{added} new calendar{'' if added == 1 else 's'}")
    # The version is in the file, so two releases never have the same bytes.
    return ", ".join(parts) or ("" if changed else "no calendar differs")


def compare_calendars(root: Path, release: WholeFiles, raw: bytes) -> Compared:
    report = Report("")
    committed = read_bytes(root / release.snapshot, release.snapshot)
    if read_whole(release, raw, report) is None:
        return Compared(report.problems, [], "", [], [])
    old, new = Answers(committed), Answers(raw)
    names = old.ranges.keys() & new.ranges.keys()
    for name in sorted(old.ranges.keys() - names):
        report.problem(
            release.snapshot, "$.calendars", f"v{release.version} removed the calendar {name}"
        )
    runs = [run for name in sorted(names) for run in calendar_runs(name, old, new)]
    added = ", ".join(sorted(new.ranges.keys() - names))
    same = f"adds {added}, and gives" if added else "gives"
    file_only = differs_in_the_file_only(committed, raw, {run.calendar for run in runs})
    return Compared(
        report.problems, [*map(str, runs)], f"{same} the same answers as", [], runs, file_only
    )


def compare(root: Path, release: Sibling | WholeFiles, raw: bytes) -> Compared:
    """raw is the file. The caller downloads it, so a failed download is not an error here."""
    try:
        if isinstance(release, WholeFiles):
            return compare_calendars(root, release, raw)
        return compare_codes(root, release, raw)
    except (AttributeError, KeyError, TypeError, ValueError, StopIteration) as error:
        raise CannotRun(
            f"{release.snapshot}: $: unknown structure ({type(error).__name__}: {error})"
        ) from error


def changes_something(root: Path, release: Sibling | WholeFiles, raw: bytes) -> bool:
    """For a release on the way. A file that is there and cannot be read counts as a change."""
    try:
        return not compare(root, release, raw).nothing
    except CannotRun:
        return True


def shown(changes: list[str], version: str) -> list[str]:
    """At most LIMIT changes, and how many more there are."""
    lines = [f"v{version} {change}" for change in changes[:LIMIT]]
    rest = len(changes) - LIMIT
    return lines + ([f"v{version} has {rest} more differences"] if rest > 0 else [])


def refused_codes(root: Path, release: Sibling, codes: list[Any]) -> list[str]:
    """The codes that a record names and that validate.py would refuse after the update."""
    now, then = Report(""), Report("")
    snapshots = Snapshots(root)
    try:
        check_named_codes(root, snapshots, now)
        snapshots.cache[release.snapshot] = codes
        check_named_codes(root, snapshots, then)
    except (KeyError, TypeError) as error:
        raise CannotRun("markets.json: $: is not usable; run validate.py") from error
    worse = [line for line in then.problems if line not in now.problems]
    return [f"{line}, with v{release.version}" for line in worse]


def in_short(found: Compared) -> str:
    """Numbers and names of our own calendars only, because the report of a release repeats it."""

    def counted(number: int, what: str) -> str:
        return f"{number} {what}{'' if number == 1 else 's'}"

    if not found.runs:
        kinds = Counter(change.partition(" ")[0] for change in found.changes)
        return ", ".join(f"{counted(number, 'code')} {kind}" for kind, number in kinds.items())
    days: dict[str, Counter[str]] = {}
    for run in found.runs:
        kind = "an answer that was refused" if run.was.open is None else "stronger evidence"
        days.setdefault(run.calendar, Counter())[kind] += (run.last - run.first).days + 1
    texts = {
        name: [f"{kind} for {counted(number, 'day')}" for kind, number in kinds.items()]
        for name, kinds in days.items()
    }
    listed = [f"{name}: {', '.join(parts)}" for name, parts in texts.items()]
    if found.file_only:
        listed.append(f"file-only: {found.file_only}")
    return "; ".join(listed)


def judge_for_release(
    root: Path, newest: Sibling | WholeFiles, found: Compared, report: Report
) -> None:
    """Stop for what is wrong in the release, and say what is deferred otherwise."""
    if isinstance(newest, WholeFiles):
        stops = [str(run) for run in found.runs if run.stops_a_release]
        for line in shown(stops, newest.version):
            report.problem(newest.snapshot, "$.calendars", line)
    else:
        stops = refused_codes(root, newest, found.codes)
        report.problems += stops
    if stops:
        print(
            f"{newest.repository} v{newest.version} changes what this release would ship; "
            f"{HOW_TO_UPDATE}"
        )
    else:
        print(f"DEFERRED: {newest.repository} v{newest.version}: {in_short(found)}")


@dataclass(frozen=True)
class Newest:
    """The newest release of a registry. fails_from is there when it is to adopt.

    unusable holds the versions that cannot be used: the newest one, or a pin whose tag is gone.
    """

    repository: str
    version: str
    fails_from: date | None = None
    unusable: tuple[str, ...] = ()

    def __str__(self) -> str:
        return f"{self.repository} v{self.version}"


@dataclass(frozen=True)
class Upstream:
    """How the registries are reached. The tests bring their own."""

    list_tags: ListTags = remote_tags
    fetch: Fetch = fetch_url
    tag_day: TagDay = remote_tag_day


def check(
    root: Path,
    sibling: Sibling | WholeFiles,
    upstream: Upstream,
    today: date | None,
    report: Report,
) -> Newest:
    """Compare one registry. today is None for a release."""
    versions = listed_versions(upstream.list_tags(sibling))
    if not versions:
        raise CannotRun(f"{sibling.repository}: $: has no vX.Y.Z tag")
    pinned = parse_version(sibling.version)
    gone = () if pinned in versions else (sibling.version,)
    if gone:
        report.problem(sibling.repository, "tags", f"the pinned tag v{sibling.version} is gone")
    newer = [
        replace(sibling, version=".".join(map(str, version)))
        for version in sorted(versions)
        if pinned is None or version > pinned
    ]
    if not newer:
        return Newest(sibling.repository, ".".join(map(str, max(versions))), unusable=gone)

    newest = newer[-1]
    result = Newest(sibling.repository, newest.version, unusable=gone)
    found = compare(root, newest, upstream.fetch(newest.url))
    if found.nothing:
        print(
            f"WARNING: {sibling.repository} v{newest.version} is out and {found.same} the "
            f"pinned v{sibling.version}; {HOW_TO_UPDATE}"
        )
        if today is None and found.file_only:
            print(f"DEFERRED: {result}: file-only, every answer is the same: {found.file_only}")
        return result
    where = "$.calendars" if isinstance(sibling, WholeFiles) else "$.codes"
    lines = shown(found.changes, newest.version)
    count = f"{len(found.changes)} differences from the pinned v{sibling.version}"
    if found.problems:
        report.problems += found.problems
        for line in lines:
            report.problem(sibling.snapshot, where, line)
        print(f"{sibling.repository} v{newest.version} cannot be used, and has {count}")
        return replace(result, unusable=(*gone, newest.version))
    if today is None:
        judge_for_release(root, newest, found, report)
        return result

    first = next(
        release
        for release in newer
        if release is newest or changes_something(root, release, upstream.fetch(release.url))
    )
    tagged = upstream.tag_day(first)
    last_day = tagged + timedelta(days=ADOPT_WITHIN_DAYS)
    fails_from = last_day + ONE_DAY
    clock = f"the first release with a change, v{first.version}, is of {tagged}"
    if today > last_day:
        for line in lines:
            report.problem(sibling.snapshot, where, line)
        verdict = f"this check fails since {fails_from}"
    else:
        for line in lines:
            print(f"{sibling.snapshot}: {where}: {line}")
        verdict = f"this check fails from {fails_from}"
    print(
        f"TO ADOPT: {sibling.repository} v{newest.version} has {count}. {clock}, so {verdict}; "
        f"{HOW_TO_UPDATE}"
    )
    return replace(result, fails_from=fails_from)


def append_output(path: Path, newest: list[Newest]) -> None:
    """The two lines for the workflow: what cannot be used, and then what is due first."""
    unusable = [f"{found.repository} v{version}" for found in newest for version in found.unusable]
    waiting = [(found.fails_from, str(found)) for found in newest if found.fails_from is not None]
    listed = "; ".join(
        [f"{name} (cannot be used)" for name in unusable]
        + [f"{name} (fails from {day})" for day, name in sorted(waiting)]
    )
    try:
        with path.open("a", encoding="utf-8") as file:
            file.write(f"siblings_checked=true\nsiblings={listed}\n")
    except OSError as error:
        raise CannotRun(f"{path.name}: $: cannot write the file ({error.strerror})") from error


def main(argv: list[str] | None = None, upstream: Upstream = Upstream()) -> int:
    parser = argument_parser(__doc__)
    parser.add_argument(
        "--today", type=date_argument, default=None, help="check as of this date (default: today)"
    )
    parser.add_argument(
        "--release", action="store_true", help="stop only for what is wrong in a release"
    )
    parser.add_argument("--output", type=Path, help="append what is to adopt to this file")
    args = parser.parse_args(argv)
    if args.release and args.today is not None:
        parser.error("--release does not depend on the day")
    if args.release and args.output is not None:
        parser.error("--output is for the daily check, and not for a release")
    today = None if args.release else date.fromisoformat(args.today or date.today().isoformat())
    report = Report("check_siblings_current")
    newest: list[Newest] = []
    for sibling in SOURCES:
        try:
            newest.append(check(args.root, sibling, upstream, today, report))
        except CannotRun as error:
            report.failed(error)
    if args.output is not None and not report.blockers:
        try:
            append_output(args.output, newest)
        except CannotRun as error:
            report.failed(error)
    return report.finish(f"newest: {', '.join(map(str, newest))}")


if __name__ == "__main__":
    raise SystemExit(main())
