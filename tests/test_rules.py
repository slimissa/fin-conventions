"""docs/rules.md: every rule has a row, every cited rule exists, and every named place exists."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from common import tracked_files

ROOT = Path(__file__).resolve().parent.parent
RULES = (ROOT / "docs/rules.md").read_text(encoding="utf-8")
ROWS = {
    match[1]: (match[2], match[3])
    for match in re.finditer(r"^\| ([EH]\d+[a-z]?) \| (.+?) \| (.+?) \|$", RULES, re.MULTILINE)
}

# A rule of another registry, such as 4217/H7, is not one of ours. fc/H7 is.
CITATION = re.compile(r"(?<![\w/.-])(?:fc/)?([EH]\d{1,2}[a-z]?)\b(?!\.\w)")


def cited(text: str) -> set[str]:
    return set(CITATION.findall(text))


def test_the_table_is_complete_and_in_order() -> None:
    essential = [f"E{number}" for number in range(1, 9)]
    hygiene = ["H1", "H2", "H3", "H4", "H5", "H6", "H6b", "H6c", "H6d", "H7", "H8", "H9", "H10"]
    assert list(ROWS) == essential + hygiene


def test_every_cited_rule_exists() -> None:
    unknown = {}
    for name in tracked_files(ROOT):
        if name.endswith((".md", ".py", ".sh", ".yml", ".yaml")) and name != "tests/test_rules.py":
            missing = cited((ROOT / name).read_text(encoding="utf-8")) - ROWS.keys()
            if missing:
                unknown[name] = sorted(missing)
    assert unknown == {}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("see H7 and fc/H6b", {"H7", "H6b"}),
        ("E1–E8, (H99)", {"E1", "E8", "H99"}),
        ("4217/H77, sc/H78, SHA1, FILE12, E501", set()),
    ],
)
def test_what_counts_as_a_citation(text: str, expected: set[str]) -> None:
    assert cited(text) == expected


def test_every_rule_names_a_place_that_exists_or_says_why_not() -> None:
    for rule, (_, where) in ROWS.items():
        places = re.findall(r"`([\w./-]+/[\w./-]+|[A-Z]+\.md)`", where)
        assert places or where.startswith("Not applicable"), rule
        for place in places:
            assert (ROOT / place).exists(), f"{rule}: {place}"
        if where.startswith("Not applicable"):
            assert re.search(r"\bphase F\d", where), rule


def test_no_heredoc() -> None:
    for name in tracked_files(ROOT):
        if name.endswith((".sh", ".yml", ".yaml")) or name == "Makefile":
            text = (ROOT / name).read_text(encoding="utf-8")
            assert not re.search(r"<<-?\s*[\"'\\]?\w", text), name


def test_every_tool_is_seen_to_fail_and_to_be_unable_to_run() -> None:
    tools = sorted(path.stem for path in (ROOT / "tools").glob("*.py") if path.stem != "common")
    assert tools
    for tool in tools:
        text = (ROOT / f"tests/test_{tool}.py").read_text(encoding="utf-8")
        assert re.search(r"== 1\b|\b1 if\b|, 1\)", text), f"{tool}: no test reaches exit code 1"
        assert re.search(r"== 2\b", text), f"{tool}: no test reaches exit code 2"


def confused_calendars(text: str) -> list[str]:
    """The sentences that name both the SOFR rate and the bond market's USGS calendar.

    SOFR has a calendar of its own. A table cell or a line ends a sentence too.
    """
    sentences = re.split(r"(?<=[.!?;:])\s+|\s\|\s|\n\s*\n|\n(?=[-|#])", text)
    return [
        sentence
        for sentence in sentences
        if "USGS" in sentence and "SOFR" in sentence and "never `USGS`" not in sentence
    ]


def test_no_document_uses_the_bond_calendar_for_sofr() -> None:
    documents = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]
    assert len(documents) > 4
    found = {path.name: confused_calendars(path.read_text(encoding="utf-8")) for path in documents}
    assert {name: sentences for name, sentences in found.items() if sentences} == {}


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("SOFR is published on\n`USGS` days.", 1),
        ("SOFR uses `US-NYFED-SOFR`, never `USGS`.", 0),
        ("Bonds use `USGS`. SOFR has its own calendar.", 0),
        ("| `USGS` for bonds | SOFR |", 0),
    ],
)
def test_a_confused_calendar_is_noticed(text: str, count: int) -> None:
    assert len(confused_calendars(text)) == count
