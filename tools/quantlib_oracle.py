#!/usr/bin/env python3
"""Compare the engine with QuantLib, an independent implementation of the same conventions.

QuantLib is an oracle: it confirms a formula that was written from a document, and it never
decides who is right. Seven files hold what the pinned release says, so that the gate does not
need the library itself:

  tools/quantlib/day_counters.json
      the name of every day counter, a coverage universe
  tests/fixtures/engine/quantlib_grid.csv
      day counts: one row per pair of dates, one column per comparison
  tests/fixtures/engine/quantlib_schedules.csv
      schedules: one row each, with the inputs and QuantLib's dates
  tests/fixtures/engine/quantlib_icma.csv
      ACT/ACT ICMA, which needs a schedule: one row for two dates in one, with the year fraction
  tests/fixtures/engine/quantlib_business_days.csv
      business days: one row for a date on one or several calendars, with how many days each
      convention and each step moves it
  tests/fixtures/engine/quantlib_rolls.csv
      rolls: one row per month, with the day on which each of QuantLib's futures dates falls
  tests/fixtures/engine/quantlib_adjusted_schedules.csv
      schedules whose dates are moved to business days: one row each, with QuantLib's dates

A day count is a number of days when the convention has a fixed denominator, and the year fraction
as QuantLib prints it otherwise. An empty value repeats the one to its left, which keeps the file
small: most conventions agree on most pairs. Numbers of days must be equal. Year fractions may
differ by 1e-11, because QuantLib computes with floats.

The dates of a schedule must be equal. QuantLib has no name for a long stub, so its own schedule
with a short stub is taken, and the inner boundary of the stub is removed. No date that the
engine computed is ever given to QuantLib.

For ACT/ACT ICMA, QuantLib is given one regular period at a time, and the results are added up.
QuantLib computes the start and the end of each one itself, as a number of months from the anchor.
This tool chooses that anchor, the one of the schedule. So the comparison confirms the arithmetic,
and it does not confirm the choice of the anchor. QuantLib can also take a whole schedule. It then
counts from another day, so that form is not used. docs/source-notes.md has both readings.

For business days, QuantLib is given the weekends and the closing days of the vendored
settlement-calendar file, and it does the rest. The comparison confirms the dates that the engine
reaches. It confirms neither their evidence, which QuantLib does not know, nor that the calendars
are right: both sides read the same file. The dates must be equal. The convention for the nearest
business day is not compared, because QuantLib's own goes by the distance and FpML's by the weekday.

For rolls, QuantLib says of each day of a month whether it is one of the dates.

For adjusted schedules, QuantLib gets the same convention for every date, the last one included.
When two dates land on the same day, QuantLib drops one of them, and the engine refuses the
schedule. The two must go together: the engine must refuse exactly where QuantLib's list is
shorter, and the days in that list must be those that the engine gives one by one. When a single
day is left, QuantLib raises an error, and that day stands for its list. With another convention
for the last date, QuantLib can also drop a date that stays apart, so that is not compared.
docs/source-notes.md has a case.

  --check              needs no QuantLib. The files match the hashes in their meta files and have
                       the rows and columns this tool defines. The engine agrees with every day
                       count, or docs/divergence_triage.json covers the difference, and every
                       verdict there is used. The engine agrees with every schedule, every
                       ACT/ACT ICMA fraction, business day, roll and adjusted schedule: there is
                       no verdict for those. Each day-count, business-day and roll record states
                       the evidence it has
  --write --date YYYY-MM-DD
                       needs QuantLib. Writes the files and their meta files
  --check-live [--pairs N] [--schedules N] [--icma N] [--business-days N] [--adjusted N]
               [--seed S]
                       needs QuantLib. Builds the files again and compares them byte for byte,
                       then compares the engine with QuantLib on random pairs of dates, on
                       random schedules, on random dates in schedules for ACT/ACT ICMA, on
                       random dates of random calendars for business days, on random schedules
                       adjusted on random calendars, and on the rolls of every month that
                       QuantLib knows but those of its first and last year

Exits 1 on a difference without a verdict, on a file or a record that does not match, and when
QuantLib has a day counter that the table in this tool does not name. Exits 2 when a file cannot
be read, and when QuantLib is missing or is not the pinned version.

Usage:
  python3 tools/quantlib_oracle.py --check
  python3 tools/quantlib_oracle.py --check-live --pairs 100000 --schedules 20000 --seed 7
"""

from __future__ import annotations

import argparse
import csv
import io
import random
import sys
from calendar import monthrange
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Any

from common import (
    QUANTLIB_ADJUSTED,
    QUANTLIB_BUSINESS_DAYS,
    QUANTLIB_GRID,
    QUANTLIB_ICMA,
    QUANTLIB_ROLLS,
    QUANTLIB_SCHEDULES,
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

from fin_conventions import (  # noqa: E402
    Period,
    adjust,
    adjust_schedule,
    load_business_days,
    load_calendars,
    load_day_counts,
    load_frequencies,
    load_rolls,
    load_stubs,
    periods_per_year,
    roll_date,
    schedule,
    year_fraction,
)

VERSION = "1.44.1"
REVIEW_BY = "2027-03-01"
UNIVERSE = "tools/quantlib/day_counters.json"
TRIAGE = "docs/divergence_triage.json"
CONVENTIONS = "conventions.json"
CALENDARS = "tools/settlement_calendar_snapshot.json"
FILES = (
    UNIVERSE,
    QUANTLIB_GRID,
    QUANTLIB_SCHEDULES,
    QUANTLIB_ICMA,
    QUANTLIB_BUSINESS_DAYS,
    QUANTLIB_ROLLS,
    QUANTLIB_ADJUSTED,
)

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
# Compared on dates in schedules, in a file of its own.
ICMA = simple("ACT/ACT.ICMA", "Actual/Actual (ISMA)", "ActualActual", "ISMA")
NOT_COMPARED = {
    "ACT/365L": "QuantLib has no counterpart",
    "BUS/252": "the engine does not compute it yet",
    "30E+/360": "QuantLib has no counterpart",
}


# QuantLib's name for each unit of the schema. It has no word for a whole term.
UNITS = {"day": "Days", "week": "Weeks", "month": "Months", "year": "Years"}
WHOLE_TERM = "term"
STUBS = ("ShortInitial", "LongInitial", "ShortFinal", "LongFinal")


@dataclass(frozen=True)
class Case:
    """The inputs of one schedule. stub is the id of a record, or empty."""

    effective: date
    termination: date
    multiplier: int
    unit: str
    stub: str = ""
    end_of_month: bool = False
    first_regular_start: date | None = None
    last_regular_end: date | None = None

    def values(self) -> list[str]:
        """The case as the columns of the file."""
        return [
            self.effective.isoformat(),
            self.termination.isoformat(),
            str(self.multiplier),
            self.unit,
            self.stub,
            "yes" if self.end_of_month else "no",
            *("" if day is None else day.isoformat() for day in self.inner()),
        ]

    def inner(self) -> tuple[date | None, date | None]:
        return self.first_regular_start, self.last_regular_end

    def length(self) -> int:
        return (self.termination - self.effective).days


CASE_COLUMNS = [
    "effective",
    "termination",
    "multiplier",
    "unit",
    "stub",
    "end_of_month",
    "first_regular_start",
    "last_regular_end",
]


def clamped(year: int, month: int, day: int) -> date:
    """That day of the month, or the last one. The month may lie outside 1 to 12."""
    year, month = year + (month - 1) // 12, (month - 1) % 12 + 1
    return date(year, month, min(day, monthrange(year, month)[1]))


def is_month_end(day: date) -> bool:
    return (day + timedelta(days=1)).day == 1


def moved(day: date, count: int, unit: str, end_of_month: bool) -> date:
    """That many units later. This tool's own arithmetic, so that no input comes from the engine."""
    if unit in ("day", "week"):
        return day + timedelta(days=count * (7 if unit == "week" else 1))
    months = count * (12 if unit == "year" else 1)
    return clamped(day.year, day.month + months, 31 if end_of_month else day.day)


def end_of_month_answers(unit: str, *anchors: date) -> tuple[bool, ...]:
    """The values end_of_month may have when the regular periods start or end on these days."""
    if unit in ("month", "year") and all(map(is_month_end, anchors)):
        return (False, True)
    return (False,)


def schedule_cases() -> list[Case]:
    """The schedules of the grid, by a rule and in order."""
    cases: set[Case] = set()
    multipliers = {"month": (1, 2, 3, 6, 12), "year": (1,), "week": (2,), "day": (28,)}
    for year in (1904, 2000, 2024, 2100):
        for day in (28, 29, 30, 31):
            winter = clamped(year - 1, 12, day)
            february = clamped(year, 2, day)
            for unit, counts in multipliers.items():
                for count in counts:
                    # Something is left over: every stub, with the anchor on that day.
                    for start, end, position in (
                        (winter, date(year, 5, 17), "Final"),
                        (february, date(year, 9, 5), "Final"),
                        (date(year - 1, 11, 12), clamped(year, 5, day), "Initial"),
                        (date(year - 1, 7, 9), february, "Initial"),
                    ):
                        anchor = start if position == "Final" else end
                        for keep in end_of_month_answers(unit, anchor):
                            for length in ("Short", "Long"):
                                stub = length + position
                                cases.add(Case(start, end, count, unit, stub, keep))
                    # Nothing is left over, counted from the start and from the end.
                    for periods in (1, 2):
                        for keep in end_of_month_answers(unit, winter):
                            end = moved(winter, periods * count, unit, keep)
                            cases.add(Case(winter, end, count, unit, "", keep))
                            # An odd period at both ends, around the same regular ones.
                            early = winter - timedelta(days=20)
                            late = end + timedelta(days=40)
                            cases.add(Case(early, late, count, unit, "", keep, winter, end))
                        start = moved(february, -periods * count, unit, False)
                        cases.add(Case(start, february, count, unit))
    return sorted(cases, key=Case.values)


# --- ACT/ACT ICMA: two dates in a schedule

ICMA_MONTHS = (1, 2, 3, 4, 6, 12)
ICMA_COLUMNS = [*(name for name in CASE_COLUMNS if name != "unit"), "from", "to", "fraction"]


@dataclass(frozen=True)
class Accrual:
    """Two dates in a schedule that counts in months."""

    case: Case
    start: date
    end: date

    def values(self) -> list[str]:
        """The accrual as the columns of the file, without its fraction."""
        case = dict(zip(CASE_COLUMNS, self.case.values(), strict=True))
        del case["unit"]
        return [*case.values(), self.start.isoformat(), self.end.isoformat()]


def odd_periods(case: Case) -> list[tuple[date, date]]:
    """Where a schedule is odd, with this tool's own arithmetic."""
    first, last = case.inner()
    if not case.stub:
        return [
            *([] if first is None else [(case.effective, first)]),
            *([] if last is None else [(last, case.termination)]),
        ]
    at_the_start = case.stub.endswith("Initial")
    anchor, limit, sign = (
        (case.termination, case.effective, -1)
        if at_the_start
        else (case.effective, case.termination, 1)
    )

    def regular(count: int) -> date:
        return moved(anchor, sign * count * case.multiplier, case.unit, case.end_of_month)

    count = 0
    while (limit - regular(count + 1)).days * sign >= 0:
        count += 1
    if regular(count) == limit:
        return []
    if case.stub.startswith("Long") and count:
        count -= 1
    inner = regular(count)
    return [(limit, inner)] if at_the_start else [(inner, limit)]


def icma_cases() -> list[Case]:
    """The schedules of the file, by a rule. Many have a regular date in February."""
    cases: set[Case] = set()
    for year in (1904, 2000, 2024, 2100):
        for day in (28, 29, 30, 31):
            winter = clamped(year - 1, 12, day)
            february = clamped(year, 2, day)
            autumn = clamped(year, 10, day)
            for count in ICMA_MONTHS:
                # A short stub alone or beside regular periods, and a long one, which needs a
                # regular period to join and so a longer schedule. Two of the years have both.
                stubs = [
                    ("ShortFinal", winter, date(year, 5, 17), winter),
                    ("ShortInitial", date(year, 1, 12), autumn, autumn),
                ]
                if year in (2024, 2100):
                    stubs += [
                        ("LongFinal", winter, date(year + 1, 5, 17), winter),
                        ("LongInitial", date(year - 1, 1, 12), autumn, autumn),
                    ]
                for stub, start, end, anchor in stubs:
                    for keep in end_of_month_answers("month", anchor):
                        cases.add(Case(start, end, count, "month", stub, keep))
                for keep in end_of_month_answers("month", autumn):
                    # No stub. For some of these, only counting back from the end fits.
                    start = moved(autumn, -2 * count, "month", keep)
                    cases.add(Case(start, autumn, count, "month", "", keep))
                for keep in end_of_month_answers("month", february):
                    # Odd at both ends. For short periods, the first one covers three regular ones.
                    inner = february, moved(february, 2 * count, "month", keep)
                    early, late = inner[0] - timedelta(days=75), inner[1] + timedelta(days=40)
                    cases.add(Case(early, late, count, "month", "", keep, *inner))
    return sorted(cases, key=Case.values)


def icma_accruals() -> list[Accrual]:
    """The rows of the file: each schedule, each odd period, and dates inside that one."""
    found = []
    for case in icma_cases():
        found.append(Accrual(case, case.effective, case.termination))
        for start, end in odd_periods(case):
            found.append(Accrual(case, start, end))
            part = (end - start) // 4
            found.append(Accrual(case, start + part, end - part))
    return found


# --- business days

# The record, QuantLib's constant and QuantLib's name for it.
BUSINESS_DAYS = {
    "FOLLOWING": ("Following", "Following"),
    "MODFOLLOWING": ("ModifiedFollowing", "Modified Following"),
    "PRECEDING": ("Preceding", "Preceding"),
    "MODPRECEDING": ("ModifiedPreceding", "Modified Preceding"),
}
# The other records: the QuantLib names they have as aliases, and why they are not compared.
BUSINESS_DAYS_NOT_COMPARED: dict[str, tuple[list[str], str]] = {
    "FRN": ([], "each date depends on the one before, and QuantLib has no known counterpart"),
    "NEAREST": ([], "QuantLib's Nearest goes by the distance, and FpML's by the weekday"),
    "NONE": (["Unadjusted"], "nothing moves; only the adjusted schedules use it"),
}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MOVES_ON = ("EUTA", "NYFD", "GBLO", "JPTO")
MOVES_FROM, MOVES_TO, LAST_MONTH_END = 2026, 2030, 2060
EASTER_SUNDAYS = (
    date(2026, 4, 5),
    date(2027, 3, 28),
    date(2028, 4, 16),
    date(2029, 4, 1),
    date(2030, 4, 21),
)
STEPS = (-2, 1, 2, 10)
MOVE_COLUMNS = ["calendars", "mode", "date", *BUSINESS_DAYS, *(f"add {step}" for step in STEPS)]
# How far a date stays from both ends of its calendars: no move of this tool goes further.
ROOM = timedelta(days=45)


@dataclass(frozen=True)
class Move:
    """A date to adjust and to step from, on one or several calendars."""

    calendars: tuple[str, ...]
    mode: str
    day: date

    def values(self) -> list[str]:
        """The move as the columns of the file, without its results."""
        return ["+".join(self.calendars), self.mode, self.day.isoformat()]


class ClosedDays:
    """What QuantLib is given: weekends and closing days, straight from the vendored file."""

    def __init__(self, root: Path) -> None:
        self.weekend: dict[str, list[int]] = {}
        self.closed: dict[str, list[date]] = {}
        self.first: dict[str, date] = {}
        self.last: dict[str, date] = {}
        try:
            for entry in load_json(root, CALENDARS)["calendars"]:
                name = entry["calendar_id"]
                if entry["special_openings"] or len(entry["weekend"]) != 1:
                    raise CannotRun(
                        f"{CALENDARS}: {name}: has a special opening or a weekend that changes, "
                        "which this comparison does not cover"
                    )
                self.weekend[name] = entry["weekend"][0]["weekend_days"]
                self.closed[name] = [
                    date.fromisoformat(day["date"])
                    for day in (*entry["closures"], *entry["ad_hoc_closures"])
                    if day["status"] == "closed"
                ]
                first, last = entry["generation_range"]
                self.first[name], self.last[name] = map(date.fromisoformat, (first, last))
        except (KeyError, TypeError, ValueError) as error:
            raise CannotRun(
                f"{CALENDARS}: $: unknown structure ({type(error).__name__}: {error})"
            ) from error

    def leaves_room(self, names: tuple[str, ...], day: date) -> bool:
        first = max(self.first[name] for name in names) + ROOM
        return first <= day <= min(self.last[name] for name in names) - ROOM


def grid_moves(closed: ClosedDays) -> list[Move]:
    """The rows of the file, by a rule. Each calendar alone, each pair and all four together."""
    names = [name for name in MOVES_ON if name in closed.closed]
    groups = [*((name,) for name in names), *combinations(names, 2), tuple(names)]
    first, last = date(MOVES_FROM, 1, 1), date(MOVES_TO, 12, 31)
    days = [first + timedelta(days=count) for count in range((last - first).days + 1)]
    near_month_end = [day for day in days if (day - timedelta(days=2)).month != day.month]
    near_month_end += [day for day in days if (day + timedelta(days=2)).month != day.month]
    # After 2030, only the month ends that fall on a weekend.
    near_month_end += [
        clamped(year, month, 31)
        for year in range(MOVES_TO + 1, LAST_MONTH_END + 1)
        for month in range(1, 13)
    ]
    easter = [day + timedelta(days=count) for day in EASTER_SUNDAYS for count in range(-3, 3)]
    found = []
    for group in groups:
        weekend = {day for name in group for day in closed.weekend[name]}
        listed = {day for name in group for day in closed.closed[name]}
        chosen = {day for day in days if day in listed and day.weekday() not in weekend}
        chosen |= {day for day in near_month_end if day.weekday() in weekend}
        rows = [day for day in sorted({*chosen, *easter}) if closed.leaves_room(group, day)]
        for mode in ("all", "any") if len(group) > 1 else ("all",):
            found += [Move(group, mode, day) for day in rows]
    return found


# --- rolls

# The record, and QuantLib's class and function. The class is QuantLib's name for the roll.
ROLLS = {"IMM": ("IMM", "isIMMdate"), "SFE": ("ASX", "isASXdate")}
ROLLS_NOT_COMPARED = {
    "FRN": "each date depends on the one before, and QuantLib has no known counterpart",
    "IMMNZD": "QuantLib has no known counterpart",
    "EOM": "the last day of a month, which the schedules compare as end_of_month",
    "NONE": "no roll, so there is nothing to compare",
    **{str(day): "a plain day of the month, which the schedules compare" for day in range(1, 31)},
    **{day[:3].upper(): "every week on that day, so nothing is computed" for day in WEEKDAYS},
}
ROLL_COLUMNS = ["month", *ROLLS]
ROLL_YEARS = range(2000, 2100)
# QuantLib knows the years 1901 to 2199.
LIVE_ROLL_YEARS = range(1902, 2199)


def months_of(years: range) -> list[date]:
    """The first day of every month."""
    return [date(year, month, 1) for year in years for month in range(1, 13)]


# --- adjusted schedules

# The convention, and QuantLib's constant for it.
ADJUSTED_BY = {**{name: found[0] for name, found in BUSINESS_DAYS.items()}, "NONE": "Unadjusted"}
ADJUSTED_ON = (*((name,) for name in MOVES_ON), ("EUTA", "NYFD"), ("GBLO", "JPTO"))
# How many regular periods a schedule of the file has, by its number of months.
ADJUSTED_PERIODS = {1: 9, 3: 6, 6: 5, 12: 4}
ADJUSTED_FROM = 2027


@dataclass(frozen=True)
class Plan:
    """A schedule in months, adjusted on one or several calendars by one convention."""

    calendars: tuple[str, ...]
    mode: str
    convention: str
    case: Case

    def values(self) -> list[str]:
        """The plan as the columns of the file, without its dates."""
        case = dict(zip(CASE_COLUMNS, self.case.values(), strict=True))
        kept = [case[name] for name in ADJUSTED_COLUMNS if name in case]
        return ["+".join(self.calendars), self.mode, self.convention, *kept]


ADJUSTED_COLUMNS = [
    *("calendars", "mode", "convention"),
    *("effective", "termination", "multiplier", "stub", "end_of_month"),
    "dates",
]


def adjusted_cases(year: int) -> list[Case]:
    """The schedules of the file that start or end in a year. Two of them lose a period."""
    cases = []
    for count, periods in ADJUSTED_PERIODS.items():
        for number, keep in ((31, True), (31, False), (30, False)):
            start = clamped(year, 1, number)
            end = moved(start, periods * count, "month", keep)
            cases.append(Case(start, end, count, "month", "", keep))
            late = end + timedelta(days=17)
            cases.append(Case(start, late, count, "month", "ShortFinal", keep))
            anchor = clamped(year + 4, 10, number)
            early = moved(anchor, -periods * count, "month", keep) - timedelta(days=17)
            cases.append(Case(early, anchor, count, "month", "ShortInitial", keep))
    # A regular date on Sunday 8 August 2027, with the Monday after it or the Saturday before it.
    sunday = date(2027, 8, 8)
    monday, saturday = sunday + timedelta(days=1), sunday - timedelta(days=1)
    cases.append(Case(date(2027, 5, 8), monday, 1, "month", "ShortFinal"))
    cases.append(Case(saturday, date(2027, 11, 8), 1, "month", "ShortInitial"))
    return cases


def adjusted_plans(closed: ClosedDays) -> list[Plan]:
    """The rows of the file, by a rule. Each group of calendars has years of its own."""
    return [
        Plan(group, "all", convention, case)
        for index, group in enumerate(ADJUSTED_ON)
        if all(name in closed.closed for name in group)
        for case in adjusted_cases(ADJUSTED_FROM + index)
        for convention in ADJUSTED_BY
    ]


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
        self.calendars: dict[tuple[tuple[str, ...], str], Any] = {}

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

    def schedule(self, case: Case) -> list[date]:
        """QuantLib's own dates for a case."""
        return self.dates_and_anchor(case)[0]

    def dates_and_anchor(self, case: Case) -> tuple[list[date], date]:
        """QuantLib's own dates for a case, and the day they are counted from."""
        rules = self.module.DateGeneration
        if case.stub:
            rule = rules.Backward if case.stub.endswith("Initial") else rules.Forward
            dates, regular = self.generate(case, rule)
            # A long stub is the short one without its inner boundary.
            if case.stub.startswith("Long") and len(regular) > 1 and not all(regular):
                del dates[1 if case.stub.endswith("Initial") else -2]
            return dates, case.termination if rule == rules.Backward else case.effective
        dates, regular = self.generate(case, rules.Forward)
        first, last = case.inner()
        inside = regular[first is not None : len(regular) - (last is not None)]
        if not all(inside):
            # Counted from the start, the regular periods do not fit. QuantLib says so itself.
            dates, _ = self.generate(case, rules.Backward)
            return dates, last or case.termination
        return dates, first or case.effective

    def icma(self, accrual: Accrual) -> float:
        """ACT/ACT ICMA from one date to another, one regular period of the schedule at a time."""
        ql, case = self.module, accrual.case
        counter = self.counter(ICMA, accrual.end)
        first, last = self.day(accrual.start), self.day(accrual.end)
        _, anchor = self.dates_and_anchor(case)

        def regular(count: int) -> Any:
            """A regular date, computed by QuantLib as a number of periods from the anchor."""
            tenor = ql.Period(count * case.multiplier, ql.Months)
            return ql.NullCalendar().advance(
                self.day(anchor), tenor, ql.Unadjusted, case.end_of_month
            )

        months = (accrual.start.year - anchor.year) * 12 + accrual.start.month - anchor.month
        count, total = months // case.multiplier - 1, 0.0
        while regular(count) < last:
            start, end = regular(count), regular(count + 1)
            count += 1
            inside = max(first, start), min(last, end)
            if inside[0] < inside[1]:
                total += counter.yearFraction(*inside, start, end)
        return total

    def calendar(self, closed: ClosedDays, names: tuple[str, ...], mode: str) -> Any:
        """A calendar of QuantLib with the closing days of the file, or several joined."""
        ql = self.module
        if (names, mode) not in self.calendars:
            if len(names) == 1:
                [name] = names
                made = ql.BespokeCalendar(name)
                for weekday in closed.weekend[name]:
                    made.addWeekend(getattr(ql, WEEKDAYS[weekday]))
                for day in closed.closed[name]:
                    made.addHoliday(self.day(day))
            else:
                rule = ql.JoinHolidays if mode == "all" else ql.JoinBusinessDays
                alone = [self.calendar(closed, (name,), "all") for name in names]
                made = ql.JointCalendar(*alone, rule)
            self.calendars[names, mode] = made
        return self.calendars[names, mode]

    def move(self, closed: ClosedDays, move: Move, steps: tuple[int, ...]) -> list[str]:
        """By how many days each convention moves a date, and then each number of steps."""
        ql, day = self.module, self.day(move.day)
        calendar = self.calendar(closed, move.calendars, move.mode)
        reached = [
            calendar.adjust(day, getattr(ql, constant)) for constant, _ in BUSINESS_DAYS.values()
        ]
        reached += [calendar.advance(day, step, ql.Days) for step in steps]
        dates = [date(there.year(), there.month(), there.dayOfMonth()) for there in reached]
        return [str((there - move.day).days) for there in dates]

    def roll(self, name: str, month: date) -> str:
        """The days of a month that QuantLib counts among these dates: one, if all is well."""
        holder, function = ROLLS[name]
        is_one = getattr(getattr(self.module, holder), function)
        days = [month + timedelta(days=count) for count in range(31)]
        return joined([d for d in days if d.month == month.month and is_one(self.day(d), False)])

    def adjusted(self, closed: ClosedDays, plan: Plan) -> str:
        """QuantLib's dates for an adjusted schedule. Dates that land on one day are one date."""
        ql, case = self.module, plan.case
        calendar = self.calendar(closed, plan.calendars, plan.mode)
        convention = getattr(ql, ADJUSTED_BY[plan.convention])
        rules = ql.DateGeneration
        try:
            made = ql.Schedule(
                self.day(case.effective),
                self.day(case.termination),
                ql.Period(case.multiplier, ql.Months),
                calendar,
                convention,
                convention,
                rules.Backward if case.stub == "ShortInitial" else rules.Forward,
                case.end_of_month,
            )
        except RuntimeError as error:
            if "degenerate single date" not in str(error):
                raise
            made = [calendar.adjust(self.day(case.effective), convention)]
        return joined([date(day.year(), day.month(), day.dayOfMonth()) for day in made])

    def generate(self, case: Case, rule: Any) -> tuple[list[date], list[bool]]:
        """The dates, and for each period whether QuantLib calls it regular."""
        ql = self.module
        made = ql.Schedule(
            self.day(case.effective),
            self.day(case.termination),
            ql.Period(case.multiplier, getattr(ql, UNITS[case.unit])),
            ql.NullCalendar(),
            ql.Unadjusted,
            ql.Unadjusted,
            rule,
            case.end_of_month,
            *(ql.Date() if day is None else self.day(day) for day in case.inner()),
        )
        dates = [date(day.year(), day.month(), day.dayOfMonth()) for day in made]
        return dates, [bool(made.isRegular(index)) for index in range(1, len(dates))]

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
        for comparison in (*COMPARISONS, ICMA):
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


class Schedules:
    """The engine's schedules, from the frequency and stub records, and what is counted in them."""

    def __init__(self, root: Path, report: Report) -> None:
        load_json(root, CONVENTIONS)
        try:
            frequencies = load_frequencies(root / CONVENTIONS)
            self.stubs = load_stubs(root / CONVENTIONS)
            self.units = {record["period"]["unit"]: record for record in frequencies.values()}
        except (KeyError, TypeError, ValueError) as error:
            raise CannotRun(f"{CONVENTIONS}: $: is not usable; run validate.py") from error
        for kind, found, known in (
            ("frequency", self.units.keys(), {*UNITS, WHOLE_TERM}),
            ("stub", self.stubs.keys(), {*STUBS}),
        ):
            for name in sorted(found ^ known):
                what = "is not compared" if name in found else "is compared, but has no record"
                report.problem(CONVENTIONS, f"{kind} {name}", what)

    def periods(self, case: Case) -> tuple[Period, ...]:
        return schedule(
            self.units[case.unit],
            case.effective,
            case.termination,
            multiplier=case.multiplier,
            end_of_month=case.end_of_month,
            stub=self.stubs[case.stub] if case.stub else None,
            first_regular_start=case.first_regular_start,
            last_regular_end=case.last_regular_end,
        )

    def fraction(self, record: dict[str, Any], accrual: Accrual) -> Fraction | str:
        """The part of a year between two dates in a schedule, or what the engine says instead."""
        case = accrual.case
        try:
            result = year_fraction(
                record,
                accrual.start,
                accrual.end,
                schedule=self.periods(case),
                frequency=periods_per_year(self.units[case.unit], multiplier=case.multiplier),
            )
        except (KeyError, ValueError) as error:
            return f"an error ({error})"
        return Fraction(result.numerator, result.denominator)

    def dates(self, case: Case) -> str:
        """The dates as the file writes them, or what the engine says instead."""
        try:
            periods = self.periods(case)
        except (KeyError, ValueError) as error:
            return f"an error ({error})"
        return joined([periods[0].start, *(period.end for period in periods)])


def joined(dates: list[date]) -> str:
    return " ".join(day.isoformat() for day in dates)


def build_schedules(library: Library) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow([*CASE_COLUMNS, "dates"])
    for case in schedule_cases():
        writer.writerow([*case.values(), joined(library.schedule(case))])
    return text.getvalue().encode("utf-8")


def check_schedules(root: Path, engine: Schedules, report: Report) -> int:
    """Compare the engine with every schedule, and return how many there are."""
    header, rows = csv_rows(root, QUANTLIB_SCHEDULES)
    cases = schedule_cases()
    if header != [*CASE_COLUMNS, "dates"] or [row[:-1] for row in rows] != [
        case.values() for case in cases
    ]:
        report.problem(QUANTLIB_SCHEDULES, "$", "does not have the columns and rows of this tool")
        return 0
    for line, (case, row) in enumerate(zip(cases, rows, strict=True), start=2):
        actual = engine.dates(case)
        if row[-1] != actual:
            where = f"line {line}"
            report.problem(
                QUANTLIB_SCHEDULES, where, f"QuantLib gives {row[-1]} and the engine {actual}"
            )
    return len(cases)


def build_icma(library: Library) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(ICMA_COLUMNS)
    for accrual in icma_accruals():
        writer.writerow([*accrual.values(), repr(library.icma(accrual))])
    return text.getvalue().encode("utf-8")


def check_icma(root: Path, engine: Schedules, report: Report) -> int:
    """Compare the engine with every ACT/ACT ICMA fraction, and return how many there are."""
    record = records_by_id(root).get(ICMA.record)
    header, rows = csv_rows(root, QUANTLIB_ICMA)
    accruals = icma_accruals()
    if header != ICMA_COLUMNS or [row[:-1] for row in rows] != [a.values() for a in accruals]:
        report.problem(QUANTLIB_ICMA, "$", "does not have the columns and rows of this tool")
        return 0
    if record is None:
        return 0  # usable_comparisons reports it.
    for line, (accrual, row) in enumerate(zip(accruals, rows, strict=True), start=2):
        actual = engine.fraction(record, accrual)
        if isinstance(actual, str) or differs(row[-1], None, actual):
            where = f"line {line}"
            report.problem(
                QUANTLIB_ICMA, where, f"QuantLib gives {row[-1]} and the engine {actual}"
            )
    return len(accruals)


class BusinessDays:
    """The engine's business days, from the vendored calendars and the business-day records."""

    def __init__(self, root: Path, report: Report) -> None:
        load_json(root, CONVENTIONS)
        try:
            self.calendars = load_calendars(root / CALENDARS)
            self.records = load_business_days(root / CONVENTIONS)
        except (KeyError, TypeError, ValueError) as error:
            raise CannotRun(f"{CONVENTIONS} or {CALENDARS}: $: is not usable") from error
        known = BUSINESS_DAYS.keys() | BUSINESS_DAYS_NOT_COMPARED.keys()
        for name in sorted(self.records.keys() ^ known):
            found = name in self.records
            what = "is not compared" if found else "is compared, but has no record"
            report.problem(CONVENTIONS, f"business_day {name}", what)
        self.compared = [self.records[name] for name in BUSINESS_DAYS if name in self.records]

    def move(self, move: Move, steps: tuple[int, ...]) -> list[str]:
        """The same as Library.move, or what the engine says instead."""
        try:
            calendar = self.calendars.joint(move.calendars, mode=move.mode)
            reached = [adjust(record, move.day, calendar) for record in self.compared]
            reached += [calendar.add(move.day, step) for step in steps]
        except (KeyError, ValueError) as error:
            return [f"an error ({error})"]
        return [str((there.date - move.day).days) for there in reached]


def build_business_days(library: Library, closed: ClosedDays) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(MOVE_COLUMNS)
    for move in grid_moves(closed):
        writer.writerow([*move.values(), *library.move(closed, move, STEPS)])
    return text.getvalue().encode("utf-8")


def check_business_days(root: Path, moves: list[Move], report: Report) -> int:
    """Compare the engine with every move of the file, and return how many there are."""
    engine = BusinessDays(root, report)
    header, rows = csv_rows(root, QUANTLIB_BUSINESS_DAYS)
    if header != MOVE_COLUMNS or [row[:3] for row in rows] != [move.values() for move in moves]:
        where = QUANTLIB_BUSINESS_DAYS
        report.problem(where, "$", "does not have the columns and rows of this tool")
        return 0
    if len(engine.compared) != len(BUSINESS_DAYS):
        return 0  # The missing record is reported.
    for line, (move, row) in enumerate(zip(moves, rows, strict=True), start=2):
        actual = engine.move(move, STEPS)
        if row[3:] != actual:
            report.problem(
                QUANTLIB_BUSINESS_DAYS,
                f"line {line}",
                f"QuantLib moves by {', '.join(row[3:])} and the engine by {', '.join(actual)}",
            )
    return len(moves) * (len(BUSINESS_DAYS) + len(STEPS))


class Rolls:
    """The engine's rolls, from the records."""

    def __init__(self, root: Path, report: Report) -> None:
        load_json(root, CONVENTIONS)
        try:
            self.records = load_rolls(root / CONVENTIONS)
        except (KeyError, TypeError, ValueError) as error:
            raise CannotRun(f"{CONVENTIONS}: $: is not usable; run validate.py") from error
        for name in sorted(self.records.keys() ^ (ROLLS.keys() | ROLLS_NOT_COMPARED.keys())):
            found = name in self.records
            what = "is not compared" if found else "is compared, but has no record"
            report.problem(CONVENTIONS, f"roll {name}", what)

    def day(self, name: str, month: date) -> str:
        """The day of the roll, or what the engine says instead."""
        try:
            return roll_date(self.records[name], month.year, month.month).isoformat()
        except (KeyError, ValueError) as error:
            return f"an error ({error})"


def build_rolls(library: Library) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(ROLL_COLUMNS)
    for month in months_of(ROLL_YEARS):
        writer.writerow([f"{month:%Y-%m}", *(library.roll(name, month) for name in ROLLS)])
    return text.getvalue().encode("utf-8")


def check_rolls(root: Path, report: Report) -> int:
    """Compare the engine with every roll of the file, and return how many there are."""
    engine = Rolls(root, report)
    header, rows = csv_rows(root, QUANTLIB_ROLLS)
    months = months_of(ROLL_YEARS)
    if header != ROLL_COLUMNS or [row[:1] for row in rows] != [[f"{m:%Y-%m}"] for m in months]:
        report.problem(QUANTLIB_ROLLS, "$", "does not have the columns and rows of this tool")
        return 0
    for line, (month, row) in enumerate(zip(months, rows, strict=True), start=2):
        actual = [engine.day(name, month) for name in ROLLS]
        if row[1:] != actual:
            what = f"QuantLib gives {', '.join(row[1:])} and the engine {', '.join(actual)}"
            report.problem(QUANTLIB_ROLLS, f"line {line}", what)
    return len(months) * len(ROLLS)


class AdjustedSchedules:
    """The engine's adjusted schedules."""

    def __init__(self, root: Path, schedules: Schedules) -> None:
        self.schedules = schedules
        self.calendars = load_calendars(root / CALENDARS)
        self.records = load_business_days(root / CONVENTIONS)

    def difference(self, plan: Plan, quantlib: str) -> str | None:
        """What the engine says, or None when QuantLib's dates say the same."""
        try:
            periods = self.schedules.periods(plan.case)
            calendar = self.calendars.joint(plan.calendars, mode=plan.mode)
            record = self.records[plan.convention]
            days = [periods[0].start, *(period.end for period in periods)]
            alone = {adjust(record, day, calendar).date for day in days}
        except (KeyError, ValueError) as error:
            return f"an error ({error})"
        three = dict.fromkeys(("convention", "effective", "termination"), record)
        try:
            result = adjust_schedule(periods, calendar, **three)
        except ValueError as error:
            # Right when two dates land on the same day, and QuantLib keeps one of them.
            same = len(alone) < len(days) and joined(sorted(alone)) == quantlib
            return None if same else f"an error ({error})"
        actual = joined([result[0].start.date, *(period.end.date for period in result)])
        return None if actual == quantlib else actual


def build_adjusted(library: Library, closed: ClosedDays) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(ADJUSTED_COLUMNS)
    for plan in adjusted_plans(closed):
        writer.writerow([*plan.values(), library.adjusted(closed, plan)])
    return text.getvalue().encode("utf-8")


def check_adjusted(root: Path, closed: ClosedDays, schedules: Schedules, report: Report) -> int:
    """Compare the engine with every adjusted schedule, and return how many there are."""
    engine = AdjustedSchedules(root, schedules)
    header, rows = csv_rows(root, QUANTLIB_ADJUSTED)
    plans = adjusted_plans(closed)
    if header != ADJUSTED_COLUMNS or [row[:-1] for row in rows] != [p.values() for p in plans]:
        report.problem(QUANTLIB_ADJUSTED, "$", "does not have the columns and rows of this tool")
        return 0
    if ADJUSTED_BY.keys() - engine.records.keys():
        return 0  # The missing record is reported.
    for line, (plan, row) in enumerate(zip(plans, rows, strict=True), start=2):
        actual = engine.difference(plan, row[-1])
        if actual is not None:
            what = f"QuantLib gives {row[-1]} and the engine {actual}"
            report.problem(QUANTLIB_ADJUSTED, f"line {line}", what)
    return len(plans)


def usable_comparisons(
    records: dict[str, dict[str, Any]], report: Report
) -> list[tuple[Comparison, dict[str, Any], int | None]]:
    """Each comparison with its record. Every record is compared or named as not compared."""
    compared = {comparison.record for comparison in (*COMPARISONS, ICMA)}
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
        shown = [
            "" if now == left else now for left, now in zip(["", *values], values, strict=False)
        ]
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


def csv_rows(root: Path, name: str) -> tuple[list[str], list[list[str]]]:
    """The header line and the other lines of a grid."""
    try:
        text = read_bytes(root / name, name).decode("utf-8")
    except UnicodeDecodeError as error:
        raise CannotRun(f"{name}: $: is not UTF-8 text") from error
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
    header, rows = csv_rows(root, QUANTLIB_GRID)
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


def check_evidence(root: Path, moves: list[Move], report: Report) -> None:
    """A record states the comparison exactly as it was made, or not at all."""

    def span(pairs: list[tuple[date, date]]) -> dict[str, str]:
        return {
            "from": min(d1 for d1, _ in pairs).isoformat(),
            "to": max(d2 for _, d2 in pairs).isoformat(),
            "source": f"QuantLib {VERSION}",
        }

    # The name in QuantLib and the range, by concept: two of them share the ids FRN and NONE.
    whole_grid = span(grid_pairs())
    day_counts = {comparison.record: (comparison.name, whole_grid) for comparison in COMPARISONS}
    accruals = [(accrual.start, accrual.end) for accrual in icma_accruals()]
    day_counts[ICMA.record] = ICMA.name, span(accruals)
    moved_days = [move.day for move in moves]
    moved_span = span([(min(moved_days), max(moved_days))])
    business_days = {name: (shown, moved_span) for name, (_, shown) in BUSINESS_DAYS.items()}
    months = months_of(ROLL_YEARS)
    roll_span = span([(months[0], clamped(months[-1].year, months[-1].month, 31))])
    rolls = {name: (holder, roll_span) for name, (holder, _) in ROLLS.items()}
    compared: dict[str, dict[str, tuple[str, dict[str, str]]]] = {
        "day_count": day_counts,
        "business_day": business_days,
        "roll": rolls,
    }
    others = {
        ("business_day", name): kept for name, (kept, _) in BUSINESS_DAYS_NOT_COMPARED.items()
    }
    listed = [
        (concept, f"$.records.{concept}[{index}]", name, record)
        for concept, records in (
            ("day_count", records_by_id(root)),
            ("business_day", load_business_days(root / CONVENTIONS)),
            ("roll", load_rolls(root / CONVENTIONS)),
        )
        for index, (name, record) in enumerate(records.items())
    ]
    for concept, at, name, record in listed:
        evidence = record["verification"]
        expected, covered = compared[concept].get(name, (None, None))
        if evidence.get("coverage", []) != ([] if covered is None else [covered]):
            report.problem(
                CONVENTIONS, f"{at}.verification.coverage", "is not the range of the grid"
            )
        if ("quantlib_oracle" in evidence["basis"]) != (expected is not None):
            report.problem(CONVENTIONS, f"{at}.verification.basis", "does not match the comparison")
        kept = others.get((concept, name), [])
        if record["aliases"]["quantlib"] != (kept if expected is None else [expected]):
            report.problem(
                CONVENTIONS, f"{at}.aliases.quantlib", "is not the name that was compared"
            )
        cited = f"QuantLib {VERSION}, {expected}"
        if expected is not None and not evidence.get("reference", "").endswith(cited):
            report.problem(
                CONVENTIONS, f"{at}.verification.reference", f"does not end with {cited}"
            )


def random_pairs(count: int, seed: int) -> Iterator[tuple[date, date]]:
    """Half of the periods last at most five years. Half of the days are near a month end."""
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


# Random schedules stay far enough from the ends of QuantLib's calendar for one more period, which
# it computes before it stops.
SCHEDULES_FROM, SCHEDULES_TO = date(1907, 1, 1), date(2190, 12, 31)
RANDOM_MULTIPLIERS = {
    "day": (1, 7, 28, 30, 90, 91, 182, 364),
    "week": (1, 2, 4, 13, 26, 52),
    "month": (1, 2, 3, 4, 6, 9, 12, 18),
    "year": (1, 2, 3, 5),
}


def random_case(source: random.Random, unit: str, count: int) -> Case:
    span = (SCHEDULES_TO - SCHEDULES_FROM).days

    def some_day(earliest: date, longest: int) -> date:
        """Half of the time one of the last four days of a month."""
        day = earliest + timedelta(days=source.randint(1, longest))
        if source.random() < 0.5:
            day = clamped(day.year, day.month, 31) - timedelta(days=source.randint(0, 3))
        return max(day, earliest + timedelta(days=1))

    start = some_day(SCHEDULES_FROM, span)
    one = {"day": 1, "week": 7, "month": 31, "year": 366}[unit] * count
    periods = source.randint(1, 30)
    kind = source.choice((*STUBS, "forward", "backward", "inner"))
    if kind in STUBS:
        end = some_day(start, one * periods)
        anchor = end if kind.endswith("Initial") else start
        keep = source.choice(end_of_month_answers(unit, anchor))
        return Case(start, end, count, unit, kind, keep)
    keep = source.choice(end_of_month_answers(unit, start))
    step = -count if kind == "backward" else count
    start, end = sorted((start, moved(start, step * periods, unit, keep)))
    if kind != "inner":
        return Case(start, end, count, unit, "", keep)
    early = start - timedelta(days=source.randint(1, one * 2))
    late = some_day(end, one * 2)
    outer = source.choice(("first", "last", "both"))
    return Case(
        start if outer == "last" else early,
        end if outer == "first" else late,
        count,
        unit,
        "",
        keep,
        None if outer == "last" else start,
        None if outer == "first" else end,
    )


def random_cases(count: int, seed: int) -> Iterator[Case]:
    """Every kind of schedule. Half of the days are near a month end."""
    source = random.Random(seed)
    while count:
        unit = source.choice(("day", "week", "month", "month", "month", "month", "year"))
        case = random_case(source, unit, source.choice(RANDOM_MULTIPLIERS[unit]))
        if SCHEDULES_FROM <= case.effective and case.termination <= SCHEDULES_TO:
            count -= 1
            yield case


def random_accruals(count: int, seed: int) -> Iterator[Accrual]:
    """Whole schedules, odd periods and any two dates. Half of the days are near a month end."""
    source = random.Random(seed)

    def some_day(case: Case) -> date:
        day = case.effective + timedelta(days=source.randint(0, case.length()))
        if source.random() < 0.5:
            day = clamped(day.year, day.month, 31) - timedelta(days=source.randint(0, 3))
        return min(max(day, case.effective), case.termination)

    while count:
        case = random_case(source, "month", source.choice(ICMA_MONTHS))
        if case.effective < SCHEDULES_FROM or case.termination > SCHEDULES_TO:
            continue
        count -= 1
        kind = source.choice(("whole", "odd", "any", "any"))
        if kind == "whole":
            yield Accrual(case, case.effective, case.termination)
        elif kind == "odd" and odd_periods(case):
            yield Accrual(case, *source.choice(odd_periods(case)))
        else:
            yield Accrual(case, *sorted((some_day(case), some_day(case))))


def random_moves(closed: ClosedDays, count: int, seed: int) -> Iterator[tuple[Move, int]]:
    """Dates on one to four of all the calendars, each with a number of steps.

    A third of the dates are closing days, and a third are near a month end.
    """
    source = random.Random(seed)
    names = sorted(closed.closed)
    while count:
        group = tuple(source.sample(names, source.randint(1, 4)))
        first = max(closed.first[name] for name in group)
        last = min(closed.last[name] for name in group)
        day = first + timedelta(days=source.randint(0, (last - first).days))
        kind = source.choice(("any", "closed", "month end"))
        if kind == "closed":
            day = source.choice(closed.closed[group[0]])
        elif kind == "month end":
            day = clamped(day.year, day.month, 31) + timedelta(days=source.randint(-3, 3))
        if closed.leaves_room(group, day):
            count -= 1
            steps = source.choice((-1, 1)) * source.randint(1, 15)
            yield Move(group, source.choice(("all", "any")), day), steps


def random_plans(closed: ClosedDays, count: int, seed: int) -> Iterator[Plan]:
    """Schedules of up to ten years on one to three of all the calendars.

    Half of the days are near a month end, and one odd period in four has at most three days, so
    that dates land on the same day.
    """
    source = random.Random(seed)
    names = sorted(closed.closed)
    while count:
        group = tuple(source.sample(names, source.randint(1, 3)))
        first = max(closed.first[name] for name in group)
        last = min(closed.last[name] for name in group)
        anchor = first + timedelta(days=source.randint(0, (last - first).days))
        if source.random() < 0.5:
            anchor = clamped(anchor.year, anchor.month, 31) - timedelta(days=source.randint(0, 3))
        months = source.choice(tuple(ADJUSTED_PERIODS))
        stub = source.choice(("", "ShortInitial", "ShortFinal"))
        sign = -1 if stub == "ShortInitial" else 1
        keep = source.choice(end_of_month_answers("month", anchor))
        periods = source.randint(1, max(1, 120 // months))
        other = moved(anchor, sign * periods * months, "month", keep)
        if stub:
            longest = 3 if source.random() < 0.25 else 28 * months
            other += timedelta(days=sign * source.randint(1, longest))
        start, end = sorted((anchor, other))
        if closed.leaves_room(group, start) and closed.leaves_room(group, end):
            count -= 1
            case = Case(start, end, months, "month", stub, keep)
            mode, convention = source.choice(("all", "any")), source.choice(tuple(ADJUSTED_BY))
            yield Plan(group, mode, convention, case)


def compare_live_adjusted(
    library: Library,
    root: Path,
    closed: ClosedDays,
    schedules: Schedules,
    count: int,
    seed: int,
    report: Report,
) -> None:
    engine = AdjustedSchedules(root, schedules)
    for plan in random_plans(closed, count, seed):
        expected = library.adjusted(closed, plan)
        actual = engine.difference(plan, expected)
        if actual is not None:
            shown = ",".join(plan.values())
            report.problem("QuantLib", shown, f"gives {expected} and the engine {actual}")


def compare_live_rolls(library: Library, root: Path, report: Report) -> int:
    engine = Rolls(root, report)
    months = months_of(LIVE_ROLL_YEARS)
    for month in months:
        for name in ROLLS:
            expected, actual = library.roll(name, month), engine.day(name, month)
            if expected != actual:
                what = f"gives {expected} and the engine {actual}"
                report.problem("QuantLib", f"{name}, {month:%Y-%m}", what)
    return len(months) * len(ROLLS)


def compare_live_business_days(
    library: Library, root: Path, closed: ClosedDays, count: int, seed: int, report: Report
) -> None:
    engine = BusinessDays(root, report)
    if len(engine.compared) != len(BUSINESS_DAYS):
        return  # The missing record is reported.
    for move, step in random_moves(closed, count, seed):
        expected, actual = library.move(closed, move, (step,)), engine.move(move, (step,))
        if expected != actual:
            shown = f"{','.join(move.values())}, {step} steps"
            what = f"moves by {', '.join(expected)} and the engine by {', '.join(actual)}"
            report.problem("QuantLib", shown, what)


def compare_live_icma(
    library: Library, root: Path, engine: Schedules, count: int, seed: int, report: Report
) -> None:
    record = records_by_id(root).get(ICMA.record)
    if record is None:
        return  # usable_comparisons reports it.
    for accrual in random_accruals(count, seed):
        expected, actual = repr(library.icma(accrual)), engine.fraction(record, accrual)
        if isinstance(actual, str) or differs(expected, None, actual):
            shown = ",".join(accrual.values())
            report.problem("QuantLib", shown, f"gives {expected} and the engine {actual}")


@dataclass(frozen=True)
class Counts:
    """How many random cases of each kind --check-live tries."""

    pairs: int
    schedules: int
    icma: int
    business_days: int
    adjusted: int


def compare_live_schedules(
    library: Library, engine: Schedules, count: int, seed: int, report: Report
) -> None:
    for case in random_cases(count, seed):
        expected, actual = joined(library.schedule(case)), engine.dates(case)
        if expected != actual:
            shown = ",".join(case.values())
            report.problem("QuantLib", shown, f"gives {expected} and the engine {actual}")


def rebuild(library: Library, root: Path, closed: ClosedDays, report: Report) -> dict[str, bytes]:
    """Every file as QuantLib gives it, or none when the table of day counters is wrong."""
    universe = library.universe(report)
    if report.problems:
        return {}
    return {
        UNIVERSE: universe,
        QUANTLIB_GRID: build_grid(library, root, report),
        QUANTLIB_SCHEDULES: build_schedules(library),
        QUANTLIB_ICMA: build_icma(library),
        QUANTLIB_BUSINESS_DAYS: build_business_days(library, closed),
        QUANTLIB_ROLLS: build_rolls(library),
        QUANTLIB_ADJUSTED: build_adjusted(library, closed),
    }


def compare_live_files(root: Path, rebuilt: dict[str, bytes], report: Report) -> None:
    for name, content in rebuilt.items():
        if read_bytes(root / name, name) != content:
            report.problem(name, "$", f"is not what QuantLib {VERSION} gives")
        else:
            print(f"{name}: the same bytes from QuantLib {VERSION}")


def compare_live_day_counts(
    library: Library, root: Path, count: int, seed: int, report: Report
) -> tuple[int, int]:
    """Returns how many values were compared, and how many differences have a verdict."""
    triage = Triage(root, report)
    usable = usable_comparisons(records_by_id(root), report)
    covered = compared = 0
    for d1, d2 in random_pairs(count, seed):
        for comparison, record, fixed in usable:
            if d1.year < comparison.first_year or d2.year > comparison.last_year:
                continue
            compared += 1
            exact = engine_fraction(record, comparison, d1, d2)
            fraction = library.fraction(comparison, d1, d2)
            days = None if fixed is None else library.days(comparison, d1, d2)
            wrong = differs(repr(fraction), None, exact)
            wrong = wrong or (days is not None and differs(str(days), fixed, exact))
            if not wrong:
                continue
            if triage.covers(comparison.record, d1, d2):
                covered += 1
                continue
            report.problem(
                "QuantLib",
                f"{comparison.column}, {d1} to {d2}",
                f"gives {fraction!r} and {days} days, and the engine {exact}",
            )
    return compared, covered


def check_live(root: Path, counts: Counts, seed: int, report: Report) -> str:
    library, closed = Library(), ClosedDays(root)
    rebuilt = rebuild(library, root, closed, report)
    if not rebuilt:
        return ""
    compare_live_files(root, rebuilt, report)
    print(
        f"random pairs: {counts.pairs}, random schedules: {counts.schedules}, "
        f"random ACT/ACT ICMA periods: {counts.icma}, "
        f"random business days: {counts.business_days}, "
        f"random adjusted schedules: {counts.adjusted}, seed {seed}"
    )
    engine = Schedules(root, report)
    compare_live_schedules(library, engine, counts.schedules, seed, report)
    compare_live_icma(library, root, engine, counts.icma, seed, report)
    compare_live_business_days(library, root, closed, counts.business_days, seed, report)
    compare_live_adjusted(library, root, closed, engine, counts.adjusted, seed, report)
    rolls = compare_live_rolls(library, root, report)
    compared, covered = compare_live_day_counts(library, root, counts.pairs, seed, report)
    return (
        f"{compared} comparisons on random pairs, {covered} differences with a verdict, "
        f"{counts.schedules} random schedules, {counts.icma} random ACT/ACT ICMA periods, "
        f"{counts.business_days} random business days, {counts.adjusted} random adjusted "
        f"schedules, {rolls} rolls"
    )


def write(root: Path, day: str, report: Report) -> str:
    library = Library()
    contents = rebuild(library, root, ClosedDays(root), report)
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
    return f"wrote {', '.join(FILES)}"


def check_day_counts(root: Path, report: Report) -> tuple[int, int]:
    """Compare every value of the grid, and return how many values and used verdicts there are."""
    triage = Triage(root, report)
    values = check_grid(root, triage, report)
    if values:
        triage.report_unused(report)
    return values, len(triage.used)


def check(root: Path, report: Report) -> str:
    check_files(root, report)
    values, verdicts = check_day_counts(root, report)
    closed = ClosedDays(root)
    moves = grid_moves(closed)
    check_evidence(root, moves, report)
    engine = Schedules(root, report)
    schedules = check_schedules(root, engine, report)
    icma = check_icma(root, engine, report)
    moved_days = check_business_days(root, moves, report)
    rolls = check_rolls(root, report)
    adjusted = check_adjusted(root, closed, engine, report)
    return (
        f"{values} day counts, {schedules} schedules, {icma} ACT/ACT ICMA fractions, "
        f"{moved_days} moves to a business day, {rolls} rolls and {adjusted} adjusted schedules "
        f"from QuantLib {VERSION}, "
        f"{verdicts} verdicts used"
    )


def positive(text: str) -> int:
    if not text.isdecimal() or int(text) == 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a positive number")
    return int(text)


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="compare the engine with the files")
    mode.add_argument("--write", action="store_true", help="write the files from QuantLib")
    mode.add_argument("--check-live", action="store_true", help="compare with QuantLib itself")
    parser.add_argument("--date", type=date_argument, help="day of the extraction, with --write")
    parser.add_argument("--pairs", type=positive, help="random pairs, with --check-live")
    parser.add_argument("--schedules", type=positive, help="random schedules, with --check-live")
    parser.add_argument("--icma", type=positive, help="random periods, with --check-live")
    parser.add_argument("--business-days", type=positive, help="random dates, with --check-live")
    parser.add_argument("--adjusted", type=positive, help="random schedules, with --check-live")
    parser.add_argument("--seed", type=int, help="random by default, with --check-live")
    args = parser.parse_args(argv)
    if args.write != (args.date is not None):
        parser.error("--write and --date go together")
    live_only = (
        *(args.pairs, args.schedules, args.icma, args.business_days, args.adjusted),
        args.seed,
    )
    if not args.check_live and any(value is not None for value in live_only):
        names = "--pairs, --schedules, --icma, --business-days, --adjusted and --seed"
        parser.error(f"{names} go with --check-live only")

    report = Report("quantlib_oracle")
    done = ""
    try:
        if args.check:
            done = check(args.root, report)
        elif args.write:
            done = write(args.root, args.date, report)
        else:
            seed = random.SystemRandom().randrange(2**32) if args.seed is None else args.seed
            counts = Counts(
                pairs=args.pairs or 100_000,
                schedules=args.schedules or 20_000,
                icma=args.icma or 20_000,
                business_days=args.business_days or 20_000,
                adjusted=args.adjusted or 20_000,
            )
            done = check_live(args.root, counts, seed, report)
    except CannotRun as error:
        report.failed(error)
    return report.finish(done)


if __name__ == "__main__":
    raise SystemExit(main())
