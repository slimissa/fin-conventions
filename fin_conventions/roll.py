"""The day of a month on which a schedule rolls, from a roll record of conventions.json.

A roll is a rule that gives one day for each month, or one weekday. This module reads the rules
that give a day for each month: a fixed day, the last day, or a weekday counted from the start of
the month or from the day after a given one. A schedule applies the rule to every month that it
reaches. No roll is known here by name.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

from fin_conventions._shared import WEEKDAYS, UnsupportedConvention, is_integer, load_records

# Kinds that give no day for a month. A schedule handles the first two, and only the dates that
# are counted from each other follow the last one.
_NOT_BY_MONTH = ("weekday", "none", "chained")
# Fields of the schema that no rule here applies yet.
_NOT_IMPLEMENTED = ("months", "business_day_offset")


def load_rolls(path: str | Path) -> dict[str, dict[str, Any]]:
    """The roll conventions of a conventions.json file, by id."""
    return load_records(path, "roll")


def _day_of_month(rule: Mapping[str, Any], first: date, last: int) -> int:
    """That day, or the last one of a month that is too short."""
    return min(rule["day"], last)


def _end_of_month(rule: Mapping[str, Any], first: date, last: int) -> int:
    return last


def weekday_number(name: str) -> int:
    """From 0, Monday, to 6, as Python counts them."""
    if name not in WEEKDAYS:
        raise UnsupportedConvention(name)
    return WEEKDAYS.index(name)


def _nth_weekday_of_month(rule: Mapping[str, Any], first: date, last: int) -> int:
    """The count starts on the day after after_day, or on the first of the month without it."""
    passed = rule.get("after_day", 0)
    to_the_weekday = (weekday_number(rule["weekday"]) - first.weekday() - passed) % 7
    day = passed + 1 + to_the_weekday + 7 * (rule["nth"] - 1)
    if day > last:
        raise ValueError(f"{first:%Y-%m} is too short for the roll: it would be on day {day}")
    return int(day)


_BY_MONTH: dict[str, Callable[[Mapping[str, Any], date, int], int]] = {
    "day_of_month": _day_of_month,
    "end_of_month": _end_of_month,
    "nth_weekday_of_month": _nth_weekday_of_month,
}


def is_by_month(record: Mapping[str, Any]) -> bool:
    """Whether the rule gives a day for each month. Raises when this engine does not apply it."""
    rule = record["rule"]
    if rule["kind"] not in (*_BY_MONTH, *_NOT_BY_MONTH):
        raise UnsupportedConvention(rule["kind"])
    for field in _NOT_IMPLEMENTED:
        if field in rule:
            raise UnsupportedConvention(field)
    return rule["kind"] in _BY_MONTH


def roll_date(record: Mapping[str, Any], year: int, month: int) -> date:
    """The day on which a roll falls in one month.

    A day that a shorter month does not have becomes its last day. No calendar of business days
    is used: the result can be a weekend or a holiday.

    Raises:
      TypeError              year or month is not an integer
      ValueError             the rule gives no day for a month, as for a weekday; the month has
                             no such day, as for a fifth Friday; or there is no such month
      UnsupportedConvention  the record uses a kind, a weekday or a field that is not implemented
    """
    for name, value in (("year", year), ("month", month)):
        if not is_integer(value):
            raise TypeError(f"{name} must be an integer, not {type(value).__name__}")
    if not is_by_month(record):
        raise ValueError(f"a roll of the kind {record['rule']['kind']} gives no day for a month")
    first = date(year, month, 1)
    rule = record["rule"]
    return first.replace(day=_BY_MONTH[rule["kind"]](rule, first, monthrange(year, month)[1]))
