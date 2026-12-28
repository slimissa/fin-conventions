"""fin_conventions/business_day.py, with the planner's reference values and invented calendars."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from invented_calendars import calendar, closed, day, write

from fin_conventions import (
    BusinessCalendar,
    MissingInput,
    OutOfRange,
    ReachedDay,
    UnsupportedConvention,
    adjust,
    load_business_days,
    load_calendars,
)

ROOT = Path(__file__).resolve().parent.parent
RECORDS = load_business_days(ROOT / "conventions.json")
CALENDARS = load_calendars(ROOT / "tools/settlement_calendar_snapshot.json")
REFERENCE: list[dict[str, Any]] = json.loads(
    (ROOT / "tests/fixtures/engine/business_days.json").read_text(encoding="utf-8")
)
UNADJUSTED = "NONE"
MOVING = sorted(RECORDS.keys() - {UNADJUSTED})


def on(text: str) -> date:
    return date.fromisoformat(text)


def moved(name: str, text: str, joint: BusinessCalendar) -> tuple[str, str | None]:
    result = adjust(RECORDS[name], on(text), joint)
    return str(result.date), result.evidence


# --- the reference values


@pytest.mark.parametrize(
    "row",
    REFERENCE,
    ids=lambda row: f"{'+'.join(row['calendars'])} {row['date']} {row['convention']}",
)
def test_reference_value(row: dict[str, Any]) -> None:
    joint = CALENDARS.joint(row["calendars"])
    if row.get("error") == "out_of_range":
        with pytest.raises(OutOfRange):
            moved(row["convention"], row["date"], joint)
        return
    assert moved(row["convention"], row["date"], joint) == (row["result"], row["evidence"])


def test_every_convention_has_reference_values() -> None:
    assert {row["convention"] for row in REFERENCE} == {*MOVING}
    questions = {(*row["calendars"], row["date"]) for row in REFERENCE}
    assert len(REFERENCE) == len(questions) * len(MOVING)


@pytest.mark.parametrize("text", sorted({row["date"] for row in REFERENCE}))
def test_no_adjustment_needs_no_calendar(text: str) -> None:
    here = ReachedDay(on(text), None)
    assert adjust(RECORDS[UNADJUSTED], on(text)) == here
    assert not here.doubtful
    # Even a calendar that does not cover the date is not looked at.
    assert adjust(RECORDS[UNADJUSTED], date.max, CALENDARS.joint(CALENDARS.ids)).date == date.max


# --- arguments


@pytest.mark.parametrize("name", MOVING)
def test_missing_calendar(name: str) -> None:
    with pytest.raises(MissingInput, match="^calendar$"):
        adjust(RECORDS[name], on("2026-04-03"))
    with pytest.raises(TypeError, match="^calendar must be a BusinessCalendar, not str$"):
        adjust(RECORDS[name], on("2026-04-03"), "EUTA")  # type: ignore[arg-type]


@pytest.mark.parametrize("name", sorted(RECORDS))
@pytest.mark.parametrize("wrong", [datetime(2026, 4, 3), "2026-04-03", None])
def test_day_that_is_not_a_date(name: str, wrong: Any) -> None:
    with pytest.raises(TypeError, match="^day must be a datetime.date, not "):
        adjust(RECORDS[name], wrong, CALENDARS.joint(CALENDARS.ids[0]))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"direction": "sideways"}, "^sideways$"),
        ({"direction": "nearest", "following_weekdays": ["holiday"]}, "^holiday$"),
    ],
)
def test_unknown_values_are_named(change: dict[str, Any], message: str) -> None:
    record = {"adjustment": {"stay_in_month": False, **change}}
    # Before a missing calendar is: with one, the engine still could not go on.
    with pytest.raises(UnsupportedConvention, match=message):
        adjust(record, on("2026-04-03"))


def test_a_chained_convention_is_not_for_one_date() -> None:
    record = {"adjustment": {"direction": "following", "stay_in_month": True, "chained": True}}
    for joint in (None, CALENDARS.joint("EUTA")):
        with pytest.raises(ValueError, match="chained_dates") as caught:
            adjust(record, on("2026-04-03"), joint)
        assert type(caught.value) is ValueError


def test_date_outside_the_calendar(tmp_path: Path) -> None:
    for name in MOVING:
        with pytest.raises(OutOfRange, match="^2051-01-01 is outside the range of ZZ-TEST"):
            moved(name, "2051-01-01", one(tmp_path))


# --- invented calendars


def one(tmp_path: Path, **changes: Any) -> BusinessCalendar:
    return load_calendars(write(tmp_path / "one.json", calendar(**changes))).joint("ZZ-TEST")


def every_day(month: int) -> list[str]:
    first = date(2050, month, 1)
    days = (first + timedelta(days=count) for count in range(31))
    return [str(found) for found in days if found.month == month]


def test_a_month_without_an_open_day(tmp_path: Path) -> None:
    joint = one(tmp_path, closures=closed(*every_day(2)))
    # 31 January 2050 is a Monday, and 1 March a Tuesday.
    for name, expected in {
        "FOLLOWING": "2050-03-01",
        "MODFOLLOWING": "2050-01-31",
        "PRECEDING": "2050-01-31",
        "MODPRECEDING": "2050-03-01",
    }.items():
        for text in ("2050-02-01", "2050-02-15", "2050-02-28"):
            assert moved(name, text, joint) == (expected, "published"), name
    # Nearest goes by the weekday: 14 February is a Monday, 15 February a Tuesday.
    assert moved("NEAREST", "2050-02-14", joint) == ("2050-03-01", "published")
    assert moved("NEAREST", "2050-02-15", joint) == ("2050-01-31", "published")


def test_a_special_opening(tmp_path: Path) -> None:
    opening = [day("2050-01-08", "open")]
    joint = one(tmp_path, special_openings=opening, closures=closed("2050-01-07"))
    # Friday 7 January is closed, and Saturday the 8th is open by exception.
    assert moved("FOLLOWING", "2050-01-07", joint) == ("2050-01-08", "published")
    assert moved("PRECEDING", "2050-01-09", joint) == ("2050-01-08", "published")
    assert moved("NEAREST", "2050-01-08", joint) == ("2050-01-08", "published")


def test_a_weekend_that_changes(tmp_path: Path) -> None:
    weekend = [
        {"effective_from": "2050-01-01", "weekend_days": [5, 6]},
        {"effective_from": "2050-02-04", "weekend_days": [3, 4]},
    ]
    joint = one(tmp_path, weekend=weekend)
    # Friday 4 February is the first day of the new weekend, on Thursday and Friday.
    assert moved("FOLLOWING", "2050-02-04", joint) == ("2050-02-05", "published")
    assert moved("PRECEDING", "2050-02-04", joint) == ("2050-02-03", "published")
    assert moved("PRECEDING", "2050-02-11", joint) == ("2050-02-09", "published")
    # Sunday counts as Sunday, although it is an open day by then.
    assert moved("NEAREST", "2050-02-06", joint) == ("2050-02-06", "published")
    assert moved("NEAREST", "2050-01-30", joint) == ("2050-01-31", "published")


@pytest.mark.parametrize("mode", ["all", "any"])
def test_a_doubtful_day_on_the_way(tmp_path: Path, mode: str) -> None:
    doubt = calendar("ZZ-DOUBT", closures=closed("2050-01-04", evidence="tentative"))
    sure = calendar("ZZ-SURE", closures=closed("2050-01-03", "2050-01-04"))
    both = load_calendars(write(tmp_path / "two.json", doubt, sure))
    joint = both.joint(["ZZ-DOUBT", "ZZ-SURE"], mode=mode)
    if mode == "all":
        # The 4th is surely closed by one of the two, and that settles it.
        assert moved("FOLLOWING", "2050-01-03", joint) == ("2050-01-05", "published")
    else:
        # The 3rd is open in one of the two. The 4th is closed only if both are right.
        assert moved("FOLLOWING", "2050-01-03", joint) == ("2050-01-03", "published")
        assert moved("FOLLOWING", "2050-01-04", joint) == ("2050-01-05", "tentative")
    alone = both.joint("ZZ-DOUBT", mode=mode)
    assert moved("FOLLOWING", "2050-01-04", alone) == ("2050-01-05", "tentative")
    assert moved("FOLLOWING", "2050-01-03", alone) == ("2050-01-03", "published")


# --- one test per rule of evidence


def spans(*parts: tuple[str, str, str]) -> dict[str, Any]:
    sources = [{"from": start, "to": end, "evidence": known} for start, end, known in parts]
    return {"coverage": {"sources": sources}}


def test_evidence_of_the_date_itself(tmp_path: Path) -> None:
    joint = one(tmp_path, closures=closed("2050-01-04", evidence="predicted"))
    assert moved("FOLLOWING", "2050-01-04", joint) == ("2050-01-05", "predicted")


def test_evidence_of_a_day_between(tmp_path: Path) -> None:
    doubt = closed("2050-01-05", evidence="predicted")
    joint = one(tmp_path, closures=[*closed("2050-01-04"), *doubt])
    assert moved("FOLLOWING", "2050-01-04", joint) == ("2050-01-06", "predicted")
    # The other way, the doubtful day is not looked at.
    assert moved("PRECEDING", "2050-01-04", joint) == ("2050-01-03", "published")


def test_evidence_of_the_result(tmp_path: Path) -> None:
    known = spans(
        ("2050-01-01", "2050-06-30", "published"), ("2050-07-01", "2050-12-31", "predicted")
    )
    joint = one(tmp_path, verification=known, closures=closed("2050-06-30"))
    # An open day in a predicted stretch is doubtful too.
    assert moved("FOLLOWING", "2050-06-30", joint) == ("2050-07-01", "predicted")
    assert moved("PRECEDING", "2050-06-30", joint) == ("2050-06-29", "published")


def test_evidence_of_the_days_tried_before_turning_back(tmp_path: Path) -> None:
    doubt = closed("2050-01-31", evidence="tentative")
    joint = one(tmp_path, closures=[*closed("2050-01-28"), *doubt])
    # Friday the 28th is closed, then comes a weekend, and the 31st may be closed or not.
    assert moved("MODFOLLOWING", "2050-01-28", joint) == ("2050-01-27", "tentative")
    assert moved("PRECEDING", "2050-01-28", joint) == ("2050-01-27", "published")
    doubt = closed("2050-02-01", evidence="tentative")
    joint = one(tmp_path, closures=[*closed("2050-02-02"), *doubt])
    assert moved("MODPRECEDING", "2050-02-02", joint) == ("2050-02-03", "tentative")


def test_no_evidence_from_the_next_month(tmp_path: Path) -> None:
    known = spans(
        ("2050-01-01", "2050-07-31", "published"), ("2050-08-01", "2050-12-31", "predicted")
    )
    joint = one(tmp_path, verification=known)
    # 31 July 2050 is a Sunday.
    assert moved("FOLLOWING", "2050-07-31", joint) == ("2050-08-01", "predicted")
    assert moved("MODFOLLOWING", "2050-07-31", joint) == ("2050-07-29", "published")


def test_no_evidence_from_the_month_before(tmp_path: Path) -> None:
    known = spans(
        ("2050-01-01", "2050-04-30", "predicted"), ("2050-05-01", "2050-12-31", "published")
    )
    joint = one(tmp_path, verification=known)
    # 1 May 2050 is a Sunday.
    assert moved("PRECEDING", "2050-05-01", joint) == ("2050-04-29", "predicted")
    assert moved("MODPRECEDING", "2050-05-01", joint) == ("2050-05-02", "published")


def test_the_calendar_may_end_with_the_month(tmp_path: Path) -> None:
    joint = one(tmp_path, generation_range=["2050-05-01", "2050-07-31"])
    assert moved("MODFOLLOWING", "2050-07-31", joint) == ("2050-07-29", "published")
    assert moved("MODPRECEDING", "2050-05-01", joint) == ("2050-05-02", "published")
    for name, text in (("FOLLOWING", "2050-07-31"), ("PRECEDING", "2050-05-01")):
        with pytest.raises(OutOfRange):
            moved(name, text, joint)


# --- nearest


def test_nearest_goes_by_the_weekday_and_not_by_the_distance() -> None:
    """The 25th and 26th are closed too: the 24th is three days away, and the 29th two."""
    joint = CALENDARS.joint("EUTA")
    assert moved("NEAREST", "2025-12-27", joint)[0] == "2025-12-24"
    assert moved("FOLLOWING", "2025-12-27", joint)[0] == "2025-12-29"


def test_nearest_moves_forward_from_the_listed_weekdays_only(tmp_path: Path) -> None:
    week = [f"2050-01-{number:02}" for number in range(10, 17)]
    joint = one(tmp_path, closures=closed(*week))
    forward = [text for text in week if moved("NEAREST", text, joint)[0] == "2050-01-17"]
    # 10 January 2050 is a Monday, and the 16th a Sunday.
    assert forward == ["2050-01-10", "2050-01-16"]
    assert {moved("NEAREST", text, joint)[0] for text in week[1:-1]} == {"2050-01-07"}


def test_nearest_can_stay_in_its_month(tmp_path: Path) -> None:
    adjustment = {**RECORDS["NEAREST"]["adjustment"], "stay_in_month": True}
    joint = one(tmp_path)
    # Sunday 31 July 2050 and Saturday 1 October 2050.
    assert str(adjust({"adjustment": adjustment}, on("2050-07-31"), joint).date) == "2050-07-29"
    assert str(adjust({"adjustment": adjustment}, on("2050-10-01"), joint).date) == "2050-10-03"
