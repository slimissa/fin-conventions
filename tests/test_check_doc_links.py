"""tools/check_doc_links.py, on small git repositories."""

from __future__ import annotations

from pathlib import Path

import pytest
from check_doc_links import anchors, links, main
from repo_tree import track

ROOT = Path(__file__).resolve().parent.parent
FENCE = "`" * 3

FILES: dict[str, bytes | str] = {
    "README.md": "# Read me\n",
    "docs/guide.md": "# Guide\n\n## Same\n\n## Same\n",
    "docs/with space (1).md": "# Spaced\n",
    "tools/run.py": "pass\n",
}


def run(root: Path) -> int:
    return main(["--root", str(root)])


def check(root: Path, text: str, name: str = "docs/page.md") -> int:
    # Git does not track an empty folder, so a link to this one is broken.
    (root / "empty").mkdir()
    track(root, {**FILES, name: text})
    return run(root)


@pytest.mark.parametrize(
    "link",
    [
        "[a](guide.md)",
        "[a](./guide.md)",
        "[a](../README.md)",
        "[a](/README.md)",
        "[a](../tools/run.py)",
        "[a](../tools/run.py#L10)",
        "[a](../tools)",
        "[a](../tools/)",
        "[a](/tools/)",
        "[a](../)",
        "[a](.)",
        "[a](guide.md?plain=1)",
        "[a](guide.md#guide)",
        "[a](guide.md#same)",
        "[a](guide.md#same-1)",
        '[a](guide.md "A title")',
        "[a](<guide.md>)",
        "[a](<with space (1).md>)",
        "[a](with%20space%20(1).md)",
        "[`code`](guide.md)",
        "![image](guide.md)",
        "[a][ref]\n\n[ref]: guide.md#guide",
        '<a href="guide.md">a</a>',
        "[a](#page)\n\n# Page",
        "[a](https://example.org/none.md)",
        "[a](mailto:nobody@example.org)",
        "[a](//example.org/none.md)",
        "<https://example.org/none.md>",
        "`[a](none.md)`",
        "``[a](none.md) ` still code``",
        f"{FENCE}\n[a](none.md)\n{FENCE}",
        f"- item\n\n  {FENCE}text\n  [a](none.md)\n  {FENCE}",
        "~~~\n[a](none.md)\n```\n[b](none.md)\n~~~",
        "text\n\n    [a](none.md)\n\n    [b](none.md)",
        "<!-- [a](none.md)\n[b](none.md) -->",
        "\\[a\\](none.md)",
        "no links at all",
    ],
)
def test_good_link_passes(tmp_path: Path, link: str) -> None:
    assert check(tmp_path, f"{link}\n") == 0


@pytest.mark.parametrize(
    ("link", "message"),
    [
        ("[a](none.md)", "none.md points to no tracked file"),
        ("[a](Guide.md)", "Guide.md points to no tracked file"),
        ("[a](docs/guide.md)", "docs/guide.md points to no tracked file"),
        ("[a](../../README.md)", "../../README.md points to no tracked file"),
        ("[a](../tools#run)", "../tools#run names a heading of a folder"),
        ("[a](../tools/#run)", "../tools/#run names a heading of a folder"),
        ("[a](../too)", "../too points to no tracked file"),
        ("[a](../empty/)", "../empty/ points to no tracked file"),
        ("[a](guide.md#none)", "guide.md#none names no heading of docs/guide.md"),
        ("[a](guide.md#same-2)", "guide.md#same-2 names no heading of docs/guide.md"),
        ("[a](guide.md#Guide)", "guide.md#Guide names no heading of docs/guide.md"),
        ("[a](#none)", "#none names no heading of docs/page.md"),
        ("![image](none.png)", "none.png points to no tracked file"),
        ("[a][ref]\n\n[ref]: none.md", "none.md points to no tracked file"),
        ('<img alt="x" src="none.png">', "none.png points to no tracked file"),
        ("- item\n\n    [a](none.md)", "none.md points to no tracked file"),
        (f"{FENCE}\ncode\n{FENCE}\n[a](none.md)", "none.md points to no tracked file"),
        ("a stray ` here\n\n[a](none.md)\n\nand ` there", "none.md points to no tracked file"),
    ],
)
def test_broken_link_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], link: str, message: str
) -> None:
    assert check(tmp_path, f"{link}\n") == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("docs/page.md: line ") and lines[0].endswith(f": {message}")


def test_every_broken_link_is_reported_with_its_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = f"[a](x.md) [b](y.md)\n\n{FENCE}\ncode\n{FENCE}\n\n[c](z.md)\n"
    assert check(tmp_path, text) == 1
    out, err = capsys.readouterr()
    assert [line.split(" points")[0] for line in err.splitlines()] == [
        "docs/page.md: line 1: x.md",
        "docs/page.md: line 1: y.md",
        "docs/page.md: line 7: z.md",
    ]
    assert out == "check_doc_links: FAILED (3 problem(s))\n"


def test_untracked_target_is_broken(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/draft.md").write_text("# Draft\n", encoding="utf-8")
    assert check(tmp_path, "[a](draft.md)\n") == 1


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("# Simple Title", "simple-title"),
        ("## D3: QLF inclusion, amended by DIR-001-A", "d3-qlf-inclusion-amended-by-dir-001-a"),
        ("## `tools/check.py` and `snake_case`", "toolscheckpy-and-snake_case"),
        ("## A & B", "a--b"),
        ("## Closed ##", "closed"),
        ("## [Linked](guide.md) text", "linked-text"),
        ("## **Bold** and _italic_ words", "bold-and-italic-words"),
        ("## Été à Kairouan", "été-à-kairouan"),
        ("## 1.2 What? Yes!", "12-what-yes"),
        ("Underlined\n==========", "underlined"),
        ("Underlined too\n---", "underlined-too"),
    ],
)
def test_anchor_follows_github(heading: str, anchor: str) -> None:
    assert anchors(f"{heading}\n") == {anchor}


def test_repeated_headings_get_the_next_free_number() -> None:
    assert anchors("# A\n# A\n# A-1\n# A\n") == {"a", "a-1", "a-1-1", "a-2"}


@pytest.mark.parametrize(
    "text",
    [
        f"{FENCE}\n# Comment\n{FENCE}\n",
        "text\n\n    # Comment\n",
        "#NoSpace\n",
        "text\n\n---\n",
        "| a |\n---\n",
        "- item\n---\n",
    ],
)
def test_what_is_not_a_heading(text: str) -> None:
    assert anchors(text) == set()


def test_links_give_the_line_and_destination() -> None:
    assert list(links("one\n[a](b.md)\n\n[c]: <d.md>\n")) == [(2, "b.md"), (4, "d.md")]


def test_outside_a_repository_cannot_run(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("ok\n", encoding="utf-8")
    assert run(tmp_path) == 2


@pytest.mark.parametrize("files", [{}, {"a.txt": "ok\n"}, {"a.md": b"\xff\n"}])
def test_nothing_readable_to_scan_cannot_run(
    tmp_path: Path, files: dict[str, bytes | str]
) -> None:
    track(tmp_path, files)
    assert run(tmp_path) == 2


def test_missing_tracked_file_cannot_run(tmp_path: Path) -> None:
    track(tmp_path, FILES)
    (tmp_path / "README.md").unlink()
    assert run(tmp_path) == 2


def test_repository_links_are_good() -> None:
    assert run(ROOT) == 0
