"""tools/validate.py: one valid tree, and one broken tree per rule."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import repo_tree
from repo_tree import alias, read, write
from validate import main

ROOT = Path(__file__).resolve().parent.parent
Edit = Callable[[Any], Any]


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return repo_tree.build(tmp_path / "repo")


def edit(tree: Path, name: str, change: Edit) -> None:
    data = read(tree / name)
    change(data)
    write(tree / name, data)


def run(tree: Path) -> int:
    return main(["--root", str(tree)])


def day_counts(data: Any) -> Any:
    return data["records"]["day_count"]


def duplicate(items: list[Any]) -> None:
    items.append(copy.deepcopy(items[0]))


def test_valid_tree_passes(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(tree) == 0
    assert capsys.readouterr().out == "validate: OK (3 data files, 13 records)\n"


def test_repository_passes() -> None:
    assert main([]) == 0


def share_fpml_value(data: Any) -> None:
    day_counts(data)[1]["aliases"]["fpml"] = ["TEST/A"]
    day_counts(data)[1]["fpml_status"] = "in_scheme"


def quantlib_record_and_verdict(data: Any) -> None:
    day_counts(data)[0]["aliases"]["quantlib"] = ["Invented()"]
    data["verdicts"].append({**data["verdicts"][0], "universe": "quantlib", "value": "Invented()"})


def share_quantlib_value(data: Any) -> None:
    for record in day_counts(data)[:2]:
        record["aliases"]["quantlib"] = ["Invented()"]


def reverse_coverage(record: Any) -> None:
    record["verification"]["coverage"] = [
        {"from": "2026-01-01", "to": "2020-12-31", "source": "Invented source"}
    ]


def use_formula(data: Any, part: str, kind: str, needs: list[str]) -> None:
    """Give the second day count another numerator or denominator kind."""
    day_counts(data)[1][part]["kind"] = kind
    day_counts(data)[1]["needs"] = needs


def use_termination_rule(data: Any, needs: list[str]) -> None:
    day_counts(data)[0]["numerator"]["d2_rules"] = ["d2_eom_feb_to_30_unless_termination"]
    day_counts(data)[0]["needs"] = needs


def cycle(data: Any) -> Any:
    return data["settlement_cycles"][0]


def currency(data: Any) -> Any:
    return data["currency_conventions"][0]


# (file, change, the one line expected on stderr)
BROKEN: dict[str, tuple[str, Edit, str]] = {
    "schema": (
        "fixings.json",
        lambda d: d["fixings"][0].pop("administrator"),
        "fixings.json: $.fixings[0]: 'administrator' is a required property",
    ),
    "forbidden_field": (
        "conventions.json",
        lambda d: d["records"]["roll"][1]["rule"].update(day=15),
        "conventions.json: $.records.roll[1].rule.day: is not allowed with the other values of "
        "this object",
    ),
    "meta_version": (
        "markets.json",
        lambda d: d["meta"].update(version="0.0.1"),
        "markets.json: $.meta.version: is 0.0.1, but VERSION is 0.0.0",
    ),
    "duplicate_convention_id": (
        "conventions.json",
        lambda d: d["records"]["roll"][1].update(id="TEST_DAY"),
        "conventions.json: $.records.roll[1].id: the id TEST_DAY is already at "
        "$.records.roll[0].id",
    ),
    "duplicate_fixing_id": (
        "fixings.json",
        lambda d: duplicate(d["fixings"]),
        "fixings.json: $.fixings[1].id: the id TESTFIX is already at $.fixings[0].id",
    ),
    "duplicate_settlement_cycle": (
        "markets.json",
        lambda d: duplicate(d["settlement_cycles"]),
        "markets.json: $.settlement_cycles[1]: the settlement cycle of XAAA equity is already at "
        "$.settlement_cycles[0]",
    ),
    "duplicate_currency": (
        "markets.json",
        lambda d: duplicate(d["currency_conventions"]),
        "markets.json: $.currency_conventions[1]: the currency AAA is already at "
        "$.currency_conventions[0]",
    ),
    "duplicate_market_verdict": (
        "markets.json",
        lambda d: duplicate(d["verdicts"]["currency_conventions"]),
        "markets.json: $.verdicts.currency_conventions[1]: the verdict for BBB spot_lag is "
        "already at $.verdicts.currency_conventions[0]",
    ),
    "equal_dates_in_settlement_cycle": (
        "markets.json",
        lambda d: cycle(d)["values"][1].update(effective_from="2001-02-03"),
        "markets.json: $.settlement_cycles[0].values[1].effective_from: 2001-02-03 is not after "
        "2001-02-03",
    ),
    "decreasing_dates_in_money_market_basis": (
        "markets.json",
        lambda d: currency(d)["money_market_basis"].reverse(),
        "markets.json: $.currency_conventions[0].money_market_basis[1].effective_from: "
        "2001-02-03 is not after 2011-02-03",
    ),
    "decreasing_dates_in_spot_lag": (
        "markets.json",
        lambda d: currency(d)["spot_lag"].reverse(),
        "markets.json: $.currency_conventions[0].spot_lag[1].effective_from: 2001-02-03 is not "
        "after 2011-02-03",
    ),
    "unknown_day_count_in_fixing": (
        "fixings.json",
        lambda d: d["fixings"][0].update(day_count="TEST/NONE"),
        "fixings.json: $.fixings[0].day_count: TEST/NONE is not a day_count id in conventions.json",
    ),
    "unknown_day_count_in_money_market_basis": (
        "markets.json",
        lambda d: currency(d)["money_market_basis"][0].update(day_count="TEST/NONE"),
        "markets.json: $.currency_conventions[0].money_market_basis[0].day_count: TEST/NONE is "
        "not a day_count id in conventions.json",
    ),
    "unknown_currency": (
        "markets.json",
        lambda d: currency(d).update(currency="ZZZ"),
        "markets.json: $.currency_conventions[0].currency: ZZZ is not in the iso4217 snapshot",
    ),
    "unknown_currency_in_verdict": (
        "markets.json",
        lambda d: d["verdicts"]["currency_conventions"][0].update(currency="ZZZ"),
        "markets.json: $.verdicts.currency_conventions[0].currency: ZZZ is not in the iso4217 "
        "snapshot",
    ),
    "expired_mic": (
        "markets.json",
        lambda d: cycle(d).update(mic="XOLD"),
        "markets.json: $.settlement_cycles[0].mic: XOLD is EXPIRED in iso10383, so not in use",
    ),
    "unknown_mic": (
        "markets.json",
        lambda d: cycle(d).update(mic="XZZZ"),
        "markets.json: $.settlement_cycles[0].mic: XZZZ is not in the iso10383 snapshot",
    ),
    "expired_mic_in_verdict": (
        "markets.json",
        lambda d: d["verdicts"]["settlement_cycles"][0].update(mic="XOLD"),
        "markets.json: $.verdicts.settlement_cycles[0].mic: XOLD is EXPIRED in iso10383, so "
        "not in use",
    ),
    "unknown_fpml_value": (
        "conventions.json",
        lambda d: d["records"]["roll"][0]["aliases"].update(fpml=["TEST/A"]),
        "conventions.json: $.records.roll[0].aliases.fpml[0]: TEST/A is not in "
        "tools/fpml/roll_convention.json",
    ),
    "fpml_value_in_two_records": (
        "conventions.json",
        share_fpml_value,
        "conventions.json: $.records.day_count[1].aliases.fpml[0]: TEST/A already belongs to "
        "$.records.day_count[0]",
    ),
    "in_scheme_without_fpml_value": (
        "conventions.json",
        lambda d: d["records"]["stub"][0]["aliases"].update(fpml=[]),
        "conventions.json: $.records.stub[0].fpml_status: in_scheme needs a value in aliases.fpml",
    ),
    "not_in_scheme_with_fpml_value": (
        "conventions.json",
        lambda d: d["records"]["stub"][0].update(fpml_status="not_in_scheme"),
        "conventions.json: $.records.stub[0].fpml_status: not_in_scheme needs an empty "
        "aliases.fpml",
    ),
    "fpml_record_and_verdict": (
        "conventions.json",
        lambda d: d["verdicts"][0].update(value="TEST/B"),
        "conventions.json: $.verdicts[0]: fpml value TEST/B also has a record at "
        "$.records.day_count[0]",
    ),
    "quantlib_record_and_verdict": (
        "conventions.json",
        quantlib_record_and_verdict,
        "conventions.json: $.verdicts[1]: quantlib value Invented() also has a record at "
        "$.records.day_count[0]",
    ),
    "unknown_quantlib_value": (
        "conventions.json",
        lambda d: day_counts(d)[1]["aliases"].update(quantlib=["None()"]),
        "conventions.json: $.records.day_count[1].aliases.quantlib[0]: None() is not in "
        "tools/quantlib/day_counters.json",
    ),
    "quantlib_value_in_two_records": (
        "conventions.json",
        share_quantlib_value,
        "conventions.json: $.records.day_count[1].aliases.quantlib[0]: Invented() already belongs "
        "to $.records.day_count[0]",
    ),
    "unknown_quantlib_value_in_verdict": (
        "conventions.json",
        lambda d: d["verdicts"][0].update(universe="quantlib", value="None()"),
        "conventions.json: $.verdicts[0].value: None() is not in tools/quantlib/day_counters.json",
    ),
    "unknown_fpml_value_in_verdict": (
        "conventions.json",
        lambda d: d["verdicts"][0].update(value="TEST/NONE"),
        "conventions.json: $.verdicts[0].value: TEST/NONE is not in "
        "tools/fpml/day_count_fraction.json",
    ),
    "settlement_value_and_verdict": (
        "markets.json",
        lambda d: d["verdicts"]["settlement_cycles"][0].update(instrument_class="equity"),
        "markets.json: $.verdicts.settlement_cycles[0]: XAAA equity also has a value at "
        "$.settlement_cycles[0]",
    ),
    "currency_value_and_verdict": (
        "markets.json",
        lambda d: d["verdicts"]["currency_conventions"][0].update(currency="AAA"),
        "markets.json: $.verdicts.currency_conventions[0]: AAA spot_lag also has a value at "
        "$.currency_conventions[0].spot_lag",
    ),
    "reversed_coverage_in_convention": (
        "conventions.json",
        lambda d: reverse_coverage(day_counts(d)[1]),
        "conventions.json: $.records.day_count[1].verification.coverage[0]: "
        "from 2026-01-01 is after to 2020-12-31",
    ),
    "reversed_coverage_in_settlement_cycle": (
        "markets.json",
        lambda d: reverse_coverage(cycle(d)),
        "markets.json: $.settlement_cycles[0].verification.coverage[0]: "
        "from 2026-01-01 is after to 2020-12-31",
    ),
    "reversed_coverage_in_currency": (
        "markets.json",
        lambda d: reverse_coverage(currency(d)),
        "markets.json: $.currency_conventions[0].verification.coverage[0]: "
        "from 2026-01-01 is after to 2020-12-31",
    ),
    "reversed_coverage_in_fixing": (
        "fixings.json",
        lambda d: reverse_coverage(d["fixings"][0]),
        "fixings.json: $.fixings[0].verification.coverage[0]: "
        "from 2026-01-01 is after to 2020-12-31",
    ),
    "missing_need_business_calendar": (
        "conventions.json",
        lambda d: use_formula(d, "numerator", "business_days", []),
        "conventions.json: $.records.day_count[1].needs: business_days needs business_calendar",
    ),
    "missing_need_schedule": (
        "conventions.json",
        lambda d: use_formula(d, "denominator", "period_length_times_frequency", ["frequency"]),
        "conventions.json: $.records.day_count[1].needs: "
        "period_length_times_frequency needs schedule",
    ),
    "missing_need_frequency": (
        "conventions.json",
        lambda d: use_formula(d, "denominator", "period_length_times_frequency", ["schedule"]),
        "conventions.json: $.records.day_count[1].needs: "
        "period_length_times_frequency needs frequency",
    ),
    "missing_need_period_end": (
        "conventions.json",
        lambda d: use_formula(d, "denominator", "leap_year_of_period_end", []),
        "conventions.json: $.records.day_count[1].needs: leap_year_of_period_end needs period_end",
    ),
    "reserved_denominator": (
        "conventions.json",
        lambda d: use_formula(d, "denominator", "leap_day_dependent", []),
        "conventions.json: $.records.day_count[1].denominator.kind: leap_day_dependent is "
        "reserved: no public text states which leap day counts",
    ),
    "thirty_360_without_a_fixed_denominator": (
        "conventions.json",
        lambda d: day_counts(d)[0].update(denominator={"kind": "split_by_calendar_year"}),
        "conventions.json: $.records.day_count[0].denominator.kind: thirty_360 needs fixed, not "
        "split_by_calendar_year",
    ),
    "frequency_of_several_units": (
        "conventions.json",
        lambda d: d["records"]["frequency"][0]["period"].update(multiplier=3),
        "conventions.json: $.records.frequency[0].period.multiplier: is 3, not 1",
    ),
    "missing_need_termination_date": (
        "conventions.json",
        lambda d: use_termination_rule(d, []),
        "conventions.json: $.records.day_count[0].needs: "
        "d2_eom_feb_to_30_unless_termination needs termination_date",
    ),
    "exchange_mic_without_alias": (
        "tools/mic_aliases.json",
        lambda d: d.clear(),
        "tools/mic_aliases.json: $: XOLD is EXPIRED in iso10383 and has no entry",
    ),
    "exchange_mic_absent_from_iso10383": (
        "tools/exchange_calendar_snapshot.json",
        lambda d: d["codes"].append("XZZZ"),
        "tools/mic_aliases.json: $: XZZZ is absent in iso10383 and has no entry",
    ),
    "alias_not_in_exchange_calendar": (
        "tools/mic_aliases.json",
        lambda d: d.append(alias("XTWO", "XNEW")),
        "tools/mic_aliases.json: $[1].exchange_calendar_mic: unused: XTWO is not in the "
        "exchange-calendar snapshot",
    ),
    "alias_for_active_mic": (
        "tools/mic_aliases.json",
        lambda d: d.append(alias("XAAA", "XAAA")),
        "tools/mic_aliases.json: $[1].exchange_calendar_mic: unused: XAAA is ACTIVE in iso10383",
    ),
    "alias_to_expired_mic": (
        "tools/mic_aliases.json",
        lambda d: d[0].update(iso10383_current_mic="XTWO"),
        "tools/mic_aliases.json: $[0].iso10383_current_mic: XTWO is EXPIRED in iso10383, so "
        "not in use",
    ),
    "alias_to_unknown_mic": (
        "tools/mic_aliases.json",
        lambda d: d[0].update(iso10383_current_mic="XZZZ"),
        "tools/mic_aliases.json: $[0].iso10383_current_mic: XZZZ is absent in iso10383, so "
        "not in use",
    ),
    "alias_collision": (
        "tools/mic_aliases.json",
        lambda d: d[0].update(iso10383_current_mic="XAAA"),
        "tools/mic_aliases.json: $: XAAA and XOLD both give XAAA",
    ),
    "alias_listed_twice": (
        "tools/mic_aliases.json",
        lambda d: duplicate(d),
        "tools/mic_aliases.json: $[1].exchange_calendar_mic: the MIC XOLD is already at "
        "$[0].exchange_calendar_mic",
    ),
}


@pytest.mark.parametrize("name", BROKEN)
def test_broken_rule_is_reported(tree: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    file, change, expected = BROKEN[name]
    edit(tree, file, change)
    assert run(tree) == 1
    assert capsys.readouterr().err.splitlines() == [expected]


ALLOWED: dict[str, tuple[str, Edit]] = {
    "business_days_with_calendar": (
        "conventions.json",
        lambda d: use_formula(d, "numerator", "business_days", ["business_calendar"]),
    ),
    "period_formula_with_schedule_and_frequency": (
        "conventions.json",
        lambda d: use_formula(
            d, "denominator", "period_length_times_frequency", ["schedule", "frequency"]
        ),
    ),
    "termination_rule_with_termination_date": (
        "conventions.json",
        lambda d: use_termination_rule(d, ["termination_date"]),
    ),
    "coverage_of_one_day": (
        "conventions.json",
        lambda d: day_counts(d)[0]["verification"]["coverage"][0].update(to="2000-01-01"),
    ),
    "no_adjustment": (
        "conventions.json",
        lambda d: d["records"]["business_day"][0].update(
            adjustment={"direction": "none", "stay_in_month": False}
        ),
    ),
    "nearest_with_its_weekdays": (
        "conventions.json",
        lambda d: d["records"]["business_day"][0].update(
            adjustment={
                "direction": "nearest",
                "stay_in_month": True,
                "following_weekdays": ["sunday"],
            }
        ),
    ),
    "no_roll": (
        "conventions.json",
        lambda d: d["records"]["roll"][0].update(rule={"kind": "none"}),
    ),
    "end_of_month_roll_in_some_months": (
        "conventions.json",
        lambda d: d["records"]["roll"][0].update(
            rule={"kind": "end_of_month", "months": [3, 9], "business_day_offset": -2}
        ),
    ),
    "recheck_date_on_a_confirmed_value": (
        "markets.json",
        lambda d: cycle(d)["values"][0].update(recheck_date="2026-06-01"),
    ),
}


@pytest.mark.parametrize("name", ALLOWED)
def test_allowed_data_passes(tree: Path, name: str) -> None:
    edit(tree, *ALLOWED[name])
    assert run(tree) == 0


LAYER_RECORDS: dict[str, tuple[str, Callable[[Any], Any], str]] = {
    "A": ("conventions.json", lambda d: d["records"]["roll"][0], "$.records.roll[0]"),
    "B cycle": ("markets.json", cycle, "$.settlement_cycles[0]"),
    "B currency": ("markets.json", currency, "$.currency_conventions[0]"),
    "C": ("fixings.json", lambda d: d["fixings"][0], "$.fixings[0]"),
}
MARKET = ("B cycle", "B currency", "C")
EVERY = ("A", *MARKET)

# (rule, layers, class, basis, the problem or None)
EVIDENCE: list[tuple[str, tuple[str, ...], str, list[str], str | None]] = [
    (
        "quantlib_is_no_market_evidence",
        MARKET,
        "source_verified",
        ["issuer_document", "quantlib_oracle"],
        "basis[1]: quantlib_oracle is not evidence for a market fact",
    ),
    (
        "quantlib_supports_a_formula",
        ("A",),
        "source_verified",
        ["issuer_document", "quantlib_oracle"],
        None,
    ),
    (
        "defining_document_is_no_market_evidence",
        MARKET,
        "source_verified",
        ["issuer_document", "defining_document"],
        "basis[1]: defining_document is not evidence for a market fact",
    ),
    ("defining_document_supports_a_formula", ("A",), "single_source", ["defining_document"], None),
    (
        "formula_source_verified_without_document",
        ("A",),
        "source_verified",
        ["published_example", "quantlib_oracle"],
        "basis: source_verified needs defining_document or issuer_document",
    ),
    (
        "formula_source_verified_by_definition",
        ("A",),
        "source_verified",
        ["defining_document"],
        None,
    ),
    ("formula_source_verified_by_issuer", ("A",), "source_verified", ["issuer_document"], None),
    (
        "market_source_verified_without_issuer",
        MARKET,
        "source_verified",
        ["published_example"],
        "basis: source_verified needs issuer_document",
    ),
    ("market_source_verified_by_issuer", MARKET, "source_verified", ["issuer_document"], None),
    (
        "example_verified_without_example",
        EVERY,
        "example_verified",
        ["issuer_document"],
        "basis: example_verified needs published_example",
    ),
    ("example_verified_by_example", EVERY, "example_verified", ["published_example"], None),
    (
        "reference_compared_without_quantlib",
        ("A",),
        "reference_compared",
        ["defining_document"],
        "basis: reference_compared needs quantlib_oracle",
    ),
    (
        "reference_compared_with_quantlib",
        ("A",),
        "reference_compared",
        ["defining_document", "quantlib_oracle"],
        None,
    ),
    *(
        (
            f"quantlib_alone_{label}",
            ("A",),
            label,
            ["quantlib_oracle"],
            "basis: quantlib_oracle is an oracle and never the only evidence",
        )
        for label in ("source_verified", "example_verified", "reference_compared", "single_source")
    ),
    (
        "reference_compared_in_a_market_layer",
        MARKET,
        "reference_compared",
        ["issuer_document"],
        "class: reference_compared is for formulas, not for market facts",
    ),
    (
        "single_source_with_two",
        EVERY,
        "single_source",
        ["issuer_document", "published_example"],
        "basis: single_source needs exactly one entry, not 2",
    ),
    ("single_source_with_one", EVERY, "single_source", ["issuer_document"], None),
]


@pytest.mark.parametrize(
    ("layer", "label", "basis", "problem"),
    [
        pytest.param(layer, label, basis, problem, id=f"{rule}-{layer}")
        for rule, layers, label, basis, problem in EVIDENCE
        for layer in layers
    ],
)
def test_evidence_label_matches_its_basis(
    tree: Path,
    capsys: pytest.CaptureFixture[str],
    layer: str,
    label: str,
    basis: list[str],
    problem: str | None,
) -> None:
    file, record, at = LAYER_RECORDS[layer]
    verification = {
        "class": label,
        "basis": basis,
        "reference": "Invented reference",
        "last_checked": "2026-01-02",
    }
    edit(tree, file, lambda d: record(d).update(verification=verification))
    assert run(tree) == (0 if problem is None else 1)
    expected = [] if problem is None else [f"{file}: {at}.verification.{problem}"]
    assert capsys.readouterr().err.splitlines() == expected


def test_schema_version_must_agree(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    edit(tree, "fixings.json", lambda d: d["meta"].update(schema_version="1.1.0"))
    assert run(tree) == 1
    lines = capsys.readouterr().err.splitlines()
    assert [line.split(": ")[0] for line in lines] == [
        "conventions.json",
        "markets.json",
        "fixings.json",
    ]
    assert all("$.meta.schema_version: differs" in line for line in lines)


@pytest.mark.parametrize(
    "change", [lambda d: d[0].pop("reason"), lambda d: d[0].update(reason=" ")]
)
def test_incomplete_alias_entry(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Edit
) -> None:
    edit(tree, "tools/mic_aliases.json", change)
    assert run(tree) == 1
    assert "$[0]: needs exactly the texts" in capsys.readouterr().err


def test_every_problem_is_printed(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for name in ("unknown_currency", "fpml_record_and_verdict", "unknown_day_count_in_fixing"):
        file, change, _ = BROKEN[name]
        edit(tree, file, change)
    assert run(tree) == 1
    out, err = capsys.readouterr()
    assert sorted(err.splitlines()) == sorted(
        BROKEN[name][2]
        for name in ("unknown_currency", "fpml_record_and_verdict", "unknown_day_count_in_fixing")
    )
    assert out == "validate: FAILED (3 problem(s))\n"


def test_withdrawn_currency_is_accepted(tree: Path) -> None:
    edit(tree, "markets.json", lambda d: currency(d).update(currency="CCC"))
    assert run(tree) == 0


def test_float_is_refused(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tree / "markets.json"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('"cycle_days": 3', '"cycle_days": 0.5'), encoding="utf-8")
    assert run(tree) == 1
    assert "markets.json: $: the number 0.5 is not an integer" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name",
    [
        "VERSION",
        "schema.json",
        "conventions.json",
        "markets.json",
        "fixings.json",
        "tools/iso4217_snapshot.json",
        "tools/iso10383_snapshot.json",
        "tools/exchange_calendar_snapshot.json",
        "tools/mic_aliases.json",
        *(f"tools/fpml/{name}.json" for name in repo_tree.FPML),
    ],
)
def test_absent_file_cannot_run(tree: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    (tree / name).unlink()
    assert run(tree) == 2
    assert f"{name}: $: cannot read the file" in capsys.readouterr().err


def test_absent_quantlib_names_cannot_run_when_a_record_has_one(tree: Path) -> None:
    (tree / "tools/quantlib/day_counters.json").unlink()
    assert run(tree) == 0
    edit(
        tree, "conventions.json", lambda d: day_counts(d)[1]["aliases"].update(quantlib=["Other()"])
    )
    assert run(tree) == 2


def test_absent_universe_matters_only_when_a_record_needs_it(tree: Path) -> None:
    edit(tree, "conventions.json", lambda d: d["records"].update(stub=[]))
    (tree / "tools/fpml/stub_period_type.json").unlink()
    assert run(tree) == 0


@pytest.mark.parametrize("name", ["markets.json", "tools/iso10383_snapshot.json"])
def test_bad_json_cannot_run(tree: Path, name: str) -> None:
    (tree / name).write_text("{", encoding="utf-8")
    assert run(tree) == 2


def test_broken_schema_cannot_run(tree: Path) -> None:
    edit(tree, "schema.json", lambda d: d["definitions"].pop("fixings_file"))
    assert run(tree) == 2


def test_committed_aliases() -> None:
    table = read(ROOT / "tools/mic_aliases.json")
    pairs = {e["exchange_calendar_mic"]: e["iso10383_current_mic"] for e in table}
    assert pairs == {"XBSP": "BVMF", "XJKT": "XIDX", "XTAD": "XADS"}


def set_status(tree: Path, mic: str, status: str) -> None:
    def change(data: Any) -> None:
        next(entry for entry in data["codes"] if entry["mic"] == mic)["status"] = status

    edit(tree, "tools/iso10383_snapshot.json", change)


# XAAA is a market with a settlement cycle, and XNEW is the target of an alias.
@pytest.mark.parametrize("mic", ["XAAA", "XNEW"])
def test_updated_mic_is_in_use(tree: Path, mic: str) -> None:
    set_status(tree, mic, "UPDATED")
    assert run(tree) == 0


def test_alias_for_updated_mic_is_unused(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    set_status(tree, "XOLD", "UPDATED")
    assert run(tree) == 1
    assert capsys.readouterr().err.splitlines() == [
        "tools/mic_aliases.json: $[0].exchange_calendar_mic: unused: XOLD is UPDATED in iso10383"
    ]


@pytest.mark.parametrize("status", ["EXPIRED", "SUSPENDED"])
def test_other_statuses_are_not_in_use(
    tree: Path, capsys: pytest.CaptureFixture[str], status: str
) -> None:
    set_status(tree, "XAAA", status)
    set_status(tree, "XNEW", status)
    assert run(tree) == 1
    err = capsys.readouterr().err
    assert f"markets.json: $.settlement_cycles[0].mic: XAAA is {status} in iso10383" in err
    assert f"$[0].iso10383_current_mic: XNEW is {status} in iso10383, so not in use" in err
    assert f"tools/mic_aliases.json: $: XAAA is {status} in iso10383 and has no entry" in err
