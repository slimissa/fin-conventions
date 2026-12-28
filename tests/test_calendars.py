"""fin_conventions/calendars.py: the rows of settlement-calendar, and what a file may hold."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import FrozenInstanceError
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from invented_calendars import calendar, closed, day, write

from fin_conventions import (
    BusinessDay,
    BusinessDayCount,
    Calendars,
    NotABusinessDay,
    OutOfRange,
    ReachedDay,
    UnknownCalendar,
    Unpublished,
    UnsupportedFormat,
    load_calendars,
)

ROOT = Path(__file__).resolve().parent.parent
ROWS = ROOT / "tests/fixtures/settlement_calendar"
SNAPSHOT = ROOT / "tools/settlement_calendar_snapshot.json"


# --- the rows of settlement-calendar


def read_rows(name: str) -> list[dict[str, Any]]:
    data = json.loads((ROWS / name).read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = data["cases"]
    return rows


FILES = {
    "cases.json": load_calendars(ROWS / "registry.json"),
    "steps.json": load_calendars(SNAPSHOT),
}
ALL_ROWS = [(name, row) for name in FILES for row in read_rows(name)]
# The engine has no cut-off times, so it cannot say when an instruction still settles.
LEFT_OUT = {"can_settle_at"}
USED = [(name, row) for name, row in ALL_ROWS if row["question"]["function"] not in LEFT_OUT]
# In an answer, the part of each calendar and the causes of a closed day. The engine gives the
# joint answer only.
NOT_ANSWERED = {"members"}
ERRORS = {
    "out_of_range": OutOfRange,
    "unpublished": Unpublished,
    "unknown_calendar": UnknownCalendar,
    "not_a_business_day": NotABusinessDay,
}
# A wrong argument, by the name of the row. A text that is no date cannot become one here, so
# it reaches the engine as a text.
INVALID_ARGUMENTS: dict[str, type[Exception]] = {
    "a count that ends before it starts": ValueError,
    "no calendar": ValueError,
    "an unknown mode": ValueError,
    "a date without its zeros": TypeError,
    "a date that does not exist": TypeError,
}


def as_date(text: str) -> Any:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return text


def ask(calendars: Calendars, question: dict[str, Any]) -> dict[str, Any]:
    """The engine's answer, in the form of the rows."""
    joint = calendars.joint(question["ids"], mode=question["mode"])
    function = question["function"]
    if function == "business_days_between":
        counted = joint.count(as_date(question["start"]), as_date(question["end"]))
        return {
            "days": counted.days,
            "evidence": counted.evidence,
            "doubtful": counted.doubtful,
        }
    asked = as_date(question["date"])
    if function == "is_business_day":
        found = joint.look(asked)
        assert found.date == asked
        return {"open": found.open, "evidence": found.evidence, "doubtful": found.doubtful}
    reached = {
        "next_business_day": lambda: joint.next(asked),
        "previous_business_day": lambda: joint.previous(asked),
        "add_business_days": lambda: joint.add(asked, question["n"]),
    }[function]()
    return {
        "date": str(reached.date),
        "evidence": reached.evidence,
        "doubtful": reached.doubtful,
    }


def label(value: Any) -> str:
    return value if isinstance(value, str) else value.get("name", value.get("asks"))


@pytest.mark.parametrize(("name", "row"), USED, ids=label)
def test_row_of_settlement_calendar(name: str, row: dict[str, Any]) -> None:
    if "error" not in row:
        expected = {key: value for key, value in row["answer"].items() if key not in NOT_ANSWERED}
        assert ask(FILES[name], row["question"]) == expected
        return
    error = ERRORS.get(row["error"]) or INVALID_ARGUMENTS[row["name"]]
    with pytest.raises(error) as caught:
        ask(FILES[name], row["question"])
    assert caught.type is error


def test_every_row_is_used_or_left_out_for_a_reason() -> None:
    functions = Counter(row["question"]["function"] for _, row in ALL_ROWS)
    assert functions == {
        "is_business_day": 61,
        "next_business_day": 22,
        "previous_business_day": 11,
        "add_business_days": 30,
        "business_days_between": 21,
        "can_settle_at": 4,
    }
    assert len(USED) == 145
    wrong = {row["name"] for _, row in USED if row.get("error") == "invalid_argument"}
    assert wrong == INVALID_ARGUMENTS.keys()
    keys = {key for _, row in USED for key in row.get("answer", {})}
    assert keys == {"open", "date", "days", "evidence", "doubtful", *NOT_ANSWERED}


def test_a_new_function_in_the_rows_is_noticed() -> None:
    question = {"function": "is_holiday", "ids": ["EUTA"], "date": "2026-01-01", "mode": "all"}
    with pytest.raises(KeyError, match="is_holiday"):
        ask(FILES["steps.json"], question)


# --- answers


def one(tmp_path: Path, **changes: Any) -> Any:
    return load_calendars(write(tmp_path / "one.json", calendar(**changes))).joint("ZZ-TEST")


def test_answers_are_frozen_and_know_their_doubt() -> None:
    today = date(2050, 1, 3)
    for evidence, doubt in (
        ("published", False),
        ("rule_derived", False),
        ("tentative", True),
        ("predicted", True),
        ("unconfirmed", True),
        (None, False),
    ):
        for answer in (
            BusinessDay(today, True, evidence),  # type: ignore[arg-type]
            ReachedDay(today, evidence),
            BusinessDayCount(3, evidence),
        ):
            assert answer.doubtful is doubt
            with pytest.raises(FrozenInstanceError):
                answer.evidence = "published"  # type: ignore[misc]


def test_the_vendored_file() -> None:
    calendars = load_calendars(SNAPSHOT)
    data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert calendars.version == data["meta"]["version"]
    assert calendars.ids == tuple(entry["calendar_id"] for entry in data["calendars"])
    assert len(calendars.ids) == 12


def test_the_error_says_which_calendar_and_which_range(tmp_path: Path) -> None:
    short = calendar("ZZ-SHORT", generation_range=["2050-03-01", "2050-03-31"])
    calendars = load_calendars(write(tmp_path / "two.json", calendar(), short))
    joint = calendars.joint(["ZZ-TEST", "ZZ-SHORT"], mode="any")
    message = "^2050-04-01 is outside the range of ZZ-SHORT, 2050-03-01 to 2050-03-31$"
    for question in (
        lambda: joint.look(date(2050, 4, 1)),
        lambda: joint.next(date(2050, 3, 31)),
        lambda: joint.add(date(2050, 3, 30), 3),
        lambda: joint.count(date(2050, 3, 30), date(2050, 4, 1)),
        # The start of a step is not looked at, and it must be in the range all the same.
        lambda: joint.previous(date(2050, 4, 1)),
    ):
        with pytest.raises(OutOfRange, match=message):
            question()
    with pytest.raises(UnknownCalendar, match="^'ZZ-NO' is not a calendar of this file$"):
        calendars.joint(["ZZ-TEST", "ZZ-NO"])


def test_an_id_can_be_given_alone_or_twice() -> None:
    calendars = FILES["steps.json"]
    asked = date(2026, 4, 3)
    [name, *_] = calendars.ids
    assert calendars.joint(name).look(asked) == calendars.joint([name, name]).look(asked)
    assert calendars.joint(iter([name])).look(asked) == calendars.joint((name,)).look(asked)


@pytest.mark.parametrize("wrong", [datetime(2050, 1, 3), "2050-01-03", None])
def test_a_day_that_is_not_a_date(tmp_path: Path, wrong: Any) -> None:
    joint = one(tmp_path)
    right = date(2050, 1, 3)
    for name, question in (
        ("day", lambda: joint.look(wrong)),
        ("day", lambda: joint.next(wrong)),
        ("day", lambda: joint.previous(wrong)),
        ("day", lambda: joint.add(wrong, 0)),
        ("start", lambda: joint.count(wrong, right)),
        ("end", lambda: joint.count(right, wrong)),
    ):
        with pytest.raises(TypeError, match=f"^{name} must be a datetime.date, not "):
            question()


@pytest.mark.parametrize("wrong", [True, 1.0, "1", None])
def test_a_count_that_is_not_an_integer(tmp_path: Path, wrong: Any) -> None:
    with pytest.raises(TypeError, match="^count must be an integer, not "):
        one(tmp_path).add(date(2050, 1, 3), wrong)


def test_the_weekend_can_change(tmp_path: Path) -> None:
    weekend = [
        {"effective_from": "2050-06-01", "weekend_days": [4, 5]},
        {"effective_from": "2049-01-01", "weekend_days": [5, 6]},
    ]
    joint = one(tmp_path, weekend=weekend)
    # 27 May and 3 June are Fridays, 29 May and 5 June are Sundays.
    answers = [joint.look(date(2050, *day)).open for day in ((5, 27), (5, 29), (6, 3), (6, 5))]
    assert answers == [True, False, False, True]


# --- what a file may hold


def change_first(kind: str, **fields: Any) -> dict[str, Any]:
    entry = day("2050-01-04", "open" if kind == "special_openings" else "closed")
    return {kind: [{**entry, **fields}]}


def spans(*parts: tuple[str, str, str]) -> dict[str, Any]:
    sources = [{"from": start, "to": end, "evidence": known} for start, end, known in parts]
    return {"verification": {"coverage": {"sources": sources}}}


WEEKEND = {"effective_from": "2050-01-01", "weekend_days": [5, 6]}
BAD_CALENDARS: dict[str, tuple[dict[str, Any], str]] = {
    "closure_evidence": (
        change_first("closures", evidence="rumour"),
        "ZZ-TEST closures 2050-01-04: 'rumour' is not one of published, ",
    ),
    "closure_unpublished": (
        change_first("closures", evidence="unpublished"),
        "ZZ-TEST closures 2050-01-04: 'unpublished' is not one of ",
    ),
    "closure_status": (
        change_first("closures", status="early_close"),
        "ZZ-TEST closures 2050-01-04: 'early_close' is not one of closed",
    ),
    "ad_hoc_status": (
        change_first("ad_hoc_closures", status="strike"),
        "ZZ-TEST ad hoc 2050-01-04: 'strike' is not one of closed, delayed_open, early_close",
    ),
    "ad_hoc_evidence": (
        change_first("ad_hoc_closures", status="early_close", evidence="rumour"),
        "ZZ-TEST ad hoc 2050-01-04: 'rumour' is not one of ",
    ),
    "opening_status": (
        change_first("special_openings", status="closed"),
        "ZZ-TEST openings 2050-01-04: 'closed' is not one of open",
    ),
    "opening_twice": (
        {"special_openings": [day("2050-01-08", "open")] * 2},
        "ZZ-TEST: 2050-01-08 is a special opening twice",
    ),
    "coverage_evidence": (
        {"evidence": "rumour"},
        "ZZ-TEST coverage: 'rumour' is not one of published, ",
    ),
    "weekday_7": (
        {"weekend": [{**WEEKEND, "weekend_days": [5, 7]}]},
        "ZZ-TEST weekend: 7 is not a weekday from 0, Monday, to 6",
    ),
    "weekday_as_text": (
        {"weekend": [{**WEEKEND, "weekend_days": ["saturday"]}]},
        "ZZ-TEST weekend: 'saturday' is not a weekday",
    ),
    "weekday_true": (
        {"weekend": [{**WEEKEND, "weekend_days": [True]}]},
        "ZZ-TEST weekend: True is not a weekday",
    ),
    "weekend_starts_late": (
        {"weekend": [{**WEEKEND, "effective_from": "2050-01-02"}]},
        "ZZ-TEST: the weekend is not known once on every day of the range",
    ),
    "weekend_twice": (
        {"weekend": [WEEKEND, WEEKEND]},
        "ZZ-TEST: the weekend is not known once on every day of the range",
    ),
    "no_weekend": (
        {"weekend": []},
        "ZZ-TEST: the weekend is not known once on every day of the range",
    ),
    "coverage_gap": (
        spans(("2050-01-01", "2050-03-31", "published"), ("2050-04-02", "2050-12-31", "published")),
        "ZZ-TEST: the coverage has a gap or an overlap at 2050-04-01",
    ),
    "coverage_too_short": (
        spans(("2050-01-01", "2050-12-30", "published")),
        "ZZ-TEST: the coverage does not end with the range, on 2050-12-31",
    ),
    "range_backwards": (
        {"generation_range": ["2050-12-31", "2050-01-01"]},
        "ZZ-TEST: the range 2050-12-31 to 2050-01-01 cannot be used",
    ),
    "range_without_a_day_after_it": (
        {"generation_range": ["2050-01-01", "9999-12-31"]},
        "ZZ-TEST: the range 2050-01-01 to 9999-12-31 cannot be used",
    ),
}


@pytest.mark.parametrize("name", BAD_CALENDARS)
def test_what_is_not_known_raises_when_the_file_is_read(tmp_path: Path, name: str) -> None:
    changes, message = BAD_CALENDARS[name]
    with pytest.raises(ValueError) as caught:
        load_calendars(write(tmp_path / "bad.json", calendar(**changes)))
    assert str(caught.value).startswith(message)


def test_a_calendar_twice(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="^the calendar ZZ-TEST is in the file twice$"):
        load_calendars(write(tmp_path / "bad.json", calendar(), calendar()))


@pytest.mark.parametrize(
    ("version", "readable"),
    [("2.0.0", True), ("2.9.1", True)]
    + [(version, False) for version in ("1.0.0", "3.0.0", "20.0.0")],
)
def test_format_version(tmp_path: Path, version: str, readable: bool) -> None:
    path = write(tmp_path / "file.json", calendar(), format_version=version)
    if readable:
        assert load_calendars(path).ids == ("ZZ-TEST",)
        return
    message = f"^the format is {version}, and only 2.x can be read$"
    with pytest.raises(UnsupportedFormat, match=message):
        load_calendars(path)


def test_a_file_with_a_float(tmp_path: Path) -> None:
    path = write(tmp_path / "file.json", calendar(closures=closed("2050-01-04")))
    path.write_text(path.read_text(encoding="utf-8").replace("5,", "5.5,", 1), encoding="utf-8")
    with pytest.raises(ValueError, match="^the number 5.5 is not an integer$"):
        load_calendars(path)


# --- how evidence is chosen: one test per rule

EVIDENCE: dict[str, tuple[Callable[[], dict[str, Any]], str, bool, str]] = {
    "a weekend has that of the span": (
        lambda: calendar(evidence="predicted"),
        "2050-01-08",
        False,
        "predicted",
    ),
    "an open day has that of the span": (
        lambda: calendar(evidence="rule_derived"),
        "2050-01-07",
        True,
        "rule_derived",
    ),
    "a closure has its own": (
        lambda: calendar(closures=closed("2050-01-07", evidence="tentative")),
        "2050-01-07",
        False,
        "tentative",
    ),
    "the strongest reason counts for a closed day": (
        lambda: calendar(
            closures=closed("2050-01-07", evidence="unconfirmed"),
            ad_hoc_closures=closed("2050-01-07", evidence="rule_derived"),
        ),
        "2050-01-07",
        False,
        "rule_derived",
    ),
    "a special opening has its own": (
        lambda: calendar(
            special_openings=[day("2050-01-08", "open", "published")], evidence="predicted"
        ),
        "2050-01-08",
        True,
        "published",
    ),
    "a doubtful opening does not open, and replaces the weekend": (
        lambda: calendar(special_openings=[day("2050-01-08", "open", "tentative")]),
        "2050-01-08",
        False,
        "tentative",
    ),
    "a closure on a special opening is the only reason": (
        lambda: calendar(
            special_openings=[day("2050-01-08", "open", "published")],
            closures=closed("2050-01-08", evidence="unconfirmed"),
        ),
        "2050-01-08",
        False,
        "unconfirmed",
    ),
    "part of a day is a business day, with that of the span": (
        lambda: calendar(ad_hoc_closures=[day("2050-01-07", "early_close", "unconfirmed")]),
        "2050-01-07",
        True,
        "published",
    ),
}


@pytest.mark.parametrize("rule", EVIDENCE)
def test_evidence_of_one_day(tmp_path: Path, rule: str) -> None:
    build, asked, opens, evidence = EVIDENCE[rule]
    joint = load_calendars(write(tmp_path / "one.json", build())).joint("ZZ-TEST")
    here = date.fromisoformat(asked)
    assert joint.look(here) == BusinessDay(here, opens, evidence)
