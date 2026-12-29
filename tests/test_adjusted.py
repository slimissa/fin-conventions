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
    chained_dates,
    load_business_days,
    load_calendars,
    load_frequencies,
    load_rolls,
    load_stubs,
    schedule,
    shift,
)

ROOT = Path(__file__).resolve().parent.parent
RECORDS = load_business_days(ROOT / "conventions.json")
FREQUENCIES = load_frequencies(ROOT / "conventions.json")
ROLLS = load_rolls(ROOT / "conventions.json")
STUBS = load_stubs(ROOT / "conventions.json")
CALENDARS = load_calendars(ROOT / "tools/settlement_calendar_snapshot.json")
REFERENCE = load_json(ROOT, "tests/fixtures/engine/adjusted_schedules.json")
CHAINED = RECORDS["FRN"]
ONE_BY_ONE = load_json(ROOT, "tests/fixtures/engine/chained_dates.json")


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


# --- dates that are counted from each other


def chain(
    joint: BusinessCalendar, start: str, count: int, months: int = 1, unit: str = "M"
) -> list[tuple[str, str | None]]:
    dates = chained_dates(
        CHAINED, FREQUENCIES[unit], on(start), count, multiplier=months, calendar=joint
    )
    return [(str(there.date), there.evidence) for there in dates]


def invented(tmp_path: Path, *closures: str, **changes: Any) -> BusinessCalendar:
    made = calendar(closures=closed(*closures), **changes)
    return load_calendars(write(tmp_path / "file.json", made)).joint("ZZ-TEST")


CHAINS = pytest.mark.parametrize(
    "row", ONE_BY_ONE, ids=lambda row: f"{'+'.join(row['calendars'])} {row['start']}"
)


@CHAINS
def test_reference_dates_that_are_chained(row: dict[str, Any]) -> None:
    joint = CALENDARS.joint(row["calendars"])
    found = chain(joint, row["start"], len(row["dates"]), row["months"])
    assert found == list(zip(row["dates"], row["evidence"], strict=True))


@CHAINS
def test_the_same_dates_counted_from_the_start(row: dict[str, Any]) -> None:
    """The other column of the reference: what a convention gives that is not chained."""
    joint, start = CALENDARS.joint(row["calendars"]), on(row["start"])
    options = {"multiplier": row["months"], "end_of_month": False}
    counted = [
        shift(start, n, FREQUENCIES["M"], **options) for n in range(1, len(row["dates"]) + 1)
    ]
    found = [str(adjust(RECORDS["MODFOLLOWING"], day, joint).date) for day in counted]
    assert found == row["modified_following_from_start"]


def test_the_reference_values_tell_the_two_apart() -> None:
    apart = [row["dates"] != row["modified_following_from_start"] for row in ONE_BY_ONE]
    assert apart == [True, True, False, False, True, False, True]


def test_a_date_that_moved_shifts_the_next_one() -> None:
    """15 May 2027 is a Saturday, so the next date is counted from Monday the 17th."""
    euta = CALENDARS.joint("EUTA")
    assert [day for day, _ in chain(euta, "2027-04-15", 2)] == ["2027-05-17", "2027-06-17"]


def test_a_month_without_the_day(tmp_path: Path) -> None:
    """2050-01-30 is a Sunday. February has no 30th, and its 28th is a Monday."""
    joint = invented(tmp_path)
    expected = ["2050-02-28", "2050-03-31", "2050-04-29", "2050-05-31"]
    assert [day for day, _ in chain(joint, "2050-01-30", 4)] == expected
    # The last business day of February, and not the last day.
    joint = invented(tmp_path, "2050-02-28")
    assert [day for day, _ in chain(joint, "2050-01-30", 1)] == ["2050-02-25"]


def test_turning_back_reaches_the_last_business_day_and_stays_there(tmp_path: Path) -> None:
    """30 April 2050 is a Saturday, and the next business day is in May."""
    joint = invented(tmp_path, "2050-03-31")
    # 30 March is the last business day of its month, because the 31st is closed.
    assert [day for day, _ in chain(joint, "2050-03-30", 3)] == [
        "2050-04-29",
        "2050-05-31",
        "2050-06-30",
    ]
    # With the 31st open, 30 March is not the last one. The 30th is a Saturday, and turns back.
    joint = invented(tmp_path)
    assert [day for day, _ in chain(joint, "2050-03-30", 2)] == ["2050-04-29", "2050-05-31"]


def test_the_end_of_the_month_stays_after_a_longer_month(tmp_path: Path) -> None:
    """From 28 February 2050, a Monday, the day number alone would give 28 March."""
    joint = invented(tmp_path)
    expected = ["2050-03-31", "2050-04-29", "2050-05-31", "2050-06-30", "2050-07-29"]
    assert [day for day, _ in chain(joint, "2050-02-28", 5)] == expected


def test_a_start_after_the_last_business_day(tmp_path: Path) -> None:
    """Saturday 30 April 2050 is not the last business day of April. The 29th is."""
    joint = invented(tmp_path)
    assert [day for day, _ in chain(joint, "2050-04-30", 2)] == ["2050-05-30", "2050-06-30"]
    assert [day for day, _ in chain(joint, "2050-04-29", 2)] == ["2050-05-31", "2050-06-30"]


def test_a_doubtful_day_at_the_end_of_the_month_counts(tmp_path: Path) -> None:
    """Whether 10 January ends its month depends on the 31st, and so do all later dates."""
    doubtful = [*closed("2050-01-31", evidence="predicted"), *closed("2050-03-30")]
    made = calendar(closures=doubtful, ad_hoc_closures=closed("2050-04-29", evidence="tentative"))
    joint = load_calendars(write(tmp_path / "file.json", made)).joint("ZZ-TEST")
    assert chain(joint, "2050-01-10", 2) == [
        ("2050-02-10", "predicted"),
        ("2050-03-10", "predicted"),
    ]
    # Counted from February, the 31st of January plays no part.
    assert chain(joint, "2050-02-10", 3) == [
        ("2050-03-10", "published"),
        ("2050-04-11", "published"),
        ("2050-05-11", "tentative"),
    ]


def test_the_month_of_a_date_that_stays_at_the_end_is_not_looked_at_again(tmp_path: Path) -> None:
    """Only the days from the end of the next month back to its last business day are."""
    made = calendar(
        closures=closed("2050-03-31"),
        ad_hoc_closures=closed("2050-03-29", evidence="predicted"),
    )
    joint = load_calendars(write(tmp_path / "file.json", made)).joint("ZZ-TEST")
    assert chain(joint, "2050-02-28", 2) == [
        ("2050-03-30", "published"),
        ("2050-04-29", "published"),
    ]


def test_a_year_and_twelve_months_are_the_same() -> None:
    euta = CALENDARS.joint("EUTA")
    assert chain(euta, "2027-05-15", 4, 1, "Y") == chain(euta, "2027-05-15", 4, 12)


def test_a_month_without_a_business_day_is_refused(tmp_path: Path) -> None:
    february = [f"2050-02-{number:02}" for number in range(1, 29)]
    joint = invented(tmp_path, *february)
    for start in ("2050-01-10", "2050-01-30", "2050-01-31"):
        with pytest.raises(ValueError, match="^no day of 2050-02 is a business day$"):
            chain(joint, start, 1)


def test_the_range_of_the_calendar_ends_the_dates(tmp_path: Path) -> None:
    joint = invented(tmp_path)
    assert len(chain(joint, "2050-06-15", 6)) == 6
    with pytest.raises(OutOfRange):
        chain(joint, "2050-06-15", 7)
    with pytest.raises(OutOfRange):
        chain(joint, "2049-12-15", 1)


CHAIN: dict[str, Any] = {
    "convention": CHAINED,
    "frequency": FREQUENCIES["M"],
    "start": date(2027, 1, 15),
    "count": 2,
    "multiplier": 1,
    "calendar": CALENDARS.joint("EUTA"),
}
SIDEWAYS = {"adjustment": {"direction": "preceding", "stay_in_month": True, "chained": True}}
LEAVES = {"adjustment": {"direction": "following", "stay_in_month": False, "chained": True}}


@pytest.mark.parametrize(
    ("name", "wrong", "error", "message"),
    [
        ("convention", RECORDS["MODFOLLOWING"], ValueError, "^the convention is not chained"),
        ("convention", RECORDS["NONE"], ValueError, "^the convention is not chained"),
        ("convention", SIDEWAYS, UnsupportedConvention, "not following in its month"),
        ("convention", LEAVES, UnsupportedConvention, "not following in its month"),
        ("frequency", FREQUENCIES["W"], ValueError, "^the unit is week, and a chained"),
        ("frequency", FREQUENCIES["D"], ValueError, "^the unit is day, and a chained"),
        ("frequency", FREQUENCIES["T"], ValueError, "^the unit is term, and a chained"),
        ("start", "2027-01-15", TypeError, "^start must be a datetime.date, not str$"),
        ("count", 0, ValueError, "^count is 0, and must be at least 1$"),
        ("count", True, TypeError, "^count must be an integer, not bool$"),
        ("count", 2.0, TypeError, "^count must be an integer, not float$"),
        ("multiplier", 0, ValueError, "^multiplier is 0, and must be at least 1$"),
        ("multiplier", "1", TypeError, "^multiplier must be an integer, not str$"),
        ("multiplier", 100_000, ValueError, "^the date after 2027-01-15 is outside the calendar$"),
        ("calendar", None, MissingInput, "^calendar$"),
        ("calendar", "EUTA", TypeError, "^calendar must be a BusinessCalendar, not str$"),
    ],
)
def test_chained_dates_refuses(
    name: str, wrong: Any, error: type[Exception], message: str
) -> None:
    given = {**CHAIN, name: wrong}
    positional = [given.pop(key) for key in ("convention", "frequency", "start", "count")]
    with pytest.raises(error, match=message) as caught:
        chained_dates(*positional, **given)
    assert type(caught.value) is error


def test_the_records_say_that_the_rule_is_a_reading() -> None:
    for record in (RECORDS["FRN"], ROLLS["FRN"]):
        assert record["source"]["version"] is None and not record["source"]["licensed"]
        assert "has not read, so it is unknown which of the two rules" in record["note"]
        # The other rule at the end of a month, and that it has no record here.
        assert "Autoliv and Vodafone have another rule" in record["note"]
        assert "no record for that rule yet" in record["note"]
    for said in (
        "This is a reading",
        "not MODFOLLOWING",
        "Nothing independent confirms the rule for the end of the month",
    ):
        assert said in RECORDS["FRN"]["note"]


def test_a_date_at_the_end_of_its_month_by_itself_binds_the_later_ones() -> None:
    """The example of docs/source-notes.md. Other bond terms go on from the 28th here."""
    dates = chained_dates(
        CHAINED,
        FREQUENCIES["M"],
        on("2028-03-28"),
        4,
        multiplier=1,
        calendar=CALENDARS.joint("EUTA"),
    )
    assert [str(there.date) for there in dates] == [
        "2028-04-28",
        "2028-05-31",
        "2028-06-30",
        "2028-07-31",
    ]
