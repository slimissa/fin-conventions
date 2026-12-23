"""tools/bump_version.py, on a copy of this repository."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from bump_version import main
from common import LAYER_FILES
from repo_tree import copy_repository, git, read

TOUCHED = ["CHANGELOG.md", "VERSION", *sorted(LAYER_FILES)]


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return copy_repository(tmp_path / "repo")


def run(tree: Path, version: str = "9.8.7", day: str = "2031-01-02") -> int:
    return main(["--root", str(tree), "--version", version, "--date", day])


def test_only_the_version_changes(tree: Path) -> None:
    before = {name: (tree / name).read_text(encoding="utf-8") for name in TOUCHED}
    assert run(tree) == 0
    assert sorted(git(tree, "diff", "--name-only").splitlines()) == sorted(TOUCHED)
    assert git(tree, "ls-files", "--others") == ""
    assert (tree / "VERSION").read_bytes() == b"9.8.7\n"
    for name in LAYER_FILES:
        old = re.sub(r'"version": "[^"]+"', '"version": "9.8.7"', before[name], count=1)
        old = re.sub(r'"updated": "[^"]+"', '"updated": "2031-01-02"', old, count=1)
        assert (tree / name).read_text(encoding="utf-8") == old
        assert read(tree / name)["meta"]["version"] == "9.8.7"
    heading = "## [Unreleased]\n"
    assert (tree / "CHANGELOG.md").read_text(encoding="utf-8") == before["CHANGELOG.md"].replace(
        heading, f"{heading}\n## [9.8.7] - 2031-01-02\n"
    )


def refused(tree: Path, code: int, **options: str) -> None:
    before = git(tree, "status", "--porcelain")
    assert run(tree, **options) == code
    assert git(tree, "status", "--porcelain") == before


def test_version_must_be_higher(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(tree) == 0
    refused(tree, 1)
    refused(tree, 1, version="9.8.6")
    assert "VERSION: $: is 9.8.7, and 9.8.6 is not higher" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("name", "old", "new", "message"),
    [
        ("CHANGELOG.md", "## [Unreleased]\n", "", "[Unreleased]: is not there exactly once"),
        (
            "CHANGELOG.md",
            "## [Unreleased]\n",
            "## [Unreleased]\n\n## [Unreleased]\n",
            "[Unreleased]: is not there exactly once",
        ),
        (
            "CHANGELOG.md",
            "## [Unreleased]\n",
            "## [Unreleased]\n\n## [9.8.7] - 2026-01-01\n",
            "[9.8.7]: already exists",
        ),
        ("markets.json", '  "meta"', ' "meta"', "$: is not in its canonical layout"),
    ],
)
def test_unexpected_file_is_refused(
    tree: Path, capsys: pytest.CaptureFixture[str], name: str, old: str, new: str, message: str
) -> None:
    text = (tree / name).read_text(encoding="utf-8")
    assert old in text
    (tree / name).write_text(text.replace(old, new), encoding="utf-8")
    refused(tree, 1)
    assert f"{name}: {message}" in capsys.readouterr().err


@pytest.mark.parametrize("name", TOUCHED)
def test_missing_file_cannot_run(tree: Path, name: str) -> None:
    (tree / name).unlink()
    refused(tree, 2)
    assert not (tree / name).exists()


def test_bad_arguments_exit_2(tree: Path) -> None:
    for options in ({"version": "9.8"}, {"day": "2031-02-30"}):
        with pytest.raises(SystemExit) as caught:
            run(tree, **options)
        assert caught.value.code == 2
