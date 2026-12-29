"""tools/check_coverage.py: the counts, the gates and the absent universes."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import repo_tree
import validate
from check_coverage import (
    CIRCULATING,
    GATES,
    MEASURES,
    NOT_CIRCULATING,
    circulating,
    is_gated,
    main,
)
from common import CannotRun
from repo_tree import read, write
from vendor_fpml import UNIVERSES

ROOT = Path(__file__).resolve().parent.parent
QUANTLIB = "tools/quantlib/day_counters.json"


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = repo_tree.build(tmp_path / "repo")
    shutil.copy(ROOT / GATES, root / GATES)
    return root


def set_phase(tree: Path, phase: str) -> None:
    gates = read(tree / GATES)
    gates["current_phase"] = phase
    write(tree / GATES, gates)


def only(tree: Path, concept: str, **changes: Any) -> None:
    """Leave one concept gated, by moving every other one far into the future."""
    gates = read(tree / GATES)
    gates["current_phase"] = "F0"
    for gate in gates["concepts"]:
        gate["blocking_from"] = "F0" if gate["concept"] == concept else "F99"
        if gate["concept"] == concept:
            gate.update(changes)
    write(tree / GATES, gates)


def run(tree: Path) -> int:
    return main(["--root", str(tree)])


def line(capsys: pytest.CaptureFixture[str], concept: str) -> str:
    out = capsys.readouterr().out
    return next(row for row in out.splitlines() if row.startswith(f"{concept}: "))


def test_one_record_covers_two_fpml_values(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Three records, of which one covers TEST/A and TEST/B; TEST/Z has a verdict; TEST/C is missing.
    (tree / QUANTLIB).unlink()
    assert run(tree) == 0
    assert line(capsys, "day_count") == (
        "day_count: records 3 / covered 2 / verdicts 1 / missing 1 / total 4"
        " / universe: partial (quantlib absent) [gated from F5]"
    )


def test_settlement_pairs_use_the_mapped_mic(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Two exchange MICs times four classes. XOLD counts through its current MIC, XNEW.
    markets = read(tree / "markets.json")
    markets["verdicts"]["settlement_cycles"].append(
        {"mic": "XNEW", "instrument_class": "equity", "verdict": "no_market", "reason": "Invented."}
    )
    write(tree / "markets.json", markets)
    assert run(tree) == 0
    assert line(capsys, "settlement_cycle").startswith(
        "settlement_cycle: records 1 / covered 1 / verdicts 2 / missing 5 / total 8 ["
    )


def test_currency_needs_both_fields(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # AAA has both values. BBB has a verdict for spot_lag only. CCC is withdrawn.
    expected = "currency_convention: records 1 / covered 1 / verdicts {} / missing {} / total 2 ["
    assert run(tree) == 0
    assert line(capsys, "currency_convention").startswith(expected.format(0, 1))
    markets = read(tree / "markets.json")
    verdicts = markets["verdicts"]["currency_conventions"]
    verdicts.append({**verdicts[0], "field": "money_market_basis"})
    write(tree / "markets.json", markets)
    assert run(tree) == 0
    assert line(capsys, "currency_convention").startswith(expected.format(1, 0))


CURRENCIES = "tools/iso4217_snapshot.json"


def add_code(tree: Path, code: str, **fields: Any) -> None:
    snapshot = read(tree / CURRENCIES)
    snapshot["codes"].append({"code": code, "status": "active", **fields})
    write(tree / CURRENCIES, snapshot)


def currencies_line(tree: Path, capsys: pytest.CaptureFixture[str]) -> str:
    capsys.readouterr()
    assert run(tree) == 0
    return line(capsys, "currency_convention")


def test_a_circulating_code_counts(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    add_code(tree, "DDD", classification="circulating")
    assert " / missing 2 / total 3 [" in currencies_line(tree, capsys)


@pytest.mark.parametrize("classification", NOT_CIRCULATING)
def test_an_active_code_of_another_class_stays_out(
    tree: Path, capsys: pytest.CaptureFixture[str], classification: str
) -> None:
    before = currencies_line(tree, capsys)
    add_code(tree, "DDD", classification=classification)
    assert currencies_line(tree, capsys) == before


def test_a_withdrawn_code_stays_out(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Whatever its class. Upstream gives none to a withdrawn code."""
    before = currencies_line(tree, capsys)
    for number, classification in enumerate(("circulating", None, "invented")):
        add_code(tree, f"DD{number}", status="withdrawn", classification=classification)
    assert currencies_line(tree, capsys) == before


@pytest.mark.parametrize(
    ("fields", "shown"),
    [
        ({"classification": "digital"}, "digital"),
        ({"classification": None}, "None"),
        ({}, "None"),
    ],
    ids=["unknown", "null", "missing"],
)
def test_an_active_code_without_a_known_class_cannot_run(
    tree: Path, capsys: pytest.CaptureFixture[str], fields: dict[str, Any], shown: str
) -> None:
    add_code(tree, "DDD", **fields)
    add_code(tree, "EEE", **fields)
    assert run(tree) == 2
    assert capsys.readouterr().err.splitlines() == [
        f"{CURRENCIES}: $.codes: no rule for the classification of these active codes: "
        f"DDD ({shown}), EEE ({shown})"
    ]


def test_an_entry_for_a_fund_code_is_valid_and_does_not_count(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    add_code(tree, "FFF", classification="fund")
    add_code(tree, "GGG", classification="fund")
    before = currencies_line(tree, capsys)
    markets = read(tree / "markets.json")
    entry = markets["currency_conventions"][0]
    verdict = markets["verdicts"]["currency_conventions"][0]
    markets["currency_conventions"].append({**entry, "currency": "FFF"})
    markets["verdicts"]["currency_conventions"].append({**verdict, "currency": "GGG"})
    write(tree / "markets.json", markets)
    assert validate.main(["--root", str(tree)]) == 0
    # Only the number of records in the file grows, and not what they cover.
    after = currencies_line(tree, capsys)
    assert after == before.replace("records 1 ", "records 2 ")


def test_the_committed_currencies() -> None:
    """The snapshot keeps every active code, and only those in circulation are to cover."""
    codes = read(ROOT / CURRENCIES)["codes"]
    found = {entry["classification"] for entry in codes if entry["status"] == "active"}
    assert found == {CIRCULATING, *NOT_CIRCULATING}
    counted = circulating(codes, CURRENCIES)
    assert {"EUR", "USD", "TND"} <= counted
    assert not counted & {"XXX", "XTS", "XAU", "XDR", "CLF", "CHE"}


def test_undefined_universe_is_absent_not_zero(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(tree) == 0
    assert line(capsys, "fixing") == "fixing: records 1 / universe: absent [gated from F8]"


def test_gated_and_complete_passes(tree: Path) -> None:
    only(tree, "business_day")
    assert run(tree) == 0


def test_gated_with_a_missing_value_exits_1(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    only(tree, "business_day")
    universe = tree / "tools/fpml/business_day_convention.json"
    write(universe, {"codes": ["TEST_BACKWARD", "TEST_FORWARD"]})
    assert run(tree) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"{GATES}: $.concepts[1]: business_day is gated and misses 1 of 2 values"
    ]


def test_gated_with_an_absent_file_exits_1(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    only(tree, "business_day")
    (tree / "tools/fpml/business_day_convention.json").unlink()
    assert run(tree) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"{GATES}: $.concepts[1]: business_day is gated and its universe is absent"
    ]


def test_gated_with_an_undefined_universe_exits_1(tree: Path) -> None:
    only(tree, "fixing")
    assert run(tree) == 1


def test_gated_with_a_partial_universe_exits_1(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    conventions = read(tree / "conventions.json")
    verdict = conventions["verdicts"][0]
    conventions["verdicts"].append({**verdict, "value": "TEST/C"})
    (tree / QUANTLIB).unlink()
    write(tree / "conventions.json", conventions)
    only(tree, "day_count")
    assert run(tree) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"{GATES}: $.concepts[0]: day_count is gated and its universe is partial (quantlib absent)"
    ]


def test_second_universe_is_measured_through_its_own_aliases(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    conventions = read(tree / "conventions.json")
    conventions["records"]["day_count"][1]["aliases"]["quantlib"] = ["Invented()"]
    write(tree / "conventions.json", conventions)
    only(tree, "day_count")
    assert run(tree) == 1
    assert "covered 3 / verdicts 1 / missing 2 / total 6 [" in line(capsys, "day_count")


@pytest.mark.parametrize(
    ("current", "blocking", "gated"),
    [
        ("F0", "F3", False),
        ("F2", "F3", False),
        ("F3", "F3", True),
        ("F4", "F3", True),
        ("F4", "F4b", False),
        ("F4b", "F4", True),
        ("F4b", "F5", False),
        ("F9", "F10", False),
        ("F10", "F9", True),
    ],
)
def test_phase_comparison(current: str, blocking: str, gated: bool) -> None:
    assert is_gated(current, blocking) is gated


def test_current_phase_opens_the_gates(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    set_phase(tree, "F5")
    (tree / QUANTLIB).unlink()
    assert run(tree) == 1
    out, err = capsys.readouterr()
    assert err.splitlines() == [
        f"{GATES}: $.concepts[0]: day_count is gated and its universe is partial (quantlib absent)",
        f"{GATES}: $.concepts[0]: day_count is gated and misses 1 of 4 values",
    ]
    assert "check_coverage: FAILED (2 problem(s))" in out


@pytest.mark.parametrize("phase", ["5", "F", "f5", None])
def test_bad_phase_cannot_run(tree: Path, phase: Any) -> None:
    with pytest.raises(CannotRun):
        is_gated(phase, "F5")
    set_phase(tree, phase)
    assert run(tree) == 2


def test_a_concept_cannot_leave_the_gates_file(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gates = read(tree / GATES)
    gates["concepts"] = [gate for gate in gates["concepts"] if gate["concept"] != "roll"]
    write(tree / GATES, gates)
    assert run(tree) == 1
    assert "lists roll 0 times, not once" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name", [GATES, "conventions.json", "markets.json", "fixings.json", "tools/mic_aliases.json"]
)
def test_absent_file_cannot_run(tree: Path, name: str) -> None:
    (tree / name).unlink()
    assert run(tree) == 2


def test_unexpected_structure_cannot_run(tree: Path) -> None:
    write(tree / "markets.json", {"meta": {}})
    assert run(tree) == 2


def test_repository_gates() -> None:
    gates = read(ROOT / GATES)
    assert gates["current_phase"] == "F3"
    assert {gate["concept"]: gate["blocking_from"] for gate in gates["concepts"]} == {
        "day_count": "F5",
        "business_day": "F3",
        "roll": "F5",
        "frequency": "F5",
        "stub": "F5",
        "compounding": "F5",
        "settlement_cycle": "F6",
        "currency_convention": "F7",
        "fixing": "F8",
    }
    assert [gate["concept"] for gate in gates["concepts"]] == list(MEASURES)
    files = {
        gate["concept"]: universe["file"]
        for gate in gates["concepts"]
        for universe in gate["universes"]
        if universe["name"] == "fpml"
    }
    assert files == {universe.concept: universe.file for universe in UNIVERSES}
    assert gates["concepts"][0]["universes"][1] == {"name": "quantlib", "file": QUANTLIB}


def test_repository_coverage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    rows = capsys.readouterr().out.splitlines()
    assert [row.split(":")[0] for row in rows if "universe: absent" in row] == ["fixing"]
    assert [row for row in rows if "universe: partial" in row] == []
    counted = "records 7 / covered 7 / verdicts 1 / missing 0 / total 8"
    assert f"business_day: {counted} [gated since F3]" in rows
    counted = "records 43 / covered 43 / verdicts 0 / missing 3 / total 46"
    assert f"roll: {counted} [gated from F5]" in rows


@pytest.mark.parametrize("name", ["coverage_gates.json", "mic_aliases.json"])
def test_authored_json_has_canonical_layout(name: str) -> None:
    raw = (ROOT / "tools" / name).read_bytes()
    assert raw.decode() == json.dumps(json.loads(raw), indent=2, ensure_ascii=False) + "\n"
