"""tools/check_recheck_dates.py."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from check_recheck_dates import main
from repo_tree import LAYERS, write


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for layer in LAYERS:
        write(tmp_path / f"{layer}.json", {})
    return tmp_path


def run(tree: Path, today: str) -> int:
    return main(["--root", str(tree), "--today", today])


def put(tree: Path, layer: str, value: Any) -> None:
    write(tree / f"{layer}.json", {"list": [{}, {"deep": {"recheck_date": value}}]})


WHERE = "$.list[1].deep.recheck_date"


@pytest.mark.parametrize("layer", LAYERS)
@pytest.mark.parametrize(
    ("today", "code"), [("2026-05-31", 0), ("2026-06-01", 0), ("2026-06-02", 1)]
)
def test_fails_only_after_the_date(tree: Path, layer: str, today: str, code: int) -> None:
    put(tree, layer, "2026-06-01")
    assert run(tree, today) == code


@pytest.mark.parametrize(
    ("today", "warning"),
    [
        ("2026-05-17", None),
        ("2026-05-18", "due in 14 days"),
        ("2026-06-01", "due in 0 days"),
        ("2026-06-02", None),
    ],
)
def test_warns_from_14_days_before(
    tree: Path, capsys: pytest.CaptureFixture[str], today: str, warning: str | None
) -> None:
    put(tree, "markets", "2026-06-01")
    run(tree, today)
    lines = [row for row in capsys.readouterr().out.splitlines() if row.startswith("WARNING")]
    expected = [f"WARNING: markets.json: {WHERE}: {warning}, on 2026-06-01"] if warning else []
    assert lines == expected


def test_prints_every_date_soonest_first(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    put(tree, "conventions", "2026-09-01")
    put(tree, "markets", "2026-02-01")
    put(tree, "fixings", "2026-01-01")
    assert run(tree, "2026-06-01") == 1
    out, err = capsys.readouterr()
    assert out.splitlines() == [
        f"2026-01-01 fixings.json: {WHERE}",
        f"2026-02-01 markets.json: {WHERE}",
        f"2026-09-01 conventions.json: {WHERE}",
        "check_recheck_dates: FAILED (2 problem(s))",
    ]
    assert err.splitlines() == [
        f"fixings.json: {WHERE}: was 2026-01-01, and today is 2026-06-01",
        f"markets.json: {WHERE}: was 2026-02-01, and today is 2026-06-01",
    ]


def test_no_date_is_a_pass(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(tree, "2026-06-01") == 0
    assert "OK (0 recheck dates" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["soon", "2026-02-30", None, 20260601])
def test_unreadable_date_exits_1(
    tree: Path, capsys: pytest.CaptureFixture[str], value: Any
) -> None:
    put(tree, "markets", value)
    assert run(tree, "2026-01-01") == 1
    assert f"markets.json: {WHERE}: {value!r} is not a" in capsys.readouterr().err


@pytest.mark.parametrize("layer", LAYERS)
def test_missing_or_bad_file_cannot_run(tree: Path, layer: str) -> None:
    (tree / f"{layer}.json").write_text("{", encoding="utf-8")
    assert run(tree, "2026-06-01") == 2
    (tree / f"{layer}.json").unlink()
    assert run(tree, "2026-06-01") == 2


def test_bad_date_argument_exits_2(tree: Path) -> None:
    with pytest.raises(SystemExit) as caught:
        run(tree, "tomorrow")
    assert caught.value.code == 2


def test_repository_dates_can_all_be_read() -> None:
    assert main(["--today", "0001-01-01"]) == 0
