"""fin_conventions, the reference engine, against reference values computed without it."""

from __future__ import annotations

import ast
import sys
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from common import load_json
from repo_tree import read, write

from fin_conventions import (
    MissingInput,
    UnsupportedConvention,
    YearFraction,
    load_day_counts,
    year_fraction,
)
from fin_conventions.day_count import _D1_RULES, _D2_RULES, DENOMINATORS, NUMERATORS

ROOT = Path(__file__).resolve().parent.parent
CONVENTIONS = ROOT / "conventions.json"
REFERENCE = load_json(ROOT, "tests/fixtures/engine/day_count.json")
PUBLISHED = load_json(ROOT, "tests/fixtures/engine/published.json")
DEFINITIONS = load_json(ROOT, "schema.json")["definitions"]
SOURCES = sorted((ROOT / "fin_conventions").rglob("*.py"))

# What no version of the engine computes yet. A kind leaves this list when it is implemented.
NOT_IMPLEMENTED = {
    "numerator": ["business_days"],
    "denominator": ["leap_day_dependent", "period_length_times_frequency"],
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


DAY_COUNTS = load_day_counts(CONVENTIONS)
ACTUAL = formula("actual_days", "fixed", 360)
NO_LEAP = formula("actual_days_excluding_feb_29", "fixed", 365)
PERIOD_END = formula("actual_days", "leap_year_of_period_end", None, "period_end")
UNIT = formula("unit", "unit")

# Formulas with reference values and no record yet, with the reason in docs/source-notes.md.
WITHOUT_RECORD = {
    "NL/365": NO_LEAP,
    "30/360": thirty(["d1_31_to_30"], ["d2_31_to_30_if_d1_30_or_31"]),
    "30/360.US.EOM": thirty(
        ["d1_eom_feb_to_30", "d1_31_to_30"],
        ["d2_eom_feb_to_30_if_d1_eom_feb", "d2_31_to_30_if_d1_30_or_31"],
    ),
    "30E/360": thirty(["d1_31_to_30"], ["d2_31_to_30"]),
    "30E/360.ISDA": thirty(
        ["d1_31_to_30", "d1_eom_feb_to_30"],
        ["d2_31_to_30", "d2_eom_feb_to_30_unless_termination"],
        "termination_date",
    ),
    "30E+/360": thirty(["d1_31_to_30"], ["d2_31_to_next_month_1"]),
    "ACT/ACT.ISDA": formula("actual_days", "split_by_calendar_year"),
    "ACT/ACT.AFB": formula("actual_days", "whole_years_then_remainder"),
}
RECORDS = DAY_COUNTS | WITHOUT_RECORD
TERMINATION = RECORDS["30E/360.ISDA"]


def day(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)


def compute(
    record: Any,
    d1: str,
    d2: str,
    period_end: str | None = None,
    termination_date: str | None = None,
) -> tuple[int, int]:
    result = year_fraction(
        record,
        day(d1),
        day(d2),
        period_end=day(period_end),
        termination_date=day(termination_date),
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
    result = compute(RECORDS[row["convention"]], row["d1"], row["d2"])
    assert result == tuple(row["fraction"])
    cents = round(Fraction(*result) * PUBLISHED["notional"] * PUBLISHED["rate_percent"])
    assert f"{cents // 100:,}.{cents % 100:02}" == row["amount"]


def test_every_record_has_a_reference_value() -> None:
    assert DAY_COUNTS
    assert not DAY_COUNTS.keys() & WITHOUT_RECORD.keys()
    names = {row["convention"] for row in REFERENCE}
    assert names == DAY_COUNTS.keys() | WITHOUT_RECORD.keys()


def test_every_record_is_computed_or_waits_for_a_listed_kind() -> None:
    waiting = [
        name
        for name, record in DAY_COUNTS.items()
        if any(record[part]["kind"] in kinds for part, kinds in NOT_IMPLEMENTED.items())
    ]
    assert waiting == []
    d1, d2 = date(2024, 1, 15), date(2024, 7, 15)
    for name in DAY_COUNTS.keys() - waiting:
        result = year_fraction(DAY_COUNTS[name], d1, d2, period_end=d2, termination_date=d2)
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
    for name, record in RECORDS.items():
        expected = (1, 1) if record is RECORDS["1/1"] else (0, 1)
        assert compute(record, same, same, same, same) == expected, name
        assert compute(record, same, same, "2030-01-01", "2030-01-01") == expected, name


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


@pytest.mark.parametrize("denominator", ["split_by_calendar_year", "whole_years_then_remainder"])
@pytest.mark.parametrize("numerator", ["actual_days_excluding_feb_29", "unit", "thirty_360"])
def test_calendar_years_divide_actual_days_only(numerator: str, denominator: str) -> None:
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
    for record in RECORDS.values():
        year_fraction(
            record, date.min, date(1, 12, 31), period_end=date.max, termination_date=date.max
        )
        year_fraction(
            record, date(9996, 2, 29), date.max, period_end=date.max, termination_date=date.max
        )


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


def names_in(source: str, names: set[str]) -> set[str]:
    """The names that are a string constant of a Python source text."""
    constants = [
        node.value for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Constant)
    ]
    return {value for value in constants if isinstance(value, str)} & names


def test_the_engine_names_no_convention() -> None:
    names = {row["convention"] for row in REFERENCE}
    for record in DAY_COUNTS.values():
        names |= {record["id"], *(name for group in record["aliases"].values() for name in group)}
    assert names_in('if record["id"] == "ACT/360": pass', names) == {"ACT/360"}
    assert SOURCES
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
