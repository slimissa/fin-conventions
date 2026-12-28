"""Move a date that is not a business day, by the rule of a business-day convention.

The record says which way the date moves, whether it must stay in its month and, for nearest,
from which weekdays it moves forward. No convention is known here by name.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fin_conventions._shared import (
    MissingInput,
    UnsupportedConvention,
    check_date,
    load_records,
)
from fin_conventions.calendars import BusinessCalendar, BusinessDay, ReachedDay, weakest

_FORWARD, _BACK = timedelta(days=1), timedelta(days=-1)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def load_business_days(path: str | Path) -> dict[str, dict[str, Any]]:
    """The business-day conventions of a conventions.json file, by id."""
    return load_records(path, "business_day")


def _nearest(adjustment: Mapping[str, Any], day: date) -> timedelta:
    """Forward from the weekdays that the record lists, and back from the others."""
    forward = adjustment["following_weekdays"]
    for name in forward:
        if name not in _WEEKDAYS:
            raise UnsupportedConvention(name)
    return _FORWARD if _WEEKDAYS[day.weekday()] in forward else _BACK


def _look_until_open(
    calendar: BusinessCalendar, day: date, step: timedelta, *, stay_in_month: bool
) -> list[BusinessDay]:
    """The days after a date, or before it, up to the first open one.

    With stay_in_month, the last day of the month in that direction ends the search. The days of
    the next month cannot change the result, so they are not looked at: they may be outside the
    range of the calendar, or less well known.
    """
    looked: list[BusinessDay] = []
    there = day + step
    while not stay_in_month or there.month == day.month:
        looked.append(calendar.look(there))
        if looked[-1].open:
            break
        there += step
    return looked


def adjust(
    record: Mapping[str, Any], day: date, calendar: BusinessCalendar | None = None
) -> ReachedDay:
    """The date that a business-day convention gives for a date.

    An open day stays where it is. With stay_in_month, a date that finds no open day that way in
    its month turns back to the first open day the other way, even in another month. The evidence
    is the weakest of the days looked at: the date itself, the days up to the result, and the
    days that were tried before turning back.

    Raises:
      TypeError              day is not a date, or is a datetime; calendar is not a
                             BusinessCalendar
      MissingInput           the convention moves dates, and no calendar was given
      OutOfRange             a day that must be looked at is outside the range of a calendar
      Unpublished            nothing is published about such a day
      UnsupportedConvention  the record uses a direction or a weekday that is not implemented
    """
    check_date("day", day)
    adjustment = record["adjustment"]
    direction = adjustment["direction"]
    if direction == "none":
        return ReachedDay(day, None)
    if direction == "following":
        step = _FORWARD
    elif direction == "preceding":
        step = _BACK
    elif direction == "nearest":
        step = _nearest(adjustment, day)
    else:
        raise UnsupportedConvention(direction)
    if calendar is None:
        raise MissingInput("calendar")
    if not isinstance(calendar, BusinessCalendar):
        raise TypeError(f"calendar must be a BusinessCalendar, not {type(calendar).__name__}")

    looked = [calendar.look(day)]
    if not looked[-1].open:
        looked += _look_until_open(calendar, day, step, stay_in_month=adjustment["stay_in_month"])
    if not looked[-1].open:
        looked += _look_until_open(calendar, day, -step, stay_in_month=False)
    return ReachedDay(looked[-1].date, weakest(answer.evidence for answer in looked))
