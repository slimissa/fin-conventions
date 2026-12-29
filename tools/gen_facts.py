#!/usr/bin/env python3
"""Write and check the numbers this repository states about itself.

The facts are the version, the schema version, the size of the coverage universe with the
records and verdicts for each concept, every vendored source with its version, and the number of
gates in tools/sentinel_gates.json. With them go two limitations: what each concept is still
missing, as check_coverage.py measures it, and the first and the last day of each calendar.

They go to two places: docs/facts.json, and README.md. There, the table of the facts is between
the lines <!-- facts:start --> and <!-- facts:end -->, and the limitations are between
<!-- limitations:start --> and <!-- limitations:end -->. The rest of README.md is left alone.

  --write  write both
  --check  compare both with the facts of the working tree; writes nothing

Exits 1 when a file is out of date, or when README.md does not have the four marker lines
once each, in order. Exits 2 when a file is missing or cannot be read.

Usage:
  python3 tools/gen_facts.py --check
  python3 tools/gen_facts.py --write
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from check_coverage import counts, gaps
from common import (
    CannotRun,
    Report,
    argument_parser,
    generated_json,
    load_json,
    meta_name,
    read_bytes,
    vendored_files,
    write_file,
)

FACTS = "docs/facts.json"
README = "README.md"
CALENDARS = "tools/settlement_calendar_snapshot.json"
START = "<!-- facts:start -->"
END = "<!-- facts:end -->"
LIMITS_START = "<!-- limitations:start -->"
LIMITS_END = "<!-- limitations:end -->"
HOW = "run python3 tools/gen_facts.py --write"


def calendar_ranges(root: Path) -> dict[str, dict[str, str]]:
    """The first and the last day of each vendored calendar."""
    calendars = load_json(root, CALENDARS)["calendars"]
    ranges = {entry["calendar_id"]: entry["generation_range"] for entry in calendars}
    return {name: {"first": first, "last": last} for name, (first, last) in sorted(ranges.items())}


def collect(root: Path) -> dict[str, Any]:
    try:
        metas = [load_json(root, meta_name(name))["meta"] for name in vendored_files(root)]
        sources = {(meta["source"], meta["source_version"]) for meta in metas}
        return {
            "version": read_bytes(root / "VERSION", "VERSION").decode("utf-8").strip(),
            "schema_version": load_json(root, "conventions.json")["meta"]["schema_version"],
            "concepts": counts(root),
            "sources": [{"name": name, "version": version} for name, version in sorted(sources)],
            "gates": len(load_json(root, "tools/sentinel_gates.json")["gates"]),
            "limitations": {"concepts": gaps(root), "calendars": calendar_ranges(root)},
        }
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise CannotRun(
            f"{FACTS}: $: a file has an unexpected structure ({type(error).__name__}: {error})"
        ) from error


def table(facts: dict[str, Any]) -> str:
    """The Markdown between the markers."""
    sources = ", ".join(f"{source['name']} {source['version']}" for source in facts["sources"])
    lines = [
        "| Fact | Value |",
        "| --- | --- |",
        f"| Version | {facts['version']} |",
        f"| Schema version | {facts['schema_version']} |",
        f"| Gates | {facts['gates']} |",
        f"| Vendored sources | {sources} |",
        "",
        "| Concept | Coverage universe | Records | Verdicts |",
        "| --- | --- | --- | --- |",
    ]
    for concept, count in facts["concepts"].items():
        size = "not defined yet" if count["universe"] is None else count["universe"]
        lines.append(f"| `{concept}` | {size} | {count['records']} | {count['verdicts']} |")
    return "\n".join(lines)


def limitations(facts: dict[str, Any]) -> str:
    """The Markdown between the markers of the limitations."""
    concepts, calendars = (facts["limitations"][name] for name in ("concepts", "calendars"))
    lines = [
        "| Concept | Names in the universe | Covered | Ruled out | Missing | Closes in |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    named = []
    for concept, gap in concepts.items():
        numbers = [gap[key] for key in ("universe", "covered", "ruled_out", "missing")]
        if gap["universe"] is None:
            cells = ["no universe yet", *["not measured"] * 3]
        else:
            cells = [str(number) for number in numbers]
            if gap["absent_universes"]:
                cells[0] += f", without {', '.join(gap['absent_universes'])}"
        lines.append(f"| `{concept}` | {' | '.join(cells)} | {gap['closes_in']} |")
        if gap["missing_names"]:
            names = ", ".join(f"`{name}`" for name in gap["missing_names"])
            named.append(f"- Missing in `{concept}`: {names}")
    lines += ["", *named, ""] if named else [""]
    lines += ["| Calendar | First day | Last day |", "| --- | --- | --- |"]
    lines += [
        f"| `{name}` | {span['first']} | {span['last']} |" for name, span in calendars.items()
    ]
    return "\n".join(lines)


# What is generated in the README: the name in a message, the two marker lines and the text.
BLOCKS: tuple[tuple[str, str, str, Callable[[dict[str, Any]], str]], ...] = (
    ("facts table", START, END, table),
    ("limitations", LIMITS_START, LIMITS_END, limitations),
)


def with_block(readme: str, start: str, end: str, text: str) -> str | None:
    """The README with a fresh block, or None when its marker lines are not as expected."""
    lines = readme.split("\n")
    if lines.count(start) != 1 or lines.count(end) != 1 or lines.index(start) > lines.index(end):
        return None
    before = lines[: lines.index(start) + 1]
    after = lines[lines.index(end) :]
    return "\n".join([*before, "", text, "", *after])


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="write both files")
    mode.add_argument("--check", action="store_true", help="compare, and write nothing")
    args = parser.parse_args(argv)

    report = Report("gen_facts")
    try:
        facts = collect(args.root)
        readme = read_bytes(args.root / README, README).decode("utf-8", "replace")
        outdated = []
        for name, start, end, text in BLOCKS:
            fresh = with_block(readme, start, end, text(facts))
            if fresh is None:
                report.problem(README, "$", f"needs one line {start} and, below it, one line {end}")
                continue
            if fresh != readme:
                outdated.append(name)
            readme = fresh
        if args.write and not report.problems:
            write_file(args.root / FACTS, generated_json(facts))
            write_file(args.root / README, readme.encode("utf-8"))
        elif args.check:
            if read_bytes(args.root / FACTS, FACTS) != generated_json(facts):
                report.problem(FACTS, "$", f"is out of date; {HOW}")
            for name in outdated:
                report.problem(README, name, f"is out of date; {HOW}")
    except CannotRun as error:
        report.failed(error)
    return report.finish(f"{'wrote' if args.write else 'checked'} {FACTS} and {README}")


if __name__ == "__main__":
    raise SystemExit(main())
