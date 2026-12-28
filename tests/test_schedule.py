"""fin_conventions.schedule, against reference values computed without it."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from common import load_json
from repo_tree import read, write

from fin_conventions import (
    Period,
    UnsupportedConvention,
    load_day_counts,
    load_frequencies,
    load_rolls,
    load_stubs,
    periods_per_year,
    schedule,
    shift,
    year_fraction,
)

ROOT = Path(__file__).resolve().parent.parent
CONVENTIONS = ROOT / "conventions.json"
FREQUENCIES = load_frequencies(CONVENTIONS)
STUBS = load_stubs(CONVENTIONS)
REFERENCE = load_json(ROOT, "tests/fixtures/engine/schedule.json")
REGULAR_PERIODS = load_json(ROOT, "tests/fixtures/engine/icma.json")["periods"]
INNER = ("first_regular_start", "last_regular_end")


def day(text: str) -> date:
    return date.fromisoformat(text)


def build(
    effective: str,
    termination: str,
    multiplier: Any,
    unit: str,
    stub: str | None = None,
    end_of_month: Any = False,
    **inner: str,
) -> tuple[Period, ...]:
    return schedule(
        FREQUENCIES[unit],
        day(effective),
        day(termination),
        multiplier=multiplier,
        end_of_month=end_of_month,
        stub=None if stub is None else STUBS[stub],
        **{name: day(text) for name, text in inner.items()},
    )


def dates(periods: tuple[Period, ...]) -> list[str]:
    return [str(periods[0].start), *(str(period.end) for period in periods)]


def notional(period: Period) -> list[list[str]]:
    return [[str(start), str(end)] for start, end in period.notional]


def kinds(periods: tuple[Period, ...]) -> list[str]:
    return [period.kind for period in periods]


@pytest.mark.parametrize(
    "row",
    REFERENCE,
    ids=lambda row: " ".join(
        str(row[key]) for key in ("effective", "termination", "multiplier", "frequency", "stub")
    ),
)
def test_reference_schedule(row: dict[str, Any]) -> None:
    periods = build(
        row["effective"],
        row["termination"],
        row["multiplier"],
        row["frequency"],
        row["stub"],
        row["end_of_month"],
        **{name: row[name] for name in INNER if name in row},
    )
    assert dates(periods) == [row["effective"], *row["dates_between"], row["termination"]]
    assert kinds(periods) == row["kinds"]
    starts = [str(period.start) for period in periods]
    assert starts == [row["effective"], *row["dates_between"]]


def test_the_reference_values_cover_every_stub_and_unit_with_dates() -> None:
    assert {row["stub"] for row in REFERENCE} == {None, *STUBS}
    assert {row["frequency"] for row in REFERENCE} == FREQUENCIES.keys() - {"T"}


def test_a_schedule_that_does_not_divide_needs_a_stub() -> None:
    with pytest.raises(ValueError, match="2024-01-15 to 2025-01-20: a stub is needed"):
        build("2024-01-15", "2025-01-20", 3, "M")


def test_dates_are_counted_from_the_anchor_and_not_from_each_other() -> None:
    month, start = FREQUENCIES["M"], day("2024-08-31")
    options = {"multiplier": 1, "end_of_month": False}
    once = shift(start, 1, month, **options)
    chained = shift(once, 1, month, **options)
    assert (str(once), str(chained)) == ("2024-09-30", "2024-10-30")
    assert str(shift(start, 2, month, **options)) == "2024-10-31"
    assert dates(build("2024-08-31", "2024-10-31", 1, "M")) == [
        "2024-08-31",
        "2024-09-30",
        "2024-10-31",
    ]


def test_end_of_month_changes_the_dates() -> None:
    """The two answers agree on the first date after 30 November, and not on the second."""
    kept = build("2023-11-30", "2024-05-31", 3, "M", end_of_month=True)
    same_day = build("2023-11-30", "2024-05-30", 3, "M", end_of_month=False)
    assert dates(kept) == ["2023-11-30", "2024-02-29", "2024-05-31"]
    assert dates(same_day) == ["2023-11-30", "2024-02-29", "2024-05-30"]


@pytest.mark.parametrize(
    ("anchor", "periods", "unit", "multiplier", "end_of_month", "expected"),
    [
        ("2024-01-31", 1, "M", 1, False, "2024-02-29"),
        ("2023-01-31", 1, "M", 1, False, "2023-02-28"),
        ("2024-03-31", -1, "M", 1, False, "2024-02-29"),
        ("2024-02-29", 1, "M", 1, False, "2024-03-29"),
        ("2024-02-29", 1, "M", 1, True, "2024-03-31"),
        ("2024-02-29", -3, "M", 1, True, "2023-11-30"),
        ("2024-01-15", -1, "M", 1, False, "2023-12-15"),
        ("2024-12-15", 1, "M", 1, False, "2025-01-15"),
        ("2024-01-15", 5, "M", 3, False, "2025-04-15"),
        ("2024-02-29", 1, "Y", 1, False, "2025-02-28"),
        ("2024-02-29", 2, "Y", 2, False, "2028-02-29"),
        ("2023-02-28", 1, "Y", 1, True, "2024-02-29"),
        ("2024-02-28", 1, "D", 2, False, "2024-03-01"),
        ("2024-03-01", -1, "W", 2, False, "2024-02-16"),
        ("2024-01-31", 0, "M", 3, True, "2024-01-31"),
    ],
)
def test_shift(
    anchor: str, periods: int, unit: str, multiplier: int, end_of_month: bool, expected: str
) -> None:
    result = shift(
        day(anchor),
        periods,
        FREQUENCIES[unit],
        multiplier=multiplier,
        end_of_month=end_of_month,
    )
    assert str(result) == expected


@pytest.mark.parametrize("stub", sorted(STUBS))
def test_a_stub_with_nothing_left_over_is_not_used(stub: str) -> None:
    periods = build("2024-01-15", "2025-01-15", 3, "M", stub)
    assert periods == build("2024-01-15", "2025-01-15", 3, "M")
    assert kinds(periods) == ["regular"] * 4


@pytest.mark.parametrize("stub", sorted(STUBS))
def test_less_than_one_period_is_one_short_period(stub: str) -> None:
    [period] = build("2024-03-01", "2024-04-15", 6, "M", stub)
    assert (str(period.start), str(period.end)) == ("2024-03-01", "2024-04-15")
    assert period.kind == "short"
    assert len(period.notional) == 1


@pytest.mark.parametrize(
    ("stub", "expected"),
    [
        ("ShortInitial", ["short", "regular"]),
        ("ShortFinal", ["regular", "short"]),
        ("LongInitial", ["long"]),
        ("LongFinal", ["long"]),
    ],
)
def test_one_period_and_a_bit(stub: str, expected: list[str]) -> None:
    periods = build("2024-01-15", "2024-05-01", 3, "M", stub)
    assert kinds(periods) == expected


def test_the_whole_term_is_one_period() -> None:
    assert build("2024-01-31", "2031-07-04", 1, "T") == (
        Period(day("2024-01-31"), day("2031-07-04"), "regular", ()),
    )


@pytest.mark.parametrize(
    ("effective", "expected"),
    [("2024-01-10", "long"), ("2024-01-15", "regular"), ("2024-01-16", "short")],
)
def test_kind_of_the_period_before_the_first_regular_one(effective: str, expected: str) -> None:
    periods = build(effective, "2024-10-15", 3, "M", first_regular_start="2024-04-15")
    assert kinds(periods) == [expected, "regular", "regular"]


@pytest.mark.parametrize(
    ("termination", "expected"),
    [("2024-10-14", "short"), ("2024-10-15", "regular"), ("2025-06-30", "long")],
)
def test_kind_of_the_period_after_the_last_regular_one(termination: str, expected: str) -> None:
    periods = build("2024-01-15", termination, 3, "M", last_regular_end="2024-07-15")
    assert kinds(periods) == ["regular", "regular", expected]


def test_outer_periods_are_compared_from_the_same_anchor() -> None:
    """The regular periods are counted from their start, or from their end if only that fits."""
    inner = {"first_regular_start": "2024-01-31", "last_regular_end": "2024-02-29"}
    # From 31 January: 31 December before, 31 March after.
    assert kinds(build("2023-12-31", "2024-03-31", 1, "M", **inner)) == ["regular"] * 3
    assert kinds(build("2023-12-31", "2024-03-29", 1, "M", **inner))[-1] == "short"
    inner = {"first_regular_start": "2024-02-29", "last_regular_end": "2024-03-31"}
    # Only 31 March fits: 31 January before, 30 April after.
    assert kinds(build("2024-01-31", "2024-04-30", 1, "M", **inner)) == ["regular"] * 3
    assert kinds(build("2024-01-29", "2024-04-29", 1, "M", **inner)) == [
        "long",
        "regular",
        "short",
    ]


def test_schedules_reach_the_ends_of_the_calendar() -> None:
    first, last = str(date.min), str(date.max)
    assert len(build(first, last, 12, "M", "ShortFinal")) == 9999
    assert len(build(first, last, 1, "Y", "ShortInitial")) == 9999
    assert kinds(build(first, "0001-02-28", 10**9, "W", "LongInitial")) == ["short"]
    assert kinds(build("9999-01-31", last, 10**9, "D", "LongFinal")) == ["short"]
    outer = build(
        first, last, 9990, "Y", first_regular_start="0005-01-01", last_regular_end="9995-01-01"
    )
    assert kinds(outer) == ["short", "regular", "short"]


@pytest.mark.parametrize(
    "row", REGULAR_PERIODS, ids=lambda row: f"{row['start']} {row['end']} {row['stub']}"
)
def test_reference_regular_periods(row: dict[str, Any]) -> None:
    periods = build(
        row["effective"],
        row["termination"],
        row["multiplier"],
        "M",
        row["stub"],
        row["end_of_month"],
        **{name: row[name] for name in INNER if name in row},
    )
    [found] = [period for period in periods if str(period.start) == row["start"]]
    assert (str(found.end), found.kind) == (row["end"], row["kind"])
    assert notional(found) == row["notional"]


@pytest.mark.parametrize("row", REFERENCE, ids=lambda row: f"{row['effective']} {row['stub']}")
def test_a_regular_period_lies_in_itself(row: dict[str, Any]) -> None:
    periods = build(
        row["effective"],
        row["termination"],
        row["multiplier"],
        row["frequency"],
        row["stub"],
        row["end_of_month"],
        **{name: row[name] for name in INNER if name in row},
    )
    for period in periods:
        itself = period.notional == ((period.start, period.end),)
        assert itself == (period.kind == "regular")


def test_regular_periods_behind_both_ends() -> None:
    inner = {"first_regular_start": "2024-01-31", "last_regular_end": "2024-02-29"}
    first, _, last = build("2023-12-10", "2024-03-15", 1, "M", **inner)
    # From 31 January.
    assert notional(first) == [["2023-11-30", "2023-12-31"], ["2023-12-31", "2024-01-31"]]
    assert notional(last) == [["2024-02-29", "2024-03-31"]]
    inner = {"first_regular_start": "2024-02-29", "last_regular_end": "2024-03-31"}
    first, _, last = build("2024-02-10", "2024-05-15", 1, "M", **inner)
    # Only 31 March fits, so the period before 29 February starts on 31 January and not on the 29th.
    assert notional(first) == [["2024-01-31", "2024-02-29"]]
    assert notional(last) == [["2024-03-31", "2024-04-30"], ["2024-04-30", "2024-05-31"]]


def test_an_outer_period_can_cover_three_regular_ones() -> None:
    first, *_ = build("2023-07-16", "2024-07-15", 3, "M", first_regular_start="2024-04-15")
    assert first.kind == "long"
    assert notional(first) == [
        ["2023-07-15", "2023-10-15"],
        ["2023-10-15", "2024-01-15"],
        ["2024-01-15", "2024-04-15"],
    ]
    *_, last = build("2024-01-15", "2025-01-15", 3, "M", last_regular_end="2024-04-15")
    # It ends on a regular date, and nothing is added after it.
    assert notional(last) == [
        ["2024-04-15", "2024-07-15"],
        ["2024-07-15", "2024-10-15"],
        ["2024-10-15", "2025-01-15"],
    ]


def test_regular_periods_of_days_weeks_and_years() -> None:
    first, *_ = build("2024-01-03", "2024-01-31", 1, "W", "LongInitial")
    assert (first.kind, notional(first)) == ("regular", [["2024-01-03", "2024-01-10"]])
    first, *_ = build("2024-01-02", "2024-01-31", 1, "W", "LongInitial")
    assert notional(first) == [["2023-12-27", "2024-01-03"], ["2024-01-03", "2024-01-10"]]
    *_, last = build("2024-02-01", "2024-03-10", 28, "D", "ShortFinal")
    assert notional(last) == [["2024-02-29", "2024-03-28"]]
    *_, last = build("2024-02-29", "2026-01-01", 1, "Y", "ShortFinal")
    assert notional(last) == [["2025-02-28", "2026-02-28"]]


def test_no_regular_period_outside_the_calendar() -> None:
    first, second, *_ = build("0001-01-01", "0002-03-15", 6, "M", "ShortInitial")
    assert (first.kind, first.notional) == ("short", ())
    assert notional(second) == [["0001-03-15", "0001-09-15"]]
    # A long stub has both of its regular periods or none.
    first, *_ = build("0001-01-01", "0002-03-15", 6, "M", "LongInitial")
    assert (str(first.end), first.kind, first.notional) == ("0001-09-15", "long", ())
    *_, before, last = build("9998-10-15", "9999-12-31", 6, "M", "ShortFinal")
    assert notional(before) == [["9999-04-15", "9999-10-15"]]
    assert (last.kind, last.notional) == ("short", ())
    first, _, last = build(
        "0001-01-01",
        "9999-12-31",
        9990,
        "Y",
        first_regular_start="0005-01-01",
        last_regular_end="9995-01-01",
    )
    assert (first.notional, last.notional) == ((), ())


@pytest.mark.parametrize("months", range(1, 25))
def test_periods_per_year(months: int) -> None:
    whole = {1: 12, 2: 6, 3: 4, 4: 3, 6: 2, 12: 1}
    if months in whole:
        assert periods_per_year(FREQUENCIES["M"], multiplier=months) == whole[months]
        return
    with pytest.raises(ValueError, match=f"^periods of {months} months do not divide a year$"):
        periods_per_year(FREQUENCIES["M"], multiplier=months)


def test_periods_per_year_of_other_units() -> None:
    assert periods_per_year(FREQUENCIES["Y"], multiplier=1) == 1
    with pytest.raises(ValueError, match="^periods of 24 months do not divide a year$"):
        periods_per_year(FREQUENCIES["Y"], multiplier=2)
    # A record can hold a multiplier of its own.
    quarter = {"period": {"multiplier": 3, "unit": "month"}}
    assert periods_per_year(quarter, multiplier=2) == 2
    for name, unit in (("D", "day"), ("W", "week"), ("T", "term")):
        with pytest.raises(ValueError, match=f"^the unit is {unit}, and only months and years"):
            periods_per_year(FREQUENCIES[name], multiplier=1)


@pytest.mark.parametrize(
    ("multiplier", "error", "message"),
    [
        (True, TypeError, "^multiplier must be an integer, not bool"),
        (3.0, TypeError, "^multiplier must be an integer, not float"),
        ("3", TypeError, "^multiplier must be an integer, not str"),
        (0, ValueError, "^multiplier is 0, and must be at least 1"),
        (-3, ValueError, "^multiplier is -3, and must be at least 1"),
    ],
)
def test_periods_per_year_checks_the_multiplier(
    multiplier: Any, error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=message):
        periods_per_year(FREQUENCIES["M"], multiplier=multiplier)


def test_periods_per_year_of_an_unknown_unit() -> None:
    with pytest.raises(UnsupportedConvention, match="^fortnight$"):
        periods_per_year({"period": {"multiplier": 1, "unit": "fortnight"}}, multiplier=1)


OUT_OF_ORDER = "the inner dates are not inside the schedule and in order"
REFUSED = {
    "termination_on_effective": (
        lambda: build("2024-01-15", "2024-01-15", 1, "M"),
        r"termination \(2024-01-15\) is not after effective",
    ),
    "termination_before_effective": (
        lambda: build("2024-01-15", "2024-01-14", 1, "M", "ShortFinal"),
        r"termination \(2024-01-14\) is not after effective",
    ),
    "multiplier_of_zero": (
        lambda: build("2024-01-15", "2024-02-15", 0, "M"),
        "multiplier is 0, and must be at least 1",
    ),
    "negative_multiplier": (
        lambda: build("2024-01-15", "2024-02-15", -1, "M"),
        "multiplier is -1, and must be at least 1",
    ),
    "multiplier_of_a_term": (
        lambda: build("2024-01-15", "2024-02-15", 2, "T"),
        "multiplier is 2, and must be 1 for the unit term",
    ),
    "stub_and_first_date": (
        lambda: build(
            "2024-01-10", "2024-05-15", 3, "M", "ShortInitial", first_regular_start="2024-02-15"
        ),
        "a stub and an inner date both say",
    ),
    "stub_and_last_date": (
        lambda: build(
            "2024-01-15", "2024-05-10", 3, "M", "ShortFinal", last_regular_end="2024-04-15"
        ),
        "a stub and an inner date both say",
    ),
    "stub_and_term": (
        lambda: build("2024-01-15", "2024-05-10", 1, "T", "ShortFinal"),
        "the unit term is one period",
    ),
    "inner_date_and_term": (
        lambda: build("2024-01-15", "2024-05-10", 1, "T", last_regular_end="2024-04-15"),
        "the unit term is one period",
    ),
    "first_date_before_effective": (
        lambda: build("2024-02-15", "2024-07-15", 3, "M", first_regular_start="2024-01-15"),
        OUT_OF_ORDER,
    ),
    "first_date_on_effective": (
        lambda: build("2024-01-15", "2024-07-15", 3, "M", first_regular_start="2024-01-15"),
        OUT_OF_ORDER,
    ),
    "first_date_on_termination": (
        lambda: build("2024-01-15", "2024-07-15", 3, "M", first_regular_start="2024-07-15"),
        OUT_OF_ORDER,
    ),
    "last_date_after_termination": (
        lambda: build("2024-01-15", "2024-07-10", 3, "M", last_regular_end="2024-07-15"),
        OUT_OF_ORDER,
    ),
    "last_date_before_first": (
        lambda: build(
            "2024-01-10",
            "2025-01-10",
            3,
            "M",
            first_regular_start="2024-07-15",
            last_regular_end="2024-04-15",
        ),
        OUT_OF_ORDER,
    ),
    "inner_dates_that_do_not_divide": (
        lambda: build("2024-01-10", "2025-01-15", 3, "M", first_regular_start="2024-04-14"),
        "2024-04-14 to 2025-01-15: a stub is needed",
    ),
    "end_of_month_with_days": (
        lambda: build("2024-01-31", "2024-02-29", 29, "D", end_of_month=True),
        "end_of_month is True, but the unit is day",
    ),
    "end_of_month_with_weeks": (
        lambda: build("2024-01-31", "2024-02-28", 1, "W", end_of_month=True),
        "end_of_month is True, but the unit is week",
    ),
    "end_of_month_with_a_term": (
        lambda: build("2024-01-31", "2024-02-29", 1, "T", end_of_month=True),
        "end_of_month is True, but the unit is term",
    ),
    "end_of_month_from_another_day": (
        lambda: build("2024-01-30", "2024-04-30", 3, "M", end_of_month=True),
        r"but the start of the regular periods \(2024-01-30\) does not end its month",
    ),
    "end_of_month_to_another_day": (
        lambda: build("2024-01-31", "2024-05-30", 1, "M", end_of_month=True),
        r"but the end of the regular periods \(2024-05-30\) does not end its month",
    ),
    "end_of_month_with_an_initial_stub": (
        lambda: build("2024-01-31", "2024-05-30", 1, "M", "ShortInitial", True),
        r"but termination \(2024-05-30\) does not end its month",
    ),
    "end_of_month_with_a_final_stub": (
        lambda: build("2024-01-30", "2024-05-31", 1, "M", "LongFinal", True),
        r"but effective \(2024-01-30\) does not end its month",
    ),
    "end_of_month_with_an_inner_date": (
        lambda: build(
            "2024-01-10", "2024-05-31", 1, "M", None, True, first_regular_start="2024-02-28"
        ),
        r"but the start of the regular periods \(2024-02-28\) does not end its month",
    ),
}


@pytest.mark.parametrize("name", REFUSED)
def test_refused(name: str) -> None:
    call, message = REFUSED[name]
    with pytest.raises(ValueError, match=message) as caught:
        call()
    assert type(caught.value) is ValueError


def test_end_of_month_does_not_ask_for_the_outer_end_of_a_stub() -> None:
    periods = build("2024-01-10", "2024-05-31", 1, "M", "ShortInitial", True)
    assert dates(periods)[:3] == ["2024-01-10", "2024-01-31", "2024-02-29"]
    periods = build("2024-01-31", "2024-05-10", 1, "M", "LongFinal", True)
    assert dates(periods)[-2:] == ["2024-03-31", "2024-05-10"]


GOOD: dict[str, Any] = {
    "effective": date(2024, 1, 10),
    "termination": date(2024, 8, 20),
    "multiplier": 3,
    "end_of_month": False,
    "first_regular_start": date(2024, 4, 15),
    "last_regular_end": date(2024, 7, 15),
}


@pytest.mark.parametrize(
    ("name", "wrong"),
    [
        *(
            (name, wrong)
            for name in ("effective", "termination", *INNER)
            for wrong in (datetime(2024, 5, 15), "2024-05-15", 20240515)
        ),
        *(("multiplier", wrong) for wrong in (True, 3.0, "3", None)),
        *(("end_of_month", wrong) for wrong in (1, 0, "no")),
    ],
)
def test_wrong_type(name: str, wrong: Any) -> None:
    schedule(FREQUENCIES["M"], **GOOD)
    with pytest.raises(TypeError, match=f"^{name} must be "):
        schedule(FREQUENCIES["M"], **{**GOOD, name: wrong})


@pytest.mark.parametrize(
    ("anchor", "periods", "unit", "options", "error", "message"),
    [
        (datetime(2024, 1, 1), 1, "M", {}, TypeError, "^anchor must be a datetime.date"),
        (date(2024, 1, 1), True, "M", {}, TypeError, "^periods must be an integer, not bool"),
        (date(2024, 1, 1), 1.0, "M", {}, TypeError, "^periods must be an integer, not float"),
        (date(2024, 1, 1), 1, "M", {"multiplier": True}, TypeError, "^multiplier must be"),
        (date(2024, 1, 1), 1, "M", {"end_of_month": 1}, TypeError, "^end_of_month must be"),
        (date(2024, 1, 1), 1, "M", {"multiplier": 0}, ValueError, "at least 1"),
        (date(2024, 1, 1), 1, "T", {}, ValueError, "the unit term has no length"),
        (date(2024, 1, 1), 1, "M", {"end_of_month": True}, ValueError, "does not end its month"),
        (date(2024, 1, 31), 1, "W", {"end_of_month": True}, ValueError, "the unit is week"),
        (date(9999, 12, 1), 1, "M", {}, ValueError, "is outside the calendar"),
        (date(1, 1, 1), -1, "Y", {}, ValueError, "is outside the calendar"),
        (date(1, 1, 1), -1, "D", {}, ValueError, "is outside the calendar"),
        (date(1, 1, 1), 10**12, "W", {}, ValueError, "is outside the calendar"),
    ],
)
def test_shift_refuses(
    anchor: Any, periods: Any, unit: str, options: Any, error: type[Exception], message: str
) -> None:
    given = {"multiplier": 1, "end_of_month": False, **options}
    with pytest.raises(error, match=message):
        shift(anchor, periods, FREQUENCIES[unit], **given)


def test_nothing_has_a_default_that_changes_the_dates() -> None:
    given = FREQUENCIES["M"], date(2024, 1, 1), date(2024, 2, 1)
    with pytest.raises(ValueError, match="^either end_of_month or roll must be given$"):
        schedule(*given, multiplier=1)
    with pytest.raises(ValueError, match="^either end_of_month or roll must be given$"):
        shift(given[1], 1, given[0], multiplier=1)
    with pytest.raises(TypeError, match="multiplier"):
        schedule(FREQUENCIES["M"], date(2024, 1, 1), date(2024, 2, 1), end_of_month=False)


# --- schedules on a roll

ROLLS = load_rolls(CONVENTIONS)
ON_A_ROLL = load_json(ROOT, "tests/fixtures/engine/roll_schedules.json")
ROLL_ROWS = pytest.mark.parametrize(
    "row", ON_A_ROLL, ids=lambda row: f"{row['from']} {row['roll']}"
)


def rolling(
    effective: str, termination: str, multiplier: int, unit: str, roll: str, **options: Any
) -> tuple[Period, ...]:
    return schedule(
        FREQUENCIES[unit],
        day(effective),
        day(termination),
        multiplier=multiplier,
        roll=ROLLS[roll],
        **options,
    )


@ROLL_ROWS
def test_reference_schedule_on_a_roll(row: dict[str, Any]) -> None:
    periods = rolling(row["from"], row["dates"][-1], row["months"], "M", row["roll"])
    assert dates(periods) == [row["from"], *row["dates"]]
    assert kinds(periods) == ["regular"] * 4
    assert [notional(p) for p in periods] == [[[str(p.start), str(p.end)]] for p in periods]


@ROLL_ROWS
def test_reference_dates_by_shift(row: dict[str, Any]) -> None:
    options = {"multiplier": row["months"], "roll": ROLLS[row["roll"]]}
    moved = [str(shift(day(row["from"]), n, FREQUENCIES["M"], **options)) for n in range(5)]
    assert moved == [row["from"], *row["dates"]]
    end = day(row["dates"][-1])
    back = [str(shift(end, -n, FREQUENCIES["M"], **options)) for n in range(5)]
    assert back == moved[::-1]


def test_an_odd_period_at_each_end_of_a_roll() -> None:
    inner = {"first_regular_start": day("2027-03-17"), "last_regular_end": day("2027-12-15")}
    periods = rolling("2027-02-01", "2028-01-20", 3, "M", "IMM", **inner)
    assert dates(periods) == [
        "2027-02-01",
        "2027-03-17",
        "2027-06-16",
        "2027-09-15",
        "2027-12-15",
        "2028-01-20",
    ]
    assert kinds(periods) == ["short", *["regular"] * 3, "short"]
    # The third Wednesdays around them, and not a date three months from the inner end.
    assert notional(periods[0]) == [["2026-12-16", "2027-03-17"]]
    assert notional(periods[-1]) == [["2027-12-15", "2028-03-15"]]
    record = load_day_counts(CONVENTIONS)["ACT/ACT.ICMA"]
    first = periods[0]
    interest = year_fraction(record, first.start, first.end, schedule=periods, frequency=4)
    assert (interest.numerator, interest.denominator) == (11, 91)  # 44 days of 4 times 91


@pytest.mark.parametrize(
    ("stub", "effective", "termination", "expected", "around"),
    [
        (
            "ShortInitial",
            "2027-02-01",
            "2027-09-15",
            ["2027-03-17", "2027-06-16"],
            [["2026-12-16", "2027-03-17"]],
        ),
        (
            "LongInitial",
            "2027-02-01",
            "2027-09-15",
            ["2027-06-16"],
            [["2026-12-16", "2027-03-17"], ["2027-03-17", "2027-06-16"]],
        ),
        (
            "ShortFinal",
            "2027-03-17",
            "2027-11-01",
            ["2027-06-16", "2027-09-15"],
            [["2027-09-15", "2027-12-15"]],
        ),
        (
            "LongFinal",
            "2027-03-17",
            "2027-11-01",
            ["2027-06-16"],
            [["2027-06-16", "2027-09-15"], ["2027-09-15", "2027-12-15"]],
        ),
    ],
)
def test_stubs_on_a_roll(
    stub: str, effective: str, termination: str, expected: list[str], around: list[list[str]]
) -> None:
    periods = rolling(effective, termination, 3, "M", "IMM", stub=STUBS[stub])
    assert dates(periods) == [effective, *expected, termination]
    assert notional(periods[0 if stub.endswith("Initial") else -1]) == around


def test_a_year_on_a_roll() -> None:
    periods = rolling("2026-12-16", "2028-12-20", 1, "Y", "IMM")
    assert dates(periods) == ["2026-12-16", "2027-12-15", "2028-12-20"]


def test_a_weekday_roll_changes_nothing_but_checks_the_anchor() -> None:
    assert rolling("2027-03-15", "2027-04-26", 2, "W", "MON") == build(
        "2027-03-15", "2027-04-26", 2, "W"
    )
    # The other end of a stub can be any day.
    periods = rolling("2027-03-15", "2027-04-01", 1, "W", "MON", stub=STUBS["ShortFinal"])
    assert dates(periods) == ["2027-03-15", "2027-03-22", "2027-03-29", "2027-04-01"]


@pytest.mark.parametrize(("unit", "multiplier"), [("D", 9), ("W", 2), ("T", 1)])
def test_no_roll(unit: str, multiplier: int) -> None:
    given = "2027-03-15", "2027-09-11" if unit == "D" else "2027-04-26", multiplier, unit
    assert rolling(*given, "NONE") == build(*given)


ANY_MONTH = "the roll gives a day for each month, but the unit is "
ROLL_REFUSED: dict[str, tuple[Any, str]] = {
    "both": (
        lambda: rolling("2027-02-28", "2027-05-30", 3, "M", "30", end_of_month=False),
        "^end_of_month and roll answer the same question",
    ),
    "by_month_with_days": (lambda: rolling("2027-02-28", "2027-05-30", 1, "D", "30"), "day"),
    "by_month_with_weeks": (lambda: rolling("2027-03-17", "2027-05-30", 1, "W", "IMM"), "week"),
    "by_month_with_a_term": (lambda: rolling("2027-02-28", "2027-05-30", 1, "T", "EOM"), "term"),
    "weekday_with_days": (
        lambda: rolling("2027-03-15", "2027-03-22", 7, "D", "MON"),
        "^the roll is a weekday, but the unit is day$",
    ),
    "weekday_with_months": (
        lambda: rolling("2027-03-15", "2027-04-15", 1, "M", "MON"),
        "^the roll is a weekday, but the unit is month$",
    ),
    "weekday_with_a_term": (
        lambda: rolling("2027-03-15", "2027-04-15", 1, "T", "MON"),
        "^the roll is a weekday, but the unit is term$",
    ),
    "none_with_months": (
        lambda: rolling("2027-03-15", "2027-04-15", 1, "M", "NONE"),
        "with the unit month, give end_of_month instead$",
    ),
    "none_with_years": (
        lambda: rolling("2027-03-15", "2028-03-15", 1, "Y", "NONE"),
        "with the unit year, give end_of_month instead$",
    ),
    "start_off_the_roll": (
        lambda: rolling("2027-03-16", "2027-06-16", 3, "M", "IMM"),
        r"^the start of the regular periods \(2027-03-16\) is not on the roll, "
        "which gives 2027-03-17 in its month$",
    ),
    "end_off_the_roll": (
        lambda: rolling("2027-02-28", "2027-05-28", 3, "M", "30"),
        r"^the end of the regular periods \(2027-05-28\) is not on the roll, "
        "which gives 2027-05-30 in its month$",
    ),
    "stub_counted_from_off_the_roll": (
        lambda: rolling("2027-01-01", "2027-05-31", 3, "M", "30", stub=STUBS["ShortInitial"]),
        r"^termination \(2027-05-31\) is not on the roll, which gives 2027-05-30 in its month$",
    ),
    "weekday_off_the_roll": (
        lambda: rolling("2027-03-16", "2027-03-30", 1, "W", "MON"),
        r"\(2027-03-16\) is not on the roll: it is a tuesday, and not a monday$",
    ),
}


@pytest.mark.parametrize("name", ROLL_REFUSED)
def test_refused_on_a_roll(name: str) -> None:
    call, message = ROLL_REFUSED[name]
    expected = f"^{ANY_MONTH}{message}$" if name.startswith("by_month") else message
    with pytest.raises(ValueError, match=expected) as caught:
        call()
    assert type(caught.value) is ValueError


def test_a_chained_roll_is_refused_for_every_unit() -> None:
    chained = {"rule": {"kind": "chained"}}
    for unit in FREQUENCIES.values():
        with pytest.raises(ValueError, match="chained_dates"):
            schedule(unit, day("2027-01-01"), day("2027-02-01"), multiplier=1, roll=chained)


@pytest.mark.parametrize(
    ("rule", "named"),
    [
        ({"kind": "lunar"}, "lunar"),
        ({"kind": "weekday", "weekday": "holiday"}, "holiday"),
        ({"kind": "end_of_month", "months": [3]}, "months"),
        ({"kind": "end_of_month", "business_day_offset": 1}, "business_day_offset"),
    ],
)
def test_a_roll_that_is_not_implemented(rule: dict[str, Any], named: str) -> None:
    unit = "W" if rule["kind"] == "weekday" else "M"
    with pytest.raises(UnsupportedConvention, match=f"^{named}$"):
        shift(day("2027-03-31"), 1, FREQUENCIES[unit], multiplier=1, roll={"rule": rule})


def test_a_month_without_the_weekday_of_the_roll_is_refused() -> None:
    fifth = {"rule": {"kind": "nth_weekday_of_month", "weekday": "wednesday", "nth": 5}}
    with pytest.raises(ValueError, match="^2027-04 is too short for the roll"):
        shift(day("2027-03-31"), 1, FREQUENCIES["M"], multiplier=1, roll=fifth)


def test_a_roll_reaches_the_end_of_the_calendar() -> None:
    given = {"multiplier": 1, "roll": ROLLS["EOM"]}
    with pytest.raises(ValueError, match="is outside the calendar"):
        shift(date.max, 1, FREQUENCIES["M"], **given)
    periods = rolling("9999-10-31", "9999-12-31", 1, "M", "EOM")
    assert dates(periods) == ["9999-10-31", "9999-11-30", "9999-12-31"]


def test_a_record_that_is_not_implemented() -> None:
    options = {"multiplier": 1, "end_of_month": False}
    dates_given = (date(2024, 1, 10), date(2024, 3, 1))
    with pytest.raises(UnsupportedConvention, match="^fortnight$"):
        schedule({"period": {"multiplier": 1, "unit": "fortnight"}}, *dates_given, **options)
    for position, length, named in (("middle", "short", "middle"), ("initial", "odd", "odd")):
        stub = {"stub_period": {"position": position, "length": length}}
        with pytest.raises(UnsupportedConvention, match=f"^{named}$"):
            schedule(FREQUENCIES["M"], *dates_given, stub=stub, **options)


def test_every_unit_and_stub_of_the_schema_is_implemented() -> None:
    definitions = load_json(ROOT, "schema.json")["definitions"]
    units = definitions["period"]["properties"]["unit"]["enum"]
    assert sorted(r["period"]["unit"] for r in FREQUENCIES.values()) == sorted(units)
    parts = definitions["stub_period"]["properties"]
    found = {tuple(r["stub_period"].values()) for r in STUBS.values()}
    assert found == {(p, n) for p in parts["position"]["enum"] for n in parts["length"]["enum"]}


def test_a_period_is_frozen_and_makes_sense() -> None:
    january = (date(2024, 1, 1), date(2024, 2, 1))
    period = Period(*january, "regular", (january,))
    with pytest.raises(FrozenInstanceError):
        period.kind = "short"  # type: ignore[misc]
    with pytest.raises(ValueError, match="cannot run from"):
        Period(date(2024, 1, 1), date(2024, 1, 1), "regular", ())
    with pytest.raises(ValueError, match="odd is not a kind"):
        Period(*january, "odd", (january,))
    with pytest.raises(TypeError, match="notional"):
        Period(*january, "regular")  # type: ignore[call-arg]


# The regular periods of an odd one from 10 January to 20 March, given by their month and day.
@pytest.mark.parametrize(
    ("given", "message"),
    [
        ([((1, 1), (2, 1)), ((2, 1), (4, 1))], None),
        ([((1, 10), (3, 20))], None),
        ([((1, 1), (1, 1)), ((1, 1), (4, 1))], "does not end after it starts"),
        ([((1, 1), (2, 1)), ((2, 2), (4, 1))], "do not touch"),
        ([((1, 1), (2, 1)), ((1, 31), (4, 1))], "do not touch"),
        ([((1, 11), (4, 1))], "do not cover 2024-01-10 to 2024-03-20"),
        ([((1, 1), (3, 19))], "do not cover 2024-01-10 to 2024-03-20"),
        ([((1, 1), (1, 10)), ((1, 10), (4, 1))], "lies outside 2024-01-10 to 2024-03-20"),
        ([((1, 1), (3, 20)), ((3, 20), (4, 1))], "lies outside 2024-01-10 to 2024-03-20"),
    ],
)
def test_a_period_checks_its_regular_periods(given: Any, message: str | None) -> None:
    regular = tuple((date(2024, *start), date(2024, *end)) for start, end in given)
    odd = (date(2024, 1, 10), date(2024, 3, 20))
    if message is None:
        assert Period(*odd, "long", regular).notional == regular
        return
    with pytest.raises(ValueError, match=message):
        Period(*odd, "long", regular)


@pytest.mark.parametrize(
    ("load", "concept"), [(load_frequencies, "frequency"), (load_stubs, "stub")]
)
def test_loading(tmp_path: Path, load: Any, concept: str) -> None:
    records = read(CONVENTIONS)["records"][concept]
    assert load(str(CONVENTIONS)) == {record["id"]: record for record in records}
    path = tmp_path / "conventions.json"
    write(path, {"records": {concept: [{"id": "A"}, {"id": "A"}]}})
    with pytest.raises(ValueError, match="the id A is used twice"):
        load(path)
