#!/usr/bin/env python3
"""Fail when a tracked text file holds mojibake: UTF-8 read as Latin-1 or Windows-1252.

A file damaged this way is still valid UTF-8, so other tools accept it while a reader sees
garbage and a search misses the word. Scans every file that git tracks, except binary files
(those with a NUL byte), and reports each hit with its line:

  - a lead byte of UTF-8 shown as a letter, followed by a continuation byte shown as a character.
    This covers accented letters, punctuation, arrows, box drawing and check marks
  - the start of an emoji after the same accident
  - a C1 control character (U+0080 to U+009F), which no text file here needs
  - U+FFFD, which a tool leaves where it could not decode a byte

Adapted from exchange-calendar v2.44.0. This version scans whatever git tracks instead of a list
of folders, has no skip marker, and also covers Windows-1252 for every character above.

Exits 1 when a file holds mojibake or is not UTF-8. Exits 2 outside a git repository, when a
tracked file cannot be read, and when there is no text file to scan.

Usage:
  python3 tools/check_mojibake.py
"""

from __future__ import annotations

import re

from common import CannotRun, Report, argument_parser, read_bytes, tracked_files


def shown_as(first: int, last: int) -> str:
    """A regex class of the characters these bytes become in Latin-1 and in Windows-1252."""
    raw = bytes(range(first, last + 1))
    characters = raw.decode("latin-1") + raw.decode("cp1252", "ignore")
    return "[" + "".join(re.escape(character) for character in sorted(set(characters))) + "]"


CONTINUATION = shown_as(0x80, 0xBF)
SIGNATURES = (
    # 0xC2 to 0xC9 lead the accented letters and symbols, 0xE2 the punctuation and arrows.
    ("UTF-8 read as Latin-1 or Windows-1252", re.compile("[\u00c2-\u00c9\u00e2]" + CONTINUATION)),
    ("an emoji read as Latin-1 or Windows-1252", re.compile("\u00f0" + shown_as(0x9F, 0x9F))),
    ("a C1 control character", re.compile("[\u0080-\u009f]")),
    ("the replacement character U+FFFD", re.compile("\ufffd")),
)


def hits(text: str) -> list[tuple[int, str]]:
    """(line, what) for each hit. One place is reported once, under the first signature."""
    found: list[tuple[int, str]] = []
    for number, line in enumerate(text.split("\n"), start=1):
        taken: set[int] = set()
        for label, pattern in SIGNATURES:
            for match in pattern.finditer(line):
                if taken.isdisjoint(range(*match.span())):
                    found.append((number, f"{label}: {ascii(match[0])}"))
                    taken.update(range(*match.span()))
    return found


def main(argv: list[str] | None = None) -> int:
    args = argument_parser(__doc__).parse_args(argv)
    report = Report("check_mojibake")
    scanned = 0
    try:
        files = tracked_files(args.root)
    except CannotRun as error:
        report.failed(error)
        return report.finish("")
    for name in files:
        try:
            raw = read_bytes(args.root / name, name)
        except CannotRun as error:
            report.failed(error)
            continue
        if b"\0" in raw:
            continue
        scanned += 1
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            line = raw.count(b"\n", 0, error.start) + 1
            report.problem(name, f"line {line}", f"is not UTF-8 (byte 0x{raw[error.start]:02x})")
            continue
        for line, what in hits(text):
            report.problem(name, f"line {line}", what)
    if not scanned and not report.blockers:
        report.blocked("check_mojibake: $: no text file to scan")
    return report.finish(f"{scanned} text files")


if __name__ == "__main__":
    raise SystemExit(main())
