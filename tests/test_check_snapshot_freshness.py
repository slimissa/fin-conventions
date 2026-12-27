"""tools/check_snapshot_freshness.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from check_snapshot_freshness import main
from common import VENDORED_ELSEWHERE

ROOT = Path(__file__).resolve().parent.parent


def add(root: Path, name: str, meta: dict[str, Any]) -> None:
    path = root / "tools" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n", encoding="utf-8")
    path.with_name(f"{path.stem}.meta.json").write_text(
        json.dumps({"meta": meta}) + "\n", encoding="utf-8"
    )


def run(root: Path, today: str) -> int:
    return main(["--root", str(root), "--today", today])


@pytest.mark.parametrize(("today", "code"), [("2027-03-01", 0), ("2027-03-02", 1)])
def test_fails_only_after_review_by(tmp_path: Path, today: str, code: int) -> None:
    add(tmp_path, "a_snapshot.json", {"review_by": "2027-03-01"})
    assert run(tmp_path, today) == code


def test_reports_every_problem_in_every_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    add(tmp_path, "a_snapshot.json", {"review_by": "2026-01-01"})
    add(tmp_path, "b_snapshot.json", {})
    add(tmp_path, "fpml/c.json", {"review_by": "soon"})
    add(tmp_path, "fpml/d.json", {"review_by": "2026-01-01"})
    assert run(tmp_path, "2026-06-01") == 1
    out, err = capsys.readouterr()
    assert err.splitlines() == [
        "tools/a_snapshot.meta.json: $.meta.review_by: was 2026-01-01, and today is 2026-06-01",
        "tools/b_snapshot.meta.json: $.meta.review_by: is missing",
        "tools/fpml/c.meta.json: $.meta.review_by: 'soon' is not a YYYY-MM-DD date",
        "tools/fpml/d.meta.json: $.meta.review_by: was 2026-01-01, and today is 2026-06-01",
    ]
    assert out == "check_snapshot_freshness: FAILED (4 problem(s))\n"


def test_top_level_review_by_does_not_count(tmp_path: Path) -> None:
    add(tmp_path, "a_snapshot.json", {})
    (tmp_path / "tools/a_snapshot.meta.json").write_text(
        '{"review_by": "2027-03-01"}\n', encoding="utf-8"
    )
    assert run(tmp_path, "2026-06-01") == 1


@pytest.mark.parametrize(
    "name", ["b_snapshot.json", "b.schema.json", "fpml/b.json", "quantlib/b.json"]
)
def test_vendored_file_without_meta(
    tmp_path: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    add(tmp_path, "a_snapshot.json", {"review_by": "2027-03-01"})
    (tmp_path / "tools" / name).parent.mkdir(exist_ok=True)
    (tmp_path / "tools" / name).write_text("{}\n", encoding="utf-8")
    assert run(tmp_path, "2026-06-01") == 1
    assert f"tools/{name}: $: has no .meta.json file" in capsys.readouterr().err


def test_meta_without_its_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    add(tmp_path, "other/a.json", {"review_by": "2027-03-01"})
    assert run(tmp_path, "2026-06-01") == 0
    (tmp_path / "tools/other/a.json").unlink()
    assert run(tmp_path, "2026-06-01") == 1
    assert capsys.readouterr().err == (
        "tools/other/a.meta.json: $: describes tools/other/a.json, which does not exist\n"
    )


@pytest.mark.parametrize("name", VENDORED_ELSEWHERE)
def test_a_quantlib_grid_and_its_meta_need_each_other(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    grid, meta = tmp_path / name, tmp_path / VENDORED_ELSEWHERE[name]
    grid.parent.mkdir(parents=True)
    grid.write_text("d1,d2\n", encoding="utf-8")
    add(tmp_path, "a_snapshot.json", {"review_by": "2027-03-01"})
    assert run(tmp_path, "2026-06-01") == 1
    assert capsys.readouterr().err == f"{name}: $: has no .meta.json file\n"
    meta.parent.mkdir()
    meta.write_text('{"meta": {"review_by": "2027-03-01"}}\n', encoding="utf-8")
    assert run(tmp_path, "2026-06-01") == 0
    grid.unlink()
    assert run(tmp_path, "2026-06-01") == 1
    assert f"{VENDORED_ELSEWHERE[name]}: $: describes {name}" in capsys.readouterr().err


def test_nothing_to_check_cannot_run(tmp_path: Path) -> None:
    assert run(tmp_path, "2026-06-01") == 2


def test_bad_json_cannot_run(tmp_path: Path) -> None:
    add(tmp_path, "a_snapshot.json", {"review_by": "2027-03-01"})
    (tmp_path / "tools/a_snapshot.meta.json").write_text("{", encoding="utf-8")
    assert run(tmp_path, "2026-06-01") == 2


def test_bad_date_argument_exits_2(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as caught:
        run(tmp_path, "tomorrow")
    assert caught.value.code == 2


def test_repository_is_fresh_until_its_first_review_date() -> None:
    metas = [json.loads(p.read_text("utf-8")) for p in (ROOT / "tools").rglob("*.meta.json")]
    assert run(ROOT, min(meta["meta"]["review_by"] for meta in metas)) == 0
    assert run(ROOT, "9999-12-31") == 1
