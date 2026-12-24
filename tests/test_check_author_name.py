"""tools/check_author_name.py, on small git repositories."""

from __future__ import annotations

from pathlib import Path

import pytest
from check_author_name import ALLOWLIST, main
from repo_tree import track

ROOT = Path(__file__).resolve().parent.parent
MESSAGE = "holds a name that is not the author's public name"


def run(root: Path, *allowed: str) -> int:
    return main(["--root", str(root)], tuple((path, "a reason") for path in allowed))


@pytest.mark.parametrize(
    ("name", "text", "where"),
    [
        ("docs/a.md", "one\n**Owner:** LASS.\n", "line 2"),
        ("a.json", '{"by": "LASS"}\n', "line 1"),
        ("a.py", "# lass's file\n", "line 1"),
        ("a.txt", "Lass-1\n", "line 1"),
        ("notes/LASS.txt", "ok\n", "path"),
        ("notes/for-lass/a.txt", "ok\n", "path"),
    ],
)
def test_the_name_is_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str, text: str, where: str
) -> None:
    track(tmp_path, {name: text})
    assert run(tmp_path) == 1
    assert capsys.readouterr().err == f"{name}: {where}: {MESSAGE}\n"


def test_longer_words_pass(tmp_path: Path) -> None:
    text = "class glass LASSO lassitude CLASS_NAME LASS_x été_lass\n"
    track(tmp_path, {"glass/classes.md": text})
    assert run(tmp_path) == 0


def test_every_hit_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    track(tmp_path, {"lass.md": "LASS\nok\nLASS LASS\n", "b.md": "LASS\n"})
    assert run(tmp_path) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"b.md: line 1: {MESSAGE}",
        f"lass.md: path: {MESSAGE}",
        f"lass.md: line 1: {MESSAGE}",
        f"lass.md: line 3: {MESSAGE}",
    ]


def test_other_files_are_skipped_and_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {"a.bin": b"\0LASS", "b.txt": b"\xffLASS\n", "c.txt": "ok\n"}
    track(tmp_path, files)
    (tmp_path / "untracked.txt").write_text("LASS\n", encoding="utf-8")
    assert run(tmp_path) == 0
    assert "OK (1 text files checked, 2 other files skipped)" in capsys.readouterr().out


def test_path_of_a_skipped_file_counts(tmp_path: Path) -> None:
    track(tmp_path, {"LASS.bin": b"\0", "c.txt": "ok\n"})
    assert run(tmp_path) == 1


def test_allowlisted_file_passes(tmp_path: Path) -> None:
    track(tmp_path, {"a.md": "LASS\n"})
    assert run(tmp_path, "a.md") == 0


@pytest.mark.parametrize("stale", ["b.md", "gone.md"])
def test_stale_allowlist_entry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], stale: str
) -> None:
    track(tmp_path, {"a.md": "LASS\n", "b.md": "ok\n"})
    assert run(tmp_path, "a.md", stale) == 1
    message = f"{stale}: ALLOWLIST: no longer holds the name; remove the entry\n"
    assert capsys.readouterr().err == message


def test_what_cannot_run(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("ok\n", encoding="utf-8")
    assert run(tmp_path) == 2
    track(tmp_path, {})
    assert run(tmp_path) == 2
    track(tmp_path, {"b.md": "ok\n"})
    (tmp_path / "b.md").unlink()
    assert run(tmp_path) == 2


def test_repository() -> None:
    assert main(["--root", str(ROOT)]) == 0
    assert [path for path, _ in ALLOWLIST] == [
        "tools/check_author_name.py",
        "tests/test_check_author_name.py",
    ]
    assert all(reason for _, reason in ALLOWLIST)
