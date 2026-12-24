#!/usr/bin/env python3
"""Compare the engine with QuantLib, an independent implementation of the same conventions.

QuantLib is an oracle: it confirms a formula that was written from a document, and it never
decides who is right. Two files hold what the pinned release says, so that the gate does not need
the library itself:

  tools/quantlib/day_counters.json         the name of every day counter, a coverage universe
  tests/fixtures/engine/quantlib_grid.csv  one row per pair of dates, one column per comparison

A column holds a number of days when the convention has a fixed denominator, and the year fraction
as QuantLib prints it otherwise. An empty value repeats the one to its left, which keeps the file
small: most conventions agree on most pairs. Numbers of days must be equal. Year fractions may differ by
1e-11, because QuantLib computes with floats.

  --check              needs no QuantLib. Both files match the hashes in their meta files, the
                       grid has the pairs and columns this tool defines, the engine agrees with
                       every value or docs/divergence_triage.json covers the difference, every
                       verdict there is used, and each record states the evidence it has
  --write --date YYYY-MM-DD
                       needs QuantLib. Writes both files and their meta files
  --check-live [--pairs N] [--seed S]
                       needs QuantLib. Builds both files again and compares them byte for byte,
                       then compares the engine with QuantLib on N random pairs of dates

Exits 1 on a difference without a verdict, on a file or a record that does not match, and when
QuantLib has a day counter that the table in this tool does not name. Exits 2 when a file cannot
be read, and when QuantLib is missing or is not the pinned version.

Usage:
  python3 tools/quantlib_oracle.py --check
  python3 tools/quantlib_oracle.py --check-live --pairs 100000 --seed 7
"""

from __future__ import annotations

import argparse
import csv
import io
import random
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

from common import (
    QUANTLIB_GRID,
    CannotRun,
    Report,
    argument_parser,
    date_argument,
    generated_json,
    load_json,
    meta_name,
    read_bytes,
    sha256,
    write_file,
)

sys.path.append(str(Path(__file__).resolve().parent.parent))

from fin_conventions import load_day_counts, year_fraction  # noqa: E402

VERSION = "1.44.1"
REVIEW_BY = "2027-03-01"
UNIVERSE = "tools/quantlib/day_counters.json"
TRIAGE = "docs/divergence_triage.json"
CONVENTIONS = "conventions.json"
FILES = (UNIVERSE, QUANTLIB_GRID)

TOLERANCE = Fraction(1, 10**11)

# QuantLib's dates run from 1901 to 2199. No period of the grid or of the random pairs can go past
# the last one, and it is not in February, so a transaction that ends then ends "later".
FIRST_YEAR = 1901
LATER = date(2199, 12, 31)

VERDICTS = ("library_error", "registry_error", "convention_difference", "unpublished")
TRIAGE_KEYS = ["convention", "applies_to", "verdict", "reason"]
# The cases a verdict may name.
CASES: dict[str, Callable[[date, date], bool]] = {"equal_dates": lambda d1, d2: d1 == d2}

# Every day counter class, with the arguments of each of its variants. A text is the name of a
# convention constant of the class.
COUNTERS: dict[str, list[tuple[Any, ...]]] = {
    "Actual360": [(False,), (True,)],
    "Actual364": [()],
    "Actual36525": [(False,), (True,)],
    "Actual365Fixed": [("Standard",), ("Canadian",), ("NoLeap",)],
    "Actual366": [(False,), (True,)],
    "ActualActual": [
        ("ISMA",),
        ("Bond",),
        ("ISDA",),
        ("Historical",),
        ("Actual365",),
        ("AFB",),
        ("Euro",),
    ],
    "Business252": [()],
    "OneDayCounter": [()],
    "SimpleDayCounter": [()],
    "Thirty360": [
        ("USA",),
        ("BondBasis",),
        ("European",),
        ("EurobondBasis",),
        ("Italian",),
        ("German",),
        ("ISMA",),
        ("ISDA",),
        ("NASD",),
    ],
    "Thirty365": [()],
}


@dataclass(frozen=True)
class Comparison:
    """One column of the grid: a record of this registry and a day counter of QuantLib."""

    column: str
    record: str
    name: str
    counter: str
    arguments: tuple[Any, ...] = ()
    # The termination date of a period that ends on d2, for the counter that takes one.
    termination: Callable[[date], date] | None = None
    # The first year in which QuantLib can start a period, and the last in which it can end one.
    first_year: int = FIRST_YEAR
    last_year: int = LATER.year


def simple(record: str, name: str, counter: str, *arguments: Any, **more: Any) -> Comparison:
    return Comparison(record, record, name, counter, arguments, **more)


ISDA_30E = ("30E/360.ISDA", "30E/360 (ISDA)", "Thirty360", ("ISDA",))
COMPARISONS = (
    simple("1/1", "1/1", "OneDayCounter"),
    simple("ACT/360", "Actual/360", "Actual360", False),
    simple("ACT/364", "Actual/364", "Actual364"),
    simple("ACT/365.FIXED", "Actual/365 (Fixed)", "Actual365Fixed", "Standard"),
    simple("NL/365", "Actual/365 (No Leap)", "Actual365Fixed", "NoLeap"),
    simple("30/360.US.EOM", "30/360 (US)", "Thirty360", "USA"),
    simple("30/360", "30/360 (Bond Basis)", "Thirty360", "BondBasis"),
    simple("30E/360", "30E/360 (Eurobond Basis)", "Thirty360", "EurobondBasis"),
    Comparison("30E/360.ISDA (terminates on d2)", *ISDA_30E, termination=lambda d2: d2),
    Comparison("30E/360.ISDA (terminates later)", *ISDA_30E, termination=lambda d2: LATER),
    # QuantLib looks at the 1st of January after the period, and its calendar ends with 2199.
    simple("ACT/ACT.ISDA", "Actual/Actual (ISDA)", "ActualActual", "ISDA", last_year=2198),
    # Counting back a year from a date in 1901 would leave QuantLib's calendar.
    simple("ACT/ACT.AFB", "Actual/Actual (AFB)", "ActualActual", "AFB", first_year=1902),
)
NOT_COMPARED = {
    "ACT/365L": "QuantLib has no counterpart",
    "30E+/360": "QuantLib has no counterpart",
}


def last_days(first: tuple[int, int], last: tuple[int, int]) -> list[date]:
    """The last two days of each month and the first of the next, for a range of (year, month)."""
    days = []
    year, month = first
    while (year, month) <= last:
        year, month = year + month // 12, month % 12 + 1
        turn = date(year, month, 1)
        days += [turn - timedelta(days=2), turn - timedelta(days=1), turn]
    return days


def around_february(year: int) -> list[date]:
    return [
        date(year, 1, 30),
        date(year, 1, 31),
        *(date(year, 2, 26) + timedelta(days=index) for index in range(6)),
        date(year, 3, 30),
        date(year, 3, 31),
        date(year, 12, 31),
        date(year + 1, 1, 1),
        date(year + 1, 2, 28),
    ]


def grid_pairs() -> list[tuple[date, date]]:
    """The pairs of the grid, by a rule and in order."""
    ends = [day for day in last_days((2003, 12), (2008, 3)) if day <= date(2008, 3, 31)]
    groups = [(last_days((2003, 12), (2005, 2)), ends)]
    for year in (1903, 1904, 1999, 2000, 2023, 2024, 2099, 2100):
        groups.append((around_february(year), around_february(year)))
    return sorted({(d1, d2) for starts, ends in groups for d1 in starts for d2 in ends if d1 <= d2})


def fixed_days(record: dict[str, Any]) -> int | None:
    """What a number of days is divided by, or None when that depends on the dates."""
    denominator = record["denominator"]
    return {"fixed": denominator.get("days"), "unit": 1}.get(denominator["kind"])


def engine_fraction(record: dict[str, Any], comparison: Comparison, d1: date, d2: date) -> Fraction:
    end = comparison.termination(d2) if comparison.termination else None
    result = year_fraction(record, d1, d2, termination_date=end)
    return Fraction(result.numerator, result.denominator)


class Library:
    """QuantLib, behind the few calls this tool makes."""

    def __init__(self) -> None:
        try:
            import QuantLib
        except ImportError as error:
            raise CannotRun("quantlib_oracle: $: QuantLib is not installed") from error
        actual = getattr(QuantLib, "__version__", "unknown")
        if actual != VERSION:
            raise CannotRun(f"quantlib_oracle: $: QuantLib is {actual}, not {VERSION}")
        self.module: Any = QuantLib
        self.cache: dict[Comparison, Any] = {}

    def classes(self) -> dict[str, type]:
        base = self.module.DayCounter
        found = {name: getattr(self.module, name) for name in dir(self.module)}
        return {
            name: value
            for name, value in found.items()
            if isinstance(value, type) and issubclass(value, base) and value is not base
        }

    def build(self, counter: str, arguments: tuple[Any, ...], end: date | None = None) -> Any:
        kind = getattr(self.module, counter)
        values = [getattr(kind, a) if isinstance(a, str) else a for a in arguments]
        return kind(*values, *([] if end is None else [self.day(end)]))

    def day(self, value: date) -> Any:
        return self.module.Date(value.day, value.month, value.year)

    def counter(self, comparison: Comparison, d2: date) -> Any:
        """The day counter for one period. Only a termination date that moves needs a new one."""
        end = comparison.termination(d2) if comparison.termination else None
        if end == d2:
            return self.build(comparison.counter, comparison.arguments, end)
        if comparison not in self.cache:
            self.cache[comparison] = self.build(comparison.counter, comparison.arguments, end)
        return self.cache[comparison]

    def days(self, comparison: Comparison, d1: date, d2: date) -> int:
        return int(self.counter(comparison, d2).dayCount(self.day(d1), self.day(d2)))

    def fraction(self, comparison: Comparison, d1: date, d2: date) -> float:
        return float(self.counter(comparison, d2).yearFraction(self.day(d1), self.day(d2)))

    def universe(self, report: Report) -> bytes:
        """Every name, after checking that COUNTERS names every class and every constant."""
        classes = self.classes()
        for name in sorted(classes.keys() ^ COUNTERS.keys()):
            what = (
                "is not in COUNTERS" if name in classes else "is in COUNTERS, but not in QuantLib"
            )
            report.problem("QuantLib", name, what)
        for name in sorted(classes.keys() & COUNTERS.keys()):
            constants = {
                key
                for key, value in vars(classes[name]).items()
                if isinstance(value, int) and not key.startswith("_")
            }
            listed = {a for variant in COUNTERS[name] for a in variant if isinstance(a, str)}
            for constant in sorted(constants ^ listed):
                where = "COUNTERS" if constant in constants else "QuantLib"
                report.problem("QuantLib", f"{name}.{constant}", f"is not in {where}")
        if report.problems:
            return b""
        names = {
            self.build(counter, variant).name()
            for counter, variants in COUNTERS.items()
            for variant in variants
        }
        for comparison in COMPARISONS:
            actual = self.counter(comparison, LATER).name()
            if actual != comparison.name:
                report.problem("QuantLib", comparison.column, f"is named {actual}")
        return generated_json({"codes": sorted(names)})


def records_by_id(root: Path) -> dict[str, dict[str, Any]]:
    load_json(root, CONVENTIONS)  # Reports a file that cannot be read the way every tool does.
    try:
        return load_day_counts(root / CONVENTIONS)
    except (KeyError, TypeError, ValueError) as error:
        raise CannotRun(f"{CONVENTIONS}: $: is not usable; run validate.py") from error


def usable_comparisons(
    records: dict[str, dict[str, Any]], report: Report
) -> list[tuple[Comparison, dict[str, Any], int | None]]:
    """Each comparison with its record. Every record is compared or named as not compared."""
    compared = {comparison.record for comparison in COMPARISONS}
    for name in sorted(records.keys() - compared - NOT_COMPARED.keys()):
        report.problem(CONVENTIONS, name, "is neither compared nor named in NOT_COMPARED")
    for name in sorted((compared | NOT_COMPARED.keys()) - records.keys()):
        report.problem(CONVENTIONS, name, "is named in quantlib_oracle.py, but has no record")
    return [
        (comparison, records[comparison.record], fixed_days(records[comparison.record]))
        for comparison in COMPARISONS
        if comparison.record in records
    ]


def build_grid(library: Library, root: Path, report: Report) -> bytes:
    usable = usable_comparisons(records_by_id(root), report)
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(["d1", "d2", *(comparison.column for comparison, _, _ in usable)])
    for d1, d2 in grid_pairs():
        values = [
            repr(library.fraction(comparison, d1, d2))
            if fixed is None
            else str(library.days(comparison, d1, d2))
            for comparison, _, fixed in usable
        ]
        shown = ["" if now == left else now for left, now in zip(["", *values], values, strict=False)]
        writer.writerow([d1.isoformat(), d2.isoformat(), *shown])
    return text.getvalue().encode("utf-8")


class Triage:
    """The verdicts on known differences, and which of them were needed."""

    def __init__(self, root: Path, report: Report) -> None:
        self.entries: list[dict[str, str]] = []
        self.used: set[int] = set()
        entries = load_json(root, TRIAGE)
        if not isinstance(entries, list):
            raise CannotRun(f"{TRIAGE}: $: is not a list")
        compared = {comparison.record for comparison in COMPARISONS}
        for index, entry in enumerate(entries):
            at = f"$[{index}]"
            if (
                not isinstance(entry, dict)
                or list(entry) != TRIAGE_KEYS
                or not all(isinstance(value, str) and value.strip() for value in entry.values())
            ):
                report.problem(TRIAGE, at, f"needs exactly the texts {', '.join(TRIAGE_KEYS)}")
                entry = dict.fromkeys(TRIAGE_KEYS, "")
            else:
                for key, known in (
                    ("convention", compared),
                    ("applies_to", CASES),
                    ("verdict", VERDICTS),
                ):
                    if entry[key] not in known:
                        report.problem(TRIAGE, f"{at}.{key}", f"{entry[key]} is not known")
            self.entries.append(entry)

    def covers(self, record: str, d1: date, d2: date) -> bool:
        for index, entry in enumerate(self.entries):
            case = CASES.get(entry["applies_to"])
            if entry["convention"] == record and case is not None and case(d1, d2):
                self.used.add(index)
                return True
        return False

    def report_unused(self, report: Report) -> None:
        for index, entry in enumerate(self.entries):
            if index not in self.used:
                name = f"{entry['convention']} {entry['applies_to']}"
                report.problem(TRIAGE, f"$[{index}]", f"covers no difference: {name}")


def meta_of(root: Path, name: str) -> dict[str, Any]:
    document = load_json(root, meta_name(name))
    if not isinstance(document, dict) or not isinstance(document.get("meta"), dict):
        raise CannotRun(f"{meta_name(name)}: $.meta: is missing")
    return document["meta"]


def check_files(root: Path, report: Report) -> None:
    for name in FILES:
        meta, actual = meta_of(root, name), sha256(read_bytes(root / name, name))
        if meta.get("snapshot_sha256") != actual:
            report.problem(name, "$", f"SHA-256 is {actual}, not {meta.get('snapshot_sha256')}")
        if meta.get("source_version") != VERSION:
            where = "$.meta.source_version"
            report.problem(
                meta_name(name), where, f"is {meta.get('source_version')}, not {VERSION}"
            )


def grid_rows(root: Path) -> tuple[list[str], list[list[str]]]:
    """The header line and the other lines of the grid."""
    try:
        text = read_bytes(root / QUANTLIB_GRID, QUANTLIB_GRID).decode("utf-8")
    except UnicodeDecodeError as error:
        raise CannotRun(f"{QUANTLIB_GRID}: $: is not UTF-8 text") from error
    header, *rows = [*csv.reader(io.StringIO(text))] or [[]]
    return header, rows


def differs(value: str, fixed: int | None, engine: Fraction) -> bool:
    try:
        if fixed is not None:
            return Fraction(int(value), fixed) != engine
        return abs(Fraction(value) - engine) > TOLERANCE
    except ValueError:
        return True


def check_grid(root: Path, triage: Triage, report: Report) -> int:
    """Compare the engine with every value, and return how many values there are."""
    usable = usable_comparisons(records_by_id(root), report)
    header, rows = grid_rows(root)
    pairs = grid_pairs()
    columns = ["d1", "d2", *(comparison.column for comparison in COMPARISONS)]
    dates = [[d1.isoformat(), d2.isoformat()] for d1, d2 in pairs]
    if header != columns or [row[:2] for row in rows] != dates:
        report.problem(QUANTLIB_GRID, "$", "does not have the columns and pairs of this tool")
        return 0
    for line, ((d1, d2), row) in enumerate(zip(pairs, rows, strict=True), start=2):
        if len(row) != len(columns):
            report.problem(QUANTLIB_GRID, f"line {line}", f"has {len(row)} values")
            continue
        for index in range(1, len(row)):
            row[index] = row[index] or row[index - 1]
        found = dict(zip(columns, row, strict=True))
        for comparison, record, fixed in usable:
            value = found[comparison.column]
            engine = engine_fraction(record, comparison, d1, d2)
            if differs(value, fixed, engine) and not triage.covers(comparison.record, d1, d2):
                shown = engine if fixed is None else engine * fixed
                report.problem(
                    QUANTLIB_GRID,
                    f"line {line}, {comparison.column}",
                    f"QuantLib gives {value} and the engine {shown}, for {d1} to {d2}",
                )
    return len(pairs) * len(usable)


def check_evidence(root: Path, report: Report) -> None:
    """A record states the comparison exactly as it was made, or not at all."""
    pairs = grid_pairs()
    span = {
        "from": min(d1 for d1, _ in pairs).isoformat(),
        "to": max(d2 for _, d2 in pairs).isoformat(),
        "source": f"QuantLib {VERSION}",
    }
    names = {comparison.record: comparison.name for comparison in COMPARISONS}
    for index, (name, record) in enumerate(records_by_id(root).items()):
        at, evidence = f"$.records.day_count[{index}]", record["verification"]
        expected = names.get(name)
        if evidence.get("coverage", []) != ([] if expected is None else [span]):
            report.problem(
                CONVENTIONS, f"{at}.verification.coverage", "is not the range of the grid"
            )
        if ("quantlib_oracle" in evidence["basis"]) != (expected is not None):
            report.problem(CONVENTIONS, f"{at}.verification.basis", "does not match the comparison")
        if record["aliases"]["quantlib"] != ([] if expected is None else [expected]):
            report.problem(
                CONVENTIONS, f"{at}.aliases.quantlib", "is not the name that was compared"
            )
        cited = f"QuantLib {VERSION}, {expected}"
        if expected is not None and not evidence.get("reference", "").endswith(cited):
            report.problem(
                CONVENTIONS, f"{at}.verification.reference", f"does not end with {cited}"
            )


def random_pairs(count: int, seed: int) -> Iterator[tuple[date, date]]:
    """Half of the periods are at most five years long, and half of the days are near a month end."""
    source = random.Random(seed)
    first = date(FIRST_YEAR, 1, 1)
    span = (LATER - first).days

    def near_month_end(day: date) -> date:
        turn = date(day.year + day.month // 12, day.month % 12 + 1, 1)
        return turn - timedelta(days=source.randint(0, 3)) if source.random() < 0.5 else day

    for _ in range(count):
        start = source.randint(0, span)
        longest = span - start if source.random() < 0.5 else min(span - start, 5 * 366)
        days = [
            first + timedelta(days=start),
            first + timedelta(days=start + source.randint(0, longest)),
        ]
        d1, d2 = sorted(min(near_month_end(day), LATER) for day in days)
        yield d1, d2


def check_live(root: Path, pairs: int, seed: int, report: Report) -> str:
    library = Library()
    rebuilt = {UNIVERSE: library.universe(report)}
    if report.problems:
        return ""
    rebuilt[QUANTLIB_GRID] = build_grid(library, root, report)
    for name, content in rebuilt.items():
        if read_bytes(root / name, name) != content:
            report.problem(name, "$", f"is not what QuantLib {VERSION} gives")
        else:
            print(f"{name}: the same bytes from QuantLib {VERSION}")
    print(f"random pairs: {pairs}, seed {seed}")
    triage = Triage(root, report)
    usable = usable_comparisons(records_by_id(root), report)
    covered = compared = 0
    for d1, d2 in random_pairs(pairs, seed):
        for comparison, record, fixed in usable:
            if d1.year < comparison.first_year or d2.year > comparison.last_year:
                continue
            compared += 1
            engine = engine_fraction(record, comparison, d1, d2)
            fraction = library.fraction(comparison, d1, d2)
            days = None if fixed is None else library.days(comparison, d1, d2)
            wrong = differs(repr(fraction), None, engine)
            wrong = wrong or (days is not None and differs(str(days), fixed, engine))
            if not wrong:
                continue
            if triage.covers(comparison.record, d1, d2):
                covered += 1
                continue
            report.problem(
                "QuantLib",
                f"{comparison.column}, {d1} to {d2}",
                f"gives {fraction!r} and {days} days, and the engine {engine}",
            )
    return f"{compared} comparisons on random pairs, {covered} differences with a verdict"


def write(root: Path, day: str, report: Report) -> str:
    library = Library()
    contents = {UNIVERSE: library.universe(report)}
    if not report.problems:
        contents[QUANTLIB_GRID] = build_grid(library, root, report)
    if report.problems:
        return ""
    for name, content in contents.items():
        meta = {
            "source": "QuantLib",
            "source_version": VERSION,
            "source_url": f"https://pypi.org/project/quantlib/{VERSION}/",
            "licence": "BSD-3-Clause",
            "snapshot_sha256": sha256(content),
            "vendored_at": day,
            "review_by": REVIEW_BY,
            "refresh_cadence": "quarterly",
        }
        write_file(root / name, content)
        write_file(root / meta_name(name), generated_json({"meta": meta}))
    return f"wrote {' and '.join(FILES)}"


def check(root: Path, report: Report) -> str:
    check_files(root, report)
    triage = Triage(root, report)
    values = check_grid(root, triage, report)
    if values:
        triage.report_unused(report)
    check_evidence(root, report)
    return f"{values} values from QuantLib {VERSION}, {len(triage.used)} verdicts used"


def positive(text: str) -> int:
    if not text.isdecimal() or int(text) == 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a positive number")
    return int(text)


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="compare the engine with the grid")
    mode.add_argument("--write", action="store_true", help="write both files from QuantLib")
    mode.add_argument("--check-live", action="store_true", help="compare with QuantLib itself")
    parser.add_argument("--date", type=date_argument, help="day of the extraction, with --write")
    parser.add_argument("--pairs", type=positive, help="random pairs, with --check-live")
    parser.add_argument("--seed", type=int, help="random by default, with --check-live")
    args = parser.parse_args(argv)
    if args.write != (args.date is not None):
        parser.error("--write and --date go together")
    if not args.check_live and (args.pairs, args.seed) != (None, None):
        parser.error("--pairs and --seed go with --check-live only")

    report = Report("quantlib_oracle")
    done = ""
    try:
        if args.check:
            done = check(args.root, report)
        elif args.write:
            done = write(args.root, args.date, report)
        else:
            seed = random.SystemRandom().randrange(2**32) if args.seed is None else args.seed
            done = check_live(args.root, args.pairs or 100_000, seed, report)
    except CannotRun as error:
        report.failed(error)
    return report.finish(done)


if __name__ == "__main__":
    raise SystemExit(main())
