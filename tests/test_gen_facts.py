"""tools/gen_facts.py, and the rule that every number in the README is computed."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from check_coverage import GATES, MOST_NAMES, measure
from gen_facts import (
    BLOCKS,
    CALENDARS,
    END,
    FACTS,
    LIMITS_END,
    LIMITS_START,
    README,
    START,
    main,
)
from repo_tree import copy_repository, read, write

ROOT = Path(__file__).resolve().parent.parent

COUNTED = (
    "checks|codes|concepts|conventions|countries|currencies|days|documents|entries|files|fixings"
    "|gates|layers|lists|markets|mics|records|registries|rules|sources|tests|universes|values"
    "|verdicts"
)
A_COUNT = re.compile(rf"\d[\d,.]*\+?\W{{0,3}}(?:\w+\W+)?(?:{COUNTED})\b|\b(?:{COUNTED})\W{{1,3}}\d", re.I)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = copy_repository(tmp_path / "repo")
    assert run(root, "--write") == 0
    return root


def run(tree: Path, *args: str) -> int:
    return main(["--root", str(tree), *args])


def outside_the_tables(text: str) -> str:
    """The README without what is generated."""
    for _, start, end, _ in BLOCKS:
        before, _, rest = text.partition(start)
        text = before + rest.partition(end)[2]
    return text


def limitations(text: str) -> str:
    """The section "Known limitations"."""
    return text.split("\n## Known limitations\n")[1].split("\n## ")[0]


def test_repository_facts_are_current() -> None:
    assert main(["--check"]) == 0


def test_facts() -> None:
    facts = read(ROOT / FACTS)
    assert set(facts) == {
        "version",
        "schema_version",
        "concepts",
        "sources",
        "gates",
        "limitations",
    }
    assert facts["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert facts["gates"] == len(read(ROOT / "tools/sentinel_gates.json")["gates"])
    assert facts["concepts"]["fixing"]["universe"] is None
    names = {source["name"] for source in facts["sources"]}
    assert {"FpML", "iso4217", "iso3166", "iso10383", "exchange-calendar"} <= names


def test_two_writes_give_identical_bytes(tree: Path) -> None:
    before = [(tree / name).read_bytes() for name in (FACTS, README)]
    assert run(tree, "--write") == 0
    assert [(tree / name).read_bytes() for name in (FACTS, README)] == before


def test_write_changes_only_the_tables(tree: Path) -> None:
    path = tree / README
    old = path.read_text(encoding="utf-8")
    (tree / "VERSION").write_text("9.8.7\n", encoding="utf-8")
    assert run(tree, "--write") == 0
    new = path.read_text(encoding="utf-8")
    assert "| Version | 9.8.7 |" in new
    assert outside_the_tables(new) == outside_the_tables(old)


def test_every_outdated_file_is_reported(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gates = read(tree / "tools/sentinel_gates.json")
    gates["gates"].pop()
    write(tree / "tools/sentinel_gates.json", gates)
    before = [(tree / name).read_bytes() for name in (FACTS, README)]
    capsys.readouterr()
    assert run(tree, "--check") == 1
    assert capsys.readouterr().err.splitlines() == [
        f"{FACTS}: $: is out of date; run python3 tools/gen_facts.py --write",
        f"{README}: facts table: is out of date; run python3 tools/gen_facts.py --write",
    ]
    # Each block of the README is named.
    calendars = read(tree / CALENDARS)
    calendars["calendars"][0]["generation_range"][1] = "2050-12-31"
    write(tree / CALENDARS, calendars)
    assert run(tree, "--check") == 1
    assert [line.split(":")[1] for line in capsys.readouterr().err.splitlines()] == [
        " $",
        " facts table",
        " limitations",
    ]
    assert [(tree / name).read_bytes() for name in (FACTS, README)] == before


FIRST, SECOND = f"{START}\n{END}\n", f"{LIMITS_START}\n{LIMITS_END}\n"


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("", [START, LIMITS_START]),
        (f"{START}\n{SECOND}", [START]),
        (f"{END}\n{START}\n{SECOND}", [START]),
        (f"{START}\n{FIRST}{SECOND}", [START]),
        (FIRST, [LIMITS_START]),
        (f"{FIRST}{LIMITS_END}\n{LIMITS_START}\n", [LIMITS_START]),
    ],
)
@pytest.mark.parametrize("mode", ["--write", "--check"])
def test_markers_are_required(
    tree: Path, capsys: pytest.CaptureFixture[str], text: str, missing: list[str], mode: str
) -> None:
    (tree / README).write_text(text, encoding="utf-8")
    facts = (tree / FACTS).read_bytes()
    capsys.readouterr()
    assert run(tree, mode) == 1
    lines = [x for x in capsys.readouterr().err.splitlines() if "README.md: $: needs one" in x]
    assert [line.split("line ")[1].split(" and,")[0] for line in lines] == missing
    # Nothing is written when one block has no place.
    assert (tree / README).read_text(encoding="utf-8") == text
    assert (tree / FACTS).read_bytes() == facts


@pytest.mark.parametrize("name", [FACTS, README, "VERSION", "tools/sentinel_gates.json"])
def test_missing_file_cannot_run(tree: Path, name: str) -> None:
    (tree / name).unlink()
    assert run(tree, "--check") == 2


def test_no_count_is_typed_in_the_readme() -> None:
    text = outside_the_tables((ROOT / README).read_text(encoding="utf-8"))
    assert [match[0] for match in A_COUNT.finditer(text)] == []


@pytest.mark.parametrize(
    "text", ["13 codes", "80 FpML codes", "1,204 records", "11 `gates`", "gates: 11", "Rules (18)"]
)
def test_a_typed_count_is_noticed(text: str) -> None:
    assert A_COUNT.search(text)


# What a README says about a branch or a version goes stale at the next release.
STALE = re.compile(r"\bmain\b|\d+\.\d+\.\d+\b")


def test_readme_stays_true_after_a_release() -> None:
    text = outside_the_tables((ROOT / README).read_text(encoding="utf-8"))
    assert STALE.findall(re.sub(r"\]\([^)]*\)", "]", text)) == []


@pytest.mark.parametrize("text", ["on `main`", "the main branch", "0.1.0 is empty", "v1.2.3"])
def test_a_branch_or_a_version_is_noticed(text: str) -> None:
    assert STALE.search(text)


def test_readme_sections_and_badge() -> None:
    text = (ROOT / README).read_text(encoding="utf-8")
    assert re.findall(r"^## (.+)$", text, flags=re.MULTILINE) == [
        "What it is",
        "At a glance",
        "The three layers",
        "How correctness is checked",
        "Known limitations",
        "Releases and roadmap",
        "Licence and notices",
    ]
    assert re.findall(r"!\[(.*?)\]", text) == ["validate"]


def test_readme_explains_every_gate() -> None:
    text = (ROOT / README).read_text(encoding="utf-8")
    for gate in json.loads((ROOT / "tools/sentinel_gates.json").read_text("utf-8"))["gates"]:
        name = "pytest" if gate["id"] == "pytest" else f"{gate['id']}.py"
        assert f"`{name}`" in text, name


# --- Known limitations


def rows(text: str, columns: int) -> dict[str, list[str]]:
    """The generated table with so many columns, by its first cell."""
    block = text.partition(LIMITS_START)[2].partition(LIMITS_END)[0]
    cells = [line.strip("| ").split(" | ") for line in block.splitlines() if line.startswith("| `")]
    return {first.strip("`"): rest for first, *rest in cells if len(rest) == columns - 1}


def test_the_tables_are_in_known_limitations() -> None:
    text = limitations((ROOT / README).read_text(encoding="utf-8"))
    assert text.index(LIMITS_START) < text.index(LIMITS_END)


def test_what_is_missing_is_what_the_coverage_check_counts() -> None:
    text = (ROOT / README).read_text(encoding="utf-8")
    table = rows(text, 6)
    facts = read(ROOT / FACTS)["limitations"]["concepts"]
    phases = {gate["concept"]: gate["blocking_from"] for gate in read(ROOT / GATES)["concepts"]}
    incomplete = {
        name: found
        for name, found in measure(ROOT).items()
        if found.missing or found.state != "complete"
    }
    assert table.keys() == facts.keys() == incomplete.keys()
    for name, found in incomplete.items():
        numbers = [found.total, found.covered, found.verdicts, found.missing]
        assert table[name][-1] == facts[name]["closes_in"] == phases[name]
        if found.present:
            assert table[name][:-1] == [str(number) for number in numbers]
            keys = ("universe", "covered", "ruled_out", "missing")
            assert [facts[name][key] for key in keys] == numbers
            assert len(found.missing_names) == found.missing
        # Every missing name is there when there are few of them.
        listed = f"\n- Missing in `{name}`: " in text
        assert listed is (0 < found.missing <= MOST_NAMES)
        if listed:
            line = text.split(f"\n- Missing in `{name}`: ")[1].split("\n")[0]
            assert line == ", ".join(f"`{value}`" for value in found.missing_names)


def test_a_concept_without_a_universe_says_so() -> None:
    table = rows((ROOT / README).read_text(encoding="utf-8"), 6)
    assert table["fixing"] == ["no universe yet", *["not measured"] * 3, "F8"]


def test_a_concept_leaves_the_table_when_it_is_complete(tree: Path) -> None:
    conventions = read(tree / "conventions.json")
    roll = [r for r in conventions["records"]["roll"] if r["id"] == "IMM"][0]
    roll["aliases"]["fpml"] += ["IMMCAD", "TBILL"]
    write(tree / "conventions.json", conventions)
    assert run(tree, "--write") == 0
    text = (tree / README).read_text(encoding="utf-8")
    assert rows(text, 6)["roll"][3] == "1" and "\n- Missing in `roll`: `IMMAUD`\n" in text
    roll["aliases"]["fpml"].append("IMMAUD")
    write(tree / "conventions.json", conventions)
    assert run(tree, "--write") == 0
    text = (tree / README).read_text(encoding="utf-8")
    assert "roll" not in rows(text, 6) and "Missing in `roll`" not in text
    assert "roll" not in read(tree / FACTS)["limitations"]["concepts"]


def test_a_universe_that_is_absent_is_named(tree: Path) -> None:
    (tree / "tools/quantlib/day_counters.json").unlink()
    (tree / "tools/quantlib/day_counters.meta.json").unlink()
    assert run(tree, "--write") == 0
    table = rows((tree / README).read_text(encoding="utf-8"), 6)
    assert table["day_count"][0].endswith(", without quantlib")


def test_the_range_of_every_calendar() -> None:
    table = rows((ROOT / README).read_text(encoding="utf-8"), 3)
    calendars = read(ROOT / CALENDARS)["calendars"]
    assert table == {entry["calendar_id"]: entry["generation_range"] for entry in calendars}
    facts = read(ROOT / FACTS)["limitations"]["calendars"]
    assert table == {name: [span["first"], span["last"]] for name, span in facts.items()}


def typed_numbers(text: str) -> list[str]:
    """Digits outside code and outside the targets of links."""
    return re.findall(r"\S*\d\S*", re.sub(r"`[^`]*`|\]\([^)]*\)", "", text))


def test_no_number_is_typed_in_the_limitations() -> None:
    text = (ROOT / README).read_text(encoding="utf-8")
    assert typed_numbers(limitations(outside_the_tables(text))) == []


@pytest.mark.parametrize(
    "text", ["9 names are missing", "until 2027", "in F5", "[phase F5](docs/ROADMAP.md)"]
)
def test_a_typed_number_is_noticed(text: str) -> None:
    assert typed_numbers(text)
    assert not typed_numbers("`TN-SGMT` in `F5`, see [the notes](docs/v0.4.0.md#1), one of two")
