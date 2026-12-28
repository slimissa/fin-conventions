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
    WEEKDAYS,
    MissingInput,
    UnsupportedConvention,
    check_date,
    load_records,
)
from fin_conventions.calendars import BusinessCalendar, BusinessDay, ReachedDay, weakest

_FORWARD, _BACK = timedelta(days=1), timedelta(days=-1)


def load_business_days(path: str | Path) -> dict[str, dict[str, Any]]:
    """The business-day conventions of a conventions.json file, by id."""
    return load_records(path, "business_day")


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


def check_calendar(calendar: object) -> None:
    if calendar is None:
        raise MissingInput("calendar")
    if not isinstance(calendar, BusinessCalendar):
        raise TypeError(f"calendar must be a BusinessCalendar, not {type(calendar).__name__}")


def check_convention(record: Mapping[str, Any], calendar: object) -> None:
    """Whether adjust can apply a record with a calendar, whatever the date is."""
    adjustment = record["adjustment"]
    direction = adjustment["direction"]
    if "chained" in adjustment:
        raise ValueError(
            "the convention is chained: a date depends on the one before it, and chained_dates "
            "gives them together"
        )
    if direction == "none":
        return
    if direction not in ("following", "preceding", "nearest"):
        raise UnsupportedConvention(direction)
    for name in adjustment.get("following_weekdays", ()):
        if name not in WEEKDAYS:
            raise UnsupportedConvention(name)
    check_calendar(calendar)


def _step(adjustment: Mapping[str, Any], day: date) -> timedelta:
    """For nearest: forward from the weekdays that the record lists, and back from the others."""
    direction = adjustment["direction"]
    if direction == "nearest":
        forward = WEEKDAYS[day.weekday()] in adjustment["following_weekdays"]
    else:
        forward = direction == "following"
    return _FORWARD if forward else _BACK


def days_looked_at(
    calendar: BusinessCalendar, day: date, step: timedelta, *, stay_in_month: bool
) -> list[BusinessDay]:
    """The date, and the days up to the first open one. The last of them is the result.

    With stay_in_month, a date that finds no open day in its month turns back.
    """
    looked = [calendar.look(day)]
    if not looked[-1].open:
        looked += _look_until_open(calendar, day, step, stay_in_month=stay_in_month)
    if not looked[-1].open:
        looked += _look_until_open(calendar, day, -step, stay_in_month=False)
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
      ValueError             the convention is for a whole schedule and not for one date
    """
    check_date("day", day)
    check_convention(record, calendar)
    adjustment = record["adjustment"]
    if calendar is None or adjustment["direction"] == "none":
        return ReachedDay(day, None)
    stay_in_month = adjustment["stay_in_month"]
    step = _step(adjustment, day)
    looked = days_looked_at(calendar, day, step, stay_in_month=stay_in_month)
    return ReachedDay(looked[-1].date, weakest(answer.evidence for answer in looked))
