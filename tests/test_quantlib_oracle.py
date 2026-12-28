"""tools/quantlib_oracle.py, without QuantLib: the tests bring a stand-in for the library."""

from __future__ import annotations

import ast
import csv
import io
import json
import shutil
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, timedelta
from itertools import product
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import quantlib_oracle
from common import (
    QUANTLIB_ADJUSTED,
    QUANTLIB_BUSINESS_DAYS,
    QUANTLIB_GRID,
    QUANTLIB_ICMA,
    QUANTLIB_ROLLS,
    QUANTLIB_SCHEDULES,
    CannotRun,
    Report,
    meta_name,
    sha256,
    tracked_files,
)
from quantlib_oracle import (
    BUSINESS_DAYS,
    BUSINESS_DAYS_NOT_COMPARED,
    CALENDARS,
    COMPARISONS,
    CONVENTIONS,
    COUNTERS,
    FILES,
    ICMA,
    ICMA_MONTHS,
    LATER,
    NOT_COMPARED,
    REVIEW_BY,
    ROLLS,
    ROLLS_NOT_COMPARED,
    STEPS,
    STUBS,
    TRIAGE,
    UNIVERSE,
    VERSION,
    AdjustedSchedules,
    Case,
    ClosedDays,
    Library,
    Plan,
    Schedules,
    adjusted_plans,
    build_grid,
    check_adjusted,
    check_business_days,
    check_day_counts,
    check_evidence,
    check_files,
    check_icma,
    check_rolls,
    check_schedules,
    compare_live_adjusted,
    compare_live_business_days,
    compare_live_day_counts,
    compare_live_files,
    compare_live_icma,
    compare_live_rolls,
    compare_live_schedules,
    engine_fraction,
    grid_moves,
    grid_pairs,
    icma_accruals,
    icma_cases,
    main,
    moved,
    odd_periods,
    random_accruals,
    random_cases,
    random_moves,
    random_pairs,
    random_plans,
    schedule_cases,
)
from repo_tree import read, write

from fin_conventions import load_day_counts

ROOT = Path(__file__).resolve().parent.parent
RECORDS = load_day_counts(ROOT / CONVENTIONS)
VENDORED_AT = read(ROOT / meta_name(UNIVERSE))["meta"]["vendored_at"]
CLOSED = ClosedDays(ROOT)
MOVES = grid_moves(CLOSED)
PLANS = adjusted_plans(CLOSED)
UNCHANGED = (ROOT / UNIVERSE).read_bytes()
SEED = 5
Edit = Callable[[Any], Any]


def committed_grid() -> dict[tuple[str, date, date], str]:
    """The grid by column and pair, with the empty values filled in."""
    header, *rows = csv.reader(io.StringIO((ROOT / QUANTLIB_GRID).read_text(encoding="utf-8")))
    found = {}
    for row in rows:
        d1, d2, left = date.fromisoformat(row[0]), date.fromisoformat(row[1]), ""
        for column, value in zip(header[2:], row[2:], strict=True):
            left = value or left
            found[column, d1, d2] = left
    return found


GRID = committed_grid()


def names_of_variants() -> dict[tuple[str, tuple[Any, ...]], str]:
    """A name for every variant. Those that are compared have their real one."""
    names = {(c.counter, c.arguments): c.name for c in (*COMPARISONS, ICMA)}
    others = sorted(set(read(ROOT / UNIVERSE)["codes"]) - set(names.values()))
    rest = [(name, a) for name, variants in COUNTERS.items() for a in variants]
    rest = [variant for variant in rest if variant not in names]
    return names | {v: others[index % len(others)] for index, v in enumerate(rest)}


NAMES = names_of_variants()


class Counter:
    """A day counter that repeats the grid, and the engine for any other pair."""

    def __init__(self, *arguments: Any) -> None:
        self.end = next((a for a in arguments if isinstance(a, date)), None)
        constants = {id(value): key for key, value in vars(type(self)).items()}
        self.arguments = tuple(
            a if isinstance(a, bool) else constants[id(a)]
            for a in arguments
            if not isinstance(a, date)
        )

    def name(self) -> str:
        return NAMES[type(self).__name__, self.arguments]

    def value(self, d1: date, d2: date) -> tuple[str | None, Any, Any]:
        found = [c for c in COMPARISONS if c.name == self.name()]
        if self.end is not None:
            found = [c for c in found if c.termination and c.termination(d2) == self.end]
        engine = engine_fraction(RECORDS[found[0].record], found[0], d1, d2)
        return GRID.get((found[0].column, d1, d2)), engine, RECORDS[found[0].record]

    def dayCount(self, d1: date, d2: date) -> int:
        known, engine, record = self.value(d1, d2)
        return int(engine * record["denominator"].get("days", 1)) if known is None else int(known)

    def yearFraction(
        self, d1: date, d2: date, start: date | None = None, end: date | None = None
    ) -> float:
        if start is not None and end is not None:
            assert self.name() == ICMA.name and start <= d1 < d2 <= end
            months = (end.year - start.year) * 12 + end.month - start.month
            return months / 12 * (d2 - d1).days / (end - start).days
        known, engine, record = self.value(d1, d2)
        if known is None:
            return float(engine)
        return float(known) if "." in known else int(known) / record["denominator"].get("days", 1)


class Day:
    """A date the way QuantLib gives it back."""

    def __init__(self, value: date) -> None:
        self.value = value

    def year(self) -> int:
        return self.value.year

    def month(self) -> int:
        return self.value.month

    def dayOfMonth(self) -> int:
        return self.value.day


UNADJUSTED = "as is"


class NoCalendar:
    """The calendar without holidays."""

    def advance(self, day: date, tenor: tuple[int, str], convention: str, keep: bool) -> date:
        count, unit = tenor
        assert (unit, convention) == ("month", UNADJUSTED)
        return moved(day, count, unit, keep)


class Holidays:
    """A calendar that is given its closing days, and looks one day after the other."""

    def __init__(self, name: str) -> None:
        self.weekend: set[int] = set()
        self.holidays: set[date] = set()

    def addWeekend(self, weekday: int) -> None:
        self.weekend.add(weekday)

    def addHoliday(self, day: date) -> None:
        self.holidays.add(day)

    def is_open(self, day: date) -> bool:
        return day.isoweekday() not in self.weekend and day not in self.holidays

    def walk(self, day: date, sign: int) -> date:
        day += timedelta(days=sign)
        while not self.is_open(day):
            day += timedelta(days=sign)
        return day

    def adjust(self, day: date, convention: str) -> Day:
        if convention == UNADJUSTED or self.is_open(day):
            return Day(day)
        sign = 1 if convention.endswith("following") else -1
        there = self.walk(day, sign)
        if convention.startswith("modified") and there.month != day.month:
            there = self.walk(day, -sign)
        return Day(there)

    def advance(self, day: date, count: int, unit: str) -> Day:
        assert unit == "day" and count != 0
        for _ in range(abs(count)):
            day = self.walk(day, 1 if count > 0 else -1)
        return Day(day)


class Joint(Holidays):
    """Several calendars together."""

    def __init__(self, *parts: Any) -> None:
        *self.members, self.rule = parts

    def is_open(self, day: date) -> bool:
        answers = [member.is_open(day) for member in self.members]
        return all(answers) if self.rule == "closed in one" else any(answers)


class Schedule:
    """A schedule with short stubs, made one date after the other from its anchor.

    On a calendar of holidays, its dates are then adjusted, and equal ones become one.
    """

    def __init__(
        self,
        effective: date,
        termination: date,
        tenor: tuple[int, str],
        calendar: NoCalendar | Holidays,
        convention: str,
        last_convention: str,
        rule: str,
        end_of_month: bool,
        first: date | None = None,
        last: date | None = None,
    ) -> None:
        assert convention == last_convention
        assert convention == UNADJUSTED or isinstance(calendar, Holidays)
        count, unit = tenor
        start, end = first or effective, last or termination
        anchor, limit, sign = (start, end, 1) if rule == "forward" else (end, start, -1)
        inside, fits = [anchor], [True]
        while inside[-1] != limit:
            day = moved(anchor, sign * count * len(inside), unit, end_of_month)
            fits.append((day - limit).days * sign <= 0)
            inside.append(day if fits[-1] else limit)
        if sign == -1:
            inside.reverse()
            fits.reverse()
        self.days = sorted({effective, *inside, termination})
        between = fits[1:] if sign == 1 else fits[:-1]
        self.regular = [False] * (first is not None) + between + [False] * (last is not None)
        if isinstance(calendar, Holidays):
            self.days = sorted({calendar.adjust(day, convention).value for day in self.days})
            if len(self.days) == 1:
                raise RuntimeError(f"degenerate single date ({self.days[0]}) schedule")

    def __iter__(self) -> Iterator[Day]:
        return map(Day, self.days)

    def isRegular(self, index: int) -> bool:
        return self.regular[index - 1]


def weekday_in(weekday: int, first: int) -> Callable[[date, bool], bool]:
    """Whether a date is this weekday, from 1 for Monday, in the week that starts on a day."""

    def answer(day: date, main_cycle: bool) -> bool:
        return not main_cycle and day.isoweekday() == weekday and 0 <= day.day - first < 7

    return answer


def install(monkeypatch: pytest.MonkeyPatch, version: str = VERSION) -> Any:
    """Put a stand-in for QuantLib where the tool imports it from."""
    module: Any = ModuleType("QuantLib")
    module.__version__ = version
    module.DayCounter = Counter
    module.Date = lambda *parts: date(*parts[::-1]) if parts else None
    module.Schedule = Schedule
    module.Period = lambda count, unit: (count, unit)
    module.Days, module.Weeks, module.Months, module.Years = "day", "week", "month", "year"
    module.NullCalendar = NoCalendar
    module.Unadjusted = UNADJUSTED
    # Only the dates of the main cycle are asked for by a second argument of True.
    module.IMM = SimpleNamespace(isIMMdate=weekday_in(3, 15))
    module.ASX = SimpleNamespace(isASXdate=weekday_in(5, 8))
    module.Following, module.Preceding = "following", "preceding"
    module.ModifiedFollowing = "modified following"
    module.ModifiedPreceding = "modified preceding"
    module.BespokeCalendar, module.JointCalendar = Holidays, Joint
    module.JoinHolidays, module.JoinBusinessDays = "closed in one", "open in one"
    week = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    for number, weekday in enumerate(week, start=1):
        setattr(module, weekday, number)
    module.DateGeneration = SimpleNamespace(Forward="forward", Backward="backward")
    for name, variants in COUNTERS.items():
        texts = sorted({a for variant in variants for a in variant if isinstance(a, str)})
        # Large numbers, so that each constant is an object of its own.
        constants = {text: 10**6 + index for index, text in enumerate(texts)}
        setattr(module, name, type(name, (Counter,), constants))
    monkeypatch.setitem(sys.modules, "QuantLib", module)
    return module


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for name in (CONVENTIONS, TRIAGE, CALENDARS, *FILES, *(meta_name(name) for name in FILES)):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    return tmp_path


def run(tree: Path, *args: str) -> int:
    return main(["--root", str(tree), *(args or ("--check",))])


# One comparison of --check or --check-live each, called as the tool calls it. No test that uses
# MOVES or CLOSED here changes the calendars they come from.
PARTS: dict[str, Callable[[Path, Report], Any]] = {
    "files": check_files,
    "day counts": check_day_counts,
    "calendars": lambda tree, report: ClosedDays(tree),
    "evidence": lambda tree, report: check_evidence(tree, MOVES, report),
    "schedules": lambda tree, report: check_schedules(tree, Schedules(tree, report), report),
    "icma": lambda tree, report: check_icma(tree, Schedules(tree, report), report),
    "business days": lambda tree, report: check_business_days(tree, MOVES, report),
    "rolls": check_rolls,
    "adjusted schedules": lambda tree, report: check_adjusted(
        tree, CLOSED, Schedules(tree, report), report
    ),
    "live grid": lambda tree, report: compare_live_files(
        tree, {QUANTLIB_GRID: build_grid(Library(), tree, report)}, report
    ),
    "live day counts": lambda tree, report: compare_live_day_counts(
        Library(), tree, 300, SEED, report
    ),
    "live schedules": lambda tree, report: compare_live_schedules(
        Library(), Schedules(tree, report), 200, SEED, report
    ),
    "live icma": lambda tree, report: compare_live_icma(
        Library(), tree, Schedules(tree, report), 250, SEED, report
    ),
    "live business days": lambda tree, report: compare_live_business_days(
        Library(), tree, CLOSED, 150, SEED, report
    ),
    "live rolls": lambda tree, report: compare_live_rolls(Library(), tree, report),
    "live adjusted schedules": lambda tree, report: compare_live_adjusted(
        Library(), tree, CLOSED, Schedules(tree, report), 100, SEED, report
    ),
}


def compare(tree: Path, *names: str) -> int:
    """Run only these comparisons, and report and return the exit code as main does."""
    report = Report("quantlib_oracle")
    try:
        for name in names:
            PARTS[name](tree, report)
    except CannotRun as error:
        report.failed(error)
    return report.finish("the same")


def edit(tree: Path, name: str, change: Edit) -> None:
    data = read(tree / name)
    change(data)
    write(tree / name, data)


def edit_grid(tree: Path, change: Callable[[list[str]], Any], name: str = QUANTLIB_GRID) -> None:
    """Change the lines of a grid, and keep its hash right."""
    lines = (tree / name).read_text(encoding="utf-8").splitlines()
    change(lines)
    content = ("\n".join(lines) + "\n").encode("utf-8")
    (tree / name).write_bytes(content)
    edit(tree, meta_name(name), lambda d: d["meta"].update(snapshot_sha256=sha256(content)))


def record(data: Any, name: str) -> Any:
    """NONE and FRN are ids of two concepts, and mean the business-day convention here."""
    concepts = ("day_count", "business_day", "roll")
    records = [record for concept in concepts for record in data["records"][concept]]
    return next(r for r in records if r["id"] == name)


def errors(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().err.splitlines()


def test_repository_passes(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--check"]) == 0
    values = len(grid_pairs()) * len(COMPARISONS)
    assert capsys.readouterr().out == (
        f"quantlib_oracle: OK ({values} day counts, {len(schedule_cases())} schedules, "
        f"{len(icma_accruals())} ACT/ACT ICMA fractions, {len(MOVES) * 8} moves to a business "
        f"day, 2400 rolls and {len(PLANS)} adjusted schedules from QuantLib {VERSION}, "
        "1 verdicts used)\n"
    )


def test_every_comparison_goes_through_main(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One wrong thing for each. The other tests call one comparison, and this one the tool."""

    def swap(name: str, line: int, old: str, new: str) -> None:
        def change(lines: list[str]) -> None:
            assert old in lines[line], name
            lines[line] = lines[line].replace(old, new, 1)

        edit_grid(tree, change, name)

    swap(QUANTLIB_GRID, 2, ",1903-01-31,1,,", ",1903-01-31,1,2,")
    swap(QUANTLIB_SCHEDULES, 1, " 1903-02-28 ", " 1903-02-27 ")
    edit_grid(tree, lambda x: x.__setitem__(4, x[4].rpartition(",")[0] + ",0.25"), QUANTLIB_ICMA)
    swap(QUANTLIB_BUSINESS_DAYS, 2, ",2,-1,-1,", ",2,2,-1,")
    swap(QUANTLIB_ROLLS, 1, "2000-01-14", "2000-01-21")
    swap(QUANTLIB_ADJUSTED, 1, "2027-08-02", "2027-08-03")
    edit(tree, meta_name(UNIVERSE), lambda d: d["meta"].update(source_version="1.0"))
    edit(tree, TRIAGE, lambda d: d.append({**d[0], "convention": "30E/360"}))
    edit(
        tree,
        CONVENTIONS,
        lambda d: record(d, "IMM")["verification"]["coverage"][0].update(to="2198-12-31"),
    )
    assert run(tree) == 1
    starts = [
        f"{meta_name(UNIVERSE)}: $.meta.source_version: ",
        f"{QUANTLIB_GRID}: line 3, ",
        f"{TRIAGE}: $[1]: covers no difference",
        f"{CONVENTIONS}: $.records.roll[31].verification.coverage: ",
        f"{QUANTLIB_SCHEDULES}: line 2: ",
        f"{QUANTLIB_ICMA}: line 5: ",
        f"{QUANTLIB_BUSINESS_DAYS}: line 3: ",
        f"{QUANTLIB_ROLLS}: line 2: ",
        f"{QUANTLIB_ADJUSTED}: line 2: ",
    ]
    lines = errors(capsys)
    wrong = [line for line in lines if not line.startswith(tuple(starts))]
    missing = [start for start in starts if not any(line.startswith(start) for line in lines)]
    assert (wrong, missing) == ([], [])


def test_the_grid() -> None:
    pairs = grid_pairs()
    assert pairs == sorted(set(pairs)) and all(d1 <= d2 for d1, d2 in pairs)
    assert 6000 < len(pairs) < 7000
    assert (ROOT / QUANTLIB_GRID).stat().st_size < 500_000
    for d1, d2 in (
        ("2004-02-28", "2008-02-29"),
        ("2005-03-01", "2008-03-31"),
        ("2000-02-29", "2000-02-29"),
        ("2100-02-28", "2100-03-01"),
        ("1903-01-30", "1904-02-28"),
        ("2023-03-03", "2023-03-31"),
    ):
        assert (date.fromisoformat(d1), date.fromisoformat(d2)) in pairs


def test_the_universe_is_sorted_and_unique() -> None:
    codes = read(ROOT / UNIVERSE)["codes"]
    assert codes == sorted(set(codes))


@pytest.mark.parametrize("name", FILES)
def test_meta_files(name: str) -> None:
    meta = read(ROOT / meta_name(name))["meta"]
    assert meta.pop("snapshot_sha256") == sha256((ROOT / name).read_bytes())
    assert meta == {
        "source": "QuantLib",
        "source_version": VERSION,
        "source_url": f"https://pypi.org/project/quantlib/{VERSION}/",
        "licence": "BSD-3-Clause",
        "vendored_at": VENDORED_AT,
        "review_by": REVIEW_BY,
        "refresh_cadence": "quarterly",
    }


def test_the_verdicts_have_the_canonical_layout() -> None:
    raw = (ROOT / TRIAGE).read_bytes().decode("utf-8")
    assert raw == json.dumps(json.loads(raw), indent=2, ensure_ascii=False) + "\n"


def test_only_this_tool_imports_quantlib_and_inside_a_function() -> None:
    users = {}
    for name in tracked_files(ROOT):
        if not name.endswith(".py"):
            continue
        parsed = ast.parse((ROOT / name).read_text(encoding="utf-8"))
        for node in ast.walk(parsed):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            if any(module.split(".")[0] == "QuantLib" for module in names):
                users[name] = node in parsed.body
    assert users == {"tools/quantlib_oracle.py": False}


@pytest.mark.parametrize("name", FILES)
def test_wrong_hash(tree: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    edit(tree, meta_name(name), lambda d: d["meta"].update(snapshot_sha256="0" * 64))
    assert compare(tree, "files") == 1
    [line] = errors(capsys)
    assert line.startswith(f"{name}: $: SHA-256 is ") and line.endswith(f", not {'0' * 64}")


def test_wrong_version_in_a_meta_file(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    edit(tree, meta_name(UNIVERSE), lambda d: d["meta"].update(source_version="1.0"))
    assert compare(tree, "files") == 1
    assert errors(capsys) == [
        f"{meta_name(UNIVERSE)}: $.meta.source_version: is 1.0, not {VERSION}"
    ]


# The second pair of the grid is 1903-01-30 to 1903-01-31, on line 3 of the file.
@pytest.mark.parametrize(
    ("index", "value", "column", "quantlib", "engine"),
    [
        (3, "2", "ACT/360", "2", "1"),
        (12, "0.0027397261", "ACT/ACT.ISDA", "0.0027397261", "1/365"),
        (13, "text", "ACT/ACT.AFB", "text", "1/365"),
        (2, "", "1/1", "1903-01-31", "1"),
    ],
)
def test_changed_value(
    tree: Path,
    capsys: pytest.CaptureFixture[str],
    index: int,
    value: str,
    column: str,
    quantlib: str,
    engine: str,
) -> None:
    def change(lines: list[str]) -> None:
        cells = lines[2].split(",")
        assert cells[:2] == ["1903-01-30", "1903-01-31"]
        # Written out, so that a change does not spread to the values on the right.
        for spot in range(3, len(cells)):
            cells[spot] = cells[spot] or cells[spot - 1]
        cells[index] = value
        lines[2] = ",".join(cells)

    edit_grid(tree, change)
    assert compare(tree, "day counts") == 1
    assert errors(capsys) == [
        f"{QUANTLIB_GRID}: line 3, {column}: QuantLib gives {quantlib} and the engine {engine}, "
        "for 1903-01-30 to 1903-01-31"
    ]


def test_a_difference_of_one_rounding_is_accepted(tree: Path) -> None:
    def change(lines: list[str]) -> None:
        assert lines[2].endswith(",0.002739726027397249,0.0027397260273972603")
        lines[2] = lines[2].replace("0.002739726027397249", "0.002739726031")

    edit_grid(tree, change)
    assert compare(tree, "day counts") == 0


@pytest.mark.parametrize(
    "change",
    [
        lambda lines: lines.pop(),
        lambda lines: lines.insert(1, lines[1]),
        lambda lines: lines.__setitem__(0, lines[0].replace("ACT/364", "ACT/366")),
        lambda lines: lines.clear(),
    ],
)
def test_grid_of_another_shape(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Callable[[list[str]], Any]
) -> None:
    edit_grid(tree, change)
    assert compare(tree, "day counts") == 1
    assert errors(capsys) == [
        f"{QUANTLIB_GRID}: $: does not have the columns and pairs of this tool"
    ]


def test_line_with_a_missing_value(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    edit_grid(tree, lambda lines: lines.__setitem__(2, lines[2].rpartition(",")[0]))
    assert compare(tree, "day counts") == 1
    assert errors(capsys) == [f"{QUANTLIB_GRID}: line 3: has 13 values"]


def test_difference_without_a_verdict(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    edit(tree, TRIAGE, lambda d: d.clear())
    assert compare(tree, "day counts") == 1
    lines = errors(capsys)
    assert lines and all("30E/360.ISDA (terminates on d2): QuantLib gives -" in x for x in lines)
    assert any(line.endswith("for 2000-02-29 to 2000-02-29") for line in lines)


def test_verdict_that_covers_nothing(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    edit(tree, TRIAGE, lambda d: d.append({**d[0], "convention": "30E/360"}))
    assert compare(tree, "day counts") == 1
    assert errors(capsys) == [f"{TRIAGE}: $[1]: covers no difference: 30E/360 equal_dates"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d[0].update(verdict="fine"), "$[0].verdict: fine is not known"),
        (lambda d: d[0].update(applies_to="always"), "$[0].applies_to: always is not known"),
        (lambda d: d[0].update(convention="X"), "$[0].convention: X is not known"),
        (lambda d: d[0].pop("reason"), "$[0]: needs exactly the texts convention, applies_to"),
        (lambda d: d[0].update(reason=" "), "$[0]: needs exactly the texts convention"),
    ],
)
def test_bad_verdict(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Edit, message: str
) -> None:
    edit(tree, TRIAGE, change)
    assert compare(tree, "day counts") == 1
    assert errors(capsys)[0].startswith(f"{TRIAGE}: {message}")


def test_changed_formula(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def change(data: Any) -> None:
        record(data, "30E/360")["numerator"]["d2_rules"] = ["d2_31_to_30_if_d1_30_or_31"]

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "day counts") == 1
    lines = errors(capsys)
    assert lines and all(", 30E/360: QuantLib gives " in line for line in lines)


def test_record_that_nobody_compares(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def change(data: Any) -> None:
        records = data["records"]["day_count"]
        records.append({**record(data, "ACT/365L"), "id": "NEW"})

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "day counts") == 1
    assert errors(capsys) == [f"{CONVENTIONS}: NEW: is neither compared nor named in NOT_COMPARED"]


@pytest.mark.parametrize("name", ["ACT/360", ICMA.record, *NOT_COMPARED])
def test_name_without_a_record(tree: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    def change(data: Any) -> None:
        data["records"]["day_count"].remove(record(data, name))

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "day counts", "evidence", "icma") == 1
    message = f"{CONVENTIONS}: {name}: is named in quantlib_oracle.py, but has no record"
    assert errors(capsys) == [message]


@pytest.mark.parametrize(
    ("name", "change", "message"),
    [
        (
            ICMA.record,
            lambda r: r["verification"]["coverage"][0].update({"from": "1903-01-30"}),
            "$.records.day_count[12].verification.coverage: is not the range of the grid",
        ),
        (
            "ACT/360",
            lambda r: r["verification"]["coverage"][0].update({"from": "1901-01-01"}),
            "$.records.day_count[1].verification.coverage: is not the range of the grid",
        ),
        (
            "ACT/360",
            lambda r: r["verification"].pop("coverage"),
            "$.records.day_count[1].verification.coverage: is not the range of the grid",
        ),
        (
            "ACT/360",
            lambda r: r["verification"]["basis"].remove("quantlib_oracle"),
            "$.records.day_count[1].verification.basis: does not match the comparison",
        ),
        (
            "ACT/365L",
            lambda r: r["verification"]["basis"].append("quantlib_oracle"),
            "$.records.day_count[4].verification.basis: does not match the comparison",
        ),
        (
            "ACT/360",
            lambda r: r["aliases"].update(quantlib=["Actual/366"]),
            "$.records.day_count[1].aliases.quantlib: is not the name that was compared",
        ),
        (
            "MODFOLLOWING",
            lambda r: r["verification"]["coverage"][0].update(to="2099-12-31"),
            "$.records.business_day[1].verification.coverage: is not the range of the grid",
        ),
        (
            "PRECEDING",
            lambda r: r["verification"]["basis"].remove("quantlib_oracle"),
            "$.records.business_day[2].verification.basis: does not match the comparison",
        ),
        (
            "PRECEDING",
            lambda r: r["verification"].update(reference="QuantLib 1.44.1, Following"),
            "$.records.business_day[2].verification.reference: does not end with "
            f"QuantLib {VERSION}, Preceding",
        ),
        (
            "NEAREST",
            lambda r: r["aliases"].update(quantlib=["Nearest"]),
            "$.records.business_day[4].aliases.quantlib: is not the name that was compared",
        ),
        (
            "IMM",
            lambda r: r["verification"]["coverage"][0].update(to="2198-12-31"),
            "$.records.roll[31].verification.coverage: is not the range of the grid",
        ),
        (
            "SFE",
            lambda r: r["aliases"].update(quantlib=["SFE"]),
            "$.records.roll[32].aliases.quantlib: is not the name that was compared",
        ),
        (
            "SFE",
            lambda r: r["verification"].update(reference="QuantLib 1.44.1, IMM"),
            f"$.records.roll[32].verification.reference: does not end with QuantLib {VERSION}, ASX",
        ),
        (
            "IMMNZD",
            lambda r: r["verification"]["basis"].append("quantlib_oracle"),
            "$.records.roll[33].verification.basis: does not match the comparison",
        ),
        (
            "FRN",
            lambda r: r["aliases"].update(quantlib=["FRN"]),
            "$.records.business_day[6].aliases.quantlib: is not the name that was compared",
        ),
        (
            "NONE",
            lambda r: r["verification"]["basis"].append("quantlib_oracle"),
            "$.records.business_day[5].verification.basis: does not match the comparison",
        ),
        (
            "ACT/360",
            lambda r: r["verification"].update(reference="QuantLib 1.0, Actual/360"),
            f"$.records.day_count[1].verification.reference: does not end with QuantLib {VERSION}, "
            "Actual/360",
        ),
    ],
)
def test_record_states_other_evidence(
    tree: Path, capsys: pytest.CaptureFixture[str], name: str, change: Edit, message: str
) -> None:
    edit(tree, CONVENTIONS, lambda d: change(record(d, name)))
    assert compare(tree, "evidence") == 1
    assert errors(capsys) == [f"{CONVENTIONS}: {message}"]


@pytest.mark.parametrize(
    "name", [CONVENTIONS, TRIAGE, CALENDARS, *FILES, *(meta_name(name) for name in FILES)]
)
def test_missing_file_cannot_run(tree: Path, name: str) -> None:
    (tree / name).unlink()
    assert run(tree) == 2


@pytest.mark.parametrize("name", [CONVENTIONS, TRIAGE, CALENDARS, meta_name(UNIVERSE)])
def test_unexpected_structure_cannot_run(tree: Path, name: str) -> None:
    write(tree / name, {"other": {}})
    assert run(tree) == 2


LIVE = (
    *("--check-live", "--pairs", "300", "--schedules", "200", "--icma", "250"),
    *("--business-days", "150", "--adjusted", "100", "--seed", str(SEED)),
)
WRITE = ("--write", "--date", VENDORED_AT)


@pytest.mark.parametrize("args", [LIVE, WRITE])
def test_without_quantlib_cannot_run(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, args: Any
) -> None:
    monkeypatch.setitem(sys.modules, "QuantLib", None)
    assert run(tree, *args) == 2
    assert errors(capsys) == ["quantlib_oracle: $: QuantLib is not installed"]


@pytest.mark.parametrize("args", [LIVE, WRITE])
def test_another_version_cannot_run(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, args: Any
) -> None:
    install(monkeypatch, version="1.44")
    assert run(tree, *args) == 2
    assert errors(capsys) == [f"quantlib_oracle: $: QuantLib is 1.44, not {VERSION}"]


def test_live(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch)
    assert run(tree, *LIVE) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:8] == [
        f"{UNIVERSE}: the same bytes from QuantLib {VERSION}",
        f"{QUANTLIB_GRID}: the same bytes from QuantLib {VERSION}",
        f"{QUANTLIB_SCHEDULES}: the same bytes from QuantLib {VERSION}",
        f"{QUANTLIB_ICMA}: the same bytes from QuantLib {VERSION}",
        f"{QUANTLIB_BUSINESS_DAYS}: the same bytes from QuantLib {VERSION}",
        f"{QUANTLIB_ROLLS}: the same bytes from QuantLib {VERSION}",
        f"{QUANTLIB_ADJUSTED}: the same bytes from QuantLib {VERSION}",
        "random pairs: 300, random schedules: 200, random ACT/ACT ICMA periods: 250, "
        "random business days: 150, random adjusted schedules: 100, seed 5",
    ]
    assert lines[-1].endswith(" 100 random adjusted schedules, 7128 rolls)")


def test_every_live_comparison_goes_through_main(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stand-in that is wrong everywhere, and committed files that all differ."""
    module = install(monkeypatch)
    fraction, advance, is_imm = Counter.yearFraction, Holidays.advance, module.IMM.isIMMdate

    class Late(Schedule):
        def __iter__(self) -> Iterator[Day]:
            return (Day(day + timedelta(days=1)) for day in self.days)

    monkeypatch.setattr(module, "Schedule", Late)
    monkeypatch.setattr(Counter, "yearFraction", lambda *given: fraction(*given) + 1)
    monkeypatch.setattr(
        Holidays, "advance", lambda *given: Day(advance(*given).value + timedelta(days=1))
    )
    monkeypatch.setattr(module.IMM, "isIMMdate", lambda day, main: not is_imm(day, main))
    edit(tree, UNIVERSE, lambda d: d["codes"].pop())
    assert run(tree, *LIVE) == 1
    found = errors(capsys)
    for name in FILES:
        assert f"{name}: $: is not what QuantLib {VERSION} gives" in found
    moves = [f"{','.join(m.values())}, {step} steps" for m, step in random_moves(CLOSED, 150, SEED)]
    drawn = {
        "schedules": [",".join(case.values()) for case in random_cases(200, SEED)],
        "icma": [",".join(accrual.values()) for accrual in random_accruals(250, SEED)],
        "business days": moves,
        "adjusted": [",".join(plan.values()) for plan in random_plans(CLOSED, 100, SEED)],
        "rolls": ["IMM, 2150-03"],
        "day counts": [f"ACT/364, {d1} to {d2}" for d1, d2 in random_pairs(300, SEED)],
    }
    shown = {line.removeprefix("QuantLib: ").partition(": ")[0] for line in found}
    assert [kind for kind, texts in drawn.items() if not shown & {*texts}] == []


def test_live_draws_and_prints_a_seed(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch)
    # The files do not depend on the seed, and test_live compares them.
    monkeypatch.setattr(quantlib_oracle, "rebuild", lambda library, *rest: {UNIVERSE: UNCHANGED})
    seeds = set()
    for _ in range(3):
        kinds = ("--pairs", "--schedules", "--icma", "--business-days", "--adjusted")
        assert run(tree, "--check-live", *(part for kind in kinds for part in (kind, "1"))) == 0
        seeds.add(capsys.readouterr().out.splitlines()[1])
    assert len(seeds) == 3


def test_live_notices_a_file_that_quantlib_does_not_give(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch)
    edit_grid(tree, lambda lines: lines.pop())
    assert compare(tree, "live grid") == 1
    assert errors(capsys) == [f"{QUANTLIB_GRID}: $: is not what QuantLib {VERSION} gives"]


@pytest.mark.parametrize("method", ["dayCount", "yearFraction"])
def test_live_notices_a_difference_on_a_random_pair(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    module = install(monkeypatch)
    original = getattr(Counter, method)

    def wrong(self: Counter, d1: date, d2: date) -> Any:
        off = 0 if (d1, d2) in set_of_pairs else 1
        return original(self, d1, d2) + off

    set_of_pairs = set(grid_pairs())
    monkeypatch.setattr(module.Actual364, method, wrong, raising=False)
    assert compare(tree, "live day counts") == 1
    lines = errors(capsys)
    assert len(lines) == 300 and all(line.startswith("QuantLib: ACT/364, ") for line in lines)


def test_two_writes_give_the_committed_bytes(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch)
    names = [*FILES, *(meta_name(name) for name in FILES)]
    for _ in range(2):
        for name in names:
            (tree / name).unlink()
        assert run(tree, *WRITE) == 0
        assert [(tree / n).read_bytes() for n in names] == [(ROOT / n).read_bytes() for n in names]


@pytest.mark.parametrize("args", [LIVE, WRITE])
@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda m: setattr(m, "Actual999", type("Actual999", (Counter,), {})),
            "QuantLib: Actual999: is not in COUNTERS",
        ),
        (
            lambda m: delattr(m, "Thirty365"),
            "QuantLib: Thirty365: is in COUNTERS, but not in QuantLib",
        ),
        (
            lambda m: setattr(m.Thirty360, "Lunar", 9),
            "QuantLib: Thirty360.Lunar: is not in COUNTERS",
        ),
        (
            lambda m: delattr(m.ActualActual, "Euro"),
            "QuantLib: ActualActual.Euro: is not in QuantLib",
        ),
    ],
)
def test_day_counter_that_the_table_does_not_name(
    tree: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    args: Any,
    change: Edit,
    message: str,
) -> None:
    change(install(monkeypatch))
    before = (tree / UNIVERSE).read_bytes()
    assert run(tree, *args) == 1
    assert errors(capsys) == [message]
    assert (tree / UNIVERSE).read_bytes() == before


def test_random_pairs() -> None:
    pairs = list(random_pairs(2000, 1))
    assert pairs == list(random_pairs(2000, 1)) != list(random_pairs(2000, 2))
    assert all(date(1901, 1, 1) <= d1 <= d2 <= LATER for d1, d2 in pairs)
    short = sum((d2 - d1).days <= 5 * 366 + 3 for d1, d2 in pairs)
    assert 1000 < short < 1400


@pytest.mark.parametrize(
    "args",
    [
        ["--check", "--write"],
        ["--write"],
        ["--write", "--date", "today"],
        ["--check", "--date", "2026-01-01"],
        ["--check", "--seed", "1"],
        ["--check", "--schedules", "1"],
        ["--check", "--icma", "1"],
        ["--check", "--business-days", "1"],
        ["--check-live", "--business-days", "0"],
        ["--check-live", "--icma", "0"],
        ["--check-live", "--schedules", "0"],
        ["--check-live", "--pairs", "0"],
        ["--check-live", "--pairs", "many"],
    ],
)
def test_bad_arguments_exit_2(tree: Path, args: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        run(tree, *args)
    assert caught.value.code == 2


def test_a_mode_is_required() -> None:
    with pytest.raises(SystemExit) as caught:
        main([])
    assert caught.value.code == 2


# --- schedules


def test_the_schedule_grid_covers_what_it_should() -> None:
    cases = schedule_cases()
    assert cases == sorted(set(cases), key=lambda case: case.values())
    assert 1000 < len(cases) < 2000
    assert (ROOT / QUANTLIB_SCHEDULES).stat().st_size < 400_000
    assert {case.unit for case in cases} == {"day", "week", "month", "year"}
    assert {case.multiplier for case in cases if case.unit == "month"} == {1, 2, 3, 6, 12}
    for unit in ("month", "year"):
        found = {(case.stub, case.end_of_month) for case in cases if case.unit == unit}
        assert found == {(stub, keep) for stub in ("", *STUBS) for keep in (False, True)}
    assert any(all(case.inner()) for case in cases)
    for stub in ("", *STUBS):
        anchors = {
            case.termination.day if stub.endswith("Initial") else case.effective.day
            for case in cases
            if case.stub == stub
        }
        assert {28, 29, 30, 31} <= anchors, stub
    for year in (1904, 2000, 2024, 2100):
        february = date(year, 2, 28)
        assert any(case.effective < february < case.termination for case in cases)


def test_no_input_of_a_schedule_comes_from_the_engine() -> None:
    """The engine is called in one place, and its answer only goes into the comparison."""
    text = (ROOT / "tools/quantlib_oracle.py").read_text(encoding="utf-8")
    calls = [
        node.func.id
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]
    assert (calls.count("schedule"), calls.count("shift")) == (1, 0)
    assert calls.count("periods_per_year") == 1


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda line: line.replace(" 1903-02-28 ", " 1903-02-27 "), "1902-02-28 1903-02-27 1904"),
        (lambda line: line.replace(" 1903-02-28 ", " "), "1902-02-28 1904-02-28"),
        (lambda line: line.rpartition(",")[0] + ",", " and the engine 1902-02-28 1903-02-28"),
    ],
)
def test_changed_schedule(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Callable[[str], str], message: str
) -> None:
    edit_grid(tree, lambda lines: lines.__setitem__(1, change(lines[1])), QUANTLIB_SCHEDULES)
    assert compare(tree, "schedules") == 1
    [line] = errors(capsys)
    assert line.startswith(f"{QUANTLIB_SCHEDULES}: line 2: QuantLib gives ") and message in line


@pytest.mark.parametrize(
    "change",
    [
        lambda lines: lines.pop(),
        lambda lines: lines.clear(),
        lambda lines: lines.__setitem__(2, lines[2].replace(",month,", ",year,")),
        lambda lines: lines.__setitem__(3, lines[3].rpartition(",")[0]),
        lambda lines: lines.__setitem__(0, lines[0].replace("stub", "odd")),
    ],
)
def test_schedules_of_another_shape(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Callable[[list[str]], Any]
) -> None:
    edit_grid(tree, change, QUANTLIB_SCHEDULES)
    assert compare(tree, "schedules") == 1
    message = f"{QUANTLIB_SCHEDULES}: $: does not have the columns and rows of this tool"
    assert errors(capsys) == [message]


def test_changed_stub_record(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def change(data: Any) -> None:
        data["records"]["stub"][0]["stub_period"]["length"] = "long"

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "schedules", "adjusted schedules") == 1
    lines = errors(capsys)
    # The schedules that are adjusted start from the same ones.
    files = f"{QUANTLIB_SCHEDULES}: line ", f"{QUANTLIB_ADJUSTED}: line "
    assert lines and all(line.startswith(files) for line in lines)
    assert all(any(line.startswith(file) for line in lines) for file in files)


def test_an_engine_that_refuses_is_a_difference(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def change(data: Any) -> None:
        data["records"]["stub"][0]["stub_period"]["length"] = "odd"

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "schedules") == 1
    assert "and the engine an error (odd)" in errors(capsys)[0]


@pytest.mark.parametrize(
    ("concept", "index", "named"),
    [("frequency", 0, "frequency day"), ("stub", 1, "stub LongInitial")],
)
def test_frequency_or_stub_without_a_record(
    tree: Path, capsys: pytest.CaptureFixture[str], concept: str, index: int, named: str
) -> None:
    edit(tree, CONVENTIONS, lambda d: d["records"][concept].pop(index))
    assert compare(tree, "schedules") == 1
    lines = errors(capsys)
    assert lines[0] == f"{CONVENTIONS}: {named}: is compared, but has no record"


def test_stub_that_nobody_compares(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def change(data: Any) -> None:
        stubs = data["records"]["stub"]
        stubs.append({**stubs[0], "id": "NEW"})

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "schedules") == 1
    assert errors(capsys) == [f"{CONVENTIONS}: stub NEW: is not compared"]


def test_live_notices_a_different_random_schedule(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    module = install(monkeypatch)
    known = {(case.effective, case.termination) for case in schedule_cases()}

    class Wrong(Schedule):
        def __init__(self, *arguments: Any) -> None:
            super().__init__(*arguments)
            if arguments[:2] not in known and isinstance(arguments[3], NoCalendar):
                self.days[0] = date(1901, 1, 1)

    module.Schedule = Wrong
    assert compare(tree, "live schedules") == 1
    lines = errors(capsys)
    assert len(lines) == 200
    assert all(line.startswith("QuantLib: ") and " gives 1901-01-01 " in line for line in lines)


def test_random_schedules() -> None:
    cases = list(random_cases(3000, 1))
    assert cases == list(random_cases(3000, 1)) != list(random_cases(3000, 2))
    assert {case.stub for case in cases} == {"", *STUBS}
    assert {case.unit for case in cases} == {"day", "week", "month", "year"}
    inner = {tuple(day is not None for day in case.inner()) for case in cases}
    assert inner == {(False, False), (False, True), (True, False), (True, True)}
    assert sum(case.end_of_month for case in cases) > 100
    near = sum(moved(case.effective, 4, "day", False).day <= 4 for case in cases)
    assert near > 1000


# --- ACT/ACT ICMA


def test_the_icma_rows_cover_what_they_should() -> None:
    cases, accruals = icma_cases(), icma_accruals()
    assert cases == sorted(set(cases), key=lambda case: case.values())
    assert 1400 < len(accruals) < 1800
    assert (ROOT / QUANTLIB_ICMA).stat().st_size < 400_000
    assert {case.unit for case in cases} == {"month"}
    for count in ICMA_MONTHS:
        found = {(case.stub, case.end_of_month) for case in cases if case.multiplier == count}
        assert found == {(stub, keep) for stub in ("", *STUBS) for keep in (False, True)}
    for stub in STUBS:
        anchors = {
            (case.termination if stub.endswith("Initial") else case.effective).day
            for case in cases
            if case.stub == stub
        }
        assert anchors == {28, 29, 30, 31}, stub
    both = [case for case in cases if all(case.inner())]
    for year in (1904, 2000, 2024, 2100):
        assert any((case.first_regular_start or LATER).year == year for case in both)
    kinds = {(len(odd_periods(case)), bool(case.stub)) for case in cases}
    assert kinds == {(0, False), (1, True), (2, False)}
    # An odd period of 75 days, over three regular ones of a month.
    assert any(case.multiplier == 1 and case.length() > 150 for case in both)


def test_the_icma_rows_hold_the_case_that_depends_on_the_anchor() -> None:
    """An odd period that ends on 28 February, in a schedule counted back from 31 October."""
    [row] = [
        accrual
        for accrual in icma_accruals()
        if (accrual.start, accrual.end) == (date(2100, 1, 12), date(2100, 2, 28))
        and accrual.case.termination.day == 31
        and accrual.case.multiplier == 4
        and not accrual.case.end_of_month
    ]
    assert row.case.stub == "ShortInitial"


def test_changed_icma_fraction(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    lines = (ROOT / QUANTLIB_ICMA).read_text(encoding="utf-8").splitlines()
    start, _, value = lines[4].rpartition(",")
    edit_grid(tree, lambda found: found.__setitem__(4, f"{start},0.25"), QUANTLIB_ICMA)
    assert compare(tree, "icma") == 1
    [line] = errors(capsys)
    assert line.startswith(f"{QUANTLIB_ICMA}: line 5: QuantLib gives 0.25 and the engine ")
    assert float(value) != 0.25


@pytest.mark.parametrize(
    "change",
    [
        lambda lines: lines.pop(),
        lambda lines: lines.clear(),
        lambda lines: lines.__setitem__(3, lines[3].rpartition(",")[0]),
        lambda lines: lines.__setitem__(0, lines[0].replace("months", "month") + ",more"),
    ],
)
def test_icma_rows_of_another_shape(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Callable[[list[str]], Any]
) -> None:
    edit_grid(tree, change, QUANTLIB_ICMA)
    assert compare(tree, "icma") == 1
    assert errors(capsys) == [
        f"{QUANTLIB_ICMA}: $: does not have the columns and rows of this tool"
    ]


def test_an_icma_record_that_the_engine_refuses(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def change(data: Any) -> None:
        record(data, ICMA.record)["numerator"]["kind"] = "unit"

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "icma") == 1
    lines = errors(capsys)
    assert len(lines) == len(icma_accruals())
    assert "and the engine an error (period_length_times_frequency with unit)" in lines[0]


def test_live_notices_a_different_icma_fraction(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    module = install(monkeypatch)
    original = Counter.yearFraction
    known = {(accrual.start, accrual.end) for accrual in icma_accruals()}
    [strange] = [
        accrual
        for accrual in random_accruals(250, 5)
        if accrual.start < accrual.end and (accrual.start, accrual.end) not in known
    ][:1]

    def wrong(self: Counter, d1: date, d2: date, *regular: date) -> float:
        return original(self, d1, d2, *regular) + bool(regular and d1 == strange.start)

    monkeypatch.setattr(module.ActualActual, "yearFraction", wrong, raising=False)
    assert compare(tree, "live icma") == 1
    [line] = errors(capsys)
    assert line.startswith(f"QuantLib: {','.join(strange.values())}: gives ")
    assert " and the engine " in line


def test_random_accruals() -> None:
    accruals = list(random_accruals(2000, 1))
    assert accruals == list(random_accruals(2000, 1)) != list(random_accruals(2000, 2))
    cases = [accrual.case for accrual in accruals]
    assert {case.multiplier for case in cases} == {*ICMA_MONTHS}
    assert {case.stub for case in cases} == {"", *STUBS}
    assert {case.unit for case in cases} == {"month"}
    assert any(all(case.inner()) for case in cases)
    for accrual in accruals:
        assert accrual.case.effective <= accrual.start <= accrual.end <= accrual.case.termination
    near = sum(moved(accrual.start, 4, "day", False).day <= 4 for accrual in accruals)
    assert near > 800


# --- business days


def test_the_rows_of_business_days_cover_what_they_should() -> None:
    assert (ROOT / QUANTLIB_BUSINESS_DAYS).stat().st_size < 400_000
    groups = {(move.calendars, move.mode) for move in MOVES}
    names = ("EUTA", "NYFD", "GBLO", "JPTO")
    assert {group for group, _ in groups if len(group) == 1} == {(name,) for name in names}
    assert len({group for group, _ in groups if len(group) == 2}) == 6
    assert len(groups) == 4 + 2 * 6 + 2
    for name in names:
        days = {move.day for move in MOVES if move.calendars == (name,)}
        weekdays = {
            day
            for day in CLOSED.closed[name]
            if day.weekday() < 5 and 2026 <= day.year <= 2030 and CLOSED.leaves_room((name,), day)
        }
        assert weekdays and weekdays <= days
        for text in ("2027-07-31", "2027-08-01", "2027-03-25", "2027-03-30", "2060-10-31"):
            assert date.fromisoformat(text) in days
    assert {move.day.year for move in MOVES} == {*range(2026, 2061)}


def test_changed_business_day(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def change(lines: list[str]) -> None:
        assert lines[2] == "EUTA,all,2026-01-31,2,-1,-1,-1,-2,2,3,13"
        lines[2] = "EUTA,all,2026-01-31,2,2,-1,-1,-2,2,3,13"

    edit_grid(tree, change, QUANTLIB_BUSINESS_DAYS)
    assert compare(tree, "business days") == 1
    assert errors(capsys) == [
        f"{QUANTLIB_BUSINESS_DAYS}: line 3: QuantLib moves by 2, 2, -1, -1, -2, 2, 3, 13 and the "
        "engine by 2, -1, -1, -1, -2, 2, 3, 13"
    ]


@pytest.mark.parametrize(
    "change",
    [
        lambda lines: lines.pop(),
        lambda lines: lines.clear(),
        lambda lines: lines.insert(1, lines[1]),
        lambda lines: lines.__setitem__(0, lines[0].replace("add 10", "add 5")),
    ],
)
def test_business_days_of_another_shape(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Callable[[list[str]], Any]
) -> None:
    edit_grid(tree, change, QUANTLIB_BUSINESS_DAYS)
    assert compare(tree, "business days") == 1
    assert errors(capsys) == [
        f"{QUANTLIB_BUSINESS_DAYS}: $: does not have the columns and rows of this tool"
    ]


def test_every_business_day_record_is_compared_or_named(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def change(data: Any) -> None:
        data["records"]["business_day"].append({**record(data, "NONE"), "id": "NEW"})

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "business days") == 1
    lines = errors(capsys)
    assert f"{CONVENTIONS}: business_day NEW: is not compared" in lines
    assert all(reason for _, reason in BUSINESS_DAYS_NOT_COMPARED.values())


@pytest.mark.parametrize("name", [*BUSINESS_DAYS, *BUSINESS_DAYS_NOT_COMPARED])
def test_business_day_without_a_record(
    tree: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    def change(data: Any) -> None:
        data["records"]["business_day"].remove(record(data, name))

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "evidence", "business days", "adjusted schedules") == 1
    message = f"{CONVENTIONS}: business_day {name}: is compared, but has no record"
    assert errors(capsys) == [message]


@pytest.mark.parametrize(
    "change",
    [
        lambda entry: entry["special_openings"].append({"date": "2027-05-01"}),
        lambda entry: entry["weekend"].append(
            {**entry["weekend"][0], "effective_from": "2050-01-01"}
        ),
    ],
)
def test_what_quantlib_cannot_be_given_cannot_run(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Edit
) -> None:
    edit(tree, CALENDARS, lambda d: change(d["calendars"][0]))
    assert compare(tree, "calendars") == 2
    [line] = errors(capsys)
    assert line.startswith(f"{CALENDARS}: EUTA: has a special opening or a weekend that changes")


def test_live_notices_a_different_business_day(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch)
    known = {move.day for move in MOVES}
    [strange] = [
        (move, step) for move, step in random_moves(CLOSED, 150, 5) if move.day not in known
    ][:1]
    original = Holidays.advance

    def wrong(self: Holidays, day: date, count: int, unit: str) -> Day:
        there = original(self, day, count, unit)
        if (day, count) == (strange[0].day, strange[1]):
            return Day(there.value + timedelta(days=1))
        return there

    assert strange[1] not in STEPS or strange[0].day not in known
    monkeypatch.setattr(Holidays, "advance", wrong)
    assert compare(tree, "live business days") == 1
    [line] = errors(capsys)
    shown = ",".join(strange[0].values())
    assert line.startswith(f"QuantLib: {shown}, {strange[1]} steps: moves by ")


def test_random_moves() -> None:
    found = list(random_moves(CLOSED, 2000, 1))
    assert found == list(random_moves(CLOSED, 2000, 1)) != list(random_moves(CLOSED, 2000, 2))
    assert {len(move.calendars) for move, _ in found} == {1, 2, 3, 4}
    assert {name for move, _ in found for name in move.calendars} == CLOSED.closed.keys()
    assert {move.mode for move, _ in found} == {"all", "any"}
    assert {step for _, step in found} == {*range(-15, 16)} - {0}
    assert all(CLOSED.leaves_room(move.calendars, move.day) for move, _ in found)


# --- rolls and adjusted schedules


def test_the_rows_of_rolls() -> None:
    lines = (ROOT / QUANTLIB_ROLLS).read_text(encoding="utf-8").splitlines()
    assert lines[0] == "month,IMM,SFE"
    assert lines[1] == "2000-01,2000-01-19,2000-01-14"
    assert lines[-1] == "2099-12,2099-12-16,2099-12-11"
    assert len(lines) == 1 + 100 * 12


def test_the_rows_of_adjusted_schedules_cover_what_they_should() -> None:
    assert (ROOT / QUANTLIB_ADJUSTED).stat().st_size < 400_000
    assert 900 < len(PLANS) < 1200 and len({tuple(plan.values()) for plan in PLANS}) == len(PLANS)
    assert {plan.calendars for plan in PLANS} == {
        *(("EUTA",), ("NYFD",), ("GBLO",), ("JPTO",)),
        *(("EUTA", "NYFD"), ("GBLO", "JPTO")),
    }
    kinds = {(p.case.multiplier, p.case.stub, p.case.end_of_month, p.convention) for p in PLANS}
    stubs = ("", "ShortInitial", "ShortFinal")
    five = (*BUSINESS_DAYS, "NONE")
    assert kinds == {*product((1, 3, 6, 12), stubs, (True, False), five)}
    for plan in PLANS:
        assert all(CLOSED.leaves_room(plan.calendars, day) for day in ends_of(plan))


def ends_of(plan: Plan) -> tuple[date, date]:
    return plan.case.effective, plan.case.termination


def shorter(plan: Plan, dates: str) -> bool:
    """Whether a list has fewer dates than the schedule before it was adjusted."""
    case, count = plan.case, 1
    anchor, limit = ends_of(plan)[:: -1 if case.stub == "ShortInitial" else 1]
    sign = 1 if limit > anchor else -1

    def regular(number: int) -> date:
        return moved(anchor, sign * number * case.multiplier, "month", case.end_of_month)

    while (limit - regular(count)).days * sign > 0:
        count += 1
    return len(dates.split()) < count + 1


def test_some_rows_lose_a_date_and_the_engine_refuses_them() -> None:
    lines = (ROOT / QUANTLIB_ADJUSTED).read_text(encoding="utf-8").splitlines()[1:]
    dates = [line.rpartition(",")[2] for line in lines]
    lost = [plan for plan, listed in zip(PLANS, dates, strict=True) if shorter(plan, listed)]
    # On every group of calendars: two schedules when dates move forward, and one when back.
    assert len(lost) == 6 * (2 + 2 + 1 + 1)
    assert {plan.convention for plan in lost} == {*BUSINESS_DAYS}


def adjusted_line(convention: str, start: str) -> int:
    """The index, in the lines of the file, of the first schedule on EUTA that starts then."""
    return 1 + next(
        index
        for index, plan in enumerate(PLANS)
        if plan.calendars == ("EUTA",)
        and (plan.convention, str(plan.case.effective)) == (convention, start)
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # The list that lost a date gets it back, and loses another one.
        ("2027-08-09", "2027-08-08 2027-08-09"),
        ("2027-07-08 ", ""),
    ],
)
def test_a_refused_schedule_needs_the_right_shorter_list(
    tree: Path, capsys: pytest.CaptureFixture[str], old: str, new: str
) -> None:
    at = adjusted_line("FOLLOWING", "2027-05-08")

    def change(lines: list[str]) -> None:
        assert lines[at].endswith(",2027-05-10 2027-06-08 2027-07-08 2027-08-09")
        head, _, dates = lines[at].rpartition(",")
        lines[at] = f"{head},{dates.replace(old, new)}"

    edit_grid(tree, change, QUANTLIB_ADJUSTED)
    assert compare(tree, "adjusted schedules") == 1
    [line] = errors(capsys)
    assert line.startswith(f"{QUANTLIB_ADJUSTED}: line {at + 1}: QuantLib gives 2027-05-10 ")
    assert line.endswith(
        "and the engine an error (no day is left between 2027-08-08 and 2027-08-09: they move to "
        "2027-08-09 and 2027-08-09)"
    )


def test_changed_adjusted_schedule(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def change(lines: list[str]) -> None:
        lines[1] = lines[1].replace("2027-08-02", "2027-08-03")

    edit_grid(tree, change, QUANTLIB_ADJUSTED)
    assert compare(tree, "adjusted schedules") == 1
    [line] = errors(capsys)
    assert line.startswith(f"{QUANTLIB_ADJUSTED}: line 2: QuantLib gives 2027-02-01 ")


def test_a_date_that_is_missing_without_a_refusal(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The engine finds all dates apart, so a shorter list is a difference."""
    edit_grid(tree, lambda x: x.__setitem__(1, x[1].replace("2027-08-02 ", "")), QUANTLIB_ADJUSTED)
    assert compare(tree, "adjusted schedules") == 1
    assert len(errors(capsys)) == 1


def test_changed_roll(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    edit_grid(
        tree, lambda x: x.__setitem__(1, x[1].replace("2000-01-14", "2000-01-21")), QUANTLIB_ROLLS
    )
    assert compare(tree, "rolls") == 1
    assert errors(capsys) == [
        f"{QUANTLIB_ROLLS}: line 2: QuantLib gives 2000-01-19, 2000-01-21 and the engine "
        "2000-01-19, 2000-01-14"
    ]


@pytest.mark.parametrize("name", [QUANTLIB_ROLLS, QUANTLIB_ADJUSTED])
@pytest.mark.parametrize(
    "change",
    [
        lambda lines: lines.pop(),
        lambda lines: lines.clear(),
        lambda lines: lines.insert(1, lines[1]),
        lambda lines: lines.__setitem__(0, f"x{lines[0]}"),
    ],
)
def test_the_new_files_in_another_shape(
    tree: Path, capsys: pytest.CaptureFixture[str], name: str, change: Callable[[list[str]], Any]
) -> None:
    edit_grid(tree, change, name)
    part = "rolls" if name == QUANTLIB_ROLLS else "adjusted schedules"
    assert compare(tree, part) == 1
    assert errors(capsys) == [f"{name}: $: does not have the columns and rows of this tool"]


def test_every_roll_record_is_compared_or_named(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def change(data: Any) -> None:
        rolls = data["records"]["roll"]
        rolls.append({**rolls[0], "id": "NEW"})

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "rolls") == 1
    assert errors(capsys) == [f"{CONVENTIONS}: roll NEW: is not compared"]
    assert all(ROLLS_NOT_COMPARED.values())
    assert not ROLLS.keys() & ROLLS_NOT_COMPARED.keys()


def test_a_roll_without_a_record(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def change(data: Any) -> None:
        data["records"]["roll"].remove(record(data, "IMMNZD"))

    edit(tree, CONVENTIONS, change)
    assert compare(tree, "evidence", "rolls") == 1
    assert errors(capsys) == [f"{CONVENTIONS}: roll IMMNZD: is compared, but has no record"]


def test_live_notices_a_different_roll(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a month that the file does not have."""
    module = install(monkeypatch)
    original = module.IMM.isIMMdate
    strange = date(2150, 3, 17)
    monkeypatch.setattr(
        module.IMM, "isIMMdate", lambda day, main: day == strange or original(day, main)
    )
    assert compare(tree, "live rolls") == 1
    assert errors(capsys) == [
        "QuantLib: IMM, 2150-03: gives 2150-03-17 2150-03-18 and the engine 2150-03-18"
    ]


@pytest.mark.parametrize("lost", [False, True])
def test_live_notices_a_different_adjusted_schedule(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, lost: bool
) -> None:
    module = install(monkeypatch)
    committed = {tuple(plan.values()) for plan in PLANS}
    strange = next(
        plan
        for plan in random_plans(CLOSED, 100, 5)
        if tuple(plan.values()) not in committed and plan.convention == "NONE" and plan.case.stub
    )

    class Wrong(Schedule):
        def __init__(self, *arguments: Any) -> None:
            super().__init__(*arguments)
            if arguments[:2] == ends_of(strange):
                self.days = self.days[1:] if lost else [*self.days, self.days[-1] + timedelta(1)]

    monkeypatch.setattr(module, "Schedule", Wrong)
    assert compare(tree, "live adjusted schedules") == 1
    [line] = errors(capsys)
    assert line.startswith(f"QuantLib: {','.join(strange.values())}: gives ")


def test_another_error_of_quantlib_is_not_hidden(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = install(monkeypatch)

    def broken(*arguments: Any) -> None:
        raise RuntimeError("something else")

    monkeypatch.setattr(module, "Schedule", broken)
    with pytest.raises(RuntimeError, match="^something else$"):
        Library().adjusted(CLOSED, PLANS[0])


def test_a_schedule_with_a_single_day_left(monkeypatch: pytest.MonkeyPatch) -> None:
    """Saturday 8 May 2027 to the Sunday. QuantLib raises, and the engine refuses."""
    install(monkeypatch)
    weekend = date(2027, 5, 8), date(2027, 5, 9)
    plan = Plan(("EUTA",), "all", "FOLLOWING", Case(*weekend, 1, "month", "ShortFinal"))
    assert Library().adjusted(CLOSED, plan) == "2027-05-10"
    report = Report("test")
    engine = AdjustedSchedules(ROOT, Schedules(ROOT, report))
    assert engine.difference(plan, "2027-05-10") is None
    assert "no day is left" in str(engine.difference(plan, "2027-05-11"))
    too_long = Case(date(2027, 5, 8), date(2199, 1, 1), 12, "month", "ShortFinal")
    outside = replace(plan, case=too_long)
    assert "outside the range" in str(engine.difference(outside, ""))


def test_random_plans() -> None:
    found = list(random_plans(CLOSED, 2000, 1))
    assert found == list(random_plans(CLOSED, 2000, 1)) != list(random_plans(CLOSED, 2000, 2))
    assert {len(plan.calendars) for plan in found} == {1, 2, 3}
    assert {name for plan in found for name in plan.calendars} == CLOSED.closed.keys()
    assert {plan.mode for plan in found} == {"all", "any"}
    assert {plan.convention for plan in found} == {*BUSINESS_DAYS, "NONE"}
    assert {plan.case.stub for plan in found} == {"", "ShortInitial", "ShortFinal"}
    assert {plan.case.multiplier for plan in found} == {1, 3, 6, 12}
    assert {plan.case.end_of_month for plan in found} == {True, False}
    for plan in found:
        assert all(CLOSED.leaves_room(plan.calendars, day) for day in ends_of(plan))
