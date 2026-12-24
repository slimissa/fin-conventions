#!/usr/bin/env python3
"""Fail when a tracked file holds LASS, a former signature that is not the author's public name.

Looks for LASS as a word of its own, in any letter case, in the content and in the path of every
file that git tracks. Longer words such as class or lasso are fine. Files that are not UTF-8
text are left out of the content check and counted in the summary; their paths are checked.

ALLOWLIST names the files that must hold the word, with the reason. An entry whose file no
longer holds it is reported too, so that the list cannot rot. The history and the tags of the
repository are not touched and not checked.

Exits 1 on a hit outside the allowlist, or on a stale entry. Exits 2 outside a git repository,
when a tracked file cannot be read, and when there is no text file to check.

Usage:
  python3 tools/check_author_name.py
"""

from __future__ import annotations

import re

from common import CannotRun, Report, argument_parser, read_bytes, tracked_files

NAME = re.compile(r"\bLASS\b", re.IGNORECASE)

# (path, reason)
ALLOWLIST = (
    ("tools/check_author_name.py", "says which word it looks for"),
    ("tests/test_check_author_name.py", "needs the word to see the check fail"),
)


def text_of(raw: bytes) -> str | None:
    """The text of a file, or None when it is not UTF-8 text."""
    if b"\0" in raw:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def main(
    argv: list[str] | None = None, allowlist: tuple[tuple[str, str], ...] = ALLOWLIST
) -> int:
    args = argument_parser(__doc__).parse_args(argv)
    report = Report("check_author_name")
    allowed = {path for path, _ in allowlist}
    used: set[str] = set()
    checked = skipped = 0
    try:
        files = tracked_files(args.root)
    except CannotRun as error:
        report.failed(error)
        return report.finish("")
    for name in files:
        hits = ["path"] if NAME.search(name) else []
        try:
            text = text_of(read_bytes(args.root / name, name))
        except CannotRun as error:
            report.failed(error)
            continue
        if text is None:
            skipped += 1
        else:
            checked += 1
            lines = enumerate(text.split("\n"), start=1)
            hits += [f"line {number}" for number, line in lines if NAME.search(line)]
        if hits and name in allowed:
            used.add(name)
            continue
        for where in hits:
            report.problem(name, where, "holds a name that is not the author's public name")
    if not checked and not report.blockers:
        report.blocked("check_author_name: $: no text file to check")
    if not report.blockers:
        for path in sorted(allowed - used):
            report.problem(path, "ALLOWLIST", "no longer holds the name; remove the entry")
    return report.finish(f"{checked} text files checked, {skipped} other files skipped")


if __name__ == "__main__":
    raise SystemExit(main())
