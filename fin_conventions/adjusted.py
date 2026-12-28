"""Move the dates of a schedule to business days.

The unadjusted schedule comes first, and then each of its dates is adjusted once, alone. One
date that moves never shifts the next one. A contract can name another convention for its first
date and for its last one, so the caller always gives three.

A period keeps its unadjusted dates, because some day counts are made for those.

A chained convention is the exception, and has a function of its own. There a date that moved does
shift the next one, because each date is counted from the one before it, after its adjustment.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from fin_conventions._shared import UnsupportedConvention, check_date, is_integer
from fin_conventions.business_day import (
    BACK,
    FORWARD,
    adjust,
    check_calendar,
    check_convention,
    days_looked_at,
    look_until_open,
)
from fin_conventions.calendars import BusinessCalendar, BusinessDay, ReachedDay, weakest
from fin_conventions.schedule import MONTHS, Period, check_periods, month_after, period_length


@dataclass(frozen=True)
class AdjustedPeriod:
    """A period of a schedule after its dates moved. period holds the unadjusted one."""

    start: ReachedDay
    end: ReachedDay
    period: Period

    def __post_init__(self) -> None:
        if self.start.date >= self.end.date:
            raise ValueError(
                f"no day is left between {self.period.start} and {self.period.end}: they move to "
                f"{self.start.date} and {self.end.date}"
            )


def adjust_schedule(
    periods: Sequence[Period],
    calendar: BusinessCalendar | None,
    *,
    convention: Mapping[str, Any],
    effective: Mapping[str, Any],
    termination: Mapping[str, Any],
) -> tuple[AdjustedPeriod, ...]:
    """The periods of a schedule, with every date moved by a business-day convention.

    periods is what the function schedule returned. effective is the convention of its first date,
    termination that of its last one, and convention that of every date in between. Two periods
    that touch share one adjusted date. calendar can be None when none of the three conventions
    moves a date.

    Raises:
      TypeError              periods is not a sequence of Period, or calendar is not a
                             BusinessCalendar
      MissingInput           one of the three conventions moves dates, and no calendar was given
      ValueError             periods is empty or has a gap; a convention is for a whole schedule
                             that is counted date by date; or two dates move to the same day, or
                             past each other, which would leave a period without days
      OutOfRange             a day that must be looked at is outside the range of a calendar
      Unpublished            nothing is published about such a day
      UnsupportedConvention  a convention uses a direction or a weekday that is not implemented
    """
    check_periods("periods", periods)
    for record in (effective, convention, termination):
        # Even one that this schedule has no date for, so that the length of a schedule does not
        # decide whether the inputs are right.
        check_convention(record, calendar)
    dates = [
        adjust(effective, periods[0].start, calendar),
        *(adjust(convention, period.start, calendar) for period in periods[1:]),
        adjust(termination, periods[-1].end, calendar),
    ]
    return tuple(map(AdjustedPeriod, dates, dates[1:], periods))


def _back_from_the_end(calendar: BusinessCalendar, year: int, month: int) -> list[BusinessDay]:
    """The days of a month from its last one back to its last business day, if it has one."""
    last = date(year, month, monthrange(year, month)[1])
    looked = [calendar.look(last)]
    if not looked[-1].open:
        looked += look_until_open(calendar, last, BACK, stay_in_month=True)
    return looked


def _check_chained(convention: Mapping[str, Any]) -> None:
    adjustment = convention["adjustment"]
    if not adjustment.get("chained"):
        raise ValueError("the convention is not chained: use adjust or adjust_schedule")
    if adjustment["direction"] != "following" or not adjustment["stay_in_month"]:
        raise UnsupportedConvention("a chained convention that is not following in its month")


def chained_dates(
    convention: Mapping[str, Any],
    frequency: Mapping[str, Any],
    start: date,
    count: int,
    *,
    multiplier: int,
    calendar: BusinessCalendar,
) -> tuple[ReachedDay, ...]:
    """The dates after start under a chained convention. start itself is not among them.

    One period is multiplier times the unit of the frequency record, months or years. The next
    date has the day number of the date before it, that many months later. When that month has no
    such day, it is the last business day of the month. When the day is not a business day, it is
    the next one, or the one before when the next is in another month. Once a date is the last
    business day of its month, and start counts too, every later date is the last business day of
    its month. start need not be a business day.

    The evidence of a date is the weakest of all the days looked at for it and for the dates
    before it, because it depends on them. To see whether a date is the last business day of its
    month, the days from the end of the month back to that one are looked at.

    Raises:
      TypeError              start is not a date, count or multiplier is not an integer, or
                             calendar is not a BusinessCalendar
      MissingInput           calendar is None
      ValueError             the convention is not chained, the unit is not the month or the year,
                             count or multiplier is less than 1, a month has no business day, or
                             a date is outside Python's calendar
      OutOfRange             a day that must be looked at is outside the range of a calendar
      Unpublished            nothing is published about such a day
      UnsupportedConvention  a record uses a direction or a unit that is not implemented
    """
    check_date("start", start)
    if not is_integer(count):
        raise TypeError(f"count must be an integer, not {type(count).__name__}")
    if count < 1:
        raise ValueError(f"count is {count}, and must be at least 1")
    _check_chained(convention)
    unit, length = period_length(frequency, multiplier)
    if unit not in MONTHS:
        raise ValueError(f"the unit is {unit}, and a chained convention counts in months or years")
    check_calendar(calendar)

    dates: list[ReachedDay] = []
    seen: list[str] = []
    previous, stays_at_the_end = start, False
    while len(dates) < count:
        if not stays_at_the_end:
            looked = _back_from_the_end(calendar, previous.year, previous.month)
            seen += [answer.evidence for answer in looked]
            stays_at_the_end = looked[-1].open and looked[-1].date == previous
        there = month_after(previous, length * MONTHS[unit])
        if there is None:
            raise ValueError(f"the date after {previous} is outside the calendar")
        if stays_at_the_end or previous.day > monthrange(*there)[1]:
            looked = _back_from_the_end(calendar, *there)
        else:
            day = date(*there, previous.day)
            looked = days_looked_at(calendar, day, FORWARD, stay_in_month=True)
        previous = looked[-1].date
        if not looked[-1].open or (previous.year, previous.month) != there:
            raise ValueError(f"no day of {date(*there, 1):%Y-%m} is a business day")
        seen = [weakest([*seen, *(answer.evidence for answer in looked)])]
        dates.append(ReachedDay(previous, seen[0]))
    return tuple(dates)
