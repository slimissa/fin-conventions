"""tools/release_steps.py: each step on its own."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
import release_steps
from common import CannotRun, sha256
from release_steps import main, push_workflow, push_workflows
from repo_tree import git, write

ROOT = Path(__file__).resolve().parent.parent
COMMIT = "a" * 40
WORKFLOW = "name: validate\n\non:\n  push:\n    branches: [main]\n  pull_request:\n\njobs:\n"


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.org")
    git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/validate.yml").write_text(WORKFLOW, encoding="utf-8")
    changelog = "# Changelog\n\n## [Unreleased]\n\n## [1.2.3] - 2026-01-02\n\n### Added\n\n- é.\n\n"
    (tmp_path / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return tmp_path


def run(tree: Path, step: str, **options: Any) -> int:
    args = [part for key, value in options.items() for part in (f"--{key}", str(value))]
    return main(["--root", str(tree), step, *args])


# --- environment


def test_environment_of_the_repository() -> None:
    assert run(ROOT, "environment") == 0


def test_environment_reports_every_difference(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    actual = metadata.version("pytest")
    never = ".".join(str(part) for part in sys.version_info[:2])
    (tree / "constraints.txt").write_text(
        f'pytest==0.0.1\nno-such-package==1.0\nold==1 ; python_full_version < "{never}"\n',
        encoding="utf-8",
    )
    assert run(tree, "environment") == 1
    assert capsys.readouterr().err.splitlines() == [
        f"constraints.txt: line 1: pytest is {actual}, not 0.0.1",
        "constraints.txt: line 2: no-such-package is not installed",
    ]


@pytest.mark.parametrize("text", [None, "pytest>=1.0\n", 'a==1 ; sys_platform == "win32"\n'])
def test_environment_that_cannot_be_judged(tree: Path, text: str | None) -> None:
    if text is not None:
        (tree / "constraints.txt").write_text(text, encoding="utf-8")
    assert run(tree, "environment") == 2


# --- workflows


def test_every_workflow_a_push_starts_is_waited_for() -> None:
    started = set()
    for path in (ROOT / ".github/workflows").iterdir():
        text = path.read_text(encoding="utf-8")
        if "\n  push:" in text.split("\njobs:")[0]:
            started.add(text.split("name: ", 1)[1].split("\n", 1)[0])
    assert started
    assert set(push_workflows(ROOT)) == started


@pytest.mark.parametrize(
    ("trigger", "started"),
    [
        ("on: push\n", True),
        ("on: [push, pull_request]\n", True),
        ("on: pull_request\n", False),
        ("on: [workflow_dispatch]\n", False),
        ("on:\n  push:\n  pull_request:\n", True),
        ("on:\n  push:\n    branches: [main]\n", True),
        ('on:\n  schedule:\n    - cron: "1 2 * * *"\n  workflow_dispatch:\n', False),
    ],
)
def test_push_trigger_is_read(trigger: str, started: bool) -> None:
    expected = "demo" if started else None
    assert push_workflow("demo.yml", f"name: demo\n\n{trigger}\njobs:\n") == expected


@pytest.mark.parametrize(
    "text",
    [
        "on: push\n",
        "name: demo\njobs:\n",
        "name: demo\non: {push: {}}\njobs:\n",
        "name: demo\non:\n  - push\njobs:\n",
        "name: demo\non:\n  push:\n    paths: [docs]\njobs:\n",
        "name: demo\non:\n  push:\n    branches: [other]\njobs:\n",
        "name: demo\non:\n  push:\n    tags: ['v*']\njobs:\n",
        "name: demo\non:\n    push:\njobs:\n",
    ],
)
def test_unclear_trigger_cannot_run(text: str) -> None:
    with pytest.raises(CannotRun):
        push_workflow("demo.yml", text)


def test_no_push_workflow_cannot_run(tree: Path) -> None:
    (tree / ".github/workflows/validate.yml").unlink()
    assert run(tree, "workflows") == 2


# --- gates


def inventory(tree: Path, *gates: tuple[str, int]) -> None:
    entries = [
        {"argv": ["python3", "-c", code], "timeout_s": limit, "ok_exit_codes": [0]}
        for code, limit in gates
    ]
    write(tree / "tools/sentinel_gates.json", {"gates": entries})


def test_gates_run_in_order_and_the_manifest_check_comes_last(tree: Path) -> None:
    inventory(tree, ("open('one', 'w')", 60), ("open('one')", 60))
    (tree / "tools/gen_registry_release.py").write_text("open('one')\n", encoding="utf-8")
    log = tree / "log.json"
    assert run(tree, "gates", log=log) == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert [entry["exit_code"] for entry in entries] == [0, 0, 0]
    assert [entry["deferred"] for entry in entries] == [[], [], []]
    assert entries[-1]["command"] == "python3 tools/gen_registry_release.py --check"


def test_first_failure_stops_the_gates(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    inventory(tree, ("pass", 60), ("raise SystemExit(2)", 60), ("open('late', 'w')", 60))
    log = tree / "log.json"
    assert run(tree, "gates", log=log) == 1
    assert "exit code: 2" in capsys.readouterr().err
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert [entry["exit_code"] for entry in entries] == [0, 2]
    assert not (tree / "late").exists()


def test_gate_that_takes_too_long_fails(tree: Path) -> None:
    inventory(tree, ("while True: pass", 1))
    log = tree / "log.json"
    assert run(tree, "gates", log=log) == 1
    assert json.loads(log.read_text(encoding="utf-8"))[0]["exit_code"] == 124


def test_a_gate_that_prints_and_then_takes_too_long(
    tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What it printed is shown and kept, also when a program that it started stays behind."""
    child = "import time\nwhile True: time.sleep(1)"
    code = (
        "import subprocess, sys\n"
        "print('DEFERRED: iso4217 v9.9.9: 1 code added')\n"
        "print('é and no newline', end='')\n"
        f"child = subprocess.Popen([sys.executable, '-c', {child!r}])\n"
        "open('child', 'w').write(str(child.pid))\n"
        "while True: pass"
    )
    inventory(tree, (code, 2), ("open('late', 'w')", 60))
    log = tree / "log.json"
    monkeypatch.setattr(release_steps, "REST_OF_THE_OUTPUT_S", 1)
    try:
        assert run(tree, "gates", log=log) == 1
    finally:
        os.kill(int((tree / "child").read_text(encoding="utf-8")), signal.SIGKILL)
    assert "é and no newline" in capsys.readouterr().out
    [entry] = json.loads(log.read_text(encoding="utf-8"))
    assert entry["exit_code"] == 124
    assert entry["deferred"] == ["DEFERRED: iso4217 v9.9.9: 1 code added"]
    assert not (tree / "late").exists()


def test_the_output_of_a_gate_is_shown_while_it_runs(tree: Path) -> None:
    """The gate ends only once its first text, without a newline, was seen outside."""
    seen = "import os\nprint('first', end='')\nwhile not os.path.exists('seen'): pass"
    inventory(tree, (seen, 60))
    tool = [sys.executable, str(ROOT / "tools/release_steps.py"), "--root", str(tree)]
    (tree / "tools/gen_registry_release.py").write_text("", encoding="utf-8")
    command = [*tool, "gates", "--log", str(tree / "log.json")]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        assert process.stdout is not None
        shown = b""
        while b"first" not in shown.rpartition(b"exists('seen'): pass\n")[2]:
            chunk = os.read(process.stdout.fileno(), 1024)
            assert chunk, shown
            shown += chunk
        (tree / "seen").write_text("", encoding="utf-8")
        process.stdout.read()
    assert process.returncode == 0


def test_only_deferred_lines_are_kept(tree: Path) -> None:
    lines = ["DEFERRED: a v1.0.0: x", "not DEFERRED: b", "WARNING: c", "DEFERRED: d v2.0.0: y"]
    inventory(tree, (f"print({chr(10).join(lines)!r})", 60))
    (tree / "tools/gen_registry_release.py").write_text("", encoding="utf-8")
    log = tree / "log.json"
    assert run(tree, "gates", log=log) == 0
    entries = json.loads(log.read_text(encoding="utf-8"))
    assert [entry["deferred"] for entry in entries] == [[lines[0], lines[3]], []]


def test_a_gate_that_cannot_start_cannot_run(tree: Path) -> None:
    gate = {"argv": ["no-such-program"], "timeout_s": 60, "ok_exit_codes": [0]}
    write(tree / "tools/sentinel_gates.json", {"gates": [gate]})
    assert run(tree, "gates", log=tree / "log.json") == 2


def test_missing_inventory_cannot_run(tree: Path) -> None:
    assert run(tree, "gates", log=tree / "log.json") == 2


# --- ci


def ci_run(number: int = 1, **changes: Any) -> dict[str, Any]:
    return {
        "databaseId": number,
        "headSha": COMMIT,
        "event": "push",
        "status": "completed",
        "conclusion": "success",
        "workflowName": "validate",
        "url": f"https://example.org/{number}",
        **changes,
    }


BUSY = {"status": "in_progress", "conclusion": ""}


@pytest.mark.parametrize(
    ("runs", "code"),
    [
        ([ci_run()], 0),
        ([ci_run(1, conclusion="failure"), ci_run(2)], 0),
        ([ci_run(2, conclusion="failure"), ci_run(1)], 1),
        ([ci_run(conclusion="failure")], 1),
        ([ci_run(conclusion="cancelled")], 1),
        ([ci_run(conclusion="skipped")], 1),
        ([ci_run(conclusion="timed_out")], 1),
        ([ci_run(), ci_run(2, workflowName="extra", conclusion="failure")], 1),
        ([ci_run(1, **BUSY), ci_run(2, workflowName="extra", conclusion="failure")], 1),
        ([], 2),
        ([ci_run(**BUSY)], 2),
        ([ci_run(status="queued", conclusion=None)], 2),
        ([ci_run(headSha="b" * 40)], 2),
        ([ci_run(event="pull_request")], 2),
        ([ci_run(workflowName="other")], 2),
        ([ci_run(), ci_run(2, workflowName="extra", **BUSY)], 2),
        ({"message": "not a list"}, 2),
    ],
)
def test_ci_verdict(tree: Path, runs: Any, code: int) -> None:
    write(tree / "runs.json", runs)
    assert run(tree, "ci", commit=COMMIT, runs=tree / "runs.json") == code


def test_unreadable_runs_give_no_verdict(tree: Path) -> None:
    (tree / "runs.json").write_text("", encoding="utf-8")
    assert run(tree, "ci", commit=COMMIT, runs=tree / "runs.json") == 2


# --- notes, tag and report


def tagged(tree: Path, message: str) -> None:
    (tree / "message").write_text(message, encoding="utf-8")
    git(tree, "commit", "--quiet", "--allow-empty", "--message", "Release")
    git(tree, "tag", "--annotate", "v1.2.3", "--file=message", "--cleanup=verbatim")


def test_notes_are_the_changelog_section(tree: Path) -> None:
    assert run(tree, "notes", version="1.2.3", out=tree / "notes.md") == 0
    text = (tree / "notes.md").read_text(encoding="utf-8")
    assert text == "## [1.2.3] - 2026-01-02\n\n### Added\n\n- é.\n"


@pytest.mark.parametrize("version", ["9.9.9"])
def test_missing_section_cannot_run(tree: Path, version: str) -> None:
    assert run(tree, "notes", version=version, out=tree / "notes.md") == 2
    assert not (tree / "notes.md").exists()


def test_tag_message_is_compared_exactly(tree: Path) -> None:
    run(tree, "notes", version="1.2.3", out=tree / "notes.md")
    notes = (tree / "notes.md").read_text(encoding="utf-8")
    tagged(tree, notes)
    assert run(tree, "tag", version="1.2.3", notes=tree / "notes.md") == 0
    (tree / "notes.md").write_text(notes + "\n", encoding="utf-8")
    assert run(tree, "tag", version="1.2.3", notes=tree / "notes.md") == 1


def test_signature_is_not_part_of_the_message(tree: Path) -> None:
    signature = "-----BEGIN SSH SIGNATURE-----\nabc\n-----END SSH SIGNATURE-----\n"
    run(tree, "notes", version="1.2.3", out=tree / "notes.md")
    tagged(tree, (tree / "notes.md").read_text(encoding="utf-8") + signature)
    assert run(tree, "tag", version="1.2.3", notes=tree / "notes.md") == 0


def test_missing_tag_cannot_run(tree: Path) -> None:
    run(tree, "notes", version="1.2.3", out=tree / "notes.md")
    assert run(tree, "tag", version="1.2.3", notes=tree / "notes.md") == 2


def test_report(tree: Path) -> None:
    tagged(tree, "Release\n")
    commit = git(tree, "rev-parse", "HEAD")
    write(tree / "log.json", [{"command": "python3 tools/demo.py", "exit_code": 0}])
    write(tree / "runs.json", [ci_run(headSha=commit)])
    options = {"log": tree / "log.json", "runs": tree / "runs.json"}
    assert run(tree, "report", version="1.2.3", **options) == 0
    text = (tree / "docs/v1.2.3-verification.md").read_text(encoding="utf-8")
    assert f"| Commit | `{commit}` |" in text
    assert f"| Tag object | `{git(tree, 'rev-parse', 'v1.2.3')}` |" in text
    assert "| CI: validate | <https://example.org/1> |" in text
    assert "| `python3 tools/demo.py` | 0 |" in text
    assert wrong_reports(tree) == []


@pytest.mark.parametrize(
    ("logged", "expected"),
    [
        (
            [["DEFERRED: a v1.0.0: x"], [], ["DEFERRED: b v2.0.0: y"]],
            "Newer releases of the sibling registries have these changes. None of them changes or\n"
            "withdraws an answer of this release.\n\n- a v1.0.0: x\n- b v2.0.0: y",
        ),
        ([[], []], "Nothing"),
        ([None, None], "Not recorded: the log of the gates does not say it."),
    ],
)
def test_report_lists_what_was_not_adopted(
    tree: Path, logged: list[list[str] | None], expected: str
) -> None:
    """None stands for a log from before this section."""
    tagged(tree, "Release\n")
    gate = {"command": "python3 tools/demo.py", "exit_code": 0}
    log = [gate if lines is None else {**gate, "deferred": lines} for lines in logged]
    write(tree / "log.json", log)
    write(tree / "runs.json", [ci_run(headSha=git(tree, "rev-parse", "HEAD"))])
    options = {"log": tree / "log.json", "runs": tree / "runs.json"}
    assert run(tree, "report", version="1.2.3", **options) == 0
    text = (tree / "docs/v1.2.3-verification.md").read_text(encoding="utf-8")
    assert f"\n## Not adopted yet\n\n{expected}\n\n## " in text


def wrong_reports(root: Path) -> list[str]:
    """The reports whose hash file is missing or says something else, and the other way round."""
    wrong = []
    reports = {path for path in (root / "docs").glob("v*-verification.md")}
    hashed = {path.with_suffix("") for path in (root / "docs").glob("*.sha256")}
    for path in reports | hashed:
        name = path.relative_to(root).as_posix()
        beside = root / f"{name}.sha256"
        if not (path.is_file() and beside.is_file()):
            wrong.append(name)
        elif beside.read_bytes() != f"{sha256(path.read_bytes())}  {name}\n".encode():
            wrong.append(name)
    return sorted(wrong)


def test_every_verification_report_matches_its_hash() -> None:
    assert {"v0.1.0-verification.md", "v0.2.0-verification.md"} <= {
        path.name for path in (ROOT / "docs").iterdir()
    }
    assert wrong_reports(ROOT) == []


@pytest.mark.parametrize(
    "change",
    [
        lambda docs: (docs / "v1.0.0-verification.md").write_text("changed\n", encoding="utf-8"),
        lambda docs: (docs / "v1.0.0-verification.md").unlink(),
        lambda docs: (docs / "v1.0.0-verification.md.sha256").unlink(),
    ],
)
def test_changed_report_is_noticed(tmp_path: Path, change: Callable[[Path], Any]) -> None:
    docs, name = tmp_path / "docs", "v1.0.0-verification.md"
    docs.mkdir()
    (docs / name).write_text("report\n", encoding="utf-8")
    digest = sha256((docs / name).read_bytes())
    (docs / f"{name}.sha256").write_text(f"{digest}  docs/{name}\n", encoding="utf-8")
    assert wrong_reports(tmp_path) == []
    change(docs)
    assert wrong_reports(tmp_path) == [f"docs/{name}"]


@pytest.mark.parametrize("args", [[], ["ci", "--commit", "HEAD", "--runs", "x"], ["gates"]])
def test_bad_arguments_exit_2(tree: Path, args: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--root", str(tree), *args])
    assert caught.value.code == 2
