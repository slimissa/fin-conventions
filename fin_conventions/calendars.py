"""Business days, read from the built file of settlement-calendar.

Written from docs/query_semantics.md of settlement-calendar v0.4.0, and checked with its rows of
questions and answers. A calendar says on which days a system is closed and how well each date
is known. That knowledge, the evidence, travels with every answer. From the strongest to the
weakest: published, rule_derived, tentative, predicted, unconfirmed. An answer that rests on one
of the last three is doubtful.

Nothing is extrapolated: a date outside the range of a calendar is refused, and so is a day for
which the authority has published nothing. No calendar is known here by name.
"""

from __future__ import annotations

import datetime
import json
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fin_conventions._shared import check_date, refuse_float

# The major version of meta.format_version that this module reads.
_FORMAT_MAJOR = 2
_EVIDENCE = ("published", "rule_derived", "tentative", "predicted", "unconfirmed")
_DOUBTFUL = _EVIDENCE[2:]
_UNPUBLISHED = "unpublished"
_CLOSED, _OPEN = "closed", "open"
# On these days the system works for a part of the day, so they are business days.
_PART_OF_A_DAY = ("delayed_open", "early_close")
_ALL, _ANY = "all", "any"
_ONE_DAY = timedelta(days=1)


class UnsupportedFormat(ValueError):
    """The file has another major format version than the one this module reads."""


class UnknownCalendar(ValueError):
    """No calendar of the file has this id."""


class OutOfRange(ValueError):
    """The date, or a day on the way, is outside the range of a calendar."""


class Unpublished(ValueError):
    """The authority has published nothing about a day that the answer needs."""


class NotABusinessDay(ValueError):
    """A step of 0 from a closed day. Choosing another day would be a convention."""


def weakest(evidence: Iterable[str]) -> str:
    return max(evidence, key=_EVIDENCE.index)


def _strongest(evidence: Iterable[str]) -> str:
    return min(evidence, key=_EVIDENCE.index)


class _Answer:
    evidence: str | None

    @property
    def doubtful(self) -> bool:
        """Whether a day that the answer rests on is tentative, predicted or unconfirmed."""
        return self.evidence in _DOUBTFUL


@dataclass(frozen=True)
class BusinessDay(_Answer):
    """Whether one date is a business day, and how well that is known."""

    date: datetime.date
    open: bool
    evidence: str


@dataclass(frozen=True)
class ReachedDay(_Answer):
    """A date that was looked for. evidence is the weakest of the days looked at on the way.

    It is None when no day was looked at.
    """

    date: datetime.date
    evidence: str | None


@dataclass(frozen=True)
class BusinessDayCount(_Answer):
    """A number of business days. evidence is the weakest of the days looked at, or None."""

    days: int
    evidence: str | None


@dataclass(frozen=True)
class _Calendar:
    """One calendar of the file, indexed by date."""

    name: str
    first: date
    last: date
    weekend_starts: Sequence[date]
    weekends: Sequence[frozenset[int]]
    span_starts: Sequence[date]
    spans: Sequence[str]
    closures: Mapping[date, Sequence[str]]
    openings: Mapping[date, str]

    def check_range(self, day: date) -> None:
        if not self.first <= day <= self.last:
            raise OutOfRange(
                f"{day} is outside the range of {self.name}, {self.first} to {self.last}"
            )

    def coverage(self, day: date) -> str:
        """How well the days around this one are known, for a day inside the range."""
        return self.spans[bisect_right(self.span_starts, day) - 1]

    def look(self, day: date) -> BusinessDay:
        """The answer for a day inside the range, in a stretch that is published."""
        coverage = self.coverage(day)
        opening = self.openings.get(day)
        reasons = list(self.closures.get(day, ()))
        if opening is not None and opening not in _DOUBTFUL:
            # It works on this day by exception. Only a closure can still close it.
            coverage = opening
        elif day.weekday() in self.weekends[bisect_right(self.weekend_starts, day) - 1]:
            # A doubtful opening does not open the day, and its doubt is the evidence.
            reasons.append(opening or coverage)
        if reasons:
            return BusinessDay(day, False, _strongest(reasons))
        return BusinessDay(day, True, coverage)


class BusinessCalendar:
    """The business days of one calendar, or of several together. Made by Calendars.joint."""

    def __init__(self, members: Sequence[_Calendar], *, every: bool) -> None:
        self._members = tuple(members)
        self._every = every

    def _check_range(self, day: date) -> None:
        for member in self._members:
            member.check_range(day)

    def look(self, day: date) -> BusinessDay:
        """Whether a date is a business day.

        With several calendars and mode all, the day is open when every one is open. Then the
        evidence is the weakest of all, and for a closed day the strongest of the closed ones.
        With mode any, one open calendar is enough: the evidence is the strongest of the open
        ones, and for a closed day the weakest of all.

        Raises OutOfRange and Unpublished, for any of the calendars, and TypeError when the day
        is not a date.
        """
        check_date("day", day)
        self._check_range(day)
        for member in self._members:
            if member.coverage(day) == _UNPUBLISHED:
                raise Unpublished(f"nothing is published for {member.name} on {day}")
        answers = [member.look(day) for member in self._members]
        # With mode all one closed calendar settles the answer, and with mode any one open one.
        settling = [answer.evidence for answer in answers if answer.open != self._every]
        if settling:
            return BusinessDay(day, not self._every, _strongest(settling))
        return BusinessDay(day, self._every, weakest(answer.evidence for answer in answers))

    def next(self, day: date) -> ReachedDay:
        """The first business day strictly after a date."""
        return self.add(day, 1)

    def previous(self, day: date) -> ReachedDay:
        """The first business day strictly before a date."""
        return self.add(day, -1)

    def add(self, day: date, count: int) -> ReachedDay:
        """The business day that is count business days after a date, or before it.

        The date can be a closed day, and it is not looked at. A count of 0 gives the date
        itself, and raises NotABusinessDay when it is closed.
        """
        check_date("day", day)
        if not isinstance(count, int) or isinstance(count, bool):
            raise TypeError(f"count must be an integer, not {type(count).__name__}")
        if count == 0:
            here = self.look(day)
            if not here.open:
                raise NotABusinessDay(f"{day} is not a business day")
            return ReachedDay(day, here.evidence)
        self._check_range(day)
        step = _ONE_DAY if count > 0 else -_ONE_DAY
        left = abs(count)
        evidence = set()
        while left:
            day += step
            answer = self.look(day)
            evidence.add(answer.evidence)
            left -= answer.open
        return ReachedDay(day, weakest(evidence))

    def count(self, start: date, end: date) -> BusinessDayCount:
        """The number of business days from start included to end excluded.

        Both dates must be in the range. Raises ValueError when end is before start.
        """
        check_date("start", start)
        check_date("end", end)
        if end < start:
            raise ValueError(f"end ({end}) is before start ({start})")
        self._check_range(start)
        self._check_range(end)
        days = 0
        evidence = set()
        while start < end:
            answer = self.look(start)
            evidence.add(answer.evidence)
            days += answer.open
            start += _ONE_DAY
        return BusinessDayCount(days, weakest(evidence) if evidence else None)


class Calendars:
    """The calendars of one file. version is that of the file."""

    def __init__(self, version: str, calendars: Mapping[str, _Calendar]) -> None:
        self.version = version
        self._calendars = dict(calendars)

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(self._calendars)

    def joint(self, ids: str | Iterable[str], *, mode: str = _ALL) -> BusinessCalendar:
        """The business days of one calendar, or of several together.

        mode says when a day is a business day of several: all, when every one is open, or any,
        when at least one is. An id that is given twice counts once.
        """
        names = [ids] if isinstance(ids, str) else list(dict.fromkeys(ids))
        if not names:
            raise ValueError("no calendar is given")
        if mode not in (_ALL, _ANY):
            raise ValueError(f"mode is {mode!r}, and must be {_ALL} or {_ANY}")
        for name in names:
            if name not in self._calendars:
                raise UnknownCalendar(f"{name!r} is not a calendar of this file")
        return BusinessCalendar([self._calendars[name] for name in names], every=mode == _ALL)


def _known(value: Any, allowed: Sequence[str], where: str) -> str:
    if value not in allowed:
        raise ValueError(f"{where}: {value!r} is not one of {', '.join(allowed)}")
    return str(value)


def _entries(entries: Any, statuses: Sequence[str], where: str) -> list[tuple[date, str, str]]:
    """The date, the status and the evidence of each entry of a list."""
    found = []
    for entry in entries:
        here = f"{where} {entry['date']}"
        status = _known(entry["status"], statuses, here)
        evidence = _known(entry["evidence"], _EVIDENCE, here)
        found.append((date.fromisoformat(entry["date"]), status, evidence))
    return found


def _weekday(value: Any, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 6:
        raise ValueError(f"{where}: {value!r} is not a weekday from 0, Monday, to 6")
    return value


def _read(record: Mapping[str, Any]) -> _Calendar:
    """Index one calendar. Whatever is unknown or does not fit raises here, and never later."""
    name = record["calendar_id"]
    first, last = (date.fromisoformat(text) for text in record["generation_range"])
    if not date.min < first <= last < date.max:
        raise ValueError(f"{name}: the range {first} to {last} cannot be used")

    weekends: dict[date, frozenset[int]] = {}
    for entry in record["weekend"]:
        days = frozenset(_weekday(day, f"{name} weekend") for day in entry["weekend_days"])
        weekends[date.fromisoformat(entry["effective_from"])] = days
    weekend_starts = sorted(weekends)
    if len(weekends) != len(record["weekend"]) or not weekends or weekend_starts[0] > first:
        raise ValueError(f"{name}: the weekend is not known once on every day of the range")

    span_starts, spans = [], []
    following = first
    for span in record["verification"]["coverage"]["sources"]:
        start, end = date.fromisoformat(span["from"]), date.fromisoformat(span["to"])
        if start != following or end < start:
            raise ValueError(f"{name}: the coverage has a gap or an overlap at {following}")
        span_starts.append(start)
        spans.append(_known(span["evidence"], (*_EVIDENCE, _UNPUBLISHED), f"{name} coverage"))
        following = end + _ONE_DAY
    if following != last + _ONE_DAY:
        raise ValueError(f"{name}: the coverage does not end with the range, on {last}")

    closures: dict[date, list[str]] = {}
    listed = _entries(record["closures"], (_CLOSED,), f"{name} closures")
    ad_hoc = _entries(record["ad_hoc_closures"], (_CLOSED, *_PART_OF_A_DAY), f"{name} ad hoc")
    for day, status, evidence in (*listed, *ad_hoc):
        if status == _CLOSED:
            closures.setdefault(day, []).append(evidence)
    openings: dict[date, str] = {}
    for day, _, evidence in _entries(record["special_openings"], (_OPEN,), f"{name} openings"):
        if day in openings:
            raise ValueError(f"{name}: {day} is a special opening twice")
        openings[day] = evidence
    return _Calendar(
        name=name,
        first=first,
        last=last,
        weekend_starts=weekend_starts,
        weekends=[weekends[start] for start in weekend_starts],
        span_starts=span_starts,
        spans=spans,
        closures=closures,
        openings=openings,
    )


def load_calendars(path: str | Path) -> Calendars:
    """The calendars of a file that settlement-calendar built, in the order of the file.

    Raises UnsupportedFormat when meta.format_version has another major version, and ValueError
    when the file holds an evidence, a status or a weekday that is not known here.
    """
    text = Path(path).read_text(encoding="utf-8")
    data = json.loads(text, parse_float=refuse_float, parse_constant=refuse_float)
    format_version = str(data["meta"]["format_version"])
    if format_version.split(".")[0] != str(_FORMAT_MAJOR):
        raise UnsupportedFormat(
            f"the format is {format_version}, and only {_FORMAT_MAJOR}.x can be read"
        )
    calendars: dict[str, _Calendar] = {}
    for record in data["calendars"]:
        calendar = _read(record)
        if calendar.name in calendars:
            raise ValueError(f"the calendar {calendar.name} is in the file twice")
        calendars[calendar.name] = calendar
    return Calendars(data["meta"]["version"], calendars)
