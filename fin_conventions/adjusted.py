"""Move the dates of a schedule to business days.

The unadjusted schedule comes first, and then each of its dates is adjusted once, alone. One
date that moves never shifts the next one. A contract can name another convention for its first
date and for its last one, so the caller always gives three.

A period keeps its unadjusted dates, because some day counts are made for those.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fin_conventions.business_day import adjust, check_convention
from fin_conventions.calendars import BusinessCalendar, ReachedDay
from fin_conventions.schedule import Period, check_periods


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
