"""What must hold for every pair of dates, whatever the formula."""

from __future__ import annotations

import math
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fin_conventions import load_day_counts, year_fraction

ROOT = Path(__file__).resolve().parent.parent
RECORDS = load_day_counts(ROOT / "conventions.json")

FIRST, LAST = date(1901, 1, 1), date(2199, 12, 31)
ONE_DAY = timedelta(days=1)

ADDITIVE = (
    "ACT/360",
    "ACT/364",
    "ACT/365.FIXED",
    "ACT/365L",
    "ACT/ACT.ISDA",
    "NL/365",
    "30E/360",
    "30E/360.ISDA",
)
# Three dates for which the two parts do not add up to the whole.
NOT_ADDITIVE = {
    "1/1": ("2024-01-15", "2024-01-31", "2024-02-15"),
    "30/360": ("2024-01-15", "2024-01-31", "2024-02-15"),
    "30/360.US.EOM": ("2024-01-15", "2024-01-31", "2024-02-15"),
    "30E+/360": ("2024-01-15", "2024-01-31", "2024-02-15"),
    "ACT/ACT.AFB": ("2023-07-01", "2024-01-01", "2024-07-01"),
}


def near_month_end(year: int, month: int, days: int) -> date:
    return date(year, month, 1) + timedelta(days=days)


years = st.integers(FIRST.year + 1, LAST.year - 1)
days_near = st.integers(-3, 1)
month_ends = st.builds(near_month_end, years, st.integers(1, 12), days_near)
februaries = st.builds(near_month_end, years, st.just(3), days_near)
any_date = st.one_of(st.dates(FIRST, LAST), month_ends, februaries)


@st.composite
def ordered(draw: st.DrawFn, count: int) -> list[date]:
    """Dates in order. Half of the time they are within a few years of each other."""
    first = draw(any_date)
    if draw(st.booleans()):
        others = [draw(any_date) for _ in range(count - 1)]
    else:
        close = st.one_of(st.integers(0, 70), st.integers(0, 1500))
        others = [min(first + timedelta(days=draw(close)), LAST) for _ in range(count - 1)]
    return sorted([first, *others])


def fraction(name: str, d1: date, d2: date, extra: date) -> Fraction:
    """extra is given as period_end and as termination_date. A record ignores what it does not need."""
    result = year_fraction(RECORDS[name], d1, d2, period_end=extra, termination_date=extra)
    return Fraction(result.numerator, result.denominator)


def shown(name: str, *dates: date) -> str:
    return " ".join([name, *map(str, dates)])


@given(ordered(3))
def test_never_negative(dates: list[date]) -> None:
    d1, d2, extra = dates
    for name in RECORDS:
        assert fraction(name, d1, d2, extra) >= 0, shown(name, *dates)
        assert fraction(name, d1, d2, d2) >= 0, shown(name, d1, d2, d2)


@given(ordered(3))
def test_never_decreases_when_the_period_is_a_day_longer(dates: list[date]) -> None:
    d1, d2, extra = dates
    for later in (extra + ONE_DAY, d2 + ONE_DAY):
        for name in RECORDS:
            now, longer = (fraction(name, d1, end, later) for end in (d2, d2 + ONE_DAY))
            assert longer >= now, shown(name, d1, d2, later)


@given(ordered(4))
def test_two_parts_add_up_to_the_whole(dates: list[date]) -> None:
    a, b, c, extra = dates
    for name in ADDITIVE:
        for end in (extra, c):
            parts = fraction(name, a, b, end) + fraction(name, b, c, end)
            assert fraction(name, a, c, end) == parts, shown(name, a, b, c, end)


@pytest.mark.parametrize("name", NOT_ADDITIVE)
def test_two_parts_do_not_always_add_up(name: str) -> None:
    a, b, c = map(date.fromisoformat, NOT_ADDITIVE[name])
    assert a < b < c
    assert fraction(name, a, c, c) != fraction(name, a, b, c) + fraction(name, b, c, c)


def test_every_record_is_additive_or_has_a_counterexample() -> None:
    assert sorted([*ADDITIVE, *NOT_ADDITIVE]) == sorted(RECORDS)


@given(any_date.filter(lambda day: (day.month, day.day) != (2, 29)))
def test_a_year_from_any_date_is_one(d1: date) -> None:
    d2 = d1.replace(year=d1.year + 1)
    for name in ("30/360", "30E/360"):
        assert fraction(name, d1, d2, d2) == 1, shown(name, d1, d2)


@given(ordered(2))
def test_a_longer_year_gives_a_smaller_fraction(dates: list[date]) -> None:
    d1, d2 = dates
    names = ("ACT/360", "ACT/364", "ACT/365.FIXED", "NL/365")
    found = [fraction(name, d1, d2, d2) for name in names]
    assert found == sorted(found, reverse=True)


@given(ordered(3))
def test_lowest_terms_and_nearest_float(dates: list[date]) -> None:
    d1, d2, extra = dates
    for name, record in RECORDS.items():
        result = year_fraction(record, d1, d2, period_end=extra, termination_date=extra)
        assert result.denominator >= 1
        assert math.gcd(result.numerator, result.denominator) == 1, shown(name, *dates)
        error = abs(Fraction(result.value) - Fraction(result.numerator, result.denominator))
        assert error <= Fraction(math.ulp(result.value)) / 2, shown(name, *dates)


@pytest.mark.parametrize(
    ("profile", "derandomize", "examples"), [("gate", True, 300), ("weekly", False, 20_000)]
)
def test_profiles(profile: str, derandomize: bool, examples: int) -> None:
    found: Any = settings.get_profile(profile)
    assert (found.derandomize, found.max_examples) == (derandomize, examples)
    assert (found.database, found.deadline) == (None, None)
