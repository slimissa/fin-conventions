"""tools/gen_facts.py, and the rule that every number in the README is computed."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from gen_facts import END, FACTS, README, START, main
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


def outside_the_table(text: str) -> str:
    before, _, rest = text.partition(START)
    return before + rest.partition(END)[2]


def test_repository_facts_are_current() -> None:
    assert main(["--check"]) == 0


def test_facts() -> None:
    facts = read(ROOT / FACTS)
    assert set(facts) == {"version", "schema_version", "concepts", "sources", "gates"}
    assert facts["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert facts["gates"] == len(read(ROOT / "tools/sentinel_gates.json")["gates"])
    assert facts["concepts"]["fixing"]["universe"] is None
    names = {source["name"] for source in facts["sources"]}
    assert {"FpML", "iso4217", "iso3166", "iso10383", "exchange-calendar"} <= names


def test_two_writes_give_identical_bytes(tree: Path) -> None:
    before = [(tree / name).read_bytes() for name in (FACTS, README)]
    assert run(tree, "--write") == 0
    assert [(tree / name).read_bytes() for name in (FACTS, README)] == before


def test_write_changes_only_the_table(tree: Path) -> None:
    path = tree / README
    old = path.read_text(encoding="utf-8")
    (tree / "VERSION").write_text("9.8.7\n", encoding="utf-8")
    assert run(tree, "--write") == 0
    new = path.read_text(encoding="utf-8")
    assert "| Version | 9.8.7 |" in new
    assert outside_the_table(new) == outside_the_table(old)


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
    assert [(tree / name).read_bytes() for name in (FACTS, README)] == before


@pytest.mark.parametrize("text", ["", START, f"{END}\n{START}", f"{START}\n{START}\n{END}"])
@pytest.mark.parametrize("mode", ["--write", "--check"])
def test_markers_are_required(
    tree: Path, capsys: pytest.CaptureFixture[str], text: str, mode: str
) -> None:
    (tree / README).write_text(f"{text}\n", encoding="utf-8")
    assert run(tree, mode) == 1
    assert "README.md: $: needs one line" in capsys.readouterr().err
    assert (tree / README).read_text(encoding="utf-8") == f"{text}\n"


@pytest.mark.parametrize("name", [FACTS, README, "VERSION", "tools/sentinel_gates.json"])
def test_missing_file_cannot_run(tree: Path, name: str) -> None:
    (tree / name).unlink()
    assert run(tree, "--check") == 2


def test_no_count_is_typed_in_the_readme() -> None:
    text = outside_the_table((ROOT / README).read_text(encoding="utf-8"))
    assert [match[0] for match in A_COUNT.finditer(text)] == []


@pytest.mark.parametrize(
    "text", ["13 codes", "80 FpML codes", "1,204 records", "11 `gates`", "gates: 11", "Rules (18)"]
)
def test_a_typed_count_is_noticed(text: str) -> None:
    assert A_COUNT.search(text)


# What a README says about a branch or a version goes stale at the next release.
STALE = re.compile(r"\bmain\b|\d+\.\d+\.\d+\b")


def test_readme_stays_true_after_a_release() -> None:
    text = outside_the_table((ROOT / README).read_text(encoding="utf-8"))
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
