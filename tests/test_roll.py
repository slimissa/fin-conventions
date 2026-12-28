"""fin_conventions/roll.py, with the planner's reference values."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from common import load_json

from fin_conventions import UnsupportedConvention, load_rolls, roll_date

ROOT = Path(__file__).resolve().parent.parent
RECORDS = load_rolls(ROOT / "conventions.json")
REFERENCE = load_json(ROOT, "tests/fixtures/engine/rolls.json")
SCHEMA = load_json(ROOT, "schema.json")["definitions"]["roll_rule"]["properties"]
DAYS = [str(number) for number in range(1, 31)]
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
SCHEMA_WEEKDAYS = load_json(ROOT, "schema.json")["definitions"]["weekday"]["enum"]


def rolled(rule: dict[str, Any], month: str) -> str:
    return str(roll_date({"rule": rule}, *map(int, month.split("-"))))


def nth(number: int, weekday: str, **more: Any) -> dict[str, Any]:
    return {"kind": "nth_weekday_of_month", "weekday": weekday, "nth": number, **more}


@pytest.mark.parametrize("row", REFERENCE, ids=lambda row: f"{row['roll']} {row['month']}")
def test_reference_value(row: dict[str, Any]) -> None:
    assert rolled(RECORDS[row["roll"]]["rule"], row["month"]) == row["date"]


def test_every_rule_by_month_has_reference_values() -> None:
    assert {row["roll"] for row in REFERENCE} == {"29", "30", "EOM", "IMM", "SFE", "IMMNZD"}
    assert len(REFERENCE) == 6 * 7


def test_the_rules_of_the_records() -> None:
    """The whole table, typed again: a wrong digit in one of the 30 days would not show."""
    expected: dict[str, dict[str, Any]] = {
        **{name: {"kind": "day_of_month", "day": int(name)} for name in DAYS},
        "EOM": {"kind": "end_of_month"},
        "IMM": nth(3, "wednesday"),
        "SFE": nth(2, "friday"),
        "IMMNZD": nth(1, "wednesday", after_day=9),
        **{
            name: {"kind": "weekday", "weekday": weekday}
            for name, weekday in zip(WEEKDAYS, SCHEMA_WEEKDAYS, strict=True)
        },
        "NONE": {"kind": "none"},
    }
    found = {name: record["rule"] for name, record in RECORDS.items()}
    assert {name: found[name] for name in expected} == expected
    # What is left counts each date from the one before, and has no day of its own.
    assert all(found[name] == {"kind": "chained"} for name in found.keys() - expected.keys())
    assert all(record["aliases"]["fpml"] == [name] for name, record in RECORDS.items())


def test_the_notes_say_what_fpml_does_not() -> None:
    short = [name for name in DAYS if "FpML does not state this" in RECORDS[name]["note"]]
    assert short == ["29", "30"]
    assert "misprint" in RECORDS["5"]["note"]


@pytest.mark.parametrize(
    ("rule", "month", "expected"),
    [
        ({"kind": "day_of_month", "day": 31}, "2027-04", "2027-04-30"),
        ({"kind": "day_of_month", "day": 1}, "2027-04", "2027-04-01"),
        # The ninth is a Wednesday, and the first Wednesday after it is the 16th.
        (nth(1, "wednesday", after_day=9), "2027-06", "2027-06-16"),
        (nth(2, "wednesday", after_day=9), "2027-06", "2027-06-23"),
        # The tenth is a Wednesday, the day on which the count starts.
        (nth(1, "wednesday", after_day=9), "2027-03", "2027-03-10"),
        # 1 February 2027 is a Monday: the first of the month counts.
        (nth(1, "monday"), "2027-02", "2027-02-01"),
        (nth(4, "sunday"), "2027-02", "2027-02-28"),
        (nth(5, "friday"), "2027-04", "2027-04-30"),
        ({"kind": "end_of_month"}, "1900-02", "1900-02-28"),
        ({"kind": "end_of_month"}, "9999-12", "9999-12-31"),
    ],
)
def test_rule(rule: dict[str, Any], month: str, expected: str) -> None:
    assert rolled(rule, month) == expected


@pytest.mark.parametrize(
    ("rule", "month"),
    [(nth(5, "monday"), "2027-04"), (nth(2, "tuesday", after_day=24), "2027-04")],
)
def test_a_weekday_that_the_month_does_not_have(rule: dict[str, Any], month: str) -> None:
    with pytest.raises(ValueError, match=f"^{month} is too short for the roll: "):
        rolled(rule, month)


@pytest.mark.parametrize("name", [*WEEKDAYS, "NONE"])
def test_no_day_for_a_month(name: str) -> None:
    kind = RECORDS[name]["rule"]["kind"]
    with pytest.raises(ValueError, match=f"^a roll of the kind {kind} gives no day for a month$"):
        roll_date(RECORDS[name], 2027, 3)
    with pytest.raises(ValueError, match="^a roll of the kind chained gives no day for a month$"):
        rolled({"kind": "chained"}, "2027-03")


@pytest.mark.parametrize(
    ("rule", "named"),
    [
        ({"kind": "lunar"}, "lunar"),
        (nth(1, "holiday"), "holiday"),
        ({"kind": "end_of_month", "months": [3, 6]}, "months"),
        (nth(2, "friday", business_day_offset=-1), "business_day_offset"),
    ],
)
def test_what_is_not_implemented_is_named(rule: dict[str, Any], named: str) -> None:
    with pytest.raises(UnsupportedConvention, match=f"^{named}$"):
        rolled(rule, "2027-03")


def test_every_kind_of_the_schema_is_known() -> None:
    fields = {"day": 7, "weekday": "friday", "nth": 1}
    for kind in SCHEMA["kind"]["enum"]:
        try:
            rolled({"kind": kind, **fields}, "2027-03")
        except ValueError as error:
            assert not isinstance(error, UnsupportedConvention), kind


@pytest.mark.parametrize(("year", "month"), [("2027", 3), (2027, 3.0), (True, 3), (2027, None)])
def test_wrong_type(year: Any, month: Any) -> None:
    with pytest.raises(TypeError, match="^(year|month) must be an integer, not "):
        roll_date(RECORDS["30"], year, month)


@pytest.mark.parametrize(("year", "month"), [(2027, 0), (2027, 13), (0, 1), (10_000, 1)])
def test_no_such_month(year: int, month: int) -> None:
    with pytest.raises(ValueError):
        roll_date(RECORDS["30"], year, month)


def test_ranges_of_the_weekday_rules() -> None:
    ranges = {"IMM": (15, 21), "SFE": (8, 14), "IMMNZD": (10, 16)}
    seen: dict[str, set[int]] = {name: set() for name in ranges}
    for year in range(2000, 2028):
        for month in range(1, 13):
            for name in ranges:
                seen[name].add(roll_date(RECORDS[name], year, month).day)
            last = monthrange(year, month)[1]
            assert roll_date(RECORDS["EOM"], year, month) == date(year, month, last)
    assert seen == {name: {*range(low, high + 1)} for name, (low, high) in ranges.items()}
