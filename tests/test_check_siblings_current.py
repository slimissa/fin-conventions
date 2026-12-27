"""tools/check_siblings_current.py, with invented tag lists and upstream files."""

from __future__ import annotations

import copy
import json
import subprocess
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import vendor_snapshots
from check_siblings_current import LIMIT, differences, listed_versions, main
from common import CannotRun
from vendor_snapshots import SIBLINGS, Sibling

NEW = "99.0.0"
BY_NAME = {sibling.name: sibling for sibling in SIBLINGS}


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
    }


class Remote:
    """Invented registries. released holds the content of the newer release of each."""

    def __init__(self) -> None:
        self.released: dict[str, Any] = {}
        self.fetched: list[str] = []

    def tags(self, sibling: Sibling) -> str:
        names = ["v0.0.1", f"v{sibling.version}", "wrappers/go/v100.0.0", "v100.0.0-rc1"]
        if sibling.name in self.released:
            names += [f"v{NEW}", f"v{NEW}^{{}}"]
        return "".join(f"{'0' * 40}\trefs/tags/{name}\n" for name in names)

    def fetch(self, url: str) -> bytes:
        self.fetched.append(url)
        for name, data in self.released.items():
            if url == replace(BY_NAME[name], version=NEW).url:
                return json.dumps({"meta": {"version": NEW}, **data}).encode()
        raise CannotRun(f"{url}: $: cannot fetch the file")

    def release(self, name: str, change: Callable[[Any], Any] = lambda data: None) -> None:
        data = upstream()[name]
        change(data)
        self.released[name] = data


@pytest.fixture
def remote() -> Remote:
    return Remote()


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A repository whose snapshots match upstream()."""
    data = upstream()
    files = {
        s.url: json.dumps({"meta": {"version": s.version}, **data[s.name]}).encode()
        for s in SIBLINGS
    }
    args = ["--root", str(tmp_path), "--write", "--date", "2026-01-02"]
    assert vendor_snapshots.main(args, fetch=files.__getitem__) == 0
    return tmp_path


def run(tree: Path, remote: Remote) -> int:
    before = {p: p.read_bytes() for p in tree.rglob("*") if p.is_file()}
    code = main(["--root", str(tree)], list_tags=remote.tags, fetch=remote.fetch)
    assert {p: p.read_bytes() for p in tree.rglob("*") if p.is_file()} == before
    return code


def test_current_pins_pass_without_a_download(tree: Path, remote: Remote) -> None:
    assert run(tree, remote) == 0
    assert remote.fetched == []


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
    registry, change, expected = CHANGES[name]
    remote.release(registry, change)
    capsys.readouterr()
    assert run(tree, remote) == 1
    out, err = capsys.readouterr()
    assert err == f"tools/{registry}_snapshot.json: $.codes: v{NEW} {expected}\n"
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
    assert main(["--root", str(tree)], list_tags=lambda sibling: listing) == 1
    assert capsys.readouterr().err.count("is gone") == len(SIBLINGS)


def test_unknown_structure_cannot_run(tree: Path, remote: Remote) -> None:
    remote.release("iso10383", lambda d: d.pop("mics"))
    assert run(tree, remote) == 2


def test_failed_download_cannot_run(tree: Path, remote: Remote) -> None:
    remote.release("iso10383")
    remote.fetch = Remote().fetch  # type: ignore[method-assign]
    assert run(tree, remote) == 2


def test_registry_without_release_cannot_run(tree: Path) -> None:
    assert main(["--root", str(tree)], list_tags=lambda sibling: "") == 2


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
    assert capsys.readouterr().err.count("fatal: no route") == len(SIBLINGS)


def test_missing_snapshot_cannot_run(tree: Path, remote: Remote) -> None:
    remote.release("iso10383")
    (tree / BY_NAME["iso10383"].snapshot).unlink()
    assert run(tree, remote) == 2


def test_versions_are_compared_as_numbers() -> None:
    names = ("v1.9.7", "v1.10.0", "v1.10.0^{}", "v2.0", "v3.0.0-rc1", "x/v4.0.0", "5.0.0")
    listing = "".join(f"{'a' * 40}\trefs/tags/{name}\n" for name in names)
    assert listed_versions(listing) == {(1, 9, 7), (1, 10, 0)}
    assert max(listed_versions(listing)) == (1, 10, 0)


def test_equal_lists_have_no_differences() -> None:
    codes = [{"mic": "XAAA", "status": "ACTIVE"}, {"mic": "XBBB", "status": "EXPIRED"}]
    assert differences(codes, list(reversed(copy.deepcopy(codes)))) == []
