"""What must hold for every pair of dates, whatever the formula."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fin_conventions import (
    BusinessCalendar,
    BusinessDayCount,
    Period,
    ReachedDay,
    adjust,
    adjust_schedule,
    chained_dates,
    load_business_days,
    load_calendars,
    load_day_counts,
    load_frequencies,
    load_rolls,
    load_stubs,
    periods_per_year,
    roll_date,
    schedule,
    shift,
    year_fraction,
)

ROOT = Path(__file__).resolve().parent.parent
RECORDS = load_day_counts(ROOT / "conventions.json")
FREQUENCIES = load_frequencies(ROOT / "conventions.json")
STUBS = load_stubs(ROOT / "conventions.json")

# These need a schedule that holds the dates, so they have properties of their own at the end.
WITH_SCHEDULE = ("ACT/ACT.ICMA",)
# The engine does not divide business days yet, so there is no fraction to check.
NOT_COMPUTED = ("BUS/252",)
WITH_DATES = {
    name: record for name, record in RECORDS.items() if name not in (*WITH_SCHEDULE, *NOT_COMPUTED)
}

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
    for name in WITH_DATES:
        assert fraction(name, d1, d2, extra) >= 0, shown(name, *dates)
        assert fraction(name, d1, d2, d2) >= 0, shown(name, d1, d2, d2)


@given(ordered(3))
def test_never_decreases_when_the_period_is_a_day_longer(dates: list[date]) -> None:
    d1, d2, extra = dates
    for later in (extra + ONE_DAY, d2 + ONE_DAY):
        for name in WITH_DATES:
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
    named = [*ADDITIVE, *NOT_ADDITIVE, *WITH_SCHEDULE, *NOT_COMPUTED]
    assert sorted(named) == sorted(RECORDS)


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
    for name, record in WITH_DATES.items():
        result = year_fraction(record, d1, d2, period_end=extra, termination_date=extra)
        assert result.denominator >= 1
        assert math.gcd(result.numerator, result.denominator) == 1, shown(name, *dates)
        error = abs(Fraction(result.value) - Fraction(result.numerator, result.denominator))
        assert error <= Fraction(math.ulp(result.value)) / 2, shown(name, *dates)


# --- schedules


@dataclass(frozen=True)
class Plan:
    """What a schedule is made from, and the day its regular periods are counted from."""

    unit: str
    multiplier: int
    effective: date
    termination: date
    end_of_month: bool
    stub: str | None
    first: date | None = None
    last: date | None = None

    def periods(self) -> tuple[Period, ...]:
        return schedule(
            FREQUENCIES[self.unit],
            self.effective,
            self.termination,
            multiplier=self.multiplier,
            end_of_month=self.end_of_month,
            stub=None if self.stub is None else STUBS[self.stub],
            first_regular_start=self.first,
            last_regular_end=self.last,
        )

    def move(self, anchor: date, count: int) -> date:
        return shift(
            anchor,
            count,
            FREQUENCIES[self.unit],
            multiplier=self.multiplier,
            end_of_month=self.end_of_month,
        )


ROLL_KINDS_BY_MONTH = ("day_of_month", "end_of_month", "nth_weekday_of_month")
LENGTHS = {"D": 1, "W": 7, "M": 28, "Y": 365}


def ends_its_month(day: date) -> bool:
    return (day + ONE_DAY).day == 1


def tenors(units: str) -> st.SearchStrategy[tuple[str, int]]:
    """A unit and a multiplier of any length, or for "MY" only those that divide a year."""
    if units == "MY":
        return st.sampled_from([*(("M", months) for months in (1, 2, 3, 4, 6, 12)), ("Y", 1)])
    return st.sampled_from(units).flatmap(
        lambda unit: st.tuples(st.just(unit), st.integers(1, 6 if unit == "Y" else 24))
    )


@st.composite
def plans(draw: st.DrawFn, units: str = "DMWY") -> Plan:
    """Schedules of at most about 40 periods, with a stub, with inner dates or with neither."""
    unit, multiplier = draw(tenors(units))
    anchor = draw(any_date)
    length = LENGTHS[unit] * multiplier
    kind = draw(st.sampled_from([*sorted(STUBS), "exact", "inner"]))
    keeps = unit in "MY" and ends_its_month(anchor) and draw(st.booleans())
    count = draw(st.integers(1, 40))
    if kind in STUBS:
        other = timedelta(days=draw(st.integers(1, length * count)))
        first, last = (
            (anchor - other, anchor) if kind.endswith("Initial") else (anchor, anchor + other)
        )
        return Plan(unit, multiplier, first, last, keeps, kind)
    exact = Plan(unit, multiplier, anchor, anchor, keeps, None)
    start, end = sorted((anchor, exact.move(anchor, draw(st.sampled_from([-count, count])))))
    if kind == "exact":
        return Plan(unit, multiplier, start, end, keeps, None)
    early = start - timedelta(days=draw(st.integers(1, length * 2)))
    late = end + timedelta(days=draw(st.integers(1, length * 2)))
    with_first, with_last = draw(st.sampled_from([(True, True), (True, False), (False, True)]))
    return Plan(
        unit,
        multiplier,
        early if with_first else start,
        late if with_last else end,
        keeps,
        None,
        start if with_first else None,
        end if with_last else None,
    )


@given(plans())
def test_periods_touch_and_fill_the_schedule(plan: Plan) -> None:
    periods = plan.periods()
    assert periods[0].start == plan.effective
    assert periods[-1].end == plan.termination
    assert all(period.start < period.end for period in periods)
    assert all(a.end == b.start for a, b in zip(periods, periods[1:], strict=False))


@given(plans())
def test_only_the_named_end_of_a_schedule_is_odd(plan: Plan) -> None:
    kinds = [period.kind for period in plan.periods()]
    if plan.stub is None:
        inside = kinds[plan.first is not None : len(kinds) - (plan.last is not None)]
        assert inside == ["regular"] * len(inside)
        return
    outer = kinds.pop(0 if plan.stub.endswith("Initial") else -1)
    assert kinds == ["regular"] * len(kinds)
    allowed = {"regular", "short"} if plan.stub.startswith("Short") else {"regular", "long"}
    # With no period to join, a long stub is short.
    assert outer in allowed or (outer == "short" and not kinds)


@given(plans())
def test_regular_periods_are_counted_from_the_anchor(plan: Plan) -> None:
    periods = plan.periods()
    start, end = plan.first or plan.effective, plan.last or plan.termination
    regular = [p for p in periods if p.kind == "regular" and start <= p.start and p.end <= end]
    found = [(period.start, period.end) for period in regular]

    def from_the_start() -> list[tuple[date, date]]:
        return [(plan.move(start, i), plan.move(start, i + 1)) for i in range(len(found))]

    def from_the_end() -> list[tuple[date, date]]:
        return [(plan.move(end, -i), plan.move(end, 1 - i)) for i in range(len(found), 0, -1)]

    if plan.stub is None:
        assert found == from_the_start() or found == from_the_end()
    else:
        assert found == (from_the_end() if plan.stub.endswith("Initial") else from_the_start())


@given(plans())
def test_regular_periods_behind_the_odd_ones_are_counted_from_the_anchor(plan: Plan) -> None:
    """All the regular periods together are one row of dates, counted from one end of the inside."""
    periods = plan.periods()
    start, end = plan.first or plan.effective, plan.last or plan.termination
    row = [pair for period in periods for pair in period.notional]
    assert all(a[1] == b[0] for a, b in zip(row, row[1:], strict=False))
    assert row[0][0] <= plan.effective and plan.termination <= row[-1][1]
    dates = [row[0][0], *(last for _, last in row)]
    anchors = [start, end]
    if plan.stub is not None:
        anchors = [end if plan.stub.endswith("Initial") else start]

    def counted_from(anchor: date) -> bool:
        if anchor not in dates or (plan.end_of_month and not ends_its_month(anchor)):
            return False
        place = dates.index(anchor)
        return dates == [plan.move(anchor, index - place) for index in range(len(dates))]

    assert any(map(counted_from, anchors))


@given(plans())
def test_end_of_month_holds_everywhere_but_at_the_outer_end_of_a_stub(plan: Plan) -> None:
    if not plan.end_of_month:
        return
    periods = plan.periods()
    dates = [periods[0].start, *(period.end for period in periods)]
    if plan.first is not None or (plan.stub or "").endswith("Initial"):
        dates.pop(0)
    if plan.last is not None or (plan.stub or "").endswith("Final"):
        dates.pop()
    assert dates and all(map(ends_its_month, dates))


@given(plans())
def test_year_fractions_of_the_periods_add_up(plan: Plan) -> None:
    parts = [fraction("ACT/360", p.start, p.end, p.end) for p in plan.periods()]
    whole = fraction("ACT/360", plan.effective, plan.termination, plan.termination)
    assert sum(parts) == whole


# --- day counts that need a schedule


def of_plan(plan: Plan, periods: tuple[Period, ...], d1: date, d2: date) -> Fraction:
    frequency = periods_per_year(FREQUENCIES[plan.unit], multiplier=plan.multiplier)
    [name] = WITH_SCHEDULE
    result = year_fraction(RECORDS[name], d1, d2, schedule=periods, frequency=frequency)
    assert math.gcd(result.numerator, result.denominator) == 1
    return Fraction(result.numerator, result.denominator)


@st.composite
def dates_inside(draw: st.DrawFn, plan: Plan, count: int) -> list[date]:
    """Dates in order, anywhere in a schedule. Half of them are at or beside one of its dates."""
    turns = [plan.effective, *(period.end for period in plan.periods())]
    span = (plan.termination - plan.effective).days
    beside = st.builds(
        lambda turn, days: min(max(turn + timedelta(days=days), plan.effective), plan.termination),
        st.sampled_from(turns),
        st.integers(-1, 1),
    )
    anywhere = st.integers(0, span).map(lambda days: plan.effective + timedelta(days=days))
    return sorted(draw(st.one_of(beside, anywhere)) for _ in range(count))


@given(plans("MY"))
def test_every_regular_period_is_the_same_part_of_a_year(plan: Plan) -> None:
    periods = plan.periods()
    frequency = periods_per_year(FREQUENCIES[plan.unit], multiplier=plan.multiplier)
    for period in periods:
        if period.kind == "regular":
            assert of_plan(plan, periods, period.start, period.end) == Fraction(1, frequency)


@given(st.data())
def test_two_parts_of_a_schedule_add_up_to_the_whole(data: st.DataObject) -> None:
    plan = data.draw(plans("MY"))
    a, b, c = data.draw(dates_inside(plan, 3))
    periods = plan.periods()
    parts = of_plan(plan, periods, a, b) + of_plan(plan, periods, b, c)
    assert of_plan(plan, periods, a, c) == parts


@given(st.data())
def test_a_fraction_of_a_schedule_never_shrinks_when_a_day_is_added(data: st.DataObject) -> None:
    plan = data.draw(plans("MY"))
    a, b = data.draw(dates_inside(plan, 2))
    periods = plan.periods()
    now = of_plan(plan, periods, a, b)
    assert now >= 0
    if b < plan.termination:
        assert of_plan(plan, periods, a, b + ONE_DAY) >= now
    if a > plan.effective:
        assert of_plan(plan, periods, a - ONE_DAY, b) >= now


# --- rolls

ROLLS = load_rolls(ROOT / "conventions.json")
BY_MONTH = sorted(
    name for name, record in ROLLS.items() if record["rule"]["kind"] in ROLL_KINDS_BY_MONTH
)
months = st.tuples(st.integers(1, 9999), st.integers(1, 12))


@given(plans("MY"))
def test_a_roll_on_the_day_of_the_anchor_changes_nothing(plan: Plan) -> None:
    """Notional periods included. The other end can be a shorter month, so the later day counts."""
    if plan.stub is None:
        ends = plan.first or plan.effective, plan.last or plan.termination
        number = max(day.day for day in ends)
    else:
        number = (plan.termination if plan.stub.endswith("Initial") else plan.effective).day
    same_day = {"rule": {"kind": "day_of_month", "day": number}}
    periods = schedule(
        FREQUENCIES[plan.unit],
        plan.effective,
        plan.termination,
        multiplier=plan.multiplier,
        roll=ROLLS["EOM"] if plan.end_of_month else ROLLS.get(str(number), same_day),
        stub=None if plan.stub is None else STUBS[plan.stub],
        first_regular_start=plan.first,
        last_regular_end=plan.last,
    )
    assert periods == plan.periods()


@given(months, st.sampled_from(BY_MONTH))
def test_a_roll_lies_in_its_month(month: tuple[int, int], name: str) -> None:
    result = roll_date(ROLLS[name], *month)
    assert (result.year, result.month) == month


@given(months)
def test_where_the_weekday_rolls_fall(month: tuple[int, int]) -> None:
    for name, weekday, earliest in (("IMM", 2, 15), ("SFE", 4, 8), ("IMMNZD", 2, 10)):
        result = roll_date(ROLLS[name], *month)
        assert result.weekday() == weekday, name
        assert earliest <= result.day <= earliest + 6, name


@given(months)
def test_the_end_of_the_month_is_the_31st_of_a_month_that_may_be_shorter(
    month: tuple[int, int],
) -> None:
    fixed = {"rule": {"kind": "day_of_month", "day": 31}}
    assert roll_date(ROLLS["EOM"], *month) == roll_date(fixed, *month)


# --- business days

CONVENTIONS = load_business_days(ROOT / "conventions.json")
# The conventions that adjust one date alone.
ALONE = sorted(name for name, r in CONVENTIONS.items() if "chained" not in r["adjustment"])
CALENDARS = load_calendars(ROOT / "tools/settlement_calendar_snapshot.json")
RANGES = {
    entry["calendar_id"]: tuple(map(date.fromisoformat, entry["generation_range"]))
    for entry in json.loads(
        (ROOT / "tools/settlement_calendar_snapshot.json").read_text(encoding="utf-8")
    )["calendars"]
}
STRENGTH = ("published", "rule_derived", "tentative", "predicted", "unconfirmed")
# No calendar has 30 business days in more than this, joined with others or not.
ROOM = timedelta(days=90)


@st.composite
def business_calendars(
    draw: st.DrawFn, modes: tuple[str, ...] = ("all", "any")
) -> tuple[BusinessCalendar, date, date]:
    """One to four vendored calendars together, and the days that leave room on each side."""
    ids = draw(st.lists(st.sampled_from(CALENDARS.ids), min_size=1, max_size=4, unique=True))
    first = max(RANGES[name][0] for name in ids) + ROOM
    last = min(RANGES[name][1] for name in ids) - ROOM
    return CALENDARS.joint(ids, mode=draw(st.sampled_from(modes))), first, last


def rank(answer: ReachedDay | BusinessDayCount) -> int:
    return -1 if answer.evidence is None else STRENGTH.index(answer.evidence)


@given(st.data())
def test_stepping_back_undoes_stepping_forward(data: st.DataObject) -> None:
    calendar, first, last = data.draw(business_calendars())
    day = data.draw(st.dates(first, last))
    steps = data.draw(st.integers(1, 30))
    opened = calendar.next(day).date
    assert calendar.look(opened).open
    assert calendar.next(calendar.previous(opened).date).date == opened
    assert calendar.previous(calendar.next(opened).date).date == opened
    assert calendar.add(calendar.add(opened, steps).date, -steps).date == opened
    assert calendar.add(calendar.add(opened, -steps).date, steps).date == opened
    # Counting agrees with stepping.
    assert calendar.count(opened, calendar.add(opened, steps).date).days == steps


@given(st.data())
def test_business_days_of_two_parts_add_up(data: st.DataObject) -> None:
    calendar, first, last = data.draw(business_calendars())
    a = data.draw(st.dates(first, last))
    b = a + timedelta(days=data.draw(st.integers(0, 45)))
    c = b + timedelta(days=data.draw(st.integers(0, 45)))
    parts, whole = (calendar.count(a, b), calendar.count(b, c)), calendar.count(a, c)
    assert sum(part.days for part in parts) == whole.days
    assert max(map(rank, parts)) == rank(whole)


@given(st.data())
def test_evidence_never_gets_stronger_on_a_longer_way(data: st.DataObject) -> None:
    calendar, first, last = data.draw(business_calendars())
    day = data.draw(st.dates(first, last))
    for sign in (1, -1):
        ways = [rank(calendar.add(day, sign * count)) for count in range(1, 8)]
        assert ways == sorted(ways)


@st.composite
def month_ends(draw: st.DrawFn, first: date, last: date) -> date:
    """Any day, or one near a month end, where a convention can turn back."""
    day = draw(st.dates(first, last))
    if draw(st.booleans()):
        return day
    near = day.replace(day=1) + timedelta(days=draw(st.integers(-4, 3)))
    return min(max(near, first), last)


@given(st.data())
def test_an_adjusted_date_is_open_and_stays_there(data: st.DataObject) -> None:
    calendar, first, last = data.draw(business_calendars())
    day = data.draw(month_ends(first, last))
    here = calendar.look(day)
    for name in ALONE:
        record = CONVENTIONS[name]
        result = adjust(record, day, calendar)
        if record["adjustment"]["direction"] == "none":
            assert (result.date, result.evidence) == (day, None), name
            continue
        there = calendar.look(result.date)
        assert there.open, name
        assert adjust(record, result.date, calendar).date == result.date, name
        assert rank(result) >= max(STRENGTH.index(here.evidence), STRENGTH.index(there.evidence))
        if here.open:
            assert (result.date, result.evidence) == (day, here.evidence), name


@given(st.data())
def test_a_modified_convention_stays_in_the_month_when_it_can(data: st.DataObject) -> None:
    calendar, first, last = data.draw(business_calendars())
    day = data.draw(month_ends(first, last))
    start = day.replace(day=1)
    days = (start + timedelta(days=count) for count in range(31))
    open_days = [there for there in days if there.month == day.month and calendar.look(there).open]
    # Every month of the vendored calendars has an open day.
    assert open_days
    after = [there for there in open_days if there >= day]
    before = [there for there in open_days if there <= day]
    for record in map(CONVENTIONS.__getitem__, ALONE):
        if not record["adjustment"]["stay_in_month"]:
            continue
        forward = record["adjustment"]["direction"] == "following"
        expected = (after or before[-1:])[0] if forward else (before or after[:1])[-1]
        assert adjust(record, day, calendar).date == expected


@given(st.data())
def test_each_date_of_a_schedule_is_adjusted_alone(data: st.DataObject) -> None:
    calendar, first, last = data.draw(business_calendars())
    start = data.draw(month_ends(first, last))
    end = start + timedelta(days=data.draw(st.integers(1, 700)))
    unit, multiplier = data.draw(st.sampled_from([("D", 5), ("W", 2), ("M", 1), ("M", 3)]))
    periods = schedule(
        FREQUENCIES[unit],
        start,
        min(end, last + ONE_DAY),
        multiplier=multiplier,
        end_of_month=False,
        stub=STUBS[data.draw(st.sampled_from(["LongInitial", "ShortInitial", "ShortFinal"]))],
    )
    names = data.draw(st.tuples(*[st.sampled_from(ALONE)] * 3))
    records = [CONVENTIONS[name] for name in names]
    alone = [
        adjust(records[0], periods[0].start, calendar),
        *(adjust(records[1], period.end, calendar) for period in periods[:-1]),
        adjust(records[2], periods[-1].end, calendar),
    ]
    conventions = dict(zip(("effective", "convention", "termination"), records, strict=True))
    if any(b.date <= a.date for a, b in zip(alone, alone[1:], strict=False)):
        with pytest.raises(ValueError, match="^no day is left between "):
            adjust_schedule(periods, calendar, **conventions)
        return
    result = adjust_schedule(periods, calendar, **conventions)
    assert [part.period for part in result] == [*periods]
    # They touch, because both sides are the same dates.
    assert [part.start for part in result] == alone[:-1]
    assert [part.end for part in result] == alone[1:]


@given(st.data())
def test_dates_that_are_counted_from_each_other(data: st.DataObject) -> None:
    calendar, first, last = data.draw(business_calendars(("all",)))
    start = data.draw(month_ends(first, last))
    months = data.draw(st.sampled_from([1, 2, 3, 6, 12]))
    most = ((last.year - start.year) * 12 + last.month - start.month) // months
    count = data.draw(st.integers(1, max(1, min(most, 12))))
    if most < 1:
        months, count = 1, 1

    def chain(begin: date, number: int) -> tuple[ReachedDay, ...]:
        month = FREQUENCIES["M"]
        given = {"multiplier": months, "calendar": calendar}
        return chained_dates(CONVENTIONS["FRN"], month, begin, number, **given)

    def ends(day: date) -> bool:
        """Whether a day is the last business day of its month."""
        there = calendar.look(day).open and calendar.next(day).date
        return there is not False and there.month != day.month

    dates = chain(start, count)
    assert len(dates) == count
    at_the_end = ends(start)
    for index, there in enumerate(dates, start=1):
        assert calendar.look(there.date).open
        passed = start.year * 12 + start.month + index * months
        assert there.date.year * 12 + there.date.month == passed
        assert ends(there.date) or not at_the_end
        at_the_end = at_the_end or ends(there.date)
    assert [rank(there) for there in dates] == sorted(map(rank, dates))
    cut = data.draw(st.integers(0, count - 1))
    if cut:
        rest = chain(dates[cut - 1].date, count - cut)
        assert [there.date for there in dates[cut:]] == [there.date for there in rest]


@pytest.mark.parametrize(
    ("profile", "derandomize", "examples"), [("gate", True, 300), ("weekly", False, 20_000)]
)
def test_profiles(profile: str, derandomize: bool, examples: int) -> None:
    found: Any = settings.get_profile(profile)
    assert (found.derandomize, found.max_examples) == (derandomize, examples)
    assert (found.database, found.deadline) == (None, None)
