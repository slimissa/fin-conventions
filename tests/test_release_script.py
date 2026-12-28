"""scripts/release.sh from start to end, with a local bare origin and a stand-in for gh.

Nothing here reaches GitHub. The script under test is the real one, and so are the tools it
runs, with two differences in the repository it releases: the two tools that need the network
are replaced by ones that do nothing, and the test suite holds two short files, because the full
suite would start these tests again. No step is left out.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest
from common import sha256
from repo_tree import copy_repository, git, read, write

VERSION = "9.8.7"
TAG = f"v{VERSION}"
REPORT = f"docs/{TAG}-verification.md"
FRENCH = "fr_FR.UTF-8"

# What `gh run list` prints for each mode, for the commit that main has on origin.
GH = '''#!/usr/bin/env python3
import json, os, subprocess, sys
mode, state = os.environ["GH_MODE"], os.environ["GH_STATE"]
if sys.argv[1:3] == ["auth", "status"]:
    raise SystemExit(1 if mode == "signed_out" else 0)
if sys.argv[1:3] != ["run", "list"]:
    raise SystemExit(f"unexpected call: {sys.argv[1:]}")
calls = len(open(state).read()) if os.path.exists(state) else 0
open(state, "a").write(".")
if mode == "slow" and calls == 0:
    raise SystemExit(1)
head = subprocess.check_output(["git", "rev-parse", "main"], cwd=os.environ["GH_ORIGIN"], text=True)
run = {"databaseId": 7, "headSha": head.strip(), "event": "push", "status": "completed",
       "conclusion": "success", "workflowName": "validate", "url": "https://example.org/run/7"}
if mode in ("failure", "cancelled"):
    run["conclusion"] = mode
if mode == "slow" and calls < 3:
    run.update(status="in_progress", conclusion="")
if mode == "other_commit":
    run["headSha"] = "0" * 40
print(json.dumps([] if mode == "never" else [run]))
'''


@dataclass
class World:
    """A repository to release, its origin, and the programs the script finds."""

    folder: Path
    repo: Path
    origin: Path

    def release(self, *args: str, mode: str = "success", **settings: str) -> tuple[int, str]:
        """Run the script, and return its exit code and everything it printed."""
        inherited = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("LC_", "RELEASE_", "GIT_DIR", "GIT_WORK")) and key != "DRY_RUN"
        }
        environment = {
            **inherited,
            "PATH": os.pathsep.join(
                [str(self.folder / "bin"), str(Path(sys.executable).parent), os.environ["PATH"]]
            ),
            "GH_MODE": mode,
            "GH_STATE": str(self.folder / "gh-calls"),
            "GH_ORIGIN": str(self.origin),
            "RELEASE_CI_TIMEOUT": "60" if mode == "slow" else "0",
            "RELEASE_CI_INTERVAL": "0",
            **settings,
        }
        command = [str(self.repo / "scripts/release.sh"), *(args or (VERSION,))]
        done = subprocess.run(
            command,
            cwd=self.folder,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        return done.returncode, done.stdout.decode("utf-8")

    def state(self) -> tuple[str, ...]:
        """Everything a refusal must leave alone, here and on origin."""
        refs = ("for-each-ref", "refs/heads", "refs/tags")
        return (git(self.repo, *refs), git(self.origin, *refs), git(self.repo, "status", "--short"))

    def push(self, name: str, change: Callable[[str], str]) -> None:
        """Commit and push one change to a file."""
        path = self.repo / name
        path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")
        git(self.repo, "commit", "--quiet", "--all", "--message", f"Change {name}")
        git(self.repo, "push", "--quiet", "origin", "main")

    def subjects(self) -> list[str]:
        return git(self.origin, "log", "--format=%s", "main").splitlines()

    def tags(self) -> list[str]:
        return git(self.origin, "tag").splitlines() + git(self.repo, "tag").splitlines()


@pytest.fixture
def world(tmp_path: Path) -> World:
    repo = copy_repository(tmp_path / "repo")
    for path in (repo / "tests").glob("test_*.py"):
        if path.name not in ("test_version.py", "test_check_author_name.py"):
            path.unlink()
    for name in ("vendor_snapshots.py", "check_siblings_current.py"):
        (repo / "tools" / name).write_text("print('stand-in: OK')\n", encoding="utf-8")
    changelog = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(
        changelog.replace(
            "## [Unreleased]\n", "## [Unreleased]\n\n### Added\n\n- Something new: é.\n", 1
        ),
        encoding="utf-8",
    )
    claims = read(repo / "tools/release_claims.json")
    claims[VERSION] = [{"file": "NOTICE", "contains": "fin-conventions"}]
    write(repo / "tools/release_claims.json", claims)
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "--message", "Prepare the test repository")

    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "--quiet", "origin", "main")

    (tmp_path / "bin").mkdir()
    gh = tmp_path / "bin/gh"
    gh.write_text(GH, encoding="utf-8")
    gh.chmod(0o755)
    return World(tmp_path, repo, origin)


def assert_released(world: World, commits: list[str], not_adopted: str = "Nothing") -> None:
    """The tag is right, from what origin holds."""
    assert world.subjects()[: len(commits)] == commits
    released = git(world.origin, "rev-parse", f"{TAG}^{{commit}}")
    assert released == git(world.origin, "rev-parse", "main~1")
    message = git(world.origin, "cat-file", "tag", TAG).partition("\n\n")[2]
    text = git(world.origin, "show", f"{TAG}:CHANGELOG.md")
    section = text[text.index(f"## [{VERSION}]") :].split("\n## [")[0].strip()
    assert message == section and "é" in message
    report = git(world.origin, "show", f"main:{REPORT}")
    assert released in report and "https://example.org/run/7" in report
    digest = sha256((world.repo / REPORT).read_bytes())
    assert git(world.origin, "show", f"main:{REPORT}.sha256") == f"{digest}  {REPORT}"
    assert git(world.origin, "show", "--name-only", "--format=", "main").splitlines() == [
        REPORT,
        f"{REPORT}.sha256",
    ]
    gates = read(world.repo / "tools/sentinel_gates.json")["gates"]
    for command in [" ".join(gate["argv"]) for gate in gates]:
        assert f"| `{command}` | 0 |" in report
    assert f"\n## Not adopted yet\n\n{not_adopted}\n\n## " in report
    check = ["python3", "tools/gen_registry_release.py", "--check-tag", TAG]
    assert subprocess.run([sys.executable, *check[1:]], cwd=world.repo, check=False).returncode == 0
    assert git(world.repo, "status", "--short") == ""


@pytest.mark.parametrize("language", ["C.UTF-8", FRENCH])
def test_full_release(world: World, language: str) -> None:
    days = {datetime.now(timezone.utc).date().isoformat()}
    code, output = world.release(mode="slow", LC_ALL=language)
    days.add(datetime.now(timezone.utc).date().isoformat())
    assert code == 0, output
    assert_released(
        world, [f"docs: verification report for {TAG}", f"Release {TAG}", "Prepare the test repository"]
    )
    # Between the bump and the tag, the tree is the release, so the gate compared its claims.
    assert f"check_release: OK ({VERSION}, 1 claims hold)" in output
    body = git(world.origin, "log", "-1", "--format=%B", TAG)
    assert body == f"Release {TAG}"
    manifest = json.loads(git(world.origin, "show", f"{TAG}:registry_release.json"))
    assert manifest["version"] == VERSION and manifest["released"] in days
    assert git(world.origin, "show", f"{TAG}:VERSION") == VERSION
    changed = git(world.origin, "diff", "--name-only", f"{TAG}~1", TAG).splitlines()
    assert sorted(changed) == sorted(
        [
            "CHANGELOG.md",
            "README.md",
            "VERSION",
            "conventions.json",
            "docs/facts.json",
            "fixings.json",
            "markets.json",
            "registry_release.json",
        ]
    )
    assert f"gh release create {TAG} " in output.splitlines()[-1]


def test_a_full_release_with_something_deferred(world: World) -> None:
    line = "settlement-calendar v9.9.9: ZZ-ONE: stronger evidence for 2 days"
    world.push(
        "tools/check_siblings_current.py",
        lambda text: (
            f"import sys\nassert sys.argv[1:] == ['--release']\nprint('DEFERRED: {line}')\n"
        ),
    )
    code, output = world.release()
    assert code == 0, output
    assert f"\nDEFERRED: {line}\n" in output
    assert_released(
        world,
        [
            f"docs: verification report for {TAG}",
            f"Release {TAG}",
            "Change tools/check_siblings_current.py",
        ],
        "Newer releases of the sibling registries have these changes. None of them changes or\n"
        f"withdraws an answer of this release.\n\n- {line}",
    )


def test_a_sibling_change_that_stops_a_release(world: World) -> None:
    world.push("tools/check_siblings_current.py", lambda text: "raise SystemExit(1)\n")
    code, output = world.release()
    assert code == 1
    assert "check_siblings_current.py --release: exit code: 1" in output
    assert world.tags() == []


@pytest.mark.parametrize("language", ["C.UTF-8", FRENCH])
def test_dry_run_changes_nothing(world: World, language: str) -> None:
    before = world.state()
    code, output = world.release(DRY_RUN="1", LC_ALL=language)
    assert code == 0, output
    assert world.state() == before
    assert f"bump_version: OK (now {VERSION}" in output
    assert "python3 tools/gen_registry_release.py --check" in output
    assert "7. create the annotated tag" in output
    assert not (world.folder / "gh-calls").exists()


def dirty(world: World) -> None:
    (world.repo / "stray.txt").write_text("x\n", encoding="utf-8")


def behind(world: World) -> None:
    world.push("CONTRIBUTING.md", lambda text: text + "\nMore.\n")
    git(world.repo, "reset", "--quiet", "--hard", "HEAD~1")


def ahead(world: World) -> None:
    git(world.repo, "commit", "--quiet", "--allow-empty", "--message", "Not pushed")


def tag_on_origin(world: World) -> None:
    git(world.origin, "tag", TAG, "main")


def nothing_unreleased(world: World) -> None:
    def change(text: str) -> str:
        before, _, rest = text.partition("## [Unreleased]\n")
        return f"{before}## [Unreleased]\n\n## [0.0.1] - 2026-01-02\n{rest}"

    world.push("CHANGELOG.md", change)


def false_claim(world: World) -> None:
    world.push("tools/release_claims.json", lambda text: text.replace('"fin-conventions"', '"never there"'))


def broken_link(world: World) -> None:
    world.push("CONTRIBUTING.md", lambda text: text + "\n[broken](none.md)\n")


def unusual_layout(world: World) -> None:
    world.push("markets.json", lambda text: text.replace('  "meta"', ' "meta"'))


def gate_that_writes(world: World) -> None:
    world.push("tools/check_siblings_current.py", lambda text: "open('stray.txt', 'w')\n")


def unclear_workflow(world: World) -> None:
    world.push(
        ".github/workflows/validate.yml", lambda text: text.replace("[main]", "[main, other]")
    )


REFUSALS: dict[str, tuple[Callable[[World], object], str]] = {
    "dirty_tree": (dirty, "the working tree is not clean"),
    "other_branch": (
        lambda w: git(w.repo, "switch", "--quiet", "--create", "topic"),
        "the branch is topic, not main",
    ),
    "behind_origin": (behind, "HEAD is not origin/main"),
    "ahead_of_origin": (ahead, "HEAD is not origin/main"),
    "tag_here": (lambda w: git(w.repo, "tag", TAG), f"the tag {TAG} already exists here"),
    "tag_on_origin": (tag_on_origin, f"the tag {TAG} already exists on origin"),
    "nothing_unreleased": (nothing_unreleased, "CHANGELOG.md: [Unreleased]: is empty"),
    "false_claim": (false_claim, "NOTICE does not contain"),
    "unclear_workflow": (unclear_workflow, "it is not clear that every push to main starts it"),
}

# These stop after files were generated, so the tree is not clean, and the script says how to undo.
LATE_REFUSALS: dict[str, tuple[Callable[[World], object], str]] = {
    "failing_gate": (broken_link, "none.md points to no tracked file"),
    "failing_bump": (unusual_layout, "markets.json: $: is not in its canonical layout"),
    "unexpected_file": (gate_that_writes, "other files changed too: ?? stray.txt"),
}


@pytest.mark.parametrize("name", REFUSALS)
def test_refusal(world: World, name: str) -> None:
    prepare, message = REFUSALS[name]
    prepare(world)
    before = world.state()
    code, output = world.release()
    assert code != 0
    assert message in output
    assert world.state() == before


@pytest.mark.parametrize("name", LATE_REFUSALS)
def test_late_refusal(world: World, name: str) -> None:
    prepare, message = LATE_REFUSALS[name]
    prepare(world)
    before = world.state()
    code, output = world.release()
    assert code == 1
    assert message in output and "Nothing was committed. To undo: git reset --hard" in output
    assert world.state()[:2] == before[:2]
    git(world.repo, "reset", "--quiet", "--hard")
    git(world.repo, "clean", "--quiet", "--force", "--", "registry_release.json", "stray.txt")
    assert world.state() == before


def test_signed_out_gh_is_refused(world: World) -> None:
    before = world.state()
    code, output = world.release(mode="signed_out")
    assert code == 1 and "gh is not signed in" in output
    assert world.state() == before


@pytest.mark.parametrize("args", [("1.2",), (TAG,), (VERSION, "extra")])
def test_bad_arguments_are_refused(world: World, args: tuple[str, ...]) -> None:
    before = world.state()
    assert world.release(*args)[0] == 1
    assert world.state() == before


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("failure", "CI did not succeed for"),
        ("cancelled", "CI did not succeed for"),
        ("never", "no result from CI after 0 seconds"),
        ("other_commit", "no result from CI after 0 seconds"),
    ],
)
def test_nothing_is_tagged_without_a_green_ci(world: World, mode: str, message: str) -> None:
    code, output = world.release(mode=mode)
    assert code == 1
    assert message in output and f"{TAG} was not created" in output
    assert world.subjects()[0] == f"Release {TAG}"
    assert world.tags() == []


def test_resume_after_a_red_ci(world: World) -> None:
    assert world.release(mode="failure")[0] == 1
    world.push("CONTRIBUTING.md", lambda text: text + "\nA fix.\n")
    code, output = world.release()
    assert code == 0, output
    assert "resuming" in output
    assert_released(
        world,
        [
            f"docs: verification report for {TAG}",
            "Change CONTRIBUTING.md",
            f"Release {TAG}",
        ],
    )


def test_resume_after_a_fix_to_a_listed_file(world: World) -> None:
    assert world.release(mode="failure")[0] == 1
    world.push("NOTICE", lambda text: text + "\nA fix.\n")
    before = world.state()
    code, output = world.release()
    assert code == 1
    assert "run python3 tools/gen_registry_release.py --write --version" in output
    assert world.state() == before
    day = read(world.repo / "registry_release.json")["released"]
    command = ["tools/gen_registry_release.py", "--write", "--version", VERSION, "--date", day]
    subprocess.run([sys.executable, *command], cwd=world.repo, check=True)
    world.push("registry_release.json", lambda text: text)
    code, output = world.release()
    assert code == 0, output
    assert_released(world, [f"docs: verification report for {TAG}", "Change registry_release.json"])


def test_rejected_tag_push_leaves_no_tag_and_can_resume(world: World) -> None:
    hook = world.origin / "hooks/update"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\ncase "$1" in refs/tags/*) exit 1;; esac\n', encoding="utf-8")
    hook.chmod(0o755)
    code, output = world.release()
    assert code == 1 and "the tag was not pushed" in output
    assert world.tags() == []
    hook.unlink()
    code, output = world.release()
    assert code == 0, output
    assert_released(world, [f"docs: verification report for {TAG}", f"Release {TAG}"])


def test_a_released_version_is_refused(world: World) -> None:
    assert world.release()[0] == 0
    before = world.state()
    code, output = world.release()
    assert code == 1 and f"the tag {TAG} already exists here" in output
    assert world.state() == before
