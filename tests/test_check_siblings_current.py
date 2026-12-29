"""tools/check_siblings_current.py, with invented tag lists and upstream files."""

from __future__ import annotations

import copy
import json
import subprocess
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import vendor_snapshots
from check_siblings_current import (
    ADOPT_WITHIN_DAYS,
    LIMIT,
    Upstream,
    day_of_tag,
    differences,
    listed_versions,
    main,
)
from common import CannotRun
from repo_tree import git, read, write
from validate import MIC_ALIAS_KEYS
from vendor_snapshots import SETTLEMENT_CALENDAR, SOURCES, Release

from fin_conventions.calendars import _EVIDENCE

NEW = "99.0.0"
# The day of a release of the tests, a day on which a change can still wait, and one on which it
# has waited for too long.
RELEASED, IN_TIME, LATE = "2027-01-10", "2027-01-20", "2027-03-01"
BY_NAME: dict[str, Release] = {source.name: source for source in SOURCES}


def upstream() -> dict[str, Any]:
    return {
        "iso4217": {
            "currencies": {
                "active": [{"code": "AAA", "classification": "fund"}, {"code": "BBB"}],
                "withdrawn": [],
            },
            "historical_non_iso": [],
            "non_iso": {},
        },
        "iso3166": {
            "countries": {
                "active": [{"alpha_2": "AA", "status": "officially-assigned"}],
                "withdrawn": [{"alpha_2": "AA", "status": "withdrawn"}],
            }
        },
        "iso10383": {"mics": [{"mic": "XAAA", "status": "ACTIVE"}]},
        "exchange_calendar": {"exchanges": [{"mic": "XAAA"}]},
        "settlement_calendar": {"calendars": [calendar("ZZ-ONE"), calendar("ZZ-TWO")]},
    }


def calendar(name: str) -> dict[str, Any]:
    """2 May 2050 is a Monday. The two closures after it are on a Sunday and on a Monday."""

    def day(text: str, status: str, evidence: str = "published") -> dict[str, Any]:
        return {"date": text, "status": status, "evidence": evidence, "name": "Invented"}

    return {
        "calendar_id": name,
        "note": "Invented.",
        "generation_range": ["2050-01-01", "2050-12-31"],
        "weekend": [{"effective_from": "2050-01-01", "weekend_days": [5, 6], "source": "s1"}],
        "closures": [
            day("2050-05-02", "closed"),
            day("2050-05-15", "closed", "unconfirmed"),
            day("2050-05-16", "closed", "tentative"),
        ],
        "ad_hoc_closures": [day("2050-05-03", "early_close")],
        "special_openings": [day("2050-05-07", "open")],
        "early_closes": [day("2050-05-04", "early_close")],
        "verification": {
            "class": "single_source",
            "coverage": {
                "sources": [{"from": "2050-01-01", "to": "2050-12-31", "evidence": "published"}]
            },
        },
    }


def content(name: str, version: str, data: Any) -> bytes:
    meta = {"version": version}
    if name == SETTLEMENT_CALENDAR.name:
        meta["format_version"] = data.get("format_version", "2.0.0")
    return json.dumps({"meta": meta, **data}).encode()


class Remote:
    """Invented registries. released holds the newer releases of each, by version."""

    def __init__(self) -> None:
        self.released: dict[str, dict[str, Any]] = {}
        self.days: dict[str, str] = {}
        self.fetched: list[str] = []
        self.dated: list[str] = []

    def tags(self, sibling: Release) -> str:
        names = ["v0.0.1", f"v{sibling.version}", "wrappers/go/v100.0.0", "v100.0.0-rc1"]
        for version in self.released.get(sibling.name, {}):
            names += [f"v{version}", f"v{version}^{{}}"]
        return "".join(f"{'0' * 40}\trefs/tags/{name}\n" for name in names)

    def fetch(self, url: str) -> bytes:
        self.fetched.append(url)
        for name, releases in self.released.items():
            for version, data in releases.items():
                if url == replace(BY_NAME[name], version=version).url and data is not None:
                    return content(name, version, data)
        raise CannotRun(f"{url}: $: cannot fetch the file")

    def tag_day(self, release: Release) -> date:
        self.dated.append(f"{release.repository} v{release.version}")
        return date.fromisoformat(self.days[release.version])

    def release(
        self,
        name: str,
        change: Callable[[Any], Any] = lambda data: None,
        version: str = NEW,
        day: str = RELEASED,
    ) -> None:
        data = upstream()[name]
        change(data)
        self.released.setdefault(name, {})[version] = data
        self.days[version] = day

    @property
    def upstream(self) -> Upstream:
        return Upstream(self.tags, self.fetch, self.tag_day)


@pytest.fixture
def remote() -> Remote:
    return Remote()


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A repository whose snapshots match upstream()."""
    data = upstream()
    files = {s.url: content(s.name, s.version, data[s.name]) for s in SOURCES}
    files.update({SETTLEMENT_CALENDAR.url_of(row): b"{}" for row, _ in SETTLEMENT_CALENDAR.rows})
    args = ["--root", str(tmp_path), "--write", "--date", "2026-01-02"]
    assert vendor_snapshots.main(args, fetch=files.__getitem__) == 0
    return tmp_path


def run(tree: Path, remote: Remote, today: str = LATE, *args: str) -> int:
    before = {p: p.read_bytes() for p in tree.rglob("*") if p.is_file()}
    code = main(["--root", str(tree), "--today", today, *args], remote.upstream)
    assert {p: p.read_bytes() for p in tree.rglob("*") if p.is_file()} == before
    return code


def test_current_pins_pass_without_a_download(tree: Path, remote: Remote) -> None:
    assert run(tree, remote) == 0
    assert remote.fetched == remote.dated == []


def test_new_release_with_the_same_codes_warns(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    remote.release("iso10383")
    capsys.readouterr()
    assert run(tree, remote) == 0
    out, err = capsys.readouterr()
    assert out.startswith(
        f"WARNING: iso10383 v{NEW} is out and has the same codes as the pinned "
        f"v{BY_NAME['iso10383'].version}; to update, change the pin"
    )
    assert err == ""


CHANGES: dict[str, tuple[str, Callable[[Any], Any], str]] = {
    "added": (
        "iso10383",
        lambda d: d["mics"].append({"mic": "XBBB", "status": "UPDATED"}),
        "added XBBB (UPDATED)",
    ),
    "removed": ("exchange_calendar", lambda d: d["exchanges"].clear(), "removed XAAA"),
    "status": (
        "iso10383",
        lambda d: d["mics"][0].update(status="EXPIRED"),
        "changed XAAA from ACTIVE to EXPIRED",
    ),
    "classification": (
        "iso4217",
        lambda d: d["currencies"]["active"][0].update(classification="circulating"),
        "changed AAA from active, fund to active, circulating",
    ),
    "one_of_two_entries": (
        "iso3166",
        lambda d: d["countries"]["active"].clear(),
        "changed AA from officially-assigned; withdrawn to withdrawn",
    ),
}


@pytest.mark.parametrize("name", CHANGES)
def test_different_codes_exit_1(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """After 30 days. Before that, the same line is on stdout."""
    registry, change, expected = CHANGES[name]
    remote.release(registry, change)
    capsys.readouterr()
    line = f"tools/{registry}_snapshot.json: $.codes: v{NEW} {expected}"
    assert run(tree, remote, IN_TIME) == 0
    out, err = capsys.readouterr()
    assert out.splitlines()[0] == line and err == ""
    assert run(tree, remote) == 1
    out, err = capsys.readouterr()
    assert err == f"{line}\n"
    assert "has 1 differences from the pinned" in out and "change the pin" in out


@pytest.mark.parametrize(("extra", "tail"), [(0, []), (3, ["has 3 more differences"])])
def test_long_lists_are_cut(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str], extra: int, tail: list[str]
) -> None:
    new = [{"mic": f"X{number:03}", "status": "ACTIVE"} for number in range(LIMIT + extra)]
    remote.release("iso10383", lambda d: d["mics"].extend(new))
    capsys.readouterr()
    assert run(tree, remote) == 1
    lines = [line.split(f"v{NEW} ")[1] for line in capsys.readouterr().err.splitlines()]
    assert lines == [f"added X{number:03} (ACTIVE)" for number in range(LIMIT)] + tail


def test_every_registry_is_checked(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    for registry, change, _ in (CHANGES["added"], CHANGES["classification"], CHANGES["removed"]):
        remote.release(registry, change)
    capsys.readouterr()
    assert run(tree, remote) == 1
    assert len(capsys.readouterr().err.splitlines()) == 3


def test_missing_pinned_tag_exits_1(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    listing = f"{'0' * 40}\trefs/tags/v0.0.1\n"
    assert main(["--root", str(tree)], Upstream(lambda sibling: listing)) == 1
    assert capsys.readouterr().err.count("is gone") == len(SOURCES)


def test_unknown_structure_cannot_run(tree: Path, remote: Remote) -> None:
    remote.release("iso10383", lambda d: d.pop("mics"))
    assert run(tree, remote) == 2


def test_failed_download_cannot_run(tree: Path, remote: Remote) -> None:
    remote.release("iso10383")
    remote.fetch = Remote().fetch  # type: ignore[method-assign]
    assert run(tree, remote) == 2


def test_registry_without_release_cannot_run(tree: Path) -> None:
    assert main(["--root", str(tree)], Upstream(lambda sibling: "")) == 2


def test_unreachable_registry_cannot_run(
    tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(command: list[str], **options: Any) -> None:
        assert command[:3] == ["git", "ls-remote", "--tags"]
        assert options["timeout"] == 60
        assert options["env"]["GIT_TERMINAL_PROMPT"] == "0"
        raise subprocess.CalledProcessError(128, command, stderr=b"fatal: no route\n")

    monkeypatch.setattr(subprocess, "run", fail)
    assert main(["--root", str(tree)]) == 2
    assert capsys.readouterr().err.count("fatal: no route") == len(SOURCES)


def test_missing_snapshot_cannot_run(tree: Path, remote: Remote) -> None:
    remote.release("iso10383")
    (tree / BY_NAME["iso10383"].snapshot).unlink()
    assert run(tree, remote) == 2


def test_versions_are_compared_as_numbers() -> None:
    names = ("v1.9.7", "v1.10.0", "v1.10.0^{}", "v2.0", "v3.0.0-rc1", "x/v4.0.0", "5.0.0")
    listing = "".join(f"{'a' * 40}\trefs/tags/{name}\n" for name in names)
    assert listed_versions(listing) == {(1, 9, 7), (1, 10, 0)}
    assert max(listed_versions(listing)) == (1, 10, 0)


# --- settlement-calendar: only what the engine answers counts

CALENDARS = SETTLEMENT_CALENDAR.name


def other_texts(data: Any) -> None:
    for entry in data["calendars"]:
        entry["note"] = "Another text."
        entry["verification"]["class"] = "dual_source"
        entry["weekend"][0]["source"] = "s2"
        entry["closures"][0]["name"] = "Another name"
        entry["early_closes"].clear()
        # Days that are closed anyway, as weekend days, and an early close more.
        entry["closures"].append({**entry["closures"][0], "date": "2050-05-08"})
        entry["closures"][1]["evidence"] = "published"
        entry["ad_hoc_closures"].append({**entry["ad_hoc_closures"][0], "date": "2050-05-04"})
    data["calendars"].reverse()


@pytest.mark.parametrize(
    ("change", "verdict"),
    [
        (other_texts, "gives the same answers as"),
        (
            lambda d: d["calendars"].extend([calendar("ZZ-NEW"), calendar("AA-NEW")]),
            "adds AA-NEW, ZZ-NEW, and gives the same answers as",
        ),
    ],
    ids=["texts", "calendars"],
)
def test_release_that_changes_no_answer_warns(
    tree: Path,
    remote: Remote,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[Any], Any],
    verdict: str,
) -> None:
    remote.release(CALENDARS, change)
    capsys.readouterr()
    assert run(tree, remote) == 0
    out, err = capsys.readouterr()
    pinned = SETTLEMENT_CALENDAR.version
    assert out.startswith(
        f"WARNING: settlement-calendar v{NEW} is out and {verdict} the pinned v{pinned}; to update"
    )
    assert err == ""


def one(data: Any) -> Any:
    return data["calendars"][0]


def until(calendar: Any, last: str) -> None:
    calendar["generation_range"][1] = last
    calendar["verification"]["coverage"]["sources"][0]["to"] = last


def longer(data: Any) -> None:
    """Without a weekend in the new year, so that all its days have the same change."""
    until(one(data), "2051-12-31")
    one(data)["weekend"].append({"effective_from": "2051-01-01", "weekend_days": []})


def split(first: str, last: str, evidence: str) -> Callable[[Any], None]:
    """Another evidence for a stretch of days, from first to last, in the middle of the range."""

    def change(data: Any) -> None:
        before = date.fromordinal(date.fromisoformat(first).toordinal() - 1).isoformat()
        after = date.fromordinal(date.fromisoformat(last).toordinal() + 1).isoformat()
        one(data)["verification"]["coverage"]["sources"] = [
            {"from": "2050-01-01", "to": before, "evidence": "published"},
            {"from": first, "to": last, "evidence": evidence},
            {"from": after, "to": "2050-12-31", "evidence": "published"},
        ]

    return change


ANSWERS: dict[str, tuple[Callable[[Any], Any], list[str]]] = {
    "longer_range": (longer, ["2051-01-01 to 2051-12-31 was refused, is open (published)"]),
    "shorter_range": (
        lambda d: until(one(d), "2050-12-28"),
        [
            "2050-12-29 to 2050-12-30 was open (published), is refused",
            "2050-12-31 was closed (published), is refused",
        ],
    ),
    "nothing_is_published": (
        split("2050-06-06", "2050-06-07", "unpublished"),
        ["2050-06-06 to 2050-06-07 was open (published), is refused"],
    ),
    "weekend": (
        lambda d: one(d)["weekend"].append(
            {"effective_from": "2050-12-19", "weekend_days": [4, 5]}
        ),
        [
            "2050-12-23 was open (published), is closed (published)",
            "2050-12-25 was closed (published), is open (published)",
            "2050-12-30 was open (published), is closed (published)",
        ],
    ),
    "weaker_evidence_of_open_days": (
        split("2050-06-07", "2050-06-08", "predicted"),
        ["2050-06-07 to 2050-06-08 was open (published), is open (predicted)"],
    ),
    "weaker_evidence_of_a_weekend_day_only": (
        split("2050-06-11", "2050-06-11", "rule_derived"),
        ["2050-06-11 was closed (published), is closed (rule_derived)"],
    ),
    "closure_that_is_gone": (
        lambda d: one(d)["closures"].pop(0),
        ["2050-05-02 was closed (published), is open (published)"],
    ),
    "new_closure": (
        lambda d: one(d)["closures"].append({**one(d)["closures"][0], "date": "2050-06-07"}),
        ["2050-06-07 was open (published), is closed (published)"],
    ),
    "stronger_evidence": (
        lambda d: one(d)["closures"][2].update(evidence="published"),
        ["2050-05-16 was closed (tentative), is closed (published)"],
    ),
    "weaker_evidence": (
        lambda d: one(d)["closures"][0].update(evidence="tentative"),
        ["2050-05-02 was closed (published), is closed (tentative)"],
    ),
    "early_close_that_closes": (
        lambda d: one(d)["ad_hoc_closures"][0].update(status="closed"),
        ["2050-05-03 was open (published), is closed (published)"],
    ),
    "special_opening": (
        lambda d: one(d)["special_openings"].clear(),
        ["2050-05-07 was open (published), is closed (published)"],
    ),
}


@pytest.mark.parametrize("name", ANSWERS)
def test_release_that_changes_an_answer(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    change, expected = ANSWERS[name]
    remote.release(CALENDARS, change)
    capsys.readouterr()
    where = f"{SETTLEMENT_CALENDAR.snapshot}: $.calendars: v{NEW} ZZ-ONE: "
    lines = [where + line for line in expected]
    assert run(tree, remote, IN_TIME) == 0
    out, err = capsys.readouterr()
    assert out.splitlines()[: len(lines)] == lines and err == ""
    assert f"TO ADOPT: settlement-calendar v{NEW} has {len(lines)} differences" in out
    assert run(tree, remote) == 1
    out, err = capsys.readouterr()
    assert err.splitlines() == lines
    assert "change the pin" in out and "WARNING" not in out


def test_two_ways_to_refuse_a_day_are_one_answer(tree: Path, remote: Remote) -> None:
    """Outside the range, and inside it without anything published."""

    def change(data: Any) -> None:
        one(data)["generation_range"][1] = "2051-12-31"
        spans = one(data)["verification"]["coverage"]["sources"]
        spans.append({"from": "2051-01-01", "to": "2051-12-31", "evidence": "unpublished"})

    remote.release(CALENDARS, change)
    assert run(tree, remote) == 0
    assert remote.dated == []


def test_calendar_that_is_gone_exits_1(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    remote.release(CALENDARS, lambda d: one(d).update(calendar_id="ZZ-NEW"))
    capsys.readouterr()
    assert run(tree, remote) == 1
    assert capsys.readouterr().err == (
        f"{SETTLEMENT_CALENDAR.snapshot}: $.calendars: v{NEW} removed the calendar ZZ-ONE\n"
    )


def test_long_lists_of_calendar_differences_are_cut(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    # Every second Tuesday is a run of its own.
    first = date(2050, 1, 4).toordinal()
    new = [
        {
            "date": date.fromordinal(first + 14 * index).isoformat(),
            "status": "closed",
            "evidence": "published",
        }
        for index in range(LIMIT + 3)
    ]
    remote.release(CALENDARS, lambda d: one(d)["closures"].extend(new))
    capsys.readouterr()
    assert run(tree, remote) == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == LIMIT + 1
    assert lines[-1].endswith(f"v{NEW} has 3 more differences")


@pytest.mark.parametrize("today", [RELEASED, LATE])
def test_what_cannot_be_used_fails_on_the_first_day(
    tree: Path, remote: Remote, today: str
) -> None:
    remote.release(CALENDARS, lambda d: one(d).update(calendar_id="ZZ-NEW"))
    assert run(tree, remote, today) == 1
    remote.release(CALENDARS, lambda d: d.update(format_version="3.0.0"))
    assert run(tree, remote, today) == 1
    remote.release(CALENDARS)
    assert run(tree, remote, today) == 0
    assert remote.dated == []


def test_release_in_another_format_exits_1(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    remote.release(CALENDARS, lambda d: d.update(format_version="3.0.0", calendars="other"))
    capsys.readouterr()
    assert run(tree, remote) == 1
    out, err = capsys.readouterr()
    url = replace(SETTLEMENT_CALENDAR, version=NEW).url
    message = "is '3.0.0', and the engine reads format 2 only"
    assert err == f"{url}: $.meta.format_version: {message}\n"
    assert "WARNING" not in out


def test_calendar_without_what_we_read_cannot_run(tree: Path, remote: Remote) -> None:
    remote.release(CALENDARS, lambda d: one(d).pop("closures"))
    assert run(tree, remote) == 2


def test_equal_lists_have_no_differences() -> None:
    codes = [{"mic": "XAAA", "status": "ACTIVE"}, {"mic": "XBBB", "status": "EXPIRED"}]
    assert differences(codes, list(reversed(copy.deepcopy(codes)))) == []


# --- how long a change can wait


def new_texts(data: Any) -> None:
    one(data)["note"] = "Another text."


def reopened(number: int) -> Callable[[Any], None]:
    """One of the closures is gone."""
    return lambda data: one(data)["closures"].pop(number)


V1, V2 = "98.0.0", "99.0.0"


@pytest.mark.parametrize(
    ("releases", "last_day_that_passes"),
    [
        ([(V1, reopened(0), "2027-01-10")], "2027-02-09"),
        ([(V1, new_texts, "2027-01-10"), (V2, reopened(0), "2027-02-20")], "2027-03-22"),
        ([(V1, reopened(0), "2027-01-10"), (V2, new_texts, "2027-02-05")], None),
        ([(V1, reopened(0), "2027-01-10"), (V2, reopened(2), "2027-02-05")], "2027-02-09"),
        (
            [
                (V1, lambda d: d.pop("calendars"), "2027-01-10"),
                (V2, reopened(0), "2027-02-05"),
            ],
            "2027-02-09",
        ),
        (
            [
                (V1, lambda d: d["calendars"].pop(0), "2027-01-10"),
                (V2, reopened(0), "2027-02-05"),
            ],
            "2027-02-09",
        ),
    ],
    ids=[
        "one change",
        "texts first",
        "taken back",
        "two changes",
        "unreadable on the way",
        "unusable on the way",
    ],
)
def test_the_first_release_with_a_change_starts_the_clock(
    tree: Path,
    remote: Remote,
    capsys: pytest.CaptureFixture[str],
    releases: list[tuple[str, Callable[[Any], Any], str]],
    last_day_that_passes: str | None,
) -> None:
    for version, change, day in releases:
        remote.release(CALENDARS, change, version, day)
    capsys.readouterr()
    if last_day_that_passes is None:
        assert run(tree, remote, "2199-12-31") == 0
        assert capsys.readouterr().out.startswith("WARNING: settlement-calendar v99.0.0 ")
        assert remote.dated == []
        return
    first_that_fails = date.fromordinal(date.fromisoformat(last_day_that_passes).toordinal() + 1)
    assert run(tree, remote, last_day_that_passes) == 0
    out, err = capsys.readouterr()
    assert f"so this check fails from {first_that_fails}; " in out and err == ""
    assert run(tree, remote, str(first_that_fails)) == 1
    out, err = capsys.readouterr()
    assert f"so this check fails since {first_that_fails}; " in out and err
    # Only one tag is asked for its day.
    assert len(set(remote.dated)) == 1
    assert ADOPT_WITHIN_DAYS == 30


def test_a_newest_release_that_cannot_be_read_cannot_run(tree: Path, remote: Remote) -> None:
    remote.release(CALENDARS, reopened(0), V1)
    remote.release(CALENDARS, version=V2)
    remote.released[CALENDARS][V2] = None
    assert run(tree, remote, IN_TIME) == 2


@pytest.mark.parametrize("today", [IN_TIME, LATE])
def test_a_failed_download_on_the_way_cannot_run(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str], today: str
) -> None:
    """It does not start the clock, and the workflow gets no answer, so the issue stays."""
    remote.release(CALENDARS, new_texts, V1, "2027-01-10")
    remote.release(CALENDARS, reopened(0), V2, "2027-02-20")
    remote.released[CALENDARS][V1] = None
    capsys.readouterr()
    assert output(tree, remote, today, 2) == ""
    out, err = capsys.readouterr()
    assert "cannot fetch the file" in err and "TO ADOPT" not in out
    assert remote.dated == []


def test_a_tag_without_a_day_cannot_run(tree: Path, remote: Remote) -> None:
    def fail(release: Release) -> date:
        raise CannotRun("no route")

    remote.release(CALENDARS, reopened(0))
    remote.tag_day = fail  # type: ignore[method-assign]
    assert run(tree, remote, IN_TIME) == 2


def test_each_registry_has_its_own_clock(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    registry, change, expected = CHANGES["added"]
    remote.release(registry, change, V1, "2027-01-10")
    remote.release(CALENDARS, reopened(0), V2, "2027-02-05")
    capsys.readouterr()
    assert run(tree, remote, "2027-02-10") == 1
    out, err = capsys.readouterr()
    assert err == f"tools/{registry}_snapshot.json: $.codes: v{V1} {expected}\n"
    assert "this check fails since 2027-02-10" in out
    assert "this check fails from 2027-03-08" in out


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ("2026-12-26T01:14:40+01:00", date(2026, 12, 26)),
        ("2026-12-26T00:07:49+01:00", date(2026, 12, 25)),
        ("2026-12-28T01:21:50+01:00", date(2026, 12, 28)),
        ("2026-12-28T23:30:00-05:00", date(2026, 12, 29)),
    ],
)
@pytest.mark.parametrize("annotated", [True, False])
def test_the_day_of_a_tag_is_in_utc(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
    expected: date,
    annotated: bool,
) -> None:
    """An annotated tag has a day of its own, and another one that of its commit."""
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.org")
    git(tmp_path, "config", "commit.gpgsign", "false")
    git(tmp_path, "config", "tag.gpgsign", "false")
    if annotated:
        monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T12:00:00+00:00")
    else:
        monkeypatch.setenv("GIT_COMMITTER_DATE", moment)
    git(tmp_path, "commit", "--quiet", "--allow-empty", "--message", "Release")
    monkeypatch.setenv("GIT_COMMITTER_DATE", moment)
    git(tmp_path, "tag", *(["--annotate", "--message", "One"] if annotated else []), "v1.2.3")
    before = git(tmp_path, "for-each-ref")
    assert day_of_tag(tmp_path.as_uri(), "v1.2.3") == expected
    assert git(tmp_path, "for-each-ref") == before
    with pytest.raises(CannotRun):
        day_of_tag(tmp_path.as_uri(), "v9.9.9")


def test_bad_day_exits_2(tree: Path) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--root", str(tree), "--today", "tomorrow"])
    assert caught.value.code == 2


# --- a release of this registry


def add_records(tree: Path, **more: Any) -> None:
    """Records that name XAAA and AAA, and an alias from XOLD, which is expired, to XAAA."""
    markets: dict[str, Any] = {
        "settlement_cycles": [{"mic": "XAAA"}],
        "currency_conventions": [{"currency": "AAA"}],
        "verdicts": {"settlement_cycles": [], "currency_conventions": []},
        **more,
    }
    alias = dict.fromkeys(MIC_ALIAS_KEYS, "Invented.")
    alias.update(exchange_calendar_mic="XOLD", iso10383_current_mic="XAAA")
    write(tree / "markets.json", markets)
    write(tree / "tools/mic_aliases.json", [alias])
    for name, code in (("iso10383", OLD), ("exchange_calendar", "XOLD")):
        snapshot = read(tree / BY_NAME[name].snapshot)
        snapshot["codes"].append(code)
        write(tree / BY_NAME[name].snapshot, snapshot)


OLD = {"mic": "XOLD", "status": "EXPIRED"}


def mics(*others: dict[str, str], status: str = "ACTIVE", old: Any = OLD) -> Any:
    """The MICs of a release: XAAA with a status, XOLD, and others."""
    listed = [{"mic": "XAAA", "status": status}] if status else []
    return lambda d: d.update(mics=[*listed, *([old] if old else []), *others])


def exchanges(*names: str) -> Any:
    return lambda d: d.update(exchanges=[{"mic": name} for name in names])


STOPS: dict[str, tuple[str, Callable[[Any], Any], str]] = {
    "currency_that_is_gone": (
        "iso4217",
        lambda d: d["currencies"]["active"].pop(0),
        "markets.json: $.currency_conventions[0].currency: AAA is not in the iso4217 snapshot",
    ),
    "mic_that_is_gone": (
        "iso10383",
        mics(status=""),
        "markets.json: $.settlement_cycles[0].mic: XAAA is not in the iso10383 snapshot",
    ),
    "mic_that_expires": (
        "iso10383",
        mics(status="EXPIRED"),
        "markets.json: $.settlement_cycles[0].mic: XAAA is EXPIRED in iso10383, so not in use",
    ),
    "alias_that_is_in_use_again": (
        "iso10383",
        mics(old={"mic": "XOLD", "status": "ACTIVE"}),
        "tools/mic_aliases.json: $[0].exchange_calendar_mic: unused: XOLD is ACTIVE in iso10383",
    ),
    "alias_that_exchange_calendar_drops": (
        "exchange_calendar",
        exchanges("XAAA"),
        "tools/mic_aliases.json: $[0].exchange_calendar_mic: unused: XOLD is not in the "
        "exchange-calendar snapshot",
    ),
}


@pytest.mark.parametrize("name", STOPS)
def test_a_code_that_a_record_names_stops_a_release(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    add_records(tree)
    registry, change, expected = STOPS[name]
    remote.release(registry, change)
    capsys.readouterr()
    assert release(tree, remote) == 1
    out, err = capsys.readouterr()
    assert f"{expected}, with v{NEW}" in err.splitlines()
    assert "DEFERRED" not in out and "change the pin" in out


def test_the_code_of_a_verdict_stops_a_release_too(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    verdicts = {"settlement_cycles": [], "currency_conventions": [{"currency": "AAA"}]}
    add_records(tree, currency_conventions=[], verdicts=verdicts)
    remote.release("iso4217", lambda d: d["currencies"]["active"].pop(0))
    capsys.readouterr()
    assert release(tree, remote) == 1
    assert "$.verdicts.currency_conventions[0].currency: AAA is not" in capsys.readouterr().err


def release(tree: Path, remote: Remote) -> int:
    """Without --today and --output, which the check of a release refuses."""
    code = main(["--root", str(tree), "--release"], remote.upstream)
    assert remote.dated == []
    return code


DEFERRED: dict[str, tuple[str, Callable[[Any], Any], str]] = {
    # ADR 0002: UPDATED is in use.
    "active_to_updated": ("iso10383", mics(status="UPDATED"), "1 code changed"),
    "codes_that_no_record_names": (
        "iso10383",
        mics({"mic": "XBBB", "status": "ACTIVE"}, {"mic": "XCCC", "status": "EXPIRED"}),
        "2 codes added",
    ),
    "a_currency_that_no_record_names": (
        "iso4217",
        lambda d: d["currencies"].update(
            active=[
                {"code": "AAA", "classification": "circulating"},
                {"code": "CCC"},
                {"code": "DDD"},
            ]
        ),
        "2 codes added, 1 code removed, 1 code changed",
    ),
    "a_country": ("iso3166", lambda d: d["countries"]["active"].clear(), "1 code changed"),
    "an_exchange_without_an_alias": (
        "exchange_calendar",
        exchanges("XAAA", "XOLD", "XNEW"),
        "1 code added",
    ),
    "stronger_evidence": (
        CALENDARS,
        ANSWERS["stronger_evidence"][0],
        "ZZ-ONE: stronger evidence for 1 day",
    ),
    "longer_range": (
        CALENDARS,
        longer,
        "ZZ-ONE: an answer that was refused for 365 days",
    ),
}


@pytest.mark.parametrize("name", DEFERRED)
def test_a_release_goes_on_and_says_what_it_defers(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    add_records(tree)
    registry, change, expected = DEFERRED[name]
    remote.release(registry, change)
    capsys.readouterr()
    assert release(tree, remote) == 0
    out, err = capsys.readouterr()
    lines = [line for line in out.splitlines() if line.startswith("DEFERRED")]
    assert lines == [f"DEFERRED: {BY_NAME[registry].repository} v{NEW}: {expected}"]
    assert err == ""


def two_kinds(data: Any) -> None:
    """An answer that is known better, a text of another calendar, and a new calendar."""
    ANSWERS["stronger_evidence"][0](data)
    data["calendars"][1]["note"] = "Another text."
    data["calendars"].append(calendar("ZZ-NEW"))


FILE_ONLY = "file-only, every answer is the same"


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d: None, f"{FILE_ONLY}: no calendar differs"),
        (other_texts, f"{FILE_ONLY}: ZZ-ONE, ZZ-TWO"),
        (lambda d: d["calendars"][1].update(note="Another."), f"{FILE_ONLY}: ZZ-TWO"),
        (
            lambda d: d["calendars"].append(calendar("ZZ-NEW")),
            f"{FILE_ONLY}: 1 new calendar",
        ),
        (
            lambda d: d["calendars"].extend([calendar("ZZ-NEW"), calendar("AA-NEW")]),
            f"{FILE_ONLY}: 2 new calendars",
        ),
        (two_kinds, "ZZ-ONE: stronger evidence for 1 day; file-only: ZZ-TWO, 1 new calendar"),
    ],
    ids=["version", "texts", "one text", "new calendar", "new calendars", "both kinds"],
)
def test_a_release_lists_a_file_that_changes_no_answer(
    tree: Path,
    remote: Remote,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[Any], Any],
    expected: str,
) -> None:
    """The file of settlement-calendar is shipped whole."""
    remote.release(CALENDARS, change)
    capsys.readouterr()
    assert release(tree, remote) == 0
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("DEFERRED")]
    assert lines == [f"DEFERRED: settlement-calendar v{NEW}: {expected}"]


@pytest.mark.parametrize("name", ["iso4217", "iso3166", "iso10383", "exchange_calendar"])
def test_the_same_codes_are_not_deferred(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Only the codes of these registries are shipped, so nothing differs."""
    remote.release(name)
    capsys.readouterr()
    assert release(tree, remote) == 0
    out = capsys.readouterr().out
    assert "WARNING: " in out and "DEFERRED" not in out


def test_the_daily_check_does_not_defer(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    remote.release(CALENDARS, other_texts)
    capsys.readouterr()
    assert run(tree, remote) == 0
    assert "DEFERRED" not in capsys.readouterr().out


WRONG_NOW = (
    "shorter_range",
    "nothing_is_published",
    "weekend",
    "weaker_evidence_of_open_days",
    "weaker_evidence_of_a_weekend_day_only",
    "closure_that_is_gone",
    "new_closure",
    "weaker_evidence",
    "early_close_that_closes",
    "special_opening",
)


def test_every_change_of_an_answer_is_judged() -> None:
    assert {*ANSWERS} == {*WRONG_NOW, "longer_range", "stronger_evidence"}


@pytest.mark.parametrize("name", WRONG_NOW)
def test_an_answer_that_is_changed_or_withdrawn_stops_a_release(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """In a calendar that no record names."""
    change, expected = ANSWERS[name]
    remote.release(CALENDARS, change)
    capsys.readouterr()
    assert release(tree, remote) == 1
    out, err = capsys.readouterr()
    where = f"{SETTLEMENT_CALENDAR.snapshot}: $.calendars: v{NEW} ZZ-ONE: "
    assert err.splitlines() == [where + line for line in expected]
    assert "DEFERRED" not in out


@pytest.mark.parametrize("was", _EVIDENCE)
@pytest.mark.parametrize("now", _EVIDENCE)
def test_every_step_of_the_evidence(tree: Path, remote: Remote, was: str, now: str) -> None:
    """The order is that of the engine."""
    name = SETTLEMENT_CALENDAR.snapshot
    committed = read(tree / name)
    one(committed)["closures"][0]["evidence"] = was
    write(tree / name, committed)
    remote.release(CALENDARS, lambda d: one(d)["closures"][0].update(evidence=now))
    assert release(tree, remote) == int(_EVIDENCE.index(now) > _EVIDENCE.index(was))


def test_one_change_that_stops_is_enough(
    tree: Path, remote: Remote, capsys: pytest.CaptureFixture[str]
) -> None:
    """The same release also has stronger evidence. Another registry is still deferred."""
    add_records(tree)

    def change(data: Any) -> None:
        one(data)["closures"][2]["evidence"] = "published"
        one(data)["closures"].pop(0)

    remote.release(CALENDARS, change)
    remote.release("iso3166", lambda d: d["countries"]["active"].clear())
    capsys.readouterr()
    assert release(tree, remote) == 1
    out, err = capsys.readouterr()
    [line] = err.splitlines()
    assert line.endswith("ZZ-ONE: 2050-05-02 was closed (published), is open (published)")
    assert [x for x in out.splitlines() if x.startswith("DEFERRED")] == [
        f"DEFERRED: iso3166 v{NEW}: 1 code changed"
    ]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda d: d["calendars"].pop(), 1),
        (lambda d: d.update(format_version="3.0.0"), 1),
        (lambda d: d["calendars"].clear(), 1),
        (lambda d: d.pop("calendars"), 2),
    ],
    ids=["calendar gone", "format", "all gone", "unreadable"],
)
def test_the_other_results_for_a_release(
    tree: Path,
    remote: Remote,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[Any], Any],
    code: int,
) -> None:
    remote.release(CALENDARS, change)
    capsys.readouterr()
    assert release(tree, remote) == code
    assert "DEFERRED" not in capsys.readouterr().out


def test_a_release_without_newer_siblings(tree: Path, remote: Remote) -> None:
    assert release(tree, remote) == 0
    assert remote.fetched == []


def test_a_release_when_a_pinned_tag_is_gone(tree: Path) -> None:
    listing = f"{'0' * 40}\trefs/tags/v0.0.1\n"
    assert main(["--root", str(tree), "--release"], Upstream(lambda sibling: listing)) == 1


@pytest.mark.parametrize("text", [None, "{}"])
def test_records_that_cannot_be_read_cannot_run(
    tree: Path, remote: Remote, text: str | None
) -> None:
    add_records(tree)
    (tree / "markets.json").unlink()
    if text is not None:
        (tree / "markets.json").write_text(text, encoding="utf-8")
    remote.release("iso10383", mics(status="UPDATED"))
    assert release(tree, remote) == 2


@pytest.mark.parametrize("more", [["--today", LATE], ["--output", "never"]])
def test_options_that_a_release_does_not_take(tree: Path, more: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--root", str(tree), "--release", *more])
    assert caught.value.code == 2


# --- the lines for the workflow


def output(tree: Path, remote: Remote, today: str, code: int) -> str:
    """What the check appends to a file that already has a line."""
    path = tree.parent / f"{tree.name}-output"
    path.write_text("before=1\n", encoding="utf-8")
    assert run(tree, remote, today, "--output", str(path)) == code
    text = path.read_text(encoding="utf-8")
    assert text.startswith("before=1\n")
    return text.removeprefix("before=1\n")


def test_output_without_anything_to_adopt(tree: Path, remote: Remote) -> None:
    remote.release("iso10383")
    assert output(tree, remote, LATE, 0) == "siblings_checked=true\nsiblings=\n"


def test_output_lists_what_is_to_adopt(tree: Path, remote: Remote) -> None:
    """The one that is due first comes first. The line is the same on every day."""
    remote.release("iso4217", CHANGES["classification"][1], "2.1.0", "2027-01-14")
    remote.release(CALENDARS, reopened(0), "0.6.0", "2027-01-10")
    remote.release("iso3166")
    expected = (
        "siblings_checked=true\n"
        "siblings=settlement-calendar v0.6.0 (fails from 2027-02-10); "
        "iso4217 v2.1.0 (fails from 2027-02-14)\n"
    )
    for today, code in (("2027-01-20", 0), ("2027-02-10", 1), ("2027-03-01", 1)):
        assert output(tree, remote, today, code) == expected


def test_output_has_no_text_from_upstream(tree: Path, remote: Remote) -> None:
    evil = "X\nsiblings_checked=$(id)"
    remote.release("iso10383", lambda d: d["mics"].append({"mic": evil, "status": evil}))
    assert output(tree, remote, IN_TIME, 0) == (
        f"siblings_checked=true\nsiblings=iso10383 v{NEW} (fails from 2027-02-10)\n"
    )


def test_output_of_a_release_that_cannot_be_used(tree: Path, remote: Remote) -> None:
    """The run is red at once. An earlier change does not wait any more, because of this one."""
    listed = "siblings_checked=true\nsiblings=settlement-calendar v{} ({})\n"
    remote.release(CALENDARS, reopened(0), V1)
    assert output(tree, remote, IN_TIME, 0) == listed.format(V1, "fails from 2027-02-10")
    remote.release(CALENDARS, lambda d: d["calendars"].pop(), V2)
    assert output(tree, remote, IN_TIME, 1) == listed.format(V2, "cannot be used")
    del remote.released[CALENDARS][V1]
    assert output(tree, remote, IN_TIME, 1) == listed.format(V2, "cannot be used")


def test_output_of_both_kinds(tree: Path, remote: Remote) -> None:
    """What cannot be used comes first, whatever the order of the registries and of the days."""
    remote.release("iso4217", CHANGES["classification"][1])
    remote.release(CALENDARS, lambda d: d.update(format_version="3.0.0"))
    assert output(tree, remote, IN_TIME, 1) == (
        f"siblings_checked=true\nsiblings=settlement-calendar v{NEW} (cannot be used); "
        f"iso4217 v{NEW} (fails from 2027-02-10)\n"
    )


def test_output_when_the_pinned_tag_is_gone(tree: Path, remote: Remote) -> None:
    """The pin is what cannot be used. A newer release can still be to adopt."""
    remote.release("iso4217", CHANGES["classification"][1])
    pinned = BY_NAME["iso4217"].version
    tags = remote.tags
    gone = f"{'0' * 40}\trefs/tags/v{pinned}\n"
    remote.tags = lambda sibling: (  # type: ignore[method-assign]
        tags(sibling).replace(gone, "") if sibling.name == "iso4217" else tags(sibling)
    )
    assert output(tree, remote, IN_TIME, 1) == (
        f"siblings_checked=true\nsiblings=iso4217 v{pinned} (cannot be used); "
        f"iso4217 v{NEW} (fails from 2027-02-10)\n"
    )


def test_no_output_when_a_registry_cannot_be_read(tree: Path, remote: Remote) -> None:
    remote.release("iso4217", CHANGES["classification"][1])
    remote.release("iso10383", lambda d: d.pop("mics"))
    assert output(tree, remote, LATE, 2) == ""


def test_output_that_cannot_be_written(tree: Path, remote: Remote) -> None:
    assert run(tree, remote, LATE, "--output", str(tree)) == 2
