"""tools/check_mojibake.py. Damaged text is built here, so that no tracked file holds any."""

from __future__ import annotations

from pathlib import Path

import pytest
from check_mojibake import main
from repo_tree import track

ROOT = Path(__file__).resolve().parent.parent

CHARACTERS = "é É ç ô ñ ü ° © – — ’ “ ” … → ├ ─ └ ✅ € 🎉"


def damage(text: str, encoding: str) -> str:
    """UTF-8 read in another encoding. cp1252 has no character for five bytes; Latin-1 has."""
    if encoding == "latin-1":
        return text.encode("utf-8").decode("latin-1")
    return "".join(
        bytes([byte]).decode("latin-1" if byte in (0x81, 0x8D, 0x8F, 0x90, 0x9D) else "cp1252")
        for byte in text.encode("utf-8")
    )


def run(root: Path) -> int:
    return main(["--root", str(root)])


@pytest.mark.parametrize("encoding", ["latin-1", "cp1252"])
@pytest.mark.parametrize("character", CHARACTERS.split())
def test_damaged_character_is_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], character: str, encoding: str
) -> None:
    text = f"clean line\nword{damage(character, encoding)}word\n"
    track(tmp_path, {"docs/a.md": text})
    assert run(tmp_path) == 1
    assert capsys.readouterr().err.startswith("docs/a.md: line 2: ")


def test_clean_text_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = f"{CHARACTERS}\nChâteau, âme, São Paulo, ÅÄÖ, « été », Đà Nẵng, 東京\n"
    track(tmp_path, {"a.txt": text, "no_suffix": text})
    assert run(tmp_path) == 0
    assert capsys.readouterr().out == "check_mojibake: OK (2 text files)\n"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"ok\nbad \xe9 byte\n", "line 2: is not UTF-8 (byte 0xe9)"),
        ("ok\n\ufffd\n".encode(), "line 2: the replacement character U+FFFD: '\\ufffd'"),
        ("a\u0085b\n".encode(), "line 1: a C1 control character: '\\x85'"),
    ],
)
def test_other_damage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], raw: bytes, message: str
) -> None:
    track(tmp_path, {"a.json": raw})
    assert run(tmp_path) == 1
    assert capsys.readouterr().err == f"a.json: {message}\n"


def test_every_file_and_every_hit_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = damage("é", "latin-1")
    track(tmp_path, {"Makefile": f"{bad} {bad}\n", "deep/er/b.py": f"\n{bad}\n", "ok.md": "ok\n"})
    assert run(tmp_path) == 1
    lines = capsys.readouterr().err.splitlines()
    assert [line.split(": ")[:2] for line in lines] == [
        ["Makefile", "line 1"],
        ["Makefile", "line 1"],
        ["deep/er/b.py", "line 2"],
    ]


def test_binary_and_untracked_files_are_left_out(tmp_path: Path) -> None:
    track(tmp_path, {"image.bin": b"\0\xff\xfe", "a.txt": "ok\n"})
    (tmp_path / "scratch.txt").write_text(damage("é", "latin-1"), encoding="utf-8")
    assert run(tmp_path) == 0


def test_outside_a_repository_cannot_run(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("ok\n", encoding="utf-8")
    assert run(tmp_path) == 2


@pytest.mark.parametrize("files", [{}, {"image.bin": b"\0"}])
def test_nothing_to_scan_cannot_run(tmp_path: Path, files: dict[str, bytes | str]) -> None:
    track(tmp_path, files)
    assert run(tmp_path) == 2


def test_unreadable_tracked_file_cannot_run(tmp_path: Path) -> None:
    track(tmp_path, {"a.txt": "ok\n", "gone.txt": "ok\n"})
    (tmp_path / "gone.txt").unlink()
    assert run(tmp_path) == 2


def test_repository_is_clean() -> None:
    assert run(ROOT) == 0
