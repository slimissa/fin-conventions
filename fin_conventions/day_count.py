"""Year fractions, computed from a day-count record of conventions.json.

The record says what to do: which kind of numerator, which kind of denominator, and which inputs
the two need. Nothing here knows a convention by its name, and nothing here guesses. A kind that
is not implemented, or an input that is missing, raises an exception.

The records are expected to be valid. tools/validate.py checks them.
"""

from __future__ import annotations

from calendar import isleap
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from math import gcd
from pathlib import Path
from typing import Any

from fin_conventions._shared import UnsupportedConvention, check_date, load_records
from fin_conventions.schedule import Period


class MissingInput(ValueError):
    """The record needs an input that was not given."""


@dataclass(frozen=True)
class YearFraction:
    """An exact fraction of a year, in lowest terms, with a denominator of at least 1."""

    numerator: int
    denominator: int

    def __post_init__(self) -> None:
        if self.denominator < 1 or gcd(self.numerator, self.denominator) != 1:
            raise ValueError(f"{self.numerator}/{self.denominator} is not in lowest terms")

    @property
    def value(self) -> float:
        """The nearest float, for convenience. The two integers are the result."""
        return self.numerator / self.denominator


@dataclass(frozen=True)
class _Inputs:
    """What year_fraction was given. The optional ones are None unless the record needs them."""

    d1: date
    d2: date
    period_end: date | None
    termination_date: date | None
    schedule: Sequence[Period] | None
    frequency: int | None


def _needed[Value](value: Value | None, name: str) -> Value:
    if value is None:
        raise MissingInput(name)
    return value


def _leap_days(first: date, last: date) -> list[date]:
    """Every 29 February of the years from first to last, inside the period or not."""
    return [date(year, 2, 29) for year in range(first.year, last.year + 1) if isleap(year)]


def _is_end_of_february(day: date) -> bool:
    return day.month == 2 and day.day == (29 if isleap(day.year) else 28)


def _actual_days(numerator: Mapping[str, Any], given: _Inputs) -> int:
    return (given.d2 - given.d1).days


def _actual_days_excluding_feb_29(numerator: Mapping[str, Any], given: _Inputs) -> int:
    left_out = sum(given.d1 < day <= given.d2 for day in _leap_days(given.d1, given.d2))
    return (given.d2 - given.d1).days - left_out


def _one(numerator: Mapping[str, Any], given: _Inputs) -> int:
    return 1


# Each rule takes D1, the day of the month, and returns it adjusted.
_D1_RULES: dict[str, Callable[[_Inputs, int], int]] = {
    "d1_31_to_30": lambda given, day1: min(day1, 30),
    "d1_eom_feb_to_30": lambda given, day1: 30 if _is_end_of_february(given.d1) else day1,
}


def _d2_31_to_30_if_d1_30_or_31(given: _Inputs, day1: int, day2: int) -> int:
    return 30 if day2 == 31 and day1 in (30, 31) else day2


def _d2_eom_feb_to_30_if_d1_eom_feb(given: _Inputs, day1: int, day2: int) -> int:
    both = _is_end_of_february(given.d1) and _is_end_of_february(given.d2)
    return 30 if both else day2


def _d2_eom_feb_to_30_unless_termination(given: _Inputs, day1: int, day2: int) -> int:
    termination = _needed(given.termination_date, "termination_date")
    return 30 if _is_end_of_february(given.d2) and given.d2 != termination else day2


# Each rule takes D1 after its own rules, and D2, and returns D2 adjusted. In 30-day months, the
# 1st of the next month is day 31 of this one, so d2_31_to_next_month_1 leaves the 31st as it is.
_D2_RULES: dict[str, Callable[[_Inputs, int, int], int]] = {
    "d2_31_to_30": lambda given, day1, day2: min(day2, 30),
    "d2_31_to_30_if_d1_30_or_31": _d2_31_to_30_if_d1_30_or_31,
    "d2_31_to_next_month_1": lambda given, day1, day2: day2,
    "d2_eom_feb_to_30_if_d1_eom_feb": _d2_eom_feb_to_30_if_d1_eom_feb,
    "d2_eom_feb_to_30_unless_termination": _d2_eom_feb_to_30_unless_termination,
}


def _thirty_360(numerator: Mapping[str, Any], given: _Inputs) -> int:
    d1, d2 = given.d1, given.d2
    if d1 == d2:
        return 0
    day1, day2 = d1.day, d2.day
    for rule in numerator["d1_rules"]:
        day1 = _D1_RULES[rule](given, day1)
    for rule in numerator["d2_rules"]:
        day2 = _D2_RULES[rule](given, day1, day2)
    return 360 * (d2.year - d1.year) + 30 * (d2.month - d1.month) + (day2 - day1)


def _fixed(denominator: Mapping[str, Any], given: _Inputs, days: int) -> Fraction:
    return Fraction(days, denominator["days"])


def _leap_year_of_period_end(denominator: Mapping[str, Any], given: _Inputs, days: int) -> Fraction:
    period_end = _needed(given.period_end, "period_end")
    return Fraction(days, 366 if isleap(period_end.year) else 365)


def _split_by_calendar_year(denominator: Mapping[str, Any], given: _Inputs, days: int) -> Fraction:
    in_leap_years = 0
    for year in filter(isleap, range(given.d1.year, given.d2.year + 1)):
        first, end = max(given.d1, date(year, 1, 1)), min(given.d2, date(year + 1, 1, 1))
        in_leap_years += (end - first).days
    return Fraction(in_leap_years, 366) + Fraction(days - in_leap_years, 365)


def _one_year_before(day: date) -> date:
    """28 and 29 February both lead to the last day of February."""
    year = day.year - 1
    if day.month == 2 and day.day >= 28:
        return date(year, 2, 29 if isleap(year) else 28)
    return day.replace(year=year)


def _whole_years_then_remainder(
    denominator: Mapping[str, Any], given: _Inputs, days: int
) -> Fraction:
    years, end = 0, given.d2
    while end.year > given.d1.year and _one_year_before(end) >= given.d1:
        years, end = years + 1, _one_year_before(end)
    has_leap_day = any(given.d1 <= day < end for day in _leap_days(given.d1, end))
    return years + Fraction((end - given.d1).days, 366 if has_leap_day else 365)


def _months(start: date, end: date) -> int:
    """How many months later end is, by year and month only."""
    return 12 * (end.year - start.year) + end.month - start.month


def _period_length_times_frequency(
    denominator: Mapping[str, Any], given: _Inputs, days: int
) -> Fraction:
    schedule = _needed(given.schedule, "schedule")
    frequency = _needed(given.frequency, "frequency")
    regular_periods = Fraction(0)
    for period in schedule:
        for start, end in period.notional:
            if _months(start, end) * frequency != 12:
                raise ValueError(
                    f"the regular period from {start} to {end} spans {_months(start, end)} months, "
                    f"and a frequency of {frequency} needs {12 // frequency}"
                )
        first, last = max(given.d1, period.start), min(given.d2, period.end)
        if first >= last:
            continue
        if not period.notional:
            raise ValueError(f"the period from {period.start} to {period.end} has no regular one")
        for start, end in period.notional:
            inside = (min(last, end) - max(first, start)).days
            regular_periods += Fraction(max(inside, 0), (end - start).days)
    return Fraction(regular_periods, frequency)


def _unit(denominator: Mapping[str, Any], given: _Inputs, days: int) -> Fraction:
    return Fraction(days)


# The kinds this engine implements, by their name in schema.json.
NUMERATORS: dict[str, Callable[[Mapping[str, Any], _Inputs], int]] = {
    "actual_days": _actual_days,
    "actual_days_excluding_feb_29": _actual_days_excluding_feb_29,
    "unit": _one,
    "thirty_360": _thirty_360,
}
DENOMINATORS: dict[str, Callable[[Mapping[str, Any], _Inputs, int], Fraction]] = {
    "fixed": _fixed,
    "leap_year_of_period_end": _leap_year_of_period_end,
    "split_by_calendar_year": _split_by_calendar_year,
    "whole_years_then_remainder": _whole_years_then_remainder,
    "period_length_times_frequency": _period_length_times_frequency,
    "unit": _unit,
}
# These share out calendar days, so no other numerator has a meaning with them.
_CALENDAR_DAYS_ONLY = (
    "split_by_calendar_year",
    "whole_years_then_remainder",
    "period_length_times_frequency",
)


def _check_supported(numerator: Mapping[str, Any], denominator: Mapping[str, Any]) -> None:
    counted, divided = numerator["kind"], denominator["kind"]
    if counted not in NUMERATORS:
        raise UnsupportedConvention(counted)
    if divided not in DENOMINATORS:
        raise UnsupportedConvention(divided)
    if divided in _CALENDAR_DAYS_ONLY and counted != "actual_days":
        raise UnsupportedConvention(f"{divided} with {counted}")
    for part, rules in (("d1_rules", _D1_RULES), ("d2_rules", _D2_RULES)):
        for rule in numerator[part]:
            if counted != "thirty_360" or rule not in rules:
                raise UnsupportedConvention(rule)


def _check_later_date(name: str, value: Any, d1: date, d2: date) -> None:
    check_date(name, value)
    if value < d2:
        raise ValueError(f"{name} ({value}) is before d2 ({d2})")


def _check_schedule(name: str, value: Any, d1: date, d2: date) -> None:
    if not isinstance(value, Sequence) or not all(isinstance(item, Period) for item in value):
        raise TypeError(f"{name} must be a sequence of Period, as the function {name} returns it")
    if not value:
        raise ValueError(f"{name} is empty")
    for before, after in zip(value, value[1:], strict=False):
        if before.end != after.start:
            raise ValueError(
                f"{name} has a gap or is not in order: a period ends on {before.end}, "
                f"and the next one starts on {after.start}"
            )
    for label, day in (("d1", d1), ("d2", d2)):
        if not value[0].start <= day <= value[-1].end:
            raise ValueError(
                f"{label} ({day}) is outside the {name}, {value[0].start} to {value[-1].end}"
            )


def _check_frequency(name: str, value: Any, d1: date, d2: date) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer, not {type(value).__name__}")
    if value < 1 or 12 % value:
        raise ValueError(f"{name} is {value}, and must be 1, 2, 3, 4, 6 or 12")


# How each optional input is checked, by its name in schema.json.
_CHECKS: dict[str, Callable[[str, Any, date, date], None]] = {
    "period_end": _check_later_date,
    "termination_date": _check_later_date,
    "schedule": _check_schedule,
    "frequency": _check_frequency,
}


def year_fraction(
    record: Mapping[str, Any],
    d1: date,
    d2: date,
    *,
    period_end: date | None = None,
    termination_date: date | None = None,
    schedule: Sequence[Period] | None = None,
    frequency: int | None = None,
) -> YearFraction:
    """The fraction of a year from d1 to d2 under a day-count record.

    period_end is the end of the calculation period that the dates belong to. For interest that
    accrues inside a period it is later than d2. termination_date is the date on which the
    transaction ends. schedule is what the function schedule returned for the transaction, all of
    it, and frequency is what periods_per_year returned; the two dates can lie anywhere in the
    schedule, in one period or across several. Each must be given when the record names it in
    needs, even when a date equals d2. A record that does not need one ignores it.

    Raises:
      TypeError              an input has the wrong type; a datetime is not a date
      ValueError             d2 is before d1, a date the record needs is before d2, or the
                             schedule and the frequency do not fit the dates or each other
      MissingInput           the record needs an input that was not given; the message names it
      UnsupportedConvention  a kind or a rule is not implemented; the message names it
    """
    check_date("d1", d1)
    check_date("d2", d2)
    if d2 < d1:
        raise ValueError(f"d2 ({d2}) is before d1 ({d1})")
    numerator, denominator = record["numerator"], record["denominator"]
    _check_supported(numerator, denominator)

    optional: dict[str, Any] = {
        "period_end": period_end,
        "termination_date": termination_date,
        "schedule": schedule,
        "frequency": frequency,
    }
    for need in record["needs"]:
        value = _needed(optional.get(need), need)
        _CHECKS[need](need, value, d1, d2)
    used = {name: optional[name] if name in record["needs"] else None for name in optional}

    given = _Inputs(d1, d2, **used)
    days = NUMERATORS[numerator["kind"]](numerator, given)
    exact = DENOMINATORS[denominator["kind"]](denominator, given, days)
    return YearFraction(exact.numerator, exact.denominator)


def load_day_counts(path: str | Path) -> dict[str, dict[str, Any]]:
    """The day-count records of a conventions.json file, by id."""
    return load_records(path, "day_count")
