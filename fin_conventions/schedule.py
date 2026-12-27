"""The dates of a schedule, from a frequency record and a stub record of conventions.json.

Every date is counted from one anchor, never from the date before it. One month after 31 August
is 30 September, and two months after it is 31 October. Counting on from 30 September would give
30 October instead, and the end of the month would be lost for good.

The dates are unadjusted: weekends and holidays play no part. Nothing here guesses. When the
regular periods do not fill the schedule, the caller says where the odd one goes, and the caller
always says whether the dates stay at the end of the month.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fin_conventions._shared import UnsupportedConvention, check_date, load_records

_DAYS = {"day": 1, "week": 7}
_MONTHS = {"month": 1, "year": 12}
_WHOLE_TERM = "term"

_REGULAR, _SHORT, _LONG = "regular", "short", "long"


@dataclass(frozen=True)
class Period:
    """One period of a schedule. kind compares its length with a regular one."""

    start: date
    end: date
    kind: str

    def __post_init__(self) -> None:
        if self.start >= self.end:
            raise ValueError(f"a period cannot run from {self.start} to {self.end}")
        if self.kind not in (_REGULAR, _SHORT, _LONG):
            raise ValueError(f"{self.kind} is not a kind of period")


def _is_end_of_month(day: date) -> bool:
    return day.day == monthrange(day.year, day.month)[1]


def _is_integer(value: object) -> bool:
    """True and False are integers to Python, but nobody means a number by them."""
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class _Step:
    """One regular period: a number of units, and what happens at the end of a month."""

    unit: str
    count: int
    end_of_month: bool

    def check_anchor(self, name: str, anchor: date) -> None:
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
        months = anchor.year * 12 + anchor.month - 1 + moved * _MONTHS[self.unit]
        year, month = months // 12, months % 12 + 1
        if not date.min.year <= year <= date.max.year:
            return None
        last = monthrange(year, month)[1]
        return date(year, month, last if self.end_of_month else min(anchor.day, last))


def _step(frequency: Mapping[str, Any], multiplier: int, end_of_month: bool) -> _Step:
    """Check what the caller says about one period. A step in terms is never taken."""
    if not _is_integer(multiplier):
        raise TypeError(f"multiplier must be an integer, not {type(multiplier).__name__}")
    if not isinstance(end_of_month, bool):
        raise TypeError(f"end_of_month must be True or False, not {type(end_of_month).__name__}")
    unit = frequency["period"]["unit"]
    if unit not in (*_DAYS, *_MONTHS, _WHOLE_TERM):
        raise UnsupportedConvention(unit)
    if multiplier < 1:
        raise ValueError(f"multiplier is {multiplier}, and must be at least 1")
    if unit == _WHOLE_TERM and multiplier != 1:
        raise ValueError(f"multiplier is {multiplier}, and must be 1 for the unit {unit}")
    if end_of_month and unit not in _MONTHS:
        raise ValueError(f"end_of_month is True, but the unit is {unit}")
    return _Step(unit, multiplier * frequency["period"]["multiplier"], end_of_month)


def shift(
    anchor: date,
    periods: int,
    frequency: Mapping[str, Any],
    *,
    multiplier: int,
    end_of_month: bool,
) -> date:
    """The date that lies a number of periods after anchor, or before it when periods is negative.

    One period is multiplier times the unit of the frequency record. With months and years, the
    result keeps the day of anchor, or takes the last day of a month that is too short. With
    end_of_month, it is always the last day of its month, and anchor must be one too.

    Raises TypeError when an input has the wrong type, ValueError when the inputs do not fit
    together or the result is outside Python's calendar, and UnsupportedConvention when the unit
    is not implemented.
    """
    check_date("anchor", anchor)
    if not _is_integer(periods):
        raise TypeError(f"periods must be an integer, not {type(periods).__name__}")
    step = _step(frequency, multiplier, end_of_month)
    if step.unit == _WHOLE_TERM:
        raise ValueError(f"the unit {step.unit} has no length of its own")
    step.check_anchor("anchor", anchor)
    result = step.from_anchor(anchor, periods)
    if result is None:
        raise ValueError(f"{periods} periods from {anchor} is outside the calendar")
    return result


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


def _periods(dates: list[date], first: str = _REGULAR, last: str = _REGULAR) -> tuple[Period, ...]:
    kinds = [_REGULAR] * (len(dates) - 1)
    kinds[0], kinds[-1] = first, last
    return tuple(Period(*period) for period in zip(dates, dates[1:], kinds, strict=False))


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
    kind = _REGULAR
    if dates[-1] != limit:
        # With no regular period to join, even a long stub is all there is, and it is short.
        kind = length if len(dates) > 1 else _SHORT
        if kind == _LONG:
            dates.pop()
        dates.append(limit)
    if at_the_start:
        dates.reverse()
    if len(dates) == 2:
        return _periods(dates, kind, kind)
    return _periods(dates, first=kind) if at_the_start else _periods(dates, last=kind)


def _with_inner_dates(
    step: _Step, effective: date, termination: date, first: date | None, last: date | None
) -> tuple[Period, ...]:
    given = [effective, *(day for day in (first, last) if day is not None), termination]
    if any(before >= after for before, after in zip(given, given[1:], strict=False)):
        shown = ", ".join(map(str, given))
        raise ValueError(f"the inner dates are not inside the schedule and in order: {shown}")
    dates, anchor = _divide(step, first or effective, last or termination)
    count = len(dates) - 1
    periods = _periods(dates)
    # The regular period on each side is counted from the same anchor as the ones in between.
    if first is not None:
        regular = step.from_anchor(anchor, -1 if anchor == dates[0] else -count - 1)
        periods = (Period(effective, first, _compare(regular, effective, before=True)), *periods)
    if last is not None:
        regular = step.from_anchor(anchor, count + 1 if anchor == dates[0] else 1)
        periods = (
            *periods,
            Period(last, termination, _compare(regular, termination, before=False)),
        )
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
    end_of_month: bool,
    stub: Mapping[str, Any] | None = None,
    first_regular_start: date | None = None,
    last_regular_end: date | None = None,
) -> tuple[Period, ...]:
    """The periods from effective to termination, in order and without a gap.

    One regular period is multiplier times the unit of the frequency record. end_of_month says
    whether a date at the end of its month stays there. It has no default, because the dates
    alone do not tell: three months after 30 November is the end of February either way, but
    three more months lead to 30 May or to 31 May.

    What does not fill a regular period goes where stub says, a stub record. The regular periods
    are then counted from the other end of the schedule. first_regular_start and last_regular_end
    give the inner end of an odd period at the start and at the end instead. Without any of
    these, the regular periods must fill the schedule exactly, counted from effective or, failing
    that, from termination.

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
    step = _step(frequency, multiplier, end_of_month)
    if termination <= effective:
        raise ValueError(f"termination ({termination}) is not after effective ({effective})")

    has_inner_date = first_regular_start is not None or last_regular_end is not None
    if stub is not None and has_inner_date:
        raise ValueError("a stub and an inner date both say where the odd period goes")
    if step.unit == _WHOLE_TERM:
        if stub is not None or has_inner_date:
            raise ValueError(f"the unit {step.unit} is one period, with no stub or inner date")
        return (Period(effective, termination, _REGULAR),)
    if stub is not None:
        return _with_stub(step, effective, termination, stub)
    return _with_inner_dates(step, effective, termination, first_regular_start, last_regular_end)


def load_frequencies(path: str | Path) -> dict[str, dict[str, Any]]:
    """The frequency records of a conventions.json file, by id."""
    return load_records(path, "frequency")


def load_stubs(path: str | Path) -> dict[str, dict[str, Any]]:
    """The stub records of a conventions.json file, by id."""
    return load_records(path, "stub")
