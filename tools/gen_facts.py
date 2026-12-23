#!/usr/bin/env python3
"""Write and check the numbers this repository states about itself.

The facts are the version, the schema version, the size of the coverage universe with the
records and verdicts for each concept, every vendored source with its version, and the number of
gates in tools/sentinel_gates.json. They go to two places: docs/facts.json, and the table in
README.md between the lines <!-- facts:start --> and <!-- facts:end -->. The rest of README.md is
left alone.

  --write  write both
  --check  compare both with the facts of the working tree; writes nothing

Exits 1 when a file is out of date, or when README.md does not have the two marker lines once
each, in order. Exits 2 when a file is missing or cannot be read.

Usage:
  python3 tools/gen_facts.py --check
  python3 tools/gen_facts.py --write
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from check_coverage import counts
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
START = "<!-- facts:start -->"
END = "<!-- facts:end -->"
HOW = "run python3 tools/gen_facts.py --write"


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
        }
    except (KeyError, TypeError, UnicodeDecodeError) as error:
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


def with_table(readme: str, facts: dict[str, Any]) -> str | None:
    """The README with a fresh table, or None when the marker lines are not as expected."""
    lines = readme.split("\n")
    if lines.count(START) != 1 or lines.count(END) != 1 or lines.index(START) > lines.index(END):
        return None
    before = lines[: lines.index(START) + 1]
    after = lines[lines.index(END) :]
    return "\n".join([*before, "", table(facts), "", *after])


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="write both files")
    mode.add_argument("--check", action="store_true", help="compare, and write nothing")
    args = parser.parse_args(argv)

    report = Report("gen_facts")
    try:
        facts = collect(args.root)
        old_readme = read_bytes(args.root / README, README)
        new_readme = with_table(old_readme.decode("utf-8", "replace"), facts)
        if new_readme is None:
            report.problem(README, "$", f"needs one line {START} and, below it, one line {END}")
        elif args.write:
            write_file(args.root / FACTS, generated_json(facts))
            write_file(args.root / README, new_readme.encode("utf-8"))
        else:
            if read_bytes(args.root / FACTS, FACTS) != generated_json(facts):
                report.problem(FACTS, "$", f"is out of date; {HOW}")
            if old_readme != new_readme.encode("utf-8"):
                report.problem(README, "facts table", f"is out of date; {HOW}")
    except CannotRun as error:
        report.failed(error)
    return report.finish(f"{'wrote' if args.write else 'checked'} {FACTS} and {README}")


if __name__ == "__main__":
    raise SystemExit(main())
