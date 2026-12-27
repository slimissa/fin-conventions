"""tools/vendor_snapshots.py, with a fetch function that serves invented registries."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
import vendor_snapshots
from common import CannotRun, sha256
from vendor_snapshots import REVIEW_BY, SIBLINGS, fetch_url, main

ROOT = Path(__file__).resolve().parent.parent
VERSION = {s.name: s.version for s in SIBLINGS}
WRITE = ["--write", "--date", "2026-01-02"]


def upstream() -> dict[str, Any]:
    """One small invented file per registry, in the shape of the real ones."""
    data: dict[str, Any] = {
        "iso4217": {
            "currencies": {
                "active": [{"code": "BBB", "classification": "fund", "conversion_rate": 1.5}],
                "withdrawn": [{"code": "AAA"}],
            },
            "historical_non_iso": [{"code": "DDD"}],
            "non_iso": {"invented": [{"code": "CCC"}]},
        },
        "iso3166": {
            "countries": {
                "active": [{"alpha_2": "AA", "status": "officially-assigned"}],
                "withdrawn": [{"alpha_2": "AA", "status": "withdrawn"}],
            }
        },
        "iso10383": {
            "mics": [{"mic": "XBBB", "status": "ACTIVE"}, {"mic": "XAAA", "status": "EXPIRED"}]
        },
        "exchange_calendar": {"exchanges": [{"mic": "XBBB"}, {"mic": "XAAA"}]},
    }
    for sibling in SIBLINGS:
        data[sibling.name]["meta"] = {"version": sibling.version}
    return data


def serve(data: dict[str, Any]) -> vendor_snapshots.Fetch:
    by_url = {s.url: json.dumps(data[s.name]).encode() for s in SIBLINGS}
    return by_url.__getitem__


def run(root: Path, args: list[str], data: dict[str, Any] | None = None) -> int:
    return main(["--root", str(root), *args], fetch=serve(data or upstream()))


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_write_then_check(tmp_path: Path) -> None:
    assert run(tmp_path, WRITE) == 0
    files = tree(tmp_path)
    assert sorted(files) == sorted(name for s in SIBLINGS for name in (s.snapshot, s.meta))
    assert run(tmp_path, ["--check"]) == 0
    assert tree(tmp_path) == files, "--check must not write"


def test_two_writes_give_identical_bytes(tmp_path: Path) -> None:
    run(tmp_path, WRITE)
    first = tree(tmp_path)
    run(tmp_path, WRITE)
    assert tree(tmp_path) == first


def test_snapshot_content_is_sorted_by_code(tmp_path: Path) -> None:
    run(tmp_path, WRITE)
    codes = {
        s.name: json.loads((tmp_path / s.snapshot).read_text(encoding="utf-8"))["codes"]
        for s in SIBLINGS
    }
    assert codes == {
        "iso4217": [
            {"code": "AAA", "status": "withdrawn", "classification": None},
            {"code": "BBB", "status": "active", "classification": "fund"},
            {"code": "CCC", "status": "non_iso", "classification": None},
            {"code": "DDD", "status": "historical_non_iso", "classification": None},
        ],
        "iso3166": [
            {"alpha_2": "AA", "status": "officially-assigned"},
            {"alpha_2": "AA", "status": "withdrawn"},
        ],
        "iso10383": [
            {"mic": "XAAA", "status": "EXPIRED"},
            {"mic": "XBBB", "status": "ACTIVE"},
        ],
        "exchange_calendar": ["XAAA", "XBBB"],
    }


def test_meta_follows_contract_cc_2(tmp_path: Path) -> None:
    run(tmp_path, WRITE)
    for sibling in SIBLINGS:
        document = json.loads((tmp_path / sibling.meta).read_text(encoding="utf-8"))
        assert list(document) == ["meta"]
        meta = document["meta"]
        assert meta["source"] == sibling.repository
        assert meta["source_version"] == sibling.version
        assert meta["source_commit"] == sibling.commit
        assert (meta["vendored_at"], meta["review_by"]) == ("2026-01-02", REVIEW_BY)
        assert meta["refresh_cadence"] == "quarterly"
        assert meta["source_sha256"] == sha256(json.dumps(upstream()[sibling.name]).encode())
        assert meta["snapshot_sha256"] == sha256((tmp_path / sibling.snapshot).read_bytes())


def test_check_reports_every_changed_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(tmp_path, WRITE)
    (tmp_path / "tools/iso4217_snapshot.json").write_text('{"codes": []}\n', encoding="utf-8")
    meta = tmp_path / "tools/iso3166_snapshot.meta.json"
    meta.write_text(meta.read_text(encoding="utf-8").replace("quarterly", "rare"), encoding="utf-8")
    before = tree(tmp_path)
    capsys.readouterr()
    assert run(tmp_path, ["--check"]) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"tools/iso4217_snapshot.json: $: differs from v{VERSION['iso4217']} upstream",
        f"tools/iso3166_snapshot.meta.json: $: differs from v{VERSION['iso3166']} upstream",
    ]
    assert tree(tmp_path) == before


def test_check_needs_a_vendoring_date(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(tmp_path, WRITE)
    (tmp_path / "tools/iso10383_snapshot.meta.json").write_text('{"meta": {}}\n', encoding="utf-8")
    assert run(tmp_path, ["--check"]) == 1
    assert "iso10383_snapshot.meta.json: $.meta.vendored_at: is missing" in capsys.readouterr().err


def test_wrong_upstream_version_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = upstream()
    data["iso3166"]["meta"]["version"] = "9.9.9"
    assert run(tmp_path, WRITE, data) == 1
    assert f"is '9.9.9', but the pin is {VERSION['iso3166']!r}" in capsys.readouterr().err
    assert tree(tmp_path) == {}


def test_duplicate_upstream_entry(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = upstream()
    data["exchange_calendar"]["exchanges"].append({"mic": "XAAA"})
    assert run(tmp_path, WRITE, data) == 1
    assert "lists 'XAAA' more than once" in capsys.readouterr().err


def test_unknown_upstream_structure_cannot_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = upstream()
    del data["iso10383"]["mics"]
    assert run(tmp_path, WRITE, data) == 2
    assert "unknown structure (KeyError: 'mics')" in capsys.readouterr().err
    assert tree(tmp_path) == {}


def test_missing_committed_file_cannot_run(tmp_path: Path) -> None:
    run(tmp_path, WRITE)
    (tmp_path / "tools/iso4217_snapshot.json").unlink()
    assert run(tmp_path, ["--check"]) == 2


def test_network_failure_cannot_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(url: str, timeout: float) -> None:
        assert timeout == 60
        raise urllib.error.URLError("no route")

    run(tmp_path, WRITE)
    monkeypatch.setattr(urllib.request, "urlopen", fail)
    assert main(["--root", str(tmp_path), "--check"]) == 2
    assert capsys.readouterr().err.count("cannot fetch the file") == len(SIBLINGS)
    with pytest.raises(CannotRun):
        fetch_url(SIBLINGS[0].url)


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--write"],
        ["--write", "--date", "2026-02-30"],
        ["--check", "--date", "2026-01-02"],
        ["--check", "--write", "--date", "2026-01-02"],
    ],
)
def test_bad_arguments_exit_2(tmp_path: Path, args: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        run(tmp_path, args)
    assert caught.value.code == 2


def test_only_pinned_tags_are_fetched() -> None:
    for sibling in SIBLINGS:
        assert f"/refs/tags/v{sibling.version}/" in sibling.url
        assert re.fullmatch(r"[0-9a-f]{40}", sibling.commit)


def test_committed_snapshots_keep_expired_mics() -> None:
    iso = json.loads((ROOT / "tools/iso10383_snapshot.json").read_text(encoding="utf-8"))["codes"]
    status = {entry["mic"]: entry["status"] for entry in iso}
    exchange = json.loads(
        (ROOT / "tools/exchange_calendar_snapshot.json").read_text(encoding="utf-8")
    )["codes"]
    assert {mic: status[mic] for mic in exchange if status[mic] != "ACTIVE"} == {
        "XBSP": "EXPIRED",
        "XJKT": "EXPIRED",
        "XTAD": "EXPIRED",
    }


def test_committed_snapshots_match_their_meta_files() -> None:
    for sibling in SIBLINGS:
        meta = json.loads((ROOT / sibling.meta).read_text(encoding="utf-8"))["meta"]
        assert meta["snapshot_sha256"] == sha256((ROOT / sibling.snapshot).read_bytes())
