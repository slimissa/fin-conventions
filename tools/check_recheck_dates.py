#!/usr/bin/env python3
"""Fail when a recheck date in the data files has passed.

A recheck_date says when to look again at a value the registry holds on doubt, or at a change
that is adopted but not yet in force. Without this check the date passes silently and the value
stays as if it were settled.

Finds every key named recheck_date, at any depth, in conventions.json, markets.json and
fixings.json, and prints each one with its file and JSON path, soonest first. A date that is
WARN_DAYS days away or less also prints a WARNING line, which does not change the exit code.

Exits 1 when a date is earlier than --today, or is not a YYYY-MM-DD date. On the day itself the
check still passes: the recheck is due, not overdue. No recheck date at all is a pass. Exits 2
when a data file is missing or is not JSON.

Usage:
  python3 tools/check_recheck_dates.py
  python3 tools/check_recheck_dates.py --today 2027-12-01
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Any

from common import (
    LAYER_FILES,
    CannotRun,
    Report,
    argument_parser,
    date_argument,
    load_json,
    parse_date,
)

WARN_DAYS = 14


def recheck_dates(node: Any, where: str = "$") -> Iterator[tuple[str, Any]]:
    """The JSON path and value of every recheck_date below a node."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "recheck_date":
                yield f"{where}.{key}", value
            yield from recheck_dates(value, f"{where}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from recheck_dates(value, f"{where}[{index}]")


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    parser.add_argument(
        "--today", type=date_argument, default=None, help="check as of this date (default: today)"
    )
    args = parser.parse_args(argv)
    today = date.fromisoformat(args.today) if args.today else date.today()

    report = Report("check_recheck_dates")
    found: list[tuple[date, str, str]] = []
    for file in LAYER_FILES:
        try:
            data = load_json(args.root, file)
        except CannotRun as error:
            report.failed(error)
            continue
        for where, value in recheck_dates(data):
            recheck = parse_date(value)
            if recheck is None:
                report.problem(file, where, f"{value!r} is not a YYYY-MM-DD date")
            else:
                found.append((recheck, file, where))

    for recheck, file, where in sorted(found):
        print(f"{recheck} {file}: {where}")
        days = (recheck - today).days
        if days < 0:
            report.problem(file, where, f"was {recheck}, and today is {today}")
        elif days <= WARN_DAYS:
            print(f"WARNING: {file}: {where}: due in {days} days, on {recheck}")
    return report.finish(f"{len(found)} recheck dates, none before {today}")


if __name__ == "__main__":
    raise SystemExit(main())
