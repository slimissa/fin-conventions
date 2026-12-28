"""tools/gen_registry_release.py, on a copy of this repository."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from common import meta_name, sha256, vendored_files
from gen_registry_release import MANIFEST, main
from repo_tree import copy_repository, git, read, write

VERSION = "9.8.7"
WRITE = ["--write", "--version", VERSION, "--date", "2026-01-02"]


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = copy_repository(tmp_path / "repo")
    # After the first release the repository has a manifest of its own.
    (root / MANIFEST).unlink(missing_ok=True)
    (root / "VERSION").write_text(f"{VERSION}\n", encoding="utf-8")
    return root


def run(tree: Path, *args: str) -> int:
    return main(["--root", str(tree), *args])


def release(tree: Path, tag: str = f"v{VERSION}") -> None:
    """Commit everything and tag it."""
    git(tree, "add", "--all")
    git(tree, "commit", "--quiet", "--message", "Release")
    git(tree, "tag", "--annotate", tag, "--message", "Release")


def test_write_then_check(tree: Path) -> None:
    assert run(tree, *WRITE) == 0
    first = (tree / MANIFEST).read_bytes()
    assert run(tree, "--check") == 0
    assert run(tree, *WRITE) == 0
    assert (tree / MANIFEST).read_bytes() == first


def test_manifest_content(tree: Path) -> None:
    run(tree, *WRITE)
    manifest = read(tree / MANIFEST)
    assert manifest["registry"] == "fin-conventions"
    assert (manifest["version"], manifest["tag"]) == (VERSION, f"v{VERSION}")
    assert manifest["released"] == "2026-01-02"
    paths = [entry["path"] for entry in manifest["files"]]
    assert paths == sorted(set(paths))
    assert MANIFEST not in paths
    vendored = vendored_files(tree)
    assert {
        "conventions.json",
        "markets.json",
        "fixings.json",
        "schema.json",
        "registry_release.schema.json",
        "LICENSE",
        "NOTICE",
        "VERSION",
        "docs/source-notes.md",
        "docs/divergence_triage.json",
        "fin_conventions/__init__.py",
        "fin_conventions/_shared.py",
        "fin_conventions/adjusted.py",
        "fin_conventions/business_day.py",
        "fin_conventions/calendars.py",
        "fin_conventions/day_count.py",
        "fin_conventions/roll.py",
        "fin_conventions/schedule.py",
        "tests/fixtures/engine/adjusted_schedules.json",
        "tests/fixtures/engine/business_days.json",
        "tests/fixtures/engine/chained_dates.json",
        "tests/fixtures/engine/day_count.json",
        "tests/fixtures/engine/icma.json",
        "tests/fixtures/engine/published.json",
        "tests/fixtures/engine/roll_schedules.json",
        "tests/fixtures/engine/rolls.json",
        "tests/fixtures/engine/schedule.json",
        *vendored,
        *(meta_name(name) for name in vendored),
    } == set(paths)
    for entry in manifest["files"]:
        content = (tree / entry["path"]).read_bytes()
        assert (entry["bytes"], entry["sha256"]) == (len(content), sha256(content))
    assert [vendor["file"] for vendor in manifest["vendors"]] == vendored
    assert manifest["counts"]["fixing"]["universe"] is None
    assert manifest["counts"]["stub"] == {"records": 4, "verdicts": 0, "universe": 4}


def test_new_vendored_file_is_listed_without_a_change_here(tree: Path) -> None:
    meta = read(tree / "tools/iso4217_snapshot.meta.json")
    write(tree / "tools/new/list.json", {"codes": []})
    write(tree / "tools/new/list.meta.json", meta)
    assert run(tree, *WRITE) == 0
    paths = [entry["path"] for entry in read(tree / MANIFEST)["files"]]
    assert {"tools/new/list.json", "tools/new/list.meta.json"} <= {*paths}


def test_new_engine_file_and_reference_value_are_listed(tree: Path) -> None:
    new = {"fin_conventions/new.py", "fin_conventions/deep/er.py", "tests/fixtures/engine/new.csv"}
    left_out = {"fin_conventions/notes.txt", "tests/fixtures/engine/.hidden"}
    for name in new | left_out:
        (tree / name).parent.mkdir(exist_ok=True)
        (tree / name).write_text("new\n", encoding="utf-8")
    assert run(tree, *WRITE) == 0
    paths = {entry["path"] for entry in read(tree / MANIFEST)["files"]}
    assert new <= paths
    assert not left_out & paths


@pytest.mark.parametrize("folder", ["fin_conventions", "tests/fixtures/engine"])
def test_empty_folder_cannot_run(tree: Path, folder: str) -> None:
    shutil.rmtree(tree / folder)
    assert run(tree, *WRITE) == 2


def test_crlf_is_hashed_as_git_stores_it(tree: Path) -> None:
    run(tree, *WRITE)
    expected = (tree / MANIFEST).read_bytes()
    path = tree / "NOTICE"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert run(tree, *WRITE) == 0
    assert (tree / MANIFEST).read_bytes() == expected
    release(tree)
    assert run(tree, "--check-tag", f"v{VERSION}") == 0


@pytest.mark.parametrize("name", ["markets.json", "NOTICE", "tools/iso4217_snapshot.json"])
def test_changed_file_fails_the_check(
    tree: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    run(tree, *WRITE)
    (tree / name).write_bytes((tree / name).read_bytes() + b"\n")
    capsys.readouterr()
    assert run(tree, "--check") == 1
    lines = capsys.readouterr().err.splitlines()
    assert lines[0] == f"{name}: $: differs from the manifest"
    assert lines[-1].startswith(f"{MANIFEST}: $: is not what --write gives; run python3")


def test_wrong_version_is_not_written(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tree / "VERSION").write_text("1.0.0\n", encoding="utf-8")
    assert run(tree, *WRITE) == 1
    assert capsys.readouterr().err == f"VERSION: $: holds 1.0.0, not {VERSION}\n"
    assert not (tree / MANIFEST).exists()


@pytest.mark.parametrize(
    ("change", "path"),
    [
        (lambda m: m.pop("released"), "$"),
        (lambda m: m.update(registry="other"), "$.registry"),
        (lambda m: m.update(extra=1), "$"),
        (lambda m: m["files"][0].update(sha256="ABC"), "$.files[0].sha256"),
        (lambda m: m["counts"].pop("roll"), "$.counts"),
        (lambda m: m["vendors"][0].update(review_by="soon"), "$.vendors[0].review_by"),
    ],
)
def test_manifest_must_follow_its_schema(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Any, path: str
) -> None:
    run(tree, *WRITE)
    manifest = read(tree / MANIFEST)
    change(manifest)
    write(tree / MANIFEST, manifest)
    capsys.readouterr()
    assert run(tree, "--check") == 1
    assert capsys.readouterr().err.startswith(f"{MANIFEST}: {path}: ")


def test_check_tag_reads_the_tag_and_not_the_working_tree(tree: Path) -> None:
    run(tree, *WRITE)
    release(tree)
    (tree / "markets.json").write_text("changed\n", encoding="utf-8")
    (tree / MANIFEST).unlink()
    assert run(tree, "--check-tag", f"v{VERSION}") == 0
    assert run(tree, "--check") == 2


def forge(tree: Path, change: Any) -> None:
    run(tree, *WRITE)
    manifest = read(tree / MANIFEST)
    change(manifest)
    write(tree / MANIFEST, manifest)
    release(tree)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m["files"][0].update(bytes=1), "bytes, not 1"),
        (lambda m: m["files"][0].update(sha256="0" * 64), f"not {'0' * 64}"),
        (lambda m: m["files"][0].update(path="gone.txt"), "gone.txt: is listed but not in the"),
        (lambda m: m.update(version="1.0.0"), "describes v"),
        (lambda m: m.pop("files"), "'files' is a required property"),
    ],
)
def test_release_that_does_not_match_its_manifest(
    tree: Path, capsys: pytest.CaptureFixture[str], change: Any, message: str
) -> None:
    forge(tree, change)
    capsys.readouterr()
    assert run(tree, "--check-tag", f"v{VERSION}") == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1 and message in lines[0]


def test_release_without_a_manifest(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    release(tree)
    assert run(tree, "--check-tag", f"v{VERSION}") == 1
    assert f"v{VERSION}: {MANIFEST}: is not in the release" in capsys.readouterr().err


def test_missing_tag_cannot_run(tree: Path) -> None:
    assert run(tree, "--check-tag", "v1.0.0") == 2


def test_newest_tag(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tree, "tag", "wrappers/go/v99.0.0")
    git(tree, "tag", "v99.0.0-rc1")
    assert run(tree, "--check-newest-tag") == 0
    assert "no vX.Y.Z tag exists" in capsys.readouterr().out
    run(tree, *WRITE)
    release(tree)
    assert run(tree, "--check-newest-tag") == 0
    assert f"v{VERSION}, " in capsys.readouterr().out
    git(tree, "tag", "v10.0.0")
    assert run(tree, "--check-newest-tag") == 1


def test_shallow_clone_cannot_run(tree: Path, tmp_path: Path) -> None:
    git(tree, "commit", "--quiet", "--allow-empty", "--message", "Second")
    clone = tmp_path / "shallow"
    git(tmp_path, "clone", "--quiet", "--depth=1", tree.as_uri(), str(clone))
    assert run(clone, "--check-newest-tag") == 2


@pytest.mark.parametrize("name", ["LICENSE", "conventions.json", "tools/iso3166_snapshot.json"])
def test_missing_file_cannot_run(tree: Path, name: str) -> None:
    (tree / name).unlink()
    assert run(tree, *WRITE) == 2


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--write"],
        ["--write", "--version", "1.0", "--date", "2026-01-02"],
        ["--write", "--version", "1.0.0", "--date", "today"],
        ["--check", "--version", "1.0.0"],
        ["--check-tag", "1.0.0"],
        ["--check-tag", "v1.0.0-rc1"],
    ],
)
def test_bad_arguments_exit_2(tree: Path, args: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        run(tree, *args)
    assert caught.value.code == 2


def test_schema_covers_the_concepts_of_the_gates_file() -> None:
    root = Path(__file__).resolve().parent.parent
    schema = json.loads((root / "registry_release.schema.json").read_text(encoding="utf-8"))
    gates = read(root / "tools/coverage_gates.json")["concepts"]
    assert schema["properties"]["counts"]["required"] == [gate["concept"] for gate in gates]
