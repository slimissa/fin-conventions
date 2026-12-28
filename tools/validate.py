#!/usr/bin/env python3
"""Validate the three data files: the schema, and the rules a schema cannot express.

Checks conventions.json, markets.json and fixings.json against schema.json, then:

  meta      version equals VERSION, and schema_version agrees across the files
  ids       unique per concept, per fixing, per market and instrument class, and per currency
  dates     effective_from strictly increasing in every dated list
  evidence  the class of a verification agrees with its basis, and neither QuantLib nor a
            defining document is evidence for a market fact (Layers B and C). In Layer A
            QuantLib is never the only evidence
  coverage  no range in verification.coverage ends before it starts
  needs     the needs of a day count name every input its formula uses, and the formula uses no
            kind that is still reserved
  30/360    a thirty_360 numerator has a fixed denominator
  period    a frequency is one unit: its multiplier is 1, because the caller gives the number
  day_count every reference from Layer B or Layer C resolves to a Layer A id
  codes     every currency is in the iso4217 snapshot, and every Layer B MIC is in use, so
            ACTIVE or UPDATED, in the iso10383 snapshot (ADR 0002)
  fpml      every aliases.fpml value is in the concept's FpML universe and in one record only;
            fpml_status agrees with aliases.fpml
  quantlib  every aliases.quantlib value of a day count is in the list of QuantLib day counters
            and in one record only
  verdicts  no value has both a record and a verdict, and every fpml verdict, and every quantlib
            verdict on a day count, names a value of its universe
  aliases   tools/mic_aliases.json maps exactly the exchange-calendar MICs that are not in use,
            each to its own MIC in use

Exits 1 when a rule is broken. Exits 2 when a file is missing or is not JSON, including a
snapshot that a record needs. The rules beyond the schema run on the files that satisfy it.

Usage:
  python3 tools/validate.py
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import jsonschema
from common import CannotRun, ForbiddenValue, Report, argument_parser, load_json, read_bytes
from vendor_fpml import UNIVERSES

QUANTLIB_COUNTERS = "tools/quantlib/day_counters.json"
LAYERS = ("conventions", "markets", "fixings")
FPML_FILES = {universe.concept: universe.file for universe in UNIVERSES}
MIC_ALIASES = "tools/mic_aliases.json"
# UPDATED means changed since the last ISO 10383 publication, and the MIC is still in use. A closed
# list, so that a status nobody has seen yet is refused (ADR 0002).
MIC_IN_USE = ("ACTIVE", "UPDATED")
MIC_ALIAS_KEYS = [
    "exchange_calendar_mic",
    "iso10383_current_mic",
    "reason",
    "iso10383_evidence",
]

# What a formula needs beyond the two dates, by the part of the record that uses it.
KIND_NEEDS = {
    "business_days": ("business_calendar",),
    "period_length_times_frequency": ("schedule", "frequency"),
    "leap_year_of_period_end": ("period_end",),
}
# Kinds the schema keeps for later, with the reason no record may use them yet.
RESERVED_KINDS = {"leap_day_dependent": "reserved: no public text states which leap day counts"}
RULE_NEEDS = {"d2_eom_feb_to_30_unless_termination": ("termination_date",)}

# The basis each verification class rests on: one of these is required.
FORMULA_EVIDENCE = {
    "source_verified": ("defining_document", "issuer_document"),
    "example_verified": ("published_example",),
    "reference_compared": ("quantlib_oracle",),
}
# Layers B and C state market facts, so what defines or computes a formula proves nothing there.
MARKET_EVIDENCE = {
    "source_verified": ("issuer_document",),
    "example_verified": ("published_example",),
}
FORMULA_ONLY_BASIS = ("defining_document", "quantlib_oracle")


class Snapshots:
    """Reads each vendored file the first time a rule needs it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.cache: dict[str, Any] = {}

    def codes(self, name: str) -> list[Any]:
        if name not in self.cache:
            data = load_json(self.root, name)
            if not isinstance(data, dict) or not isinstance(data.get("codes"), list):
                raise CannotRun(f"{name}: $.codes: is not a list")
            self.cache[name] = data["codes"]
        return self.cache[name]

    def currencies(self) -> set[str]:
        return set(self.statuses("tools/iso4217_snapshot.json", "code"))

    def mics(self) -> dict[str, str]:
        return self.statuses("tools/iso10383_snapshot.json", "mic")

    def exchange_mics(self) -> list[str]:
        return self.codes("tools/exchange_calendar_snapshot.json")

    def statuses(self, name: str, key: str) -> dict[str, str]:
        try:
            return {entry[key]: entry["status"] for entry in self.codes(name)}
        except (KeyError, TypeError) as error:
            raise CannotRun(f"{name}: $.codes: an entry has no {key} or status") from error


def schema_errors(
    schema: dict[str, Any], layer: str, data: Any
) -> Iterator[jsonschema.ValidationError]:
    """Errors against one file's own definition, so that each names the exact field."""
    layer_schema = {
        "$schema": schema["$schema"],
        "$ref": f"#/definitions/{layer}_file",
        "definitions": schema["definitions"],
    }
    checker = jsonschema.Draft7Validator.FORMAT_CHECKER
    validator = jsonschema.Draft7Validator(layer_schema, format_checker=checker)
    yield from sorted(validator.iter_errors(data), key=lambda error: error.json_path)


def describe(error: jsonschema.ValidationError) -> str:
    """The library's message, except for a field that the schema forbids with {"not": {}}."""
    if error.validator == "not" and error.validator_value == {}:
        return "is not allowed with the other values of this object"
    return error.message


def load_schema(root: Path) -> dict[str, Any]:
    schema = load_json(root, "schema.json")
    try:
        jsonschema.Draft7Validator.check_schema(schema)
        for layer in LAYERS:
            schema["definitions"][f"{layer}_file"]
    except (jsonschema.SchemaError, KeyError, TypeError) as error:
        raise CannotRun(f"schema.json: $: is not a usable schema ({type(error).__name__})") from error
    return schema


def check_meta(root: Path, data: dict[str, Any], report: Report) -> None:
    version = read_bytes(root / "VERSION", "VERSION").decode("utf-8", "replace").strip()
    for layer, content in data.items():
        actual = content["meta"]["version"]
        if actual != version:
            report.problem(
                f"{layer}.json", "$.meta.version", f"is {actual}, but VERSION is {version}"
            )
    versions = {layer: content["meta"]["schema_version"] for layer, content in data.items()}
    if len(set(versions.values())) > 1:
        listed = ", ".join(f"{layer}.json {value}" for layer, value in versions.items())
        for layer in versions:
            report.problem(f"{layer}.json", "$.meta.schema_version", f"differs: {listed}")


def check_unique(
    entries: list[tuple[str, Any]], file: str, what: str, report: Report
) -> None:
    """entries holds (json path, key) pairs."""
    first: dict[Any, str] = {}
    for where, key in entries:
        if key in first:
            shown = " ".join(key) if isinstance(key, tuple) else key
            report.problem(file, where, f"{what} {shown} is already at {first[key]}")
        else:
            first[key] = where


def check_increasing(values: list[dict[str, Any]], where: str, report: Report) -> None:
    for index in range(1, len(values)):
        previous, current = (values[i]["effective_from"] for i in (index - 1, index))
        if current <= previous:
            report.problem(
                "markets.json",
                f"{where}[{index}].effective_from",
                f"{current} is not after {previous}",
            )


def check_verification(
    file: str, where: str, verification: dict[str, Any], report: Report
) -> None:
    label, basis = verification["class"], verification["basis"]
    formulas = file == "conventions.json"
    if not formulas:
        for index, item in enumerate(basis):
            if item in FORMULA_ONLY_BASIS:
                report.problem(
                    file, f"{where}.basis[{index}]", f"{item} is not evidence for a market fact"
                )
    if label == "reference_compared" and not formulas:
        report.problem(file, f"{where}.class", f"{label} is for formulas, not for market facts")
    needed = (FORMULA_EVIDENCE if formulas else MARKET_EVIDENCE).get(label)
    if formulas and basis == ["quantlib_oracle"]:
        report.problem(
            file, f"{where}.basis", "quantlib_oracle is an oracle and never the only evidence"
        )
    elif needed is not None and not set(needed) & set(basis):
        report.problem(file, f"{where}.basis", f"{label} needs {' or '.join(needed)}")
    if label == "single_source" and len(basis) != 1:
        report.problem(file, f"{where}.basis", f"{label} needs exactly one entry, not {len(basis)}")
    for index, span in enumerate(verification.get("coverage", [])):
        if span["from"] > span["to"]:
            report.problem(
                file, f"{where}.coverage[{index}]", f"from {span['from']} is after to {span['to']}"
            )


def check_formula(file: str, where: str, record: dict[str, Any], report: Report) -> None:
    """One problem per missing need. A record may name a need that no rule here requires."""
    parts = [
        (record["numerator"]["kind"], KIND_NEEDS),
        (record["denominator"]["kind"], KIND_NEEDS),
        *((rule, RULE_NEEDS) for rule in record["numerator"]["d2_rules"]),
    ]
    kind = record["denominator"]["kind"]
    if kind in RESERVED_KINDS:
        report.problem(file, f"{where}.denominator.kind", f"{kind} is {RESERVED_KINDS[kind]}")
    if record["numerator"]["kind"] == "thirty_360" and kind != "fixed":
        report.problem(file, f"{where}.denominator.kind", f"thirty_360 needs fixed, not {kind}")
    for part, table in parts:
        for need in table.get(part, ()):
            if need not in record["needs"]:
                report.problem(file, f"{where}.needs", f"{part} needs {need}")


def check_conventions(data: dict[str, Any], snapshots: Snapshots, report: Report) -> None:
    file = "conventions.json"
    users: dict[tuple[str, str, str], str] = {}
    for concept, records in data["records"].items():
        where = [f"$.records.{concept}[{index}]" for index in range(len(records))]
        ids = [(f"{at}.id", record["id"]) for at, record in zip(where, records, strict=True)]
        check_unique(ids, file, "the id", report)
        for at, record in zip(where, records, strict=True):
            check_verification(file, f"{at}.verification", record["verification"], report)
            if concept == "day_count":
                check_formula(file, at, record, report)
            if concept == "frequency" and record["period"]["multiplier"] != 1:
                actual = record["period"]["multiplier"]
                report.problem(file, f"{at}.period.multiplier", f"is {actual}, not 1")
            aliases = record["aliases"]
            in_scheme = record["fpml_status"] == "in_scheme"
            if in_scheme and not aliases["fpml"]:
                report.problem(file, f"{at}.fpml_status", "in_scheme needs a value in aliases.fpml")
            if not in_scheme and aliases["fpml"]:
                report.problem(
                    file, f"{at}.fpml_status", "not_in_scheme needs an empty aliases.fpml"
                )
            for index, value in enumerate(aliases["fpml"]):
                spot = f"{at}.aliases.fpml[{index}]"
                if value not in snapshots.codes(FPML_FILES[concept]):
                    report.problem(file, spot, f"{value} is not in {FPML_FILES[concept]}")
                if (concept, "fpml", value) in users:
                    other = users[concept, "fpml", value]
                    report.problem(file, spot, f"{value} already belongs to {other}")
            for index, value in enumerate(aliases["quantlib"] if concept == "day_count" else []):
                spot = f"{at}.aliases.quantlib[{index}]"
                if value not in snapshots.codes(QUANTLIB_COUNTERS):
                    report.problem(file, spot, f"{value} is not in {QUANTLIB_COUNTERS}")
                if (concept, "quantlib", value) in users:
                    other = users[concept, "quantlib", value]
                    report.problem(file, spot, f"{value} already belongs to {other}")
            for universe in ("fpml", "quantlib"):
                for value in aliases[universe]:
                    users.setdefault((concept, universe, value), at)
    for index, verdict in enumerate(data["verdicts"]):
        at = f"$.verdicts[{index}]"
        concept, universe, value = (verdict[key] for key in ("concept", "universe", "value"))
        if (concept, universe, value) in users:
            other = users[concept, universe, value]
            report.problem(file, at, f"{universe} value {value} also has a record at {other}")
        if universe == "fpml" and value not in snapshots.codes(FPML_FILES[concept]):
            report.problem(file, f"{at}.value", f"{value} is not in {FPML_FILES[concept]}")
        if (universe, concept) == ("quantlib", "day_count"):
            if value not in snapshots.codes(QUANTLIB_COUNTERS):
                report.problem(file, f"{at}.value", f"{value} is not in {QUANTLIB_COUNTERS}")


def check_day_count(
    file: str, where: str, value: str, conventions: dict[str, Any] | None, report: Report
) -> None:
    """Skipped when conventions.json is unusable, which is reported on its own."""
    if conventions is None:
        return
    if value not in {record["id"] for record in conventions["records"]["day_count"]}:
        report.problem(file, where, f"{value} is not a day_count id in conventions.json")


def check_mic(where: str, mic: str, snapshots: Snapshots, report: Report) -> None:
    status = snapshots.mics().get(mic)
    if status is None:
        report.problem("markets.json", where, f"{mic} is not in the iso10383 snapshot")
    elif status not in MIC_IN_USE:
        report.problem("markets.json", where, f"{mic} is {status} in iso10383, so not in use")


def check_currency(where: str, code: str, snapshots: Snapshots, report: Report) -> None:
    if code not in snapshots.currencies():
        report.problem("markets.json", where, f"{code} is not in the iso4217 snapshot")


def check_codes(data: dict[str, Any], snapshots: Snapshots, report: Report) -> None:
    """Every MIC and every currency that an entry or a verdict of markets.json names."""
    fields: tuple[tuple[str, str, Callable[..., None]], ...] = (
        ("settlement_cycles", "mic", check_mic),
        ("currency_conventions", "currency", check_currency),
    )
    for group, field, check_code in fields:
        for at, holder in (("$", data), ("$.verdicts", data["verdicts"])):
            for index, entry in enumerate(holder[group]):
                check_code(f"{at}.{group}[{index}].{field}", entry[field], snapshots, report)


def check_markets(
    data: dict[str, Any],
    conventions: dict[str, Any] | None,
    snapshots: Snapshots,
    report: Report,
) -> None:
    file = "markets.json"
    covered: dict[tuple[str, str], str] = {}
    check_codes(data, snapshots, report)

    cycles = data["settlement_cycles"]
    keys = [
        (f"$.settlement_cycles[{index}]", (cycle["mic"], cycle["instrument_class"]))
        for index, cycle in enumerate(cycles)
    ]
    check_unique(keys, file, "the settlement cycle of", report)
    for (at, key), cycle in zip(keys, cycles, strict=True):
        covered.setdefault(key, at)
        check_increasing(cycle["values"], f"{at}.values", report)
        check_verification(file, f"{at}.verification", cycle["verification"], report)

    currencies = data["currency_conventions"]
    names = [
        (f"$.currency_conventions[{index}]", entry["currency"])
        for index, entry in enumerate(currencies)
    ]
    check_unique(names, file, "the currency", report)
    for (at, currency), entry in zip(names, currencies, strict=True):
        check_verification(file, f"{at}.verification", entry["verification"], report)
        for field in ("money_market_basis", "spot_lag"):
            check_increasing(entry[field], f"{at}.{field}", report)
            if entry[field]:
                covered.setdefault((currency, field), f"{at}.{field}")
        for index, value in enumerate(entry["money_market_basis"]):
            where = f"{at}.money_market_basis[{index}].day_count"
            check_day_count(file, where, value["day_count"], conventions, report)

    for group, first, second in (
        ("settlement_cycles", "mic", "instrument_class"),
        ("currency_conventions", "currency", "field"),
    ):
        verdicts = [
            (f"$.verdicts.{group}[{index}]", (verdict[first], verdict[second]))
            for index, verdict in enumerate(data["verdicts"][group])
        ]
        check_unique(verdicts, file, "the verdict for", report)
        for at, key in verdicts:
            if key in covered:
                report.problem(file, at, f"{' '.join(key)} also has a value at {covered[key]}")


def check_fixings(
    data: dict[str, Any], conventions: dict[str, Any] | None, report: Report
) -> None:
    file = "fixings.json"
    ids = [(f"$.fixings[{i}].id", fixing["id"]) for i, fixing in enumerate(data["fixings"])]
    check_unique(ids, file, "the id", report)
    for index, fixing in enumerate(data["fixings"]):
        at = f"$.fixings[{index}]"
        check_day_count(file, f"{at}.day_count", fixing["day_count"], conventions, report)
        check_verification(file, f"{at}.verification", fixing["verification"], report)


def usable_aliases(root: Path, report: Report) -> list[tuple[str, str, str]]:
    """The json path, the MIC of exchange-calendar and the MIC in use, for each good entry."""
    aliases = load_json(root, MIC_ALIASES)
    if not isinstance(aliases, list):
        raise ForbiddenValue(f"{MIC_ALIASES}: $: is not a list")
    usable: list[tuple[str, str, str]] = []
    for index, entry in enumerate(aliases):
        at = f"$[{index}]"
        if (
            not isinstance(entry, dict)
            or list(entry) != MIC_ALIAS_KEYS
            or not all(isinstance(value, str) and value.strip() for value in entry.values())
        ):
            report.problem(MIC_ALIASES, at, f"needs exactly the texts {', '.join(MIC_ALIAS_KEYS)}")
            continue
        usable.append((at, entry["exchange_calendar_mic"], entry["iso10383_current_mic"]))
    return usable


def check_alias_codes(
    usable: list[tuple[str, str, str]], snapshots: Snapshots, report: Report
) -> None:
    """The two MICs that each alias names."""
    statuses = snapshots.mics()
    exchange_mics = snapshots.exchange_mics()
    for at, source, target in usable:
        where = f"{at}.exchange_calendar_mic"
        if source not in exchange_mics:
            report.problem(
                MIC_ALIASES, where, f"unused: {source} is not in the exchange-calendar snapshot"
            )
        elif statuses.get(source) in MIC_IN_USE:
            report.problem(
                MIC_ALIASES, where, f"unused: {source} is {statuses[source]} in iso10383"
            )
        if statuses.get(target) not in MIC_IN_USE:
            status = statuses.get(target, "absent")
            report.problem(
                MIC_ALIASES,
                f"{at}.iso10383_current_mic",
                f"{target} is {status} in iso10383, so not in use",
            )


def check_named_codes(root: Path, snapshots: Snapshots, report: Report) -> None:
    """Every code of a sibling registry that a record names, and nothing else.

    conventions.json and fixings.json name none. check_siblings_current.py calls this with the
    codes of a newer release.
    """
    check_codes(load_json(root, "markets.json"), snapshots, report)
    check_alias_codes(usable_aliases(root, report), snapshots, report)


def check_mic_aliases(root: Path, snapshots: Snapshots, report: Report) -> None:
    usable = usable_aliases(root, report)
    check_unique(
        [(f"{at}.exchange_calendar_mic", source) for at, source, _ in usable],
        MIC_ALIASES,
        "the MIC",
        report,
    )
    check_alias_codes(usable, snapshots, report)
    statuses = snapshots.mics()
    exchange_mics = snapshots.exchange_mics()
    mapping = {source: target for _, source, target in usable}
    for mic in exchange_mics:
        if statuses.get(mic) not in MIC_IN_USE and mic not in mapping:
            status = statuses.get(mic, "absent")
            report.problem(
                MIC_ALIASES, "$", f"{mic} is {status} in iso10383 and has no entry"
            )
    results: dict[str, str] = {}
    for mic in exchange_mics:
        target = mapping.get(mic, mic)
        if target in results:
            report.problem(MIC_ALIASES, "$", f"{results[target]} and {mic} both give {target}")
        results.setdefault(target, mic)


def run(report: Report, check: Callable[..., None], *args: Any) -> None:
    """Run one group of rules, so that a missing file does not hide the other groups."""
    try:
        check(*args, report)
    except CannotRun as error:
        report.failed(error)


def main(argv: list[str] | None = None) -> int:
    args = argument_parser(__doc__).parse_args(argv)
    root: Path = args.root
    report = Report("validate")
    snapshots = Snapshots(root)

    data: dict[str, Any] = {}
    try:
        schema = load_schema(root)
        for layer in LAYERS:
            file = f"{layer}.json"
            try:
                content = load_json(root, file)
            except CannotRun as error:
                report.failed(error)
                continue
            errors = list(schema_errors(schema, layer, content))
            for error in errors:
                report.problem(file, error.json_path, describe(error))
            if not errors:
                data[layer] = content
    except CannotRun as error:
        report.failed(error)

    conventions = data.get("conventions")
    run(report, check_meta, root, data)
    if conventions is not None:
        run(report, check_conventions, conventions, snapshots)
    if "markets" in data:
        run(report, check_markets, data["markets"], conventions, snapshots)
    if "fixings" in data:
        run(report, check_fixings, data["fixings"], conventions)
    run(report, check_mic_aliases, root, snapshots)

    records = sum(len(group) for group in conventions["records"].values()) if conventions else 0
    if "markets" in data:
        records += sum(len(data["markets"][k]) for k in ("settlement_cycles", "currency_conventions"))
    if "fixings" in data:
        records += len(data["fixings"]["fixings"])
    return report.finish(f"{len(data)} data files, {records} records")


if __name__ == "__main__":
    raise SystemExit(main())
