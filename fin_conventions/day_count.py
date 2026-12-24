"""Year fractions, computed from a day-count record of conventions.json.

The record says what to do: which kind of numerator, which kind of denominator, and which inputs
the two need. Nothing here knows a convention by its name, and nothing here guesses. A kind that
is not implemented, or an input that is missing, raises an exception.

The records are expected to be valid. tools/validate.py checks them.
"""

from __future__ import annotations

import json
from calendar import isleap
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from math import gcd
from pathlib import Path
from typing import Any, NoReturn


class UnsupportedConvention(ValueError):
    """The record uses a kind or a rule that this engine does not implement."""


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


def _actual_days(d1: date, d2: date) -> int:
    return (d2 - d1).days


def _actual_days_excluding_feb_29(d1: date, d2: date) -> int:
    leap_years = filter(isleap, range(d1.year, d2.year + 1))
    left_out = sum(d1 < date(year, 2, 29) <= d2 for year in leap_years)
    return _actual_days(d1, d2) - left_out


def _one(d1: date, d2: date) -> int:
    return 1


def _fixed(denominator: Mapping[str, Any], period_end: date | None) -> int:
    days: int = denominator["days"]
    return days


def _leap_year_of_period_end(denominator: Mapping[str, Any], period_end: date | None) -> int:
    if period_end is None:
        raise MissingInput("period_end")
    return 366 if isleap(period_end.year) else 365


def _unit(denominator: Mapping[str, Any], period_end: date | None) -> int:
    return 1


# The kinds this engine implements, by their name in schema.json.
NUMERATORS: dict[str, Callable[[date, date], int]] = {
    "actual_days": _actual_days,
    "actual_days_excluding_feb_29": _actual_days_excluding_feb_29,
    "unit": _one,
}
DENOMINATORS: dict[str, Callable[[Mapping[str, Any], date | None], int]] = {
    "fixed": _fixed,
    "leap_year_of_period_end": _leap_year_of_period_end,
    "unit": _unit,
}


def _check_date(name: str, value: object) -> None:
    """A datetime is a date to Python, but its time of day would be lost without a word."""
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime.date, not {type(value).__name__}")


def year_fraction(
    record: Mapping[str, Any], d1: date, d2: date, *, period_end: date | None = None
) -> YearFraction:
    """The fraction of a year from d1 to d2 under a day-count record.

    period_end is the end of the calculation period that the dates belong to. For interest that
    accrues inside a period it is later than d2. It must be given when the record names it in
    needs, even when it equals d2. A record that does not need it ignores it.

    Raises:
      TypeError              an input is not a date, or is a datetime
      ValueError             d2 is before d1, or a needed period_end is before d2
      MissingInput           the record needs an input that was not given; the message names it
      UnsupportedConvention  a kind or a rule is not implemented; the message names it
    """
    _check_date("d1", d1)
    _check_date("d2", d2)
    if d2 < d1:
        raise ValueError(f"d2 ({d2}) is before d1 ({d1})")

    numerator, denominator = record["numerator"], record["denominator"]
    if numerator["kind"] not in NUMERATORS:
        raise UnsupportedConvention(numerator["kind"])
    if denominator["kind"] not in DENOMINATORS:
        raise UnsupportedConvention(denominator["kind"])
    for rule in (*numerator["d1_rules"], *numerator["d2_rules"]):
        raise UnsupportedConvention(rule)

    for need in record["needs"]:
        if need != "period_end" or period_end is None:
            raise MissingInput(need)
        _check_date("period_end", period_end)
        if period_end < d2:
            raise ValueError(f"period_end ({period_end}) is before d2 ({d2})")
    if "period_end" not in record["needs"]:
        period_end = None

    days = NUMERATORS[numerator["kind"]](d1, d2)
    exact = Fraction(days, DENOMINATORS[denominator["kind"]](denominator, period_end))
    return YearFraction(exact.numerator, exact.denominator)


def _refuse_float(text: str) -> NoReturn:
    raise ValueError(f"the number {text} is not an integer")


def load_day_counts(path: str | Path) -> dict[str, dict[str, Any]]:
    """The day-count records of a conventions.json file, by id."""
    text = Path(path).read_text(encoding="utf-8")
    data = json.loads(text, parse_float=_refuse_float, parse_constant=_refuse_float)
    records: dict[str, dict[str, Any]] = {}
    for record in data["records"]["day_count"]:
        if record["id"] in records:
            raise ValueError(f"the id {record['id']} is used twice")
        records[record["id"]] = record
    return records
