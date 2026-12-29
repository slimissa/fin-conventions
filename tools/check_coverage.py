#!/usr/bin/env python3
"""Measure how much of each coverage universe has a record or a verdict (D8).

tools/coverage_gates.json gives each concept its universes and the phase from which missing
values block a release. For each concept this tool prints:

  records   records in the data file
  covered   universe values that a record covers; one record can cover several
  verdicts  universe values that only a verdict accounts for
  missing   universe values with neither
  total     size of the universe

The values are FpML or QuantLib codes for Layer A, a pair of current MIC and instrument class for
settlement cycles, and a circulating currency for currency conventions: active codes for funds,
metals, units of account and tests are left out by their classification. A currency counts when
both of its fields, money_market_basis and spot_lag, have a value or a verdict.

A universe that is not defined or not vendored is printed as absent or partial, never as zero
missing. Exits 1 when a gated concept has a missing value or an absent or partial universe, or
when the gates file does not list every concept exactly once. Exits 2 when a file cannot be used,
or when an active currency code has no classification or one that nobody has decided on. Run
validate.py first: this tool expects valid data.

Usage:
  python3 tools/check_coverage.py
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from common import CannotRun, Report, argument_parser, load_json

GATES = "tools/coverage_gates.json"
MIC_ALIASES = "tools/mic_aliases.json"
# How many missing names are listed one by one.
MOST_NAMES = 10
CURRENCY_FIELDS = ("money_market_basis", "spot_lag")
CIRCULATING = "circulating"
# The other classes of an active code in iso4217. None of them has money-market conventions.
NOT_CIRCULATING = (
    "fund",
    "precious_metal",
    "bond_market_unit",
    "supranational_unit",
    "indexation",
    "testing",
    "no_currency",
)


@dataclass
class Coverage:
    """The counts for one concept, summed over its universes."""

    records: int
    covered: int = 0
    verdicts: int = 0
    total: int = 0
    present: list[str] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)
    missing_names: list[str] = field(default_factory=list)

    @property
    def missing(self) -> int:
        return self.total - self.covered - self.verdicts

    def add(self, name: str, universe: set[Any], recorded: set[Any], judged: set[Any]) -> None:
        self.present.append(name)
        self.total += len(universe)
        self.covered += len(universe & recorded)
        self.verdicts += len((universe & judged) - recorded)
        left = universe - recorded - judged
        self.missing_names += sorted(
            " ".join(value) if isinstance(value, tuple) else value for value in left
        )

    @property
    def state(self) -> str:
        if not self.present:
            return "absent"
        return f"partial ({', '.join(self.absent)} absent)" if self.absent else "complete"


class Data:
    """The data files and the vendored files, read once each."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.conventions = load_json(root, "conventions.json")
        self.markets = load_json(root, "markets.json")
        self.fixings = load_json(root, "fixings.json")
        self.schema = load_json(root, "schema.json")

    def universe(self, file: str | None) -> list[Any] | None:
        """The codes of a vendored file, or None when it is not declared or not there."""
        if file is None or not (self.root / file).exists():
            return None
        return load_json(self.root, file)["codes"]


def layer_a(data: Data, gate: dict[str, Any]) -> Coverage:
    concept = gate["concept"]
    records = data.conventions["records"][concept]
    result = Coverage(len(records))
    for universe in gate["universes"]:
        name = universe["name"]
        codes = data.universe(universe["file"])
        if codes is None:
            result.absent.append(name)
            continue
        recorded = {value for record in records for value in record["aliases"][name]}
        judged = {
            verdict["value"]
            for verdict in data.conventions["verdicts"]
            if (verdict["concept"], verdict["universe"]) == (concept, name)
        }
        result.add(name, set(codes), recorded, judged)
    return result


def settlement_cycle(data: Data, gate: dict[str, Any]) -> Coverage:
    cycles = data.markets["settlement_cycles"]
    result = Coverage(len(cycles))
    for universe in gate["universes"]:
        mics = data.universe(universe["file"])
        if mics is None:
            result.absent.append(universe["name"])
            continue
        aliases = {
            entry["exchange_calendar_mic"]: entry["iso10383_current_mic"]
            for entry in load_json(data.root, MIC_ALIASES)
        }
        classes = data.schema["definitions"]["instrument_class"]["enum"]
        pairs = {(aliases.get(mic, mic), kind) for mic in mics for kind in classes}
        recorded = {(cycle["mic"], cycle["instrument_class"]) for cycle in cycles}
        judged = {
            (verdict["mic"], verdict["instrument_class"])
            for verdict in data.markets["verdicts"]["settlement_cycles"]
        }
        result.add(universe["name"], pairs, recorded, judged)
    return result


def circulating(codes: list[dict[str, Any]], file: str) -> set[str]:
    """The active codes of currencies in use. A new class has to be decided on first."""
    active = [entry for entry in codes if entry["status"] == "active"]
    unknown = [
        f"{entry['code']} ({entry.get('classification')})"
        for entry in active
        if entry.get("classification") not in (CIRCULATING, *NOT_CIRCULATING)
    ]
    if unknown:
        raise CannotRun(
            f"{file}: $.codes: no rule for the classification of these active codes: "
            f"{', '.join(unknown)}"
        )
    return {entry["code"] for entry in active if entry["classification"] == CIRCULATING}


def currency_convention(data: Data, gate: dict[str, Any]) -> Coverage:
    entries = data.markets["currency_conventions"]
    result = Coverage(len(entries))
    for universe in gate["universes"]:
        codes = data.universe(universe["file"])
        if codes is None:
            result.absent.append(universe["name"])
            continue
        currencies = circulating(codes, universe["file"])
        valued = {(e["currency"], name) for e in entries for name in CURRENCY_FIELDS if e[name]}
        judged = {
            (verdict["currency"], verdict["field"])
            for verdict in data.markets["verdicts"]["currency_conventions"]
        }
        done = {
            code
            for code in currencies
            if all((code, name) in valued | judged for name in CURRENCY_FIELDS)
        }
        recorded = {code for code in done if any((code, name) in valued for name in CURRENCY_FIELDS)}
        result.add(universe["name"], currencies, recorded, done)
    return result


def fixing(data: Data, gate: dict[str, Any]) -> Coverage:
    """No universe is defined for fixings yet, so one in the gates file cannot be measured."""
    if gate["universes"]:
        raise CannotRun(f"{GATES}: $: fixing has a universe, but no rule here measures it")
    return Coverage(len(data.fixings["fixings"]))


MEASURES: dict[str, Callable[[Data, dict[str, Any]], Coverage]] = {
    "day_count": layer_a,
    "business_day": layer_a,
    "roll": layer_a,
    "frequency": layer_a,
    "stub": layer_a,
    "compounding": layer_a,
    "settlement_cycle": settlement_cycle,
    "currency_convention": currency_convention,
    "fixing": fixing,
}


def phase_key(phase: Any) -> tuple[int, str]:
    """F4 < F4b < F5 < F10."""
    match = re.fullmatch(r"F(\d+)([a-z]?)", phase) if isinstance(phase, str) else None
    if match is None:
        raise CannotRun(f"{GATES}: $: {phase!r} is not a phase such as F5 or F4b")
    return int(match[1]), match[2]


def is_gated(current_phase: Any, blocking_from: Any) -> bool:
    return phase_key(current_phase) >= phase_key(blocking_from)


def measure(root: Path) -> dict[str, Coverage]:
    """The coverage of every concept in the gates file."""
    try:
        data = Data(root)
        gates = load_json(root, GATES)["concepts"]
        return {gate["concept"]: MEASURES[gate["concept"]](data, gate) for gate in gates}
    except (KeyError, TypeError, AttributeError) as error:
        raise CannotRun(
            f"{GATES}: $: a file has an unexpected structure ({type(error).__name__}: {error})"
        ) from error


def counts(root: Path) -> dict[str, dict[str, int | None]]:
    """Records, verdicts and universe size per concept. The size is None without a universe."""
    return {
        concept: {
            "records": coverage.records,
            "verdicts": coverage.verdicts,
            "universe": coverage.total if coverage.present else None,
        }
        for concept, coverage in measure(root).items()
    }


def gaps(root: Path) -> dict[str, dict[str, Any]]:
    """What is missing, for each concept that is not complete, and the phase that closes it.

    The numbers are None without a universe. The names are None when there are more than
    MOST_NAMES.
    """
    phases = {gate["concept"]: gate["blocking_from"] for gate in load_json(root, GATES)["concepts"]}
    found: dict[str, dict[str, Any]] = {}
    for concept, coverage in measure(root).items():
        if coverage.state == "complete" and not coverage.missing:
            continue
        measured = bool(coverage.present)
        names = coverage.missing_names
        found[concept] = {
            "universe": coverage.total if measured else None,
            "absent_universes": coverage.absent,
            "covered": coverage.covered if measured else None,
            "ruled_out": coverage.verdicts if measured else None,
            "missing": coverage.missing if measured else None,
            "missing_names": names if measured and len(names) <= MOST_NAMES else None,
            "closes_in": phases[concept],
        }
    return found


def check(root: Path, report: Report) -> int:
    """Print one line per concept, and return how many concepts are gated."""
    gates = load_json(root, GATES)
    data = Data(root)
    listed = [gate["concept"] for gate in gates["concepts"]]
    for concept in MEASURES:
        if listed.count(concept) != 1:
            report.problem(
                GATES, "$.concepts", f"lists {concept} {listed.count(concept)} times, not once"
            )
    gated_count = 0
    print(f"current phase: {gates['current_phase']}")
    for index, gate in enumerate(gates["concepts"]):
        at = f"$.concepts[{index}]"
        concept = gate["concept"]
        if concept not in MEASURES:
            report.problem(GATES, at, f"{concept} is not a known concept")
            continue
        gated = is_gated(gates["current_phase"], gate["blocking_from"])
        gated_count += gated
        result = MEASURES[concept](data, gate)
        counts = f"records {result.records}"
        if result.present:
            counts += (
                f" / covered {result.covered} / verdicts {result.verdicts}"
                f" / missing {result.missing} / total {result.total}"
            )
        note = "" if result.state == "complete" else f" / universe: {result.state}"
        phase = f"gated since {gate['blocking_from']}" if gated else f"gated from {gate['blocking_from']}"
        print(f"{concept}: {counts}{note} [{phase}]")
        if gated and result.state != "complete":
            report.problem(GATES, at, f"{concept} is gated and its universe is {result.state}")
        if gated and result.missing:
            report.problem(
                GATES, at, f"{concept} is gated and misses {result.missing} of {result.total} values"
            )
    return gated_count


def main(argv: list[str] | None = None) -> int:
    args = argument_parser(__doc__).parse_args(argv)
    report = Report("check_coverage")
    gated = 0
    try:
        gated = check(args.root, report)
    except CannotRun as error:
        report.failed(error)
    except (KeyError, TypeError, AttributeError) as error:
        report.blocked(
            f"check_coverage: $: a file has an unexpected structure "
            f"({type(error).__name__}: {error}); run validate.py"
        )
    return report.finish(f"{len(MEASURES)} concepts, {gated} gated")


if __name__ == "__main__":
    raise SystemExit(main())
