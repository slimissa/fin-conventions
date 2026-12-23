#!/usr/bin/env python3
"""Move the repository to a new version. scripts/release.sh runs this; nobody else needs to.

Writes the version to VERSION and to meta.version of the three data files, and the date to
meta.updated. In CHANGELOG.md, ## [Unreleased] becomes ## [X.Y.Z] - DATE, with a new empty
## [Unreleased] above it. Nothing else changes, byte for byte.

Exits 1, and writes nothing, when the version is not higher than VERSION, when CHANGELOG.md does
not have exactly one ## [Unreleased] or already has the version, and when a data file is not in
its canonical layout, because writing it would change more than the version. Exits 2 when a file
cannot be read.

Usage:
  python3 tools/bump_version.py --version 1.2.3 --date 2027-01-31
"""

from __future__ import annotations

from pathlib import Path

from common import (
    LAYER_FILES,
    CannotRun,
    Report,
    argument_parser,
    canonical_json,
    changelog_sections,
    date_argument,
    parse_json,
    parse_version,
    read_bytes,
    version_argument,
    write_file,
)

CHANGELOG = "CHANGELOG.md"
HEADING = b"## [Unreleased]\n"


def changed_files(root: Path, version: str, day: str, report: Report) -> dict[str, bytes]:
    """The new content of every file that holds the version."""
    current = read_bytes(root / "VERSION", "VERSION").decode("utf-8", "replace").strip()
    old, new = parse_version(current), parse_version(version)
    if old is None or new is None:
        raise CannotRun(f"VERSION: $: {current!r} is not a version such as 1.2.3")
    if new <= old:
        report.problem("VERSION", "$", f"is {current}, and {version} is not higher")
    files = {"VERSION": f"{version}\n".encode()}

    for name in LAYER_FILES:
        raw = read_bytes(root / name, name)
        data = parse_json(raw, name)
        if canonical_json(data) != raw:
            report.problem(name, "$", "is not in its canonical layout")
        try:
            data["meta"]["version"]
            data["meta"]["updated"]
        except (KeyError, TypeError) as error:
            raise CannotRun(f"{name}: $.meta: has no version or no updated") from error
        data["meta"].update(version=version, updated=day)
        files[name] = canonical_json(data)

    changelog = read_bytes(root / CHANGELOG, CHANGELOG)
    if changelog.count(b"\n" + HEADING) != 1:
        report.problem(CHANGELOG, "[Unreleased]", "is not there exactly once")
    if version in changelog_sections(changelog.decode("utf-8", "replace")):
        report.problem(CHANGELOG, f"[{version}]", "already exists")
    released = HEADING + f"\n## [{version}] - {day}\n".encode()
    files[CHANGELOG] = changelog.replace(b"\n" + HEADING, b"\n" + released)
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    parser.add_argument("--version", type=version_argument, required=True, help="the new version")
    parser.add_argument("--date", type=date_argument, required=True, help="the release date")
    args = parser.parse_args(argv)
    report = Report("bump_version")
    try:
        files = changed_files(args.root, args.version, args.date, report)
        if not report.problems:
            for name, content in files.items():
                write_file(args.root / name, content)
    except CannotRun as error:
        report.failed(error)
    return report.finish(f"now {args.version}, dated {args.date}")


if __name__ == "__main__":
    raise SystemExit(main())
