"""fin_conventions/adjusted.py, with the planner's reference values and invented calendars."""

from __future__ import annotations

from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from common import load_json
from invented_calendars import calendar, closed, write

from fin_conventions import (
    AdjustedPeriod,
    BusinessCalendar,
    MissingInput,
    OutOfRange,
    Period,
    ReachedDay,
    UnsupportedConvention,
    adjust,
    adjust_schedule,
    load_business_days,
    load_calendars,
    load_frequencies,
    load_rolls,
    load_stubs,
    schedule,
)

ROOT = Path(__file__).resolve().parent.parent
RECORDS = load_business_days(ROOT / "conventions.json")
FREQUENCIES = load_frequencies(ROOT / "conventions.json")
ROLLS = load_rolls(ROOT / "conventions.json")
STUBS = load_stubs(ROOT / "conventions.json")
CALENDARS = load_calendars(ROOT / "tools/settlement_calendar_snapshot.json")
REFERENCE = load_json(ROOT, "tests/fixtures/engine/adjusted_schedules.json")
CHAINED = {"adjustment": {"direction": "following", "stay_in_month": True, "chained": True}}


def on(text: str) -> date:
    return date.fromisoformat(text)


def daily(first: str, last: str, step: int) -> tuple[Period, ...]:
    """Periods of some days, the last one shorter when they do not fit."""
    return schedule(
        FREQUENCIES["D"],
        on(first),
        on(last),
        multiplier=step,
        end_of_month=False,
        stub=STUBS["ShortFinal"],
    )


def moved(
    periods: tuple[Period, ...], joint: BusinessCalendar | None, *names: str
) -> tuple[AdjustedPeriod, ...]:
    """names are the conventions of the first date, of those in between and of the last one."""
    first, between, last = (RECORDS[name] for name in names)
    return adjust_schedule(
        periods, joint, effective=first, convention=between, termination=last
    )


def reached(periods: tuple[AdjustedPeriod, ...]) -> list[tuple[str, str | None]]:
    dates = [periods[0].start, *(period.end for period in periods)]
    return [(str(there.date), there.evidence) for there in dates]


# --- the reference values


@pytest.mark.parametrize("row", REFERENCE, ids=lambda row: "+".join(row["calendars"]))
def test_reference_schedule(row: dict[str, Any]) -> None:
    lines = row["dates"]
    roll = {"roll": ROLLS[row["roll"]]} if "roll" in row else {"end_of_month": row["end_of_month"]}
    ends = on(lines[0]["unadjusted"]), on(lines[-1]["unadjusted"])
    periods = schedule(FREQUENCIES["M"], *ends, multiplier=row["months"], **roll)
    names = [line["convention"] for line in lines]
    assert len({*names[1:-1]}) == 1
    result = moved(periods, CALENDARS.joint(row["calendars"]), names[0], names[1], names[-1])
    unadjusted = [result[0].period.start, *(part.period.end for part in result)]
    assert [str(day) for day in unadjusted] == [line["unadjusted"] for line in lines]
    assert reached(result) == [(line["adjusted"], line["evidence"]) for line in lines]
    assert tuple(part.period for part in result) == periods
    assert all(a.end is b.start for a, b in pairwise(result))


def test_a_short_period_over_a_weekend() -> None:
    """Saturday 8 May 2027 to Sunday the 16th. Both ends move to the Monday after them."""
    euta = CALENDARS.joint("EUTA")
    [period] = moved(daily("2027-05-08", "2027-05-16", 30), euta, *["FOLLOWING"] * 3)
    assert (str(period.start.date), str(period.end.date)) == ("2027-05-10", "2027-05-17")
    assert (period.period.start, period.period.end) == (on("2027-05-08"), on("2027-05-16"))


def test_evidence_differs_from_date_to_date() -> None:
    """On the calendar GBLO, 2030 is predicted."""
    given = on("2028-11-15"), on("2030-05-15")
    periods = schedule(FREQUENCIES["M"], *given, multiplier=6, end_of_month=False)
    result = moved(periods, CALENDARS.joint("GBLO"), "NONE", "MODFOLLOWING", "MODFOLLOWING")
    assert [evidence for _, evidence in reached(result)] == [
        None,
        "published",
        "published",
        "predicted",
    ]
    assert [part.end.doubtful for part in result] == [False, False, True]


# --- arguments


def test_no_calendar_is_needed_when_nothing_moves() -> None:
    periods = daily("2027-05-01", "2027-05-09", 4)
    result = moved(periods, None, "NONE", "NONE", "NONE")
    assert [(p.start.date, p.end.date) for p in result] == [(p.start, p.end) for p in periods]
    assert {evidence for _, evidence in reached(result)} == {None}


@pytest.mark.parametrize("place", range(3))
@pytest.mark.parametrize("periods", [1, 2])
def test_each_convention_that_moves_needs_a_calendar(place: int, periods: int) -> None:
    """Also the one for the dates in between, in a schedule that has none."""
    names = ["NONE"] * 3
    names[place] = "FOLLOWING"
    given = daily("2027-05-03", "2027-05-11", 8 // periods)
    assert len(given) == periods
    with pytest.raises(MissingInput, match="^calendar$"):
        moved(given, None, *names)
    with pytest.raises(TypeError, match="^calendar must be a BusinessCalendar, not str$"):
        moved(given, "EUTA", *names)  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["convention", "effective", "termination"])
def test_the_three_conventions_are_required(name: str) -> None:
    three = dict.fromkeys(("convention", "effective", "termination"), RECORDS["NONE"])
    del three[name]
    with pytest.raises(TypeError, match=f"'{name}'"):
        adjust_schedule(daily("2027-05-03", "2027-05-11", 4), None, **three)


@pytest.mark.parametrize("name", ["convention", "effective", "termination"])
@pytest.mark.parametrize(
    ("record", "error", "message"),
    [
        (CHAINED, ValueError, "chained_dates"),
        ({"adjustment": {"direction": "sideways"}}, UnsupportedConvention, "^sideways$"),
    ],
)
def test_a_convention_that_cannot_be_used(
    name: str, record: Any, error: type[ValueError], message: str
) -> None:
    three = dict.fromkeys(("convention", "effective", "termination"), RECORDS["NONE"])
    with pytest.raises(error, match=message) as caught:
        adjust_schedule(daily("2027-05-03", "2027-05-11", 8), None, **{**three, name: record})
    assert type(caught.value) is error


PERIODS = daily("2027-05-03", "2027-05-11", 2)


@pytest.mark.parametrize(
    ("periods", "error", "message"),
    [
        (None, TypeError, "^periods must be a sequence of Period, as the function schedule"),
        ([(on("2027-05-03"), on("2027-05-04"))], TypeError, "^periods must be a sequence of"),
        (iter(PERIODS), TypeError, "^periods must be a sequence of Period"),
        ((), ValueError, "^periods is empty$"),
        ((PERIODS[0], PERIODS[2]), ValueError, "^periods has a gap or is not in order: a period"),
        (PERIODS[::-1], ValueError, "^periods has a gap or is not in order"),
    ],
)
def test_what_schedule_does_not_return(periods: Any, error: type[Exception], message: str) -> None:
    with pytest.raises(error, match=message):
        moved(periods, CALENDARS.joint("EUTA"), *["FOLLOWING"] * 3)


# --- dates that leave no period


@pytest.mark.parametrize(
    ("first", "last", "names", "message"),
    [
        (
            # Saturday and Sunday both move to Monday.
            "2027-05-08",
            "2027-05-09",
            ("FOLLOWING", "FOLLOWING", "FOLLOWING"),
            "2027-05-08 and 2027-05-09: they move to 2027-05-10 and 2027-05-10",
        ),
        (
            # Sunday moves forward and Monday, a holiday in the file below, back past it.
            "2050-05-08",
            "2050-05-09",
            ("FOLLOWING", "FOLLOWING", "PRECEDING"),
            "2050-05-08 and 2050-05-09: they move to 2050-05-10 and 2050-05-06",
        ),
    ],
)
def test_a_period_without_days_is_refused(
    tmp_path: Path, first: str, last: str, names: tuple[str, ...], message: str
) -> None:
    invented = load_calendars(
        write(tmp_path / "file.json", calendar(closures=closed("2050-05-09")))
    )
    joint = CALENDARS.joint("EUTA") if first < "2050" else invented.joint("ZZ-TEST")
    with pytest.raises(ValueError, match=f"^no day is left between {message}$") as caught:
        moved(daily(first, last, 1), joint, *names)
    assert type(caught.value) is ValueError


def test_a_period_in_the_middle_is_not_dropped() -> None:
    """Friday to Tuesday, a day at a time: Saturday, Sunday and Monday are one day."""
    with pytest.raises(ValueError, match="between 2027-05-08 and 2027-05-09"):
        moved(daily("2027-05-07", "2027-05-11", 1), CALENDARS.joint("EUTA"), *["FOLLOWING"] * 3)


def test_a_date_outside_the_calendar() -> None:
    file = load_json(ROOT, "tools/settlement_calendar_snapshot.json")
    name, (_, last) = file["calendars"][0]["calendar_id"], file["calendars"][0]["generation_range"]
    periods = schedule(
        FREQUENCIES["Y"], on(last), on("2200-12-31"), multiplier=1, end_of_month=True
    )
    with pytest.raises(OutOfRange, match=f"is outside the range of {name}"):
        moved(periods, CALENDARS.joint(name), "NONE", "PRECEDING", "NONE")


def test_an_adjusted_period_makes_sense() -> None:
    period = Period(on("2027-05-08"), on("2027-05-09"), "regular", ())
    monday = ReachedDay(on("2027-05-10"), "published")
    with pytest.raises(ValueError, match="^no day is left between 2027-05-08 and 2027-05-09"):
        AdjustedPeriod(monday, monday, period)


def test_each_date_moves_as_it_does_alone() -> None:
    euta = CALENDARS.joint("EUTA")
    periods = daily("2027-03-20", "2027-06-20", 9)
    result = moved(periods, euta, "PRECEDING", "MODFOLLOWING", "FOLLOWING")
    alone = [adjust(RECORDS["MODFOLLOWING"], period.end, euta) for period in periods[:-1]]
    assert [part.end for part in result[:-1]] == alone
    assert result[0].start == adjust(RECORDS["PRECEDING"], periods[0].start, euta)
    assert result[-1].end == adjust(RECORDS["FOLLOWING"], periods[-1].end, euta)
