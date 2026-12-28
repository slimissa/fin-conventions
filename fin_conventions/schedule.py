"""The dates of a schedule, from a frequency record and a stub record of conventions.json.

Every date is counted from one anchor, never from the date before it. One month after 31 August
is 30 September, and two months after it is 31 October. Counting on from 30 September would give
30 October instead, and the end of the month would be lost for good.

The dates are unadjusted: weekends and holidays play no part. Nothing here guesses. When the
regular periods do not fill the schedule, the caller says where the odd one goes. The caller also
always says on which day of a month the dates fall: either whether they stay at the end of the
month, or by a roll, a record that gives one day for each month.

An odd period also carries the regular periods that it lies in, because some day counts divide by
their length. They are counted from the anchor of the schedule, like every other date, and not
from the inner end of the odd period. That end can be shorter than the anchor: with coupons at
the end of October and June, the one in February is on the 28th.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fin_conventions._shared import (
    WEEKDAYS,
    UnsupportedConvention,
    check_date,
    is_integer,
    load_records,
)
from fin_conventions.roll import is_by_month, roll_date, weekday_number

_WEEK = "week"
_DAYS = {"day": 1, _WEEK: 7}
# How many months a unit has. No other unit has a number of them.
MONTHS = {"month": 1, "year": 12}
_WHOLE_TERM = "term"

_REGULAR, _SHORT, _LONG = "regular", "short", "long"


@dataclass(frozen=True)
class Period:
    """One period of a schedule. kind compares its length with a regular one.

    notional holds the regular periods that this one lies in, in order, each as its start and its
    end. A regular period lies in itself. It is empty when there are none: a whole term has no
    regular length, and a regular date can lie outside Python's calendar.
    """

    start: date
    end: date
    kind: str
    notional: tuple[tuple[date, date], ...]

    def __post_init__(self) -> None:
        if self.start >= self.end:
            raise ValueError(f"a period cannot run from {self.start} to {self.end}")
        if self.kind not in (_REGULAR, _SHORT, _LONG):
            raise ValueError(f"{self.kind} is not a kind of period")
        if not self.notional:
            return
        if any(start >= end for start, end in self.notional):
            raise ValueError("a regular period does not end after it starts")
        if any(a[1] != b[0] for a, b in zip(self.notional, self.notional[1:], strict=False)):
            raise ValueError("the regular periods do not touch")
        if self.notional[0][0] > self.start or self.notional[-1][1] < self.end:
            raise ValueError(f"the regular periods do not cover {self.start} to {self.end}")
        if any(end <= self.start or start >= self.end for start, end in self.notional):
            raise ValueError(f"a regular period lies outside {self.start} to {self.end}")


def check_periods(name: str, value: object) -> None:
    """Whether a value is what the function schedule returns: periods in order, without a gap."""
    if not isinstance(value, Sequence) or not all(isinstance(item, Period) for item in value):
        raise TypeError(f"{name} must be a sequence of Period, as the function schedule returns it")
    if not value:
        raise ValueError(f"{name} is empty")
    for before, after in zip(value, value[1:], strict=False):
        if before.end != after.start:
            raise ValueError(
                f"{name} has a gap or is not in order: a period ends on {before.end}, "
                f"and the next one starts on {after.start}"
            )


def _is_end_of_month(day: date) -> bool:
    return day.day == monthrange(day.year, day.month)[1]


def month_after(day: date, months: int) -> tuple[int, int] | None:
    """The year and the month that lie so many months later, or None outside Python's calendar."""
    count = day.year * 12 + day.month - 1 + months
    year, month = count // 12, count % 12 + 1
    return (year, month) if date.min.year <= year <= date.max.year else None


@dataclass(frozen=True)
class _Step:
    """One regular period: a number of units, and the day of a month on which it ends."""

    unit: str
    count: int
    end_of_month: bool
    roll: Mapping[str, Any] | None

    def _check_roll(self, roll: Mapping[str, Any], name: str, anchor: date) -> None:
        if self.unit in MONTHS:
            expected = roll_date(roll, anchor.year, anchor.month)
            if anchor != expected:
                raise ValueError(
                    f"{name} ({anchor}) is not on the roll, which gives {expected} in its month"
                )
        elif "weekday" in roll["rule"]:
            weekday = roll["rule"]["weekday"]
            if anchor.weekday() != weekday_number(weekday):
                actual = WEEKDAYS[anchor.weekday()]
                raise ValueError(
                    f"{name} ({anchor}) is not on the roll: it is a {actual}, and not a {weekday}"
                )

    def check_anchor(self, name: str, anchor: date) -> None:
        if self.roll is not None:
            self._check_roll(self.roll, name, anchor)
        if self.end_of_month and not _is_end_of_month(anchor):
            raise ValueError(f"end_of_month is True, but {name} ({anchor}) does not end its month")

    def from_anchor(self, anchor: date, periods: int) -> date | None:
        """The date that many periods away, or None when Python's calendar does not reach it."""
        moved = periods * self.count
        if self.unit in _DAYS:
            try:
                return anchor + timedelta(days=moved * _DAYS[self.unit])
            except OverflowError:
                return None
        there = month_after(anchor, moved * MONTHS[self.unit])
        if there is None:
            return None
        year, month = there
        if self.roll is not None:
            return roll_date(self.roll, year, month)
        last = monthrange(year, month)[1]
        return date(year, month, last if self.end_of_month else min(anchor.day, last))


def period_length(frequency: Mapping[str, Any], multiplier: int) -> tuple[str, int]:
    """The unit of one period and how many of them it has, after checking what the caller says."""
    if not is_integer(multiplier):
        raise TypeError(f"multiplier must be an integer, not {type(multiplier).__name__}")
    unit = frequency["period"]["unit"]
    if unit not in (*_DAYS, *MONTHS, _WHOLE_TERM):
        raise UnsupportedConvention(unit)
    if multiplier < 1:
        raise ValueError(f"multiplier is {multiplier}, and must be at least 1")
    if unit == _WHOLE_TERM and multiplier != 1:
        raise ValueError(f"multiplier is {multiplier}, and must be 1 for the unit {unit}")
    return unit, multiplier * frequency["period"]["multiplier"]


def _check_roll_and_unit(roll: Mapping[str, Any], unit: str) -> None:
    """A roll must say something about periods of this unit, and all that they need."""
    by_month, kind = is_by_month(roll), roll["rule"]["kind"]
    if kind == "chained":
        raise ValueError(
            "the roll is chained: its dates depend on business days, and chained_dates gives them"
        )
    if by_month and unit not in MONTHS:
        raise ValueError(f"the roll gives a day for each month, but the unit is {unit}")
    if kind == "weekday" and unit != _WEEK:
        raise ValueError(f"the roll is a weekday, but the unit is {unit}")
    if kind == "none" and unit in MONTHS:
        raise ValueError(
            f"the roll is {kind}, which does not say what a short month does: with the unit "
            f"{unit}, give end_of_month instead"
        )


def _step(
    frequency: Mapping[str, Any],
    multiplier: int,
    end_of_month: bool | None,
    roll: Mapping[str, Any] | None,
) -> _Step:
    """Check what the caller says about one period. A step in terms is never taken."""
    unit, count = period_length(frequency, multiplier)
    if roll is None:
        if end_of_month is None:
            raise ValueError("either end_of_month or roll must be given")
        if not isinstance(end_of_month, bool):
            raise TypeError(
                f"end_of_month must be True or False, not {type(end_of_month).__name__}"
            )
        if end_of_month and unit not in MONTHS:
            raise ValueError(f"end_of_month is True, but the unit is {unit}")
        return _Step(unit, count, end_of_month, None)
    if end_of_month is not None:
        raise ValueError("end_of_month and roll answer the same question: give only one of them")
    _check_roll_and_unit(roll, unit)
    return _Step(unit, count, False, roll)


def shift(
    anchor: date,
    periods: int,
    frequency: Mapping[str, Any],
    *,
    multiplier: int,
    end_of_month: bool | None = None,
    roll: Mapping[str, Any] | None = None,
) -> date:
    """The date that lies a number of periods after anchor, or before it when periods is negative.

    One period is multiplier times the unit of the frequency record. Either end_of_month or roll
    must be given, and never both. With months and years and end_of_month=False, the result keeps
    the day of anchor, or takes the last day of a month that is too short. With end_of_month=True,
    it is always the last day of its month, and anchor must be one too. With a roll that gives a
    day for each month, the result is that day in its month, and anchor must be on the roll too.

    Raises TypeError when an input has the wrong type, ValueError when the inputs do not fit
    together or the result is outside Python's calendar, and UnsupportedConvention when the unit
    is not implemented.
    """
    check_date("anchor", anchor)
    if not is_integer(periods):
        raise TypeError(f"periods must be an integer, not {type(periods).__name__}")
    step = _step(frequency, multiplier, end_of_month, roll)
    if step.unit == _WHOLE_TERM:
        raise ValueError(f"the unit {step.unit} has no length of its own")
    step.check_anchor("anchor", anchor)
    result = step.from_anchor(anchor, periods)
    if result is None:
        raise ValueError(f"{periods} periods from {anchor} is outside the calendar")
    return result


def periods_per_year(frequency: Mapping[str, Any], *, multiplier: int) -> int:
    """How many regular periods end in a year, for periods of 1, 2, 3, 4, 6 or 12 months.

    One period is multiplier times the unit of the frequency record.

    Raises ValueError for every other length, because no whole number of such periods makes a
    year, TypeError when multiplier is not an integer, and UnsupportedConvention when the unit is
    not implemented.
    """
    unit, count = period_length(frequency, multiplier)
    if unit not in MONTHS:
        raise ValueError(f"the unit is {unit}, and only months and years divide a year")
    months = count * MONTHS[unit]
    if months > 12 or 12 % months:
        raise ValueError(f"periods of {months} months do not divide a year")
    return 12 // months


def _count(step: _Step, anchor: date, limit: date) -> list[date]:
    """anchor and every regular date on the way to limit, in that order, limit included."""
    direction = 1 if limit > anchor else -1
    dates = [anchor]
    while True:
        day = step.from_anchor(anchor, direction * len(dates))
        if day is None or (day > limit if direction == 1 else day < limit):
            return dates
        dates.append(day)


def _divide(step: _Step, start: date, end: date) -> tuple[list[date], date]:
    """The dates that cut a stretch into regular periods, in order, and the anchor that did it."""
    step.check_anchor("the start of the regular periods", start)
    step.check_anchor("the end of the regular periods", end)
    forward = _count(step, start, end)
    if forward[-1] == end:
        return forward, start
    backward = _count(step, end, start)
    if backward[-1] == start:
        return backward[::-1], end
    raise ValueError(f"regular periods do not fill {start} to {end}: a stub is needed")


def _regular_periods(dates: list[date]) -> tuple[Period, ...]:
    pairs = zip(dates, dates[1:], strict=False)
    return tuple(Period(start, end, _REGULAR, ((start, end),)) for start, end in pairs)


def _notional(
    step: _Step, anchor: date, index: int, direction: int, limit: date
) -> tuple[tuple[date, date], ...]:
    """The regular periods around an odd one, from its inner end outwards until they reach limit.

    index is the number of periods from the anchor to the inner end. direction is 1 when the odd
    period comes after that end, and -1 when it comes before. Empty when the calendar ends first.
    """
    boundaries = []
    while True:
        day = step.from_anchor(anchor, index)
        if day is None:
            return ()
        boundaries.append(day)
        if day >= limit if direction == 1 else day <= limit:
            break
        index += direction
    boundaries.sort()
    return tuple(zip(boundaries, boundaries[1:], strict=False))


def _with_stub(
    step: _Step, effective: date, termination: date, stub: Mapping[str, Any]
) -> tuple[Period, ...]:
    position, length = stub["stub_period"]["position"], stub["stub_period"]["length"]
    if position not in ("initial", "final"):
        raise UnsupportedConvention(position)
    if length not in (_SHORT, _LONG):
        raise UnsupportedConvention(length)
    at_the_start = position == "initial"
    anchor, limit = (termination, effective) if at_the_start else (effective, termination)
    step.check_anchor("termination" if at_the_start else "effective", anchor)

    dates = _count(step, anchor, limit)
    if dates[-1] == limit:
        return _regular_periods(sorted(dates))
    # With no regular period to join, even a long stub is all there is, and it is short.
    kind = length if len(dates) > 1 else _SHORT
    if kind == _LONG:
        dates.pop()
    direction = -1 if at_the_start else 1
    around = _notional(step, anchor, direction * (len(dates) - 1), direction, limit)
    regular = _regular_periods(sorted(dates))
    if at_the_start:
        return (Period(effective, dates[-1], kind, around), *regular)
    return (*regular, Period(dates[-1], termination, kind, around))


def _with_inner_dates(
    step: _Step, effective: date, termination: date, first: date | None, last: date | None
) -> tuple[Period, ...]:
    given = [effective, *(day for day in (first, last) if day is not None), termination]
    if any(before >= after for before, after in zip(given, given[1:], strict=False)):
        shown = ", ".join(map(str, given))
        raise ValueError(f"the inner dates are not inside the schedule and in order: {shown}")
    dates, anchor = _divide(step, first or effective, last or termination)
    count = len(dates) - 1
    # The regular periods on each side are counted from the same anchor as the ones in between.
    start_index, end_index = (0, count) if anchor == dates[0] else (-count, 0)
    periods = _regular_periods(dates)
    if first is not None:
        kind = _compare(step.from_anchor(anchor, start_index - 1), effective, before=True)
        around = _notional(step, anchor, start_index, -1, effective)
        periods = (Period(effective, first, kind, around), *periods)
    if last is not None:
        kind = _compare(step.from_anchor(anchor, end_index + 1), termination, before=False)
        around = _notional(step, anchor, end_index, 1, termination)
        periods = (*periods, Period(last, termination, kind, around))
    return periods


def _compare(regular: date | None, actual: date, *, before: bool) -> str:
    """The kind of an outer period, from where it ends and where a regular one would.

    Without a regular date the calendar ends first, so the period is shorter.
    """
    if regular == actual:
        return _REGULAR
    if regular is None:
        return _SHORT
    return _LONG if (actual < regular) == before else _SHORT


def schedule(
    frequency: Mapping[str, Any],
    effective: date,
    termination: date,
    *,
    multiplier: int,
    end_of_month: bool | None = None,
    roll: Mapping[str, Any] | None = None,
    stub: Mapping[str, Any] | None = None,
    first_regular_start: date | None = None,
    last_regular_end: date | None = None,
) -> tuple[Period, ...]:
    """The periods from effective to termination, in order and without a gap.

    One regular period is multiplier times the unit of the frequency record. Either end_of_month
    or roll must be given, because the dates alone do not tell: three months after 30 November is
    the end of February either way, but three more months lead to 30 May or to 31 May. Both answer
    this question, so giving both is refused.

    end_of_month says whether a date at the end of its month stays there. roll is a roll record.
    When it gives a day for each month, every regular date is that day in its month, so a schedule
    that rolls on the 30th goes from 28 February to 30 May. When it is a weekday, the unit must be
    the week. When it is none, the unit must be the day, the week or the term. The day that the
    dates are counted from must lie on the roll. It is never moved there: where it does not, the
    period is odd, and an inner date says so.

    What does not fill a regular period goes where stub says, a stub record. The regular periods
    are then counted from the other end of the schedule. first_regular_start and last_regular_end
    give the inner end of an odd period at the start and at the end instead. Without any of
    these, the regular periods must fill the schedule exactly, counted from effective or, failing
    that, from termination. Each odd period also names the regular periods that it lies in,
    counted from the same day.

    Raises TypeError when an input has the wrong type, ValueError when the inputs do not fit
    together or a stub is needed, and UnsupportedConvention when a record is not implemented.
    """
    check_date("effective", effective)
    check_date("termination", termination)
    for name, day in (
        ("first_regular_start", first_regular_start),
        ("last_regular_end", last_regular_end),
    ):
        if day is not None:
            check_date(name, day)
    step = _step(frequency, multiplier, end_of_month, roll)
    if termination <= effective:
        raise ValueError(f"termination ({termination}) is not after effective ({effective})")

    has_inner_date = first_regular_start is not None or last_regular_end is not None
    if stub is not None and has_inner_date:
        raise ValueError("a stub and an inner date both say where the odd period goes")
    if step.unit == _WHOLE_TERM:
        if stub is not None or has_inner_date:
            raise ValueError(f"the unit {step.unit} is one period, with no stub or inner date")
        return (Period(effective, termination, _REGULAR, ()),)
    if stub is not None:
        return _with_stub(step, effective, termination, stub)
    return _with_inner_dates(step, effective, termination, first_regular_start, last_regular_end)


def load_frequencies(path: str | Path) -> dict[str, dict[str, Any]]:
    """The frequency records of a conventions.json file, by id."""
    return load_records(path, "frequency")


def load_stubs(path: str | Path) -> dict[str, dict[str, Any]]:
    """The stub records of a conventions.json file, by id."""
    return load_records(path, "stub")
