"""fin_conventions, the reference engine, against reference values computed without it."""

from __future__ import annotations

import ast
import re
import sys
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from common import load_json
from repo_tree import read, write

from fin_conventions import (
    MissingInput,
    Period,
    UnsupportedConvention,
    YearFraction,
    load_day_counts,
    load_frequencies,
    load_stubs,
    periods_per_year,
    schedule,
    year_fraction,
)
from fin_conventions.day_count import _D1_RULES, _D2_RULES, DENOMINATORS, NUMERATORS

ROOT = Path(__file__).resolve().parent.parent
CONVENTIONS = ROOT / "conventions.json"
REFERENCE = load_json(ROOT, "tests/fixtures/engine/day_count.json")
PUBLISHED = load_json(ROOT, "tests/fixtures/engine/published.json")
ICMA = load_json(ROOT, "tests/fixtures/engine/icma.json")
DEFINITIONS = load_json(ROOT, "schema.json")["definitions"]
SOURCES = sorted((ROOT / "fin_conventions").rglob("*.py"))

# What no version of the engine computes yet. A kind leaves this list when it is implemented.
NOT_IMPLEMENTED = {
    "numerator": ["business_days"],
    "denominator": ["leap_day_dependent"],
}


def formula(numerator: str, denominator: str, days: int | None = None, *needs: str) -> Any:
    """The part of a record that the engine reads."""
    length = {} if days is None else {"days": days}
    return {
        "numerator": {"kind": numerator, "d1_rules": [], "d2_rules": []},
        "denominator": {"kind": denominator, **length},
        "needs": list(needs),
    }


def thirty(d1_rules: list[str], d2_rules: list[str], *needs: str) -> Any:
    record = formula("thirty_360", "fixed", 360, *needs)
    record["numerator"].update(d1_rules=d1_rules, d2_rules=d2_rules)
    return record


ALL_RECORDS = load_day_counts(CONVENTIONS)
# The records whose formula the engine does not compute yet: a number of business days.
# The tests that go over every record leave them out: there is nothing to compute.
WAITING = ["BUS/252"]
RECORDS = {name: record for name, record in ALL_RECORDS.items() if name not in WAITING}
ACTUAL = formula("actual_days", "fixed", 360)
NO_LEAP = formula("actual_days_excluding_feb_29", "fixed", 365)
PERIOD_END = formula("actual_days", "leap_year_of_period_end", None, "period_end")
UNIT = formula("unit", "unit")

TERMINATION = RECORDS["30E/360.ISDA"]
REGULAR_PERIODS = RECORDS["ACT/ACT.ICMA"]
MONTH = load_frequencies(CONVENTIONS)["M"]
STUBS = load_stubs(CONVENTIONS)


def day(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)


def bond(row: dict[str, Any]) -> dict[str, Any]:
    """The schedule and the frequency that a row of the fixtures describes."""
    months = row["multiplier"]
    inner = {name: day(row.get(name)) for name in ("first_regular_start", "last_regular_end")}
    periods = schedule(
        MONTH,
        date.fromisoformat(row["effective"]),
        date.fromisoformat(row["termination"]),
        multiplier=months,
        end_of_month=row["end_of_month"],
        stub=None if row["stub"] is None else STUBS[row["stub"]],
        **inner,
    )
    return {"schedule": periods, "frequency": periods_per_year(MONTH, multiplier=months)}


def years_back(end: date, count: int) -> dict[str, Any]:
    """A yearly schedule that ends on a date, for the tests that go over every record."""
    start = end.replace(year=end.year - count, day=min(end.day, 28))
    stub = STUBS["ShortInitial"]
    periods = schedule(MONTH, start, end, multiplier=12, end_of_month=False, stub=stub)
    return {"schedule": periods, "frequency": 1}


def compute(
    record: Any,
    d1: str,
    d2: str,
    period_end: str | None = None,
    termination_date: str | None = None,
    **bond_terms: Any,
) -> tuple[int, int]:
    result = year_fraction(
        record,
        day(d1),
        day(d2),
        period_end=day(period_end),
        termination_date=day(termination_date),
        **bond_terms,
    )
    return result.numerator, result.denominator


@pytest.mark.parametrize(
    "row", REFERENCE, ids=lambda row: f"{row['convention']} {row['d1']} {row['d2']}"
)
def test_reference_value(row: dict[str, Any]) -> None:
    optional = {key: row[key] for key in ("period_end", "termination_date") if key in row}
    result = compute(RECORDS[row["convention"]], row["d1"], row["d2"], **optional)
    assert result == tuple(row["fraction"])


@pytest.mark.parametrize(
    "row", PUBLISHED["examples"], ids=lambda row: f"{row['convention']} {row['example']}"
)
def test_published_example(row: dict[str, Any]) -> None:
    """The memo prints an amount: the notional, times the rate, times the fraction."""
    terms = bond(row["schedule"]) if "schedule" in row else {}
    result = compute(RECORDS[row["convention"]], row["d1"], row["d2"], **terms)
    assert result == tuple(row["fraction"])
    cents = round(Fraction(*result) * PUBLISHED["notional"] * PUBLISHED["rate_percent"])
    assert f"{cents // 100:,}.{cents % 100:02}" == row["amount"]


def test_every_record_has_a_reference_value() -> None:
    assert RECORDS
    assert {ICMA["convention"], *(row["convention"] for row in REFERENCE)} == RECORDS.keys()


def test_every_record_is_computed_or_waits_for_a_listed_kind() -> None:
    waiting = [
        name
        for name, record in ALL_RECORDS.items()
        if any(record[part]["kind"] in kinds for part, kinds in NOT_IMPLEMENTED.items())
    ]
    assert waiting == WAITING
    d1, d2 = date(2024, 1, 15), date(2024, 7, 15)
    for name in RECORDS:
        result = year_fraction(
            RECORDS[name], d1, d2, period_end=d2, termination_date=d2, **years_back(d2, 1)
        )
        assert result.denominator >= 1, name


def test_reversed_dates() -> None:
    for record in (ACTUAL, UNIT):
        with pytest.raises(ValueError, match="d2 .* is before d1"):
            compute(record, "2024-01-02", "2024-01-01")


def test_equal_dates() -> None:
    same = "2024-02-29"
    assert compute(ACTUAL, same, same) == (0, 1)
    assert compute(NO_LEAP, same, same) == (0, 1)
    assert compute(PERIOD_END, same, same, same) == (0, 1)
    assert compute(UNIT, same, same) == (1, 1)


@pytest.mark.parametrize("same", ["2024-01-31", "2024-02-28", "2024-02-29", "2023-02-28"])
def test_equal_dates_give_nothing_whatever_the_rules(same: str) -> None:
    later = "2030-01-01"
    for name, record in RECORDS.items():
        expected = (1, 1) if record is RECORDS["1/1"] else (0, 1)
        for end in (same, later):
            terms = years_back(date.fromisoformat(end), 10)
            assert compute(record, same, same, end, end, **terms) == expected, name


def test_missing_input() -> None:
    with pytest.raises(MissingInput, match="^period_end$"):
        compute(PERIOD_END, "2024-01-01", "2024-02-01")
    # The formula itself needs it, even when a record forgets to say so.
    unsaid = formula("actual_days", "leap_year_of_period_end")
    with pytest.raises(MissingInput, match="^period_end$"):
        compute(unsaid, "2024-01-01", "2024-02-01", "2024-02-01")
    with pytest.raises(MissingInput, match="^termination_date$"):
        compute(TERMINATION, "2024-01-01", "2024-02-01", "2024-02-01")
    unsaid = {**TERMINATION, "needs": []}
    with pytest.raises(MissingInput, match="^termination_date$"):
        compute(unsaid, "2024-01-01", "2024-02-01", None, "2024-02-01")


@pytest.mark.parametrize("need", DEFINITIONS["need"]["enum"])
def test_every_need_is_named_when_missing(need: str) -> None:
    with pytest.raises(MissingInput, match=f"^{need}$"):
        compute(formula("actual_days", "fixed", 360, need), "2024-01-01", "2024-02-01")
    # Another input does not stand in for it.
    other = {name: "2024-02-01" for name in ("period_end", "termination_date") if name != need}
    with pytest.raises(MissingInput, match=f"^{need}$"):
        compute(formula("actual_days", "fixed", 360, need), "2024-01-01", "2024-02-01", **other)


def test_period_end_before_d2() -> None:
    with pytest.raises(ValueError, match="period_end .* is before d2"):
        compute(PERIOD_END, "2024-01-01", "2024-02-01", "2024-01-31")


def test_termination_date_before_d2() -> None:
    with pytest.raises(ValueError, match="termination_date .* is before d2"):
        compute(TERMINATION, "2024-01-01", "2024-02-01", None, "2024-01-31")


def test_termination_date_is_ignored_when_not_needed() -> None:
    without = compute(ACTUAL, "2024-01-01", "2024-02-01")
    for termination_date in ("2025-01-01", "2023-01-01"):
        assert compute(ACTUAL, "2024-01-01", "2024-02-01", None, termination_date) == without


def test_period_end_is_ignored_when_not_needed() -> None:
    without = compute(ACTUAL, "2024-01-01", "2024-02-01")
    assert compute(ACTUAL, "2024-01-01", "2024-02-01", "2025-01-01") == without
    assert compute(ACTUAL, "2024-01-01", "2024-02-01", "2023-01-01") == without


@pytest.mark.parametrize("wrong", [datetime(2024, 3, 1), "2024-03-01", 20240301])
@pytest.mark.parametrize("name", ["d1", "d2", "period_end"])
def test_only_dates_are_accepted(name: str, wrong: Any) -> None:
    dates = {"d1": date(2024, 1, 1), "d2": date(2024, 2, 1), "period_end": date(2024, 4, 1)}
    dates[name] = wrong
    with pytest.raises(TypeError, match=f"^{name} must be a datetime.date"):
        year_fraction(PERIOD_END, dates["d1"], dates["d2"], period_end=dates["period_end"])


@pytest.mark.parametrize("wrong", [datetime(2024, 3, 1), "2024-03-01", 20240301])
def test_termination_date_is_a_date(wrong: Any) -> None:
    with pytest.raises(TypeError, match="^termination_date must be a datetime.date"):
        year_fraction(TERMINATION, date(2024, 1, 1), date(2024, 2, 1), termination_date=wrong)


@pytest.mark.parametrize("part", ["numerator", "denominator"])
def test_every_kind_is_implemented_or_listed(part: str) -> None:
    implemented = {"numerator": NUMERATORS, "denominator": DENOMINATORS}[part]
    kinds = DEFINITIONS[part]["properties"]["kind"]["enum"]
    assert sorted([*implemented, *NOT_IMPLEMENTED[part]]) == sorted(kinds)


@pytest.mark.parametrize(
    ("part", "kind"),
    [(part, kind) for part, kinds in NOT_IMPLEMENTED.items() for kind in [*kinds, "not_a_kind"]],
)
def test_unsupported_kind(part: str, kind: str) -> None:
    record = formula("actual_days", "fixed", 360)
    record[part]["kind"] = kind
    with pytest.raises(UnsupportedConvention, match=f"^{kind}$"):
        compute(record, "2024-01-01", "2024-02-01")


@pytest.mark.parametrize("name", WAITING)
def test_a_record_that_waits_is_refused_by_its_kind(name: str) -> None:
    """The kind is named, and not the calendar: with one, the engine still could not compute it."""
    assert ALL_RECORDS[name]["needs"] == ["business_calendar"]
    with pytest.raises(UnsupportedConvention, match="^business_days$"):
        compute(ALL_RECORDS[name], "2024-01-01", "2024-02-01")


def test_a_rule_is_never_passed_over() -> None:
    record = formula("actual_days", "fixed", 360)
    record["numerator"]["d2_rules"] = ["d2_31_to_30"]
    with pytest.raises(UnsupportedConvention, match="^d2_31_to_30$"):
        compute(record, "2024-01-01", "2024-02-01")
    with pytest.raises(UnsupportedConvention, match="^not_a_rule$"):
        compute(thirty([], ["not_a_rule"]), "2024-01-01", "2024-02-01")


def test_every_rule_of_the_schema_is_implemented() -> None:
    assert sorted(_D1_RULES) == sorted(DEFINITIONS["d1_rule"]["enum"])
    assert sorted(_D2_RULES) == sorted(DEFINITIONS["d2_rule"]["enum"])


# (d1 rules, d2 rules, d1, d2, days). Each row changes when its rule does nothing.
RULES = [
    (["d1_31_to_30"], [], "2024-01-31", "2024-02-01", 1),
    (["d1_eom_feb_to_30"], [], "2024-02-29", "2024-03-01", 1),
    (["d1_eom_feb_to_30"], [], "2024-02-28", "2024-03-01", 3),
    ([], ["d2_31_to_30"], "2024-01-01", "2024-01-31", 29),
    ([], ["d2_31_to_30_if_d1_30_or_31"], "2024-01-29", "2024-01-31", 2),
    ([], ["d2_31_to_30_if_d1_30_or_31"], "2024-01-30", "2024-01-31", 0),
    (["d1_eom_feb_to_30"], ["d2_31_to_30_if_d1_30_or_31"], "2023-02-28", "2023-03-31", 30),
    ([], ["d2_31_to_30_if_d1_30_or_31"], "2023-02-28", "2023-03-31", 33),
    ([], ["d2_31_to_next_month_1"], "2023-12-30", "2023-12-31", 1),
    ([], ["d2_eom_feb_to_30_if_d1_eom_feb"], "2023-02-28", "2024-02-29", 362),
    ([], ["d2_eom_feb_to_30_if_d1_eom_feb"], "2023-02-27", "2024-02-29", 362),
    ([], ["d2_eom_feb_to_30_if_d1_eom_feb"], "2023-02-28", "2024-02-28", 360),
]


@pytest.mark.parametrize(("d1_rules", "d2_rules", "d1", "d2", "days"), RULES)
def test_rule(d1_rules: list[str], d2_rules: list[str], d1: str, d2: str, days: int) -> None:
    result = year_fraction(
        thirty(d1_rules, d2_rules), date.fromisoformat(d1), date.fromisoformat(d2)
    )
    assert Fraction(result.numerator, result.denominator) == Fraction(days, 360)


@pytest.mark.parametrize(
    "denominator",
    ["split_by_calendar_year", "whole_years_then_remainder", "period_length_times_frequency"],
)
@pytest.mark.parametrize("numerator", ["actual_days_excluding_feb_29", "unit", "thirty_360"])
def test_shared_out_days_are_actual_days(numerator: str, denominator: str) -> None:
    with pytest.raises(UnsupportedConvention, match=f"^{denominator} with {numerator}$"):
        compute(formula(numerator, denominator), "2024-01-01", "2024-02-01")


def test_act_act_isda_against_a_count_day_by_day() -> None:
    record, start = RECORDS["ACT/ACT.ISDA"], date(2099, 11, 15)
    expected, current = Fraction(0), start
    while current < date(2105, 2, 1):
        expected += Fraction(1, 366 if current.year == 2104 else 365)
        current += timedelta(days=1)
        result = year_fraction(record, start, current)
        assert Fraction(result.numerator, result.denominator) == expected, current


def test_the_first_and_last_years_of_the_calendar() -> None:
    end = {"period_end": date.max, "termination_date": date.max}
    yearly = {"multiplier": 12, "end_of_month": False, "stub": STUBS["ShortFinal"]}
    first = schedule(MONTH, date.min, date(1, 12, 31), **yearly)
    for record in RECORDS.values():
        year_fraction(record, date.min, date(1, 12, 31), **end, schedule=first, frequency=1)
        year_fraction(record, date(9996, 2, 29), date.max, **end, **years_back(date.max, 5))


@pytest.mark.parametrize(
    ("year", "days", "days_without"), [(1900, 1, 1), (2000, 2, 1), (2024, 2, 1), (2100, 1, 1)]
)
def test_end_of_february(year: int, days: int, days_without: int) -> None:
    d1, d2 = f"{year}-02-28", f"{year}-03-01"
    result = year_fraction(ACTUAL, date.fromisoformat(d1), date.fromisoformat(d2))
    assert result.numerator * 360 == days * result.denominator
    assert compute(NO_LEAP, d1, d2) == (days_without, 365)


@pytest.mark.parametrize(("year", "length"), [(1900, 365), (2000, 366), (2024, 366), (2100, 365)])
def test_length_of_the_year_of_period_end(year: int, length: int) -> None:
    assert compute(PERIOD_END, f"{year}-03-01", f"{year}-03-02", f"{year}-12-31") == (1, length)


def test_several_years_without_29_february() -> None:
    """Against a count made one day at a time."""
    checked = 0
    for start in (date(1896, 2, 28), date(1896, 2, 29), date(1999, 7, 15), date(2095, 3, 1)):
        count, current = 0, start
        while current < start.replace(year=start.year + 9, day=28):
            current += timedelta(days=1)
            count += (current.month, current.day) != (2, 29)
            result = year_fraction(NO_LEAP, start, current)
            assert result.numerator * 365 == count * result.denominator, (start, current)
            checked += 1
    assert checked > 13000


def test_year_fraction_value() -> None:
    result = year_fraction(ACTUAL, date(2024, 1, 1), date(2024, 1, 31))
    assert result == YearFraction(1, 12)
    assert result.value == 1 / 12
    with pytest.raises(FrozenInstanceError):
        result.numerator = 2  # type: ignore[misc]


@pytest.mark.parametrize(("numerator", "denominator"), [(2, 4), (0, 360), (1, 0), (1, -2)])
def test_year_fraction_is_in_lowest_terms(numerator: int, denominator: int) -> None:
    with pytest.raises(ValueError, match="not in lowest terms"):
        YearFraction(numerator, denominator)


def test_load_day_counts(tmp_path: Path) -> None:
    fixture = ROOT / "tests/fixtures/conventions/valid/complete.json"
    records = read(fixture)["records"]["day_count"]
    assert load_day_counts(fixture) == {record["id"]: record for record in records}
    assert load_day_counts(str(fixture)).keys() == {record["id"] for record in records}
    path = tmp_path / "conventions.json"
    write(path, {"records": {"day_count": [{"id": "A"}, {"id": "A"}]}})
    with pytest.raises(ValueError, match="the id A is used twice"):
        load_day_counts(path)
    write(path, {"records": {"day_count": [{"id": "A", "denominator": {"days": 365.25}}]}})
    with pytest.raises(ValueError, match="365.25 is not an integer"):
        load_day_counts(path)


# --- a denominator that needs a schedule


@pytest.mark.parametrize(
    "row", ICMA["periods"], ids=lambda row: f"{row['start']} {row['end']} {row['stub']}"
)
def test_fraction_of_a_whole_period(row: dict[str, Any]) -> None:
    result = compute(RECORDS[ICMA["convention"]], row["start"], row["end"], **bond(row))
    assert result == tuple(row["fraction"])


@pytest.mark.parametrize("row", ICMA["accrued"]["figures"], ids=lambda row: row["figure"])
def test_interest_that_accrues_inside_a_period(row: dict[str, Any]) -> None:
    result = compute(RECORDS[ICMA["convention"]], row["d1"], row["d2"], **bond(row))
    assert result == tuple(row["fraction"])


def test_dates_in_several_periods() -> None:
    row = {"effective": "2002-08-15", "termination": "2004-01-15", "multiplier": 6}
    terms = bond({**row, "stub": "LongInitial", "end_of_month": False})
    # 31 days of the first regular period behind the stub, all of the second, half of the next.
    expected = (Fraction(31, 184) + 1 + Fraction(92, 184)) / 2
    result = compute(REGULAR_PERIODS, "2002-12-15", "2003-10-15", **terms)
    assert Fraction(*result) == expected


def bond_of(months: int = 6, end: str = "2025-01-15", stub: str | None = None) -> dict[str, Any]:
    row = {"effective": "2024-01-15", "termination": end, "multiplier": months}
    return bond({**row, "stub": stub, "end_of_month": False})


D1, D2 = "2024-02-01", "2024-09-01"


@pytest.mark.parametrize("missing", ["schedule", "frequency"])
def test_schedule_and_frequency_are_named_when_missing(missing: str) -> None:
    given = {**bond_of(), missing: None}
    with pytest.raises(MissingInput, match=f"^{missing}$"):
        compute(REGULAR_PERIODS, D1, D2, **given)
    # The formula itself needs them, even when a record forgets to say so.
    unsaid = {**REGULAR_PERIODS, "needs": [n for n in REGULAR_PERIODS["needs"] if n != missing]}
    with pytest.raises(MissingInput, match=f"^{missing}$"):
        compute(unsaid, D1, D2, **bond_of())


@pytest.mark.parametrize(
    "wrong", [5, "2024-01-15", ["2024-01-15"], (None,), iter(()), {"start": 1}, bond_of()]
)
def test_schedule_of_the_wrong_type(wrong: Any) -> None:
    with pytest.raises(TypeError, match="^schedule must be a sequence of Period"):
        compute(REGULAR_PERIODS, D1, D2, schedule=wrong, frequency=2)
    [first, *_] = bond_of()["schedule"]
    for given in (first, [first, "2024-07-15"]):
        with pytest.raises(TypeError, match="^schedule must be a sequence of Period"):
            compute(REGULAR_PERIODS, D1, D2, schedule=given, frequency=2)


def test_a_list_of_periods_is_a_schedule() -> None:
    terms = bond_of()
    listed = {**terms, "schedule": list(terms["schedule"])}
    assert compute(REGULAR_PERIODS, D1, D2, **listed) == compute(REGULAR_PERIODS, D1, D2, **terms)


@pytest.mark.parametrize("wrong", [True, 2.0, "2", Fraction(2)])
def test_frequency_of_the_wrong_type(wrong: Any) -> None:
    given = {**bond_of(), "frequency": wrong}
    with pytest.raises(
        TypeError, match=f"^frequency must be an integer, not {type(wrong).__name__}"
    ):
        compute(REGULAR_PERIODS, D1, D2, **given)


def test_schedule_that_is_empty_or_has_a_gap_or_is_not_in_order() -> None:
    first, second, third = bond_of(4)["schedule"]
    with pytest.raises(ValueError, match="^schedule is empty$"):
        compute(REGULAR_PERIODS, D1, D2, schedule=(), frequency=3)
    message = "^schedule has a gap or is not in order: a period ends on "
    for given in ((first, third), (second, first), (third, second, first), (first, first)):
        with pytest.raises(ValueError, match=message):
            compute(REGULAR_PERIODS, D1, "2024-02-02", schedule=given, frequency=3)


def test_dates_outside_the_schedule() -> None:
    terms = bond_of()
    with pytest.raises(ValueError, match=r"^d1 \(2024-01-14\) is outside the schedule, 2024-01-15"):
        compute(REGULAR_PERIODS, "2024-01-14", D2, **terms)
    with pytest.raises(ValueError, match=r"^d2 \(2025-01-16\) is outside .* to 2025-01-15$"):
        compute(REGULAR_PERIODS, D1, "2025-01-16", **terms)
    with pytest.raises(ValueError, match="^d1 .* is outside the schedule"):
        compute(REGULAR_PERIODS, "2030-01-01", "2030-01-01", **terms)
    assert compute(REGULAR_PERIODS, "2024-01-15", "2025-01-15", **terms) == (1, 1)


@pytest.mark.parametrize("frequency", [*range(-2, 14), 24, 365])
def test_frequency_that_is_no_number_of_periods_in_a_year(frequency: int) -> None:
    if frequency in (1, 2, 3, 4, 6, 12):
        terms = bond_of(12 // frequency)
        assert compute(REGULAR_PERIODS, "2024-01-15", "2025-01-15", **terms) == (1, 1)
        return
    with pytest.raises(ValueError, match=f"^frequency is {frequency}, and must be 1, 2, 3, 4, 6"):
        compute(REGULAR_PERIODS, D1, D2, **{**bond_of(), "frequency": frequency})


def test_a_quarterly_schedule_with_a_frequency_of_two() -> None:
    given = {**bond_of(3), "frequency": 2}
    with pytest.raises(ValueError, match="spans 3 months, and a frequency of 2 needs 6$"):
        compute(REGULAR_PERIODS, D1, D2, **given)
    # Also when the dates touch no period, or only a stub.
    with pytest.raises(ValueError, match="spans 3 months, and a frequency of 2 needs 6$"):
        compute(REGULAR_PERIODS, D1, D1, **given)
    given = {**bond_of(3, "2024-02-15", "ShortFinal"), "frequency": 12}
    with pytest.raises(ValueError, match="spans 3 months, and a frequency of 12 needs 1$"):
        compute(REGULAR_PERIODS, D1, "2024-02-10", **given)


def test_a_period_without_a_regular_one() -> None:
    first, *others = bond_of()["schedule"]
    given = {"schedule": (replace(first, notional=()), *others), "frequency": 2}
    with pytest.raises(
        ValueError, match="^the period from 2024-01-15 to 2024-07-15 has no regular"
    ):
        compute(REGULAR_PERIODS, D1, D2, **given)
    with pytest.raises(ValueError, match="has no regular"):
        compute(REGULAR_PERIODS, "2024-07-14", D2, **given)
    # The dates only touch the others.
    assert compute(REGULAR_PERIODS, "2024-07-15", "2025-01-15", **given) == (1, 2)


def test_schedule_and_frequency_are_ignored_when_not_needed() -> None:
    without = compute(ACTUAL, D1, D2)
    assert compute(ACTUAL, D1, D2, **bond_of()) == without
    assert compute(ACTUAL, D1, D2, schedule="nothing", frequency=True) == without


def test_a_period_built_by_hand_is_enough() -> None:
    start, end = date(2024, 1, 15), date(2024, 7, 15)
    period = Period(start, end, "regular", ((start, end),))
    assert compute(REGULAR_PERIODS, D1, "2024-07-15", schedule=[period], frequency=2) == (165, 364)


def test_the_record_and_the_page_say_that_the_anchor_is_an_inference() -> None:
    text = (ROOT / "docs/source-notes.md").read_text(encoding="utf-8")
    section = text.partition("\n### Which anchor\n")[2].partition("\n### ")[0]
    for said in (REGULAR_PERIODS["note"], section):
        assert "inference" in said
        assert "7/45" in said and "56/369" in said
        assert "SIX" in said and "ISDA memo" in said


README_EXAMPLES = re.findall(
    r"^```python\n(.*?)^```$",
    (ROOT / "README.md").read_text(encoding="utf-8"),
    flags=re.MULTILINE | re.DOTALL,
)


@pytest.mark.parametrize("example", README_EXAMPLES, ids=["schedule", "business day", "adjusted schedule"])
def test_the_examples_in_the_readme(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], example: str
) -> None:
    """They run from the root of the repository and print what their comments say."""
    promised = example.rstrip().rpartition("  # ")[2]
    monkeypatch.chdir(ROOT)
    exec(compile(example, "README.md", "exec"), {})
    assert capsys.readouterr().out == f"{promised}\n"


def names_in(source: str, names: set[str]) -> set[str]:
    """The names that are a string constant of a Python source text."""
    constants = [
        node.value for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Constant)
    ]
    return {value for value in constants if isinstance(value, str)} & names


def test_the_engine_names_no_convention() -> None:
    names = {ICMA["convention"], *(row["convention"] for row in REFERENCE)}
    conventions = read(CONVENTIONS)["records"]
    for concept in ("frequency", "stub", "business_day", "roll"):
        assert conventions[concept]
    for record in (record for records in conventions.values() for record in records):
        names |= {record["id"], *(name for group in record["aliases"].values() for name in group)}
    calendars = read(ROOT / "tools/settlement_calendar_snapshot.json")["calendars"]
    names |= {entry["calendar_id"] for entry in calendars}
    assert names_in('if record["id"] == "ACT/360": pass', names) == {"ACT/360"}
    assert names_in('calendars.joint("EUTA")', names) == {"EUTA"}
    modules = "adjusted", "business_day", "calendars", "day_count", "roll", "schedule"
    assert {path.stem for path in SOURCES} >= {*modules}
    for path in SOURCES:
        assert names_in(path.read_text(encoding="utf-8"), names) == set(), path.name


def test_one_place_creates_a_float() -> None:
    nodes = [node for path in SOURCES for node in ast.walk(ast.parse(path.read_text("utf-8")))]
    assert sum(isinstance(node, ast.Div) for node in nodes) == 1
    assert not [n for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, float)]
    calls = [n.func.id for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "float" not in calls


def test_the_engine_uses_the_standard_library_only() -> None:
    for path in SOURCES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            modules = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            modules += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for module in modules:
                assert module.split(".")[0] in {*sys.stdlib_module_names, "fin_conventions"}
