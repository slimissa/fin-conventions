"""tools/common.py: strict JSON, safe writes, dates and exit codes."""

from __future__ import annotations

from pathlib import Path

import pytest
from common import (
    CannotRun,
    ForbiddenValue,
    Report,
    generated_json,
    parse_date,
    parse_json,
    write_file,
)


@pytest.mark.parametrize("literal", ["0.5", "1.0", "1e3", "NaN", "Infinity"])
def test_non_integer_numbers_are_refused(literal: str) -> None:
    with pytest.raises(ForbiddenValue, match=f"the number {literal} is not an integer"):
        parse_json(f'{{"a": {literal}}}'.encode(), "x.json")


def test_duplicate_keys_are_refused() -> None:
    with pytest.raises(ForbiddenValue, match="the key 'a' appears twice"):
        parse_json(b'{"a": 1, "a": 2}', "x.json")


@pytest.mark.parametrize("raw", [b"{", b"\xff", b""])
def test_bad_json_cannot_run(raw: bytes) -> None:
    with pytest.raises(CannotRun, match="not valid JSON") as caught:
        parse_json(raw, "x.json")
    assert not isinstance(caught.value, ForbiddenValue)


def test_generated_json_layout() -> None:
    assert generated_json({"b": "é", "a": [1]}) == '{\n  "a": [\n    1\n  ],\n  "b": "é"\n}\n'.encode()


def test_write_file_replaces_and_leaves_nothing_behind(tmp_path: Path) -> None:
    target = tmp_path / "new" / "a.json"
    write_file(target, b"one\n")
    write_file(target, b"two\n")
    assert target.read_bytes() == b"two\n"
    assert [p.name for p in target.parent.iterdir()] == ["a.json"]


@pytest.mark.parametrize("text", ["2026-02-30", "20260101", "2026-1-1", "2026-01-01\n", None, 5])
def test_parse_date_refuses(text: object) -> None:
    assert parse_date(text) is None


def test_report_prints_everything_and_picks_the_exit_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = Report("demo")
    assert report.finish("fine") == 0
    report.problem("a.json", "$.x", "is wrong")
    report.failed(ForbiddenValue("b.json: $: forbidden"))
    assert report.finish("fine") == 1
    report.failed(CannotRun("c.json: $: missing"))
    capsys.readouterr()
    assert report.finish("fine") == 2
    out, err = capsys.readouterr()
    assert err.splitlines() == ["a.json: $.x: is wrong", "b.json: $: forbidden", "c.json: $: missing"]
    assert out == "demo: CANNOT RUN (1 blocker(s), 2 problem(s))\n"
