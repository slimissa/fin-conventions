#!/usr/bin/env python3
"""Fail when a vendored file is due for review.

Reads meta.review_by from every *.meta.json under tools/, in any subfolder. A file is fresh up
to and including its review_by date.

Exits 1 when a review_by date has passed, is missing or is not a date, and when a vendored
JSON file (tools/*_snapshot.json, tools/*.schema.json, tools/fpml/*.json,
tools/quantlib/*.json) or the QuantLib grid has no .meta.json, or a .meta.json describes a file that does not exist. Exits 2 when a meta file is not
valid JSON, or when there is no meta file at all: a check that finds nothing to check has not run.

Usage:
  python3 tools/check_snapshot_freshness.py
  python3 tools/check_snapshot_freshness.py --today 2027-03-02
"""

from __future__ import annotations

from datetime import date

from common import (
    CannotRun,
    Report,
    argument_parser,
    date_argument,
    load_json,
    meta_name,
    parse_date,
    vendored_files,
)


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    parser.add_argument(
        "--today", type=date_argument, default=None, help="check as of this date (default: today)"
    )
    args = parser.parse_args(argv)
    today = args.today or date.today().isoformat()

    report = Report("check_snapshot_freshness")
    metas = sorted((args.root / "tools").rglob("*.meta.json"))
    if not metas:
        report.blocked("tools: $: no *.meta.json file found")
    for path in metas:
        name = path.relative_to(args.root).as_posix()
        try:
            data = load_json(args.root, name)
        except CannotRun as error:
            report.failed(error)
            continue
        meta = data.get("meta") if isinstance(data, dict) else None
        review_by = meta.get("review_by") if isinstance(meta, dict) else None
        if review_by is None:
            report.problem(name, "$.meta.review_by", "is missing")
        elif parse_date(review_by) is None:
            report.problem(name, "$.meta.review_by", f"{review_by!r} is not a YYYY-MM-DD date")
        elif review_by < today:
            report.problem(name, "$.meta.review_by", f"was {review_by}, and today is {today}")
    for name in vendored_files(args.root):
        if not (args.root / meta_name(name)).is_file():
            report.problem(name, "$", "has no .meta.json file")
        if not (args.root / name).is_file():
            report.problem(meta_name(name), "$", f"describes {name}, which does not exist")
    return report.finish(f"{len(metas)} meta files fresh on {today}")


if __name__ == "__main__":
    raise SystemExit(main())
