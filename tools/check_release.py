#!/usr/bin/env python3
"""Hold the version, the changelog and the release claims to each other.

Without an option, this checks the version the repository has now: VERSION and the meta.version
of the three data files agree. Once VERSION is no longer 0.0.0, CHANGELOG.md must also have one
dated section for it, and tools/release_claims.json at least one claim for it, all well-formed.

The claims describe the files of that release. So they are compared with the files only while
## [Unreleased] is empty, that is, while the tree still is the release. Once it says something,
the repository has moved on, and the claims were checked when the version was released. A change
that breaks a claim therefore needs a changelog entry.

  --target X.Y.Z  check that the next release can start: X.Y.Z is higher than VERSION and has no
                  section yet, ## [Unreleased] says something and holds no placeholder (TODO,
                  TBD, XXX), and there is at least one claim for X.Y.Z and all of them hold

A claim names a file and a text the file `contains`, or a text that is `absent` from it.

Exits 1 when a rule is broken, including a claim about a file that does not exist. Exits 2 when
VERSION, CHANGELOG.md, a data file or the claims cannot be read.

Usage:
  python3 tools/check_release.py
  python3 tools/check_release.py --target 1.2.3
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from common import (
    LAYER_FILES,
    CannotRun,
    Report,
    argument_parser,
    changelog_sections,
    load_json,
    parse_date,
    parse_version,
    read_bytes,
    version_argument,
)

CHANGELOG = "CHANGELOG.md"
CLAIMS = "tools/release_claims.json"
UNRELEASED = "Unreleased"
NO_RELEASE = "0.0.0"
PLACEHOLDER = re.compile(r"\b(?:TODO|TBD|XXX)\b")


def text_of(root: Path, name: str) -> str:
    try:
        return read_bytes(root / name, name).decode("utf-8")
    except UnicodeDecodeError as error:
        raise CannotRun(f"{name}: $: is not UTF-8 ({error})") from error


def current_version(root: Path, report: Report) -> str:
    version = text_of(root, "VERSION").strip()
    if parse_version(version) is None:
        raise CannotRun(f"VERSION: $: {version!r} is not a version such as 1.2.3")
    for file in LAYER_FILES:
        try:
            actual = load_json(root, file)["meta"]["version"]
        except (KeyError, TypeError) as error:
            raise CannotRun(f"{file}: $.meta.version: is missing") from error
        if actual != version:
            report.problem(file, "$.meta.version", f"is {actual}, but VERSION is {version}")
    return version


def one_section(root: Path, name: str, report: Report) -> tuple[str, str] | None:
    """The heading and body of a section that must be there exactly once."""
    sections = changelog_sections(text_of(root, CHANGELOG)).get(name, [])
    if len(sections) != 1:
        report.problem(CHANGELOG, f"[{name}]", f"appears {len(sections)} times, not once")
        return None
    return sections[0]


def unreleased_lines(root: Path) -> list[str]:
    """What the changelog says under Unreleased, without blank lines and headings."""
    return [
        line
        for _, body in changelog_sections(text_of(root, CHANGELOG)).get(UNRELEASED, [])
        for line in body.splitlines()
        if line.strip() and not line.startswith("#")
    ]


def check_claims(root: Path, version: str, report: Report, compare: bool = True) -> int:
    """Check every claim for a version, and return how many there are.

    Without compare, only their form is checked, and not the files they name.
    """
    document = load_json(root, CLAIMS)
    claims = document.get(version) if isinstance(document, dict) else None
    if not isinstance(claims, list) or not claims:
        report.problem(CLAIMS, f"$['{version}']", "has no claim")
        return 0
    for index, claim in enumerate(claims):
        at = f"$['{version}'][{index}]"
        if not usable(claim):
            report.problem(CLAIMS, at, "needs file, and either contains or absent, all texts")
            continue
        if not compare:
            continue
        name = claim["file"]
        if not (root / name).is_file():
            report.problem(CLAIMS, at, f"{name} does not exist")
            continue
        text = text_of(root, name)
        if "contains" in claim and claim["contains"] not in text:
            report.problem(CLAIMS, at, f"{name} does not contain {claim['contains']!r}")
        if "absent" in claim and claim["absent"] in text:
            report.problem(CLAIMS, at, f"{name} contains {claim['absent']!r}")
    return len(claims)


def usable(claim: Any) -> bool:
    return (
        isinstance(claim, dict)
        and set(claim) in ({"file", "contains"}, {"file", "absent"})
        and all(isinstance(value, str) and value.strip() for value in claim.values())
    )


def check_current(root: Path, version: str, report: Report) -> str:
    if version == NO_RELEASE:
        return "0.0.0, no release yet"
    section = one_section(root, version, report)
    if section is not None:
        heading, _ = section
        if not heading.startswith("- ") or parse_date(heading[2:]) is None:
            report.problem(CHANGELOG, f"[{version}]", "has no date, such as ' - 2027-01-31'")
    moved_on = bool(unreleased_lines(root))
    count = check_claims(root, version, report, compare=not moved_on)
    if moved_on:
        return f"{version}, {count} claims checked when it was released"
    return f"{version}, {count} claims hold"


def check_target(root: Path, version: str, target: str, report: Report) -> str:
    if (parse_version(target) or ()) <= (parse_version(version) or ()):
        report.problem("VERSION", "$", f"is {version}, and {target} is not higher")
    if target in changelog_sections(text_of(root, CHANGELOG)):
        report.problem(CHANGELOG, f"[{target}]", "already exists")
    if one_section(root, UNRELEASED, report) is not None:
        lines = unreleased_lines(root)
        if not lines:
            report.problem(CHANGELOG, f"[{UNRELEASED}]", "is empty")
        for line in lines:
            for word in PLACEHOLDER.findall(line):
                report.problem(CHANGELOG, f"[{UNRELEASED}]", f"holds the placeholder {word}")
    return f"{version} can become {target}, {check_claims(root, target, report)} claims"


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    parser.add_argument("--target", type=version_argument, help="the version to be released")
    args = parser.parse_args(argv)
    report = Report("check_release")
    done = ""
    try:
        version = current_version(args.root, report)
        if args.target is None:
            done = check_current(args.root, version, report)
        else:
            done = check_target(args.root, version, args.target, report)
    except CannotRun as error:
        report.failed(error)
    return report.finish(done)


if __name__ == "__main__":
    raise SystemExit(main())
