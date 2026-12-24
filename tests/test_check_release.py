"""tools/check_release.py, on a small invented repository."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from check_release import CHANGELOG, CLAIMS, main
from common import LAYER_FILES
from repo_tree import read, write

ROOT = Path(__file__).resolve().parent.parent

CHANGES = """# Changelog

## [Unreleased]

### Added

- Something new.

## [1.0.0] - 2026-01-02

- The first release.
"""


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    (tmp_path / "VERSION").write_text("1.0.0\n", encoding="utf-8")
    for name in LAYER_FILES:
        write(tmp_path / name, {"meta": {"version": "1.0.0"}})
    (tmp_path / CHANGELOG).write_text(CHANGES, encoding="utf-8")
    (tmp_path / "a.txt").write_text("alpha\n", encoding="utf-8")
    claims = [{"file": "a.txt", "contains": "alpha"}, {"file": "a.txt", "absent": "beta"}]
    write(tmp_path / CLAIMS, {"1.0.0": claims[:1], "1.1.0": claims})
    return tmp_path


def run(tree: Path, *args: str) -> int:
    return main(["--root", str(tree), *args])


def replace(old: str, new: str) -> Callable[[Path], None]:
    def change(tree: Path) -> None:
        text = (tree / CHANGELOG).read_text(encoding="utf-8")
        assert old in text
        (tree / CHANGELOG).write_text(text.replace(old, new), encoding="utf-8")

    return change


def claims(version: str, value: Any) -> Callable[[Path], None]:
    return lambda tree: write(tree / CLAIMS, {**read(tree / CLAIMS), version: value})


def nothing_unreleased(tree: Path) -> None:
    """Make the tree the release itself: nothing changed since."""
    replace("### Added\n\n- Something new.\n", "")(tree)


def test_current_and_next_version_pass(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(tree) == 0
    assert run(tree, "--target", "1.1.0") == 0
    assert capsys.readouterr().out.splitlines() == [
        "check_release: OK (1.0.0, 1 claims checked when it was released)",
        "check_release: OK (1.0.0 can become 1.1.0, 2 claims)",
    ]


def test_claims_are_compared_while_the_tree_is_the_release(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    nothing_unreleased(tree)
    assert run(tree) == 0
    assert capsys.readouterr().out == "check_release: OK (1.0.0, 1 claims hold)\n"


def false_claim(tree: Path) -> None:
    (tree / "a.txt").write_text("gamma\n", encoding="utf-8")


def test_change_that_breaks_a_claim_needs_a_changelog_entry(tree: Path) -> None:
    false_claim(tree)
    assert run(tree) == 0
    nothing_unreleased(tree)
    assert run(tree) == 1


def test_headings_alone_do_not_count_as_an_entry(tree: Path) -> None:
    false_claim(tree)
    replace("- Something new.\n", "")(tree)
    assert run(tree) == 1


def test_claims_must_be_there_after_the_release_too(tree: Path) -> None:
    write(tree / CLAIMS, {"1.0.0": [{"file": "a.txt"}]})
    assert run(tree) == 1
    write(tree / CLAIMS, {})
    assert run(tree) == 1
    (tree / CLAIMS).write_text("{", encoding="utf-8")
    assert run(tree) == 2


def test_before_the_first_release_only_the_versions_count(tree: Path) -> None:
    (tree / "VERSION").write_text("0.0.0\n", encoding="utf-8")
    for name in LAYER_FILES:
        write(tree / name, {"meta": {"version": "0.0.0"}})
    (tree / CHANGELOG).unlink()
    (tree / CLAIMS).unlink()
    assert run(tree) == 0


CURRENT: dict[str, tuple[Callable[[Path], None], str]] = {
    "other_version_in_a_file": (
        lambda t: write(t / "markets.json", {"meta": {"version": "0.9.0"}}),
        "markets.json: $.meta.version: is 0.9.0, but VERSION is 1.0.0",
    ),
    "no_section": (replace("[1.0.0]", "[0.9.0]"), "CHANGELOG.md: [1.0.0]: appears 0 times, not once"),
    "two_sections": (
        replace("[Unreleased]", "[1.0.0] - 2026-01-01"),
        "CHANGELOG.md: [1.0.0]: appears 2 times, not once",
    ),
    "no_date": (
        replace(" - 2026-01-02", ""),
        "CHANGELOG.md: [1.0.0]: has no date, such as ' - 2027-01-31'",
    ),
    "impossible_date": (
        replace("2026-01-02", "2026-02-30"),
        "CHANGELOG.md: [1.0.0]: has no date, such as ' - 2027-01-31'",
    ),
    "claim_does_not_hold": (
        lambda t: false_claim(t),
        "tools/release_claims.json: $['1.0.0'][0]: a.txt does not contain 'alpha'",
    ),
    "no_claim": (claims("1.0.0", []), "tools/release_claims.json: $['1.0.0']: has no claim"),
}

TARGET: dict[str, tuple[Callable[[Path], None], str]] = {
    "nothing_unreleased": (
        replace("- Something new.\n", ""),
        "CHANGELOG.md: [Unreleased]: is empty",
    ),
    "no_unreleased_section": (
        replace("## [Unreleased]\n", ""),
        "CHANGELOG.md: [Unreleased]: appears 0 times, not once",
    ),
    "placeholder": (
        replace("Something", "TBD"),
        "CHANGELOG.md: [Unreleased]: holds the placeholder TBD",
    ),
    "target_has_a_section": (
        replace("[1.0.0]", "[1.1.0]"),
        "CHANGELOG.md: [1.1.0]: already exists",
    ),
    "no_claim": (claims("1.1.0", None), "tools/release_claims.json: $['1.1.0']: has no claim"),
    "absent_text_is_there": (
        lambda t: (t / "a.txt").write_text("alpha beta\n", encoding="utf-8"),
        "tools/release_claims.json: $['1.1.0'][1]: a.txt contains 'beta'",
    ),
    "claim_about_no_file": (
        claims("1.1.0", [{"file": "none.txt", "absent": "x"}]),
        "tools/release_claims.json: $['1.1.0'][0]: none.txt does not exist",
    ),
    "claim_with_both": (
        claims("1.1.0", [{"file": "a.txt", "absent": "x", "contains": "alpha"}]),
        "tools/release_claims.json: $['1.1.0'][0]: needs file, and either contains or absent, "
        "all texts",
    ),
    "empty_claim": (
        claims("1.1.0", [{"file": "a.txt", "contains": ""}]),
        "tools/release_claims.json: $['1.1.0'][0]: needs file, and either contains or absent, "
        "all texts",
    ),
}


@pytest.mark.parametrize("name", CURRENT)
def test_current_version_problem(
    tree: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    change, expected = CURRENT[name]
    if name != "two_sections":
        nothing_unreleased(tree)
    change(tree)
    assert run(tree) == 1
    assert capsys.readouterr().err.splitlines() == [expected]


@pytest.mark.parametrize("name", TARGET)
def test_target_problem(tree: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    change, expected = TARGET[name]
    change(tree)
    assert run(tree, "--target", "1.1.0") == 1
    assert capsys.readouterr().err.splitlines() == [expected]


@pytest.mark.parametrize("target", ["1.0.0", "0.9.9"])
def test_target_must_be_higher(
    tree: Path, capsys: pytest.CaptureFixture[str], target: str
) -> None:
    assert run(tree, "--target", target) == 1
    assert f"VERSION: $: is 1.0.0, and {target} is not higher" in capsys.readouterr().err


def test_versions_are_compared_as_numbers(tree: Path) -> None:
    write(tree / CLAIMS, {"1.10.0": [{"file": "a.txt", "contains": "alpha"}]})
    (tree / "VERSION").write_text("1.9.0\n", encoding="utf-8")
    for name in LAYER_FILES:
        write(tree / name, {"meta": {"version": "1.9.0"}})
    assert run(tree, "--target", "1.10.0") == 0


@pytest.mark.parametrize("name", ["VERSION", CHANGELOG, CLAIMS, "fixings.json"])
def test_missing_file_cannot_run(tree: Path, name: str) -> None:
    (tree / name).unlink()
    assert run(tree) == 2


def test_unreadable_version_cannot_run(tree: Path) -> None:
    (tree / "VERSION").write_text("one\n", encoding="utf-8")
    assert run(tree) == 2


def test_bad_target_exits_2(tree: Path) -> None:
    with pytest.raises(SystemExit) as caught:
        run(tree, "--target", "v1.1.0")
    assert caught.value.code == 2


def test_repository() -> None:
    assert main([]) == 0
    raw = (ROOT / CLAIMS).read_bytes()
    assert raw.decode() == json.dumps(json.loads(raw), indent=2, ensure_ascii=False) + "\n"
