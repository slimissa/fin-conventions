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
    load_frequencies,
    load_stubs,
    schedule,
    shift,
)

ROOT = Path(__file__).resolve().parent.parent
CONVENTIONS = ROOT / "conventions.json"
FREQUENCIES = load_frequencies(CONVENTIONS)
STUBS = load_stubs(CONVENTIONS)
REFERENCE = load_json(ROOT, "tests/fixtures/engine/schedule.json")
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
    assert period == Period(day("2024-03-01"), day("2024-04-15"), "short")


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
        Period(day("2024-01-31"), day("2031-07-04"), "regular"),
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
        *(("end_of_month", wrong) for wrong in (1, 0, None, "no")),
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
    with pytest.raises(TypeError, match="end_of_month"):
        schedule(FREQUENCIES["M"], date(2024, 1, 1), date(2024, 2, 1), multiplier=1)
    with pytest.raises(TypeError, match="multiplier"):
        schedule(FREQUENCIES["M"], date(2024, 1, 1), date(2024, 2, 1), end_of_month=False)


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
    period = Period(date(2024, 1, 1), date(2024, 2, 1), "regular")
    with pytest.raises(FrozenInstanceError):
        period.kind = "short"  # type: ignore[misc]
    with pytest.raises(ValueError, match="cannot run from"):
        Period(date(2024, 1, 1), date(2024, 1, 1), "regular")
    with pytest.raises(ValueError, match="odd is not a kind"):
        Period(date(2024, 1, 1), date(2024, 2, 1), "odd")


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
