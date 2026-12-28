"""Reference engine for the conventions of this registry. Python standard library only."""

from __future__ import annotations

from fin_conventions._shared import MissingInput, UnsupportedConvention
from fin_conventions.adjusted import AdjustedPeriod, adjust_schedule, chained_dates
from fin_conventions.business_day import adjust, load_business_days
from fin_conventions.calendars import (
    BusinessCalendar,
    BusinessDay,
    BusinessDayCount,
    Calendars,
    NotABusinessDay,
    OutOfRange,
    ReachedDay,
    UnknownCalendar,
    Unpublished,
    UnsupportedFormat,
    load_calendars,
)
from fin_conventions.day_count import (
    YearFraction,
    load_day_counts,
    year_fraction,
)
from fin_conventions.roll import load_rolls, roll_date
from fin_conventions.schedule import (
    Period,
    load_frequencies,
    load_stubs,
    periods_per_year,
    schedule,
    shift,
)

__all__ = [
    "AdjustedPeriod",
    "BusinessCalendar",
    "BusinessDay",
    "BusinessDayCount",
    "Calendars",
    "MissingInput",
    "NotABusinessDay",
    "OutOfRange",
    "Period",
    "ReachedDay",
    "UnknownCalendar",
    "Unpublished",
    "UnsupportedConvention",
    "UnsupportedFormat",
    "YearFraction",
    "adjust",
    "adjust_schedule",
    "chained_dates",
    "load_business_days",
    "load_calendars",
    "load_day_counts",
    "load_frequencies",
    "load_rolls",
    "load_stubs",
    "periods_per_year",
    "roll_date",
    "schedule",
    "shift",
    "year_fraction",
]
