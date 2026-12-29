"""Each check belongs to the right workflow, and nothing hides an exit code."""

from __future__ import annotations

import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest
from quantlib_oracle import VERSION as QUANTLIB

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / ".github/workflows"
MAKEFILE = (ROOT / "Makefile").read_text(encoding="utf-8")
WORKFLOWS = {path.name: path.read_text(encoding="utf-8") for path in sorted(FOLDER.iterdir())}
VALIDATE = WORKFLOWS["validate.yml"]
SCHEDULED = WORKFLOWS["scheduled-checks.yml"]
DIVERGENCE = WORKFLOWS["divergence.yml"]
GATE, AUDIT = VALIDATE.split("\n  audit:\n")
CHECKS, REST = SCHEDULED.split("\n  audit:\n")
DAILY_AUDIT, REST = REST.split("\n  # Also when a check failed.")
ADOPT, REPORT = REST.split("\n  adopt:\n")[1].split("\n  report:\n")
WEEKLY, WEEKLY_REPORT = DIVERGENCE.split("\n  report:\n")
INSTALL = "python3 -m pip install -r requirements-dev.txt -c constraints.txt"
INSTALL_QUANTLIB = (
    "python3 -m pip install -r requirements-divergence.txt -c constraints.txt "
    "-c constraints-divergence.txt"
)
PIP_AUDIT = [
    "python3 -m pip install pip-audit==2.10.1",
    "python3 -m pip_audit --strict -r requirements-divergence.txt -r constraints.txt "
    "-r constraints-divergence.txt",
]
RUN_URL = "https://example.org/run/1"
EVERY_WORKFLOW = pytest.mark.parametrize("name", WORKFLOWS)

# A sibling's release must not turn a push red, so this one runs on the schedule only.
SCHEDULE_ONLY = "check_siblings_current.py"

NOT_IN_THE_GATE = {
    "common.py": "a library",
    SCHEDULE_ONLY: "runs on the schedule and in the release script",
    "release_steps.py": "holds parts of the release script",
    "bump_version.py": "changes files, so only the release script runs it",
    "gen_registry_release.py": "describes a release, so it runs on the schedule and in the script",
}


def workflow_commands(text: str) -> list[str]:
    """The one-line commands."""
    return re.findall(r"^\s+run: ([^|\n].*)$", text, flags=re.MULTILINE)


def make_recipe(text: str, target: str) -> list[str]:
    block = re.search(rf"^{target}:.*\n((?:\t.+\n)+)", text, flags=re.MULTILINE)
    assert block is not None, f"no recipe for {target}"
    return [line.strip().replace("$(PYTHON)", "python3") for line in block[1].splitlines()]


def script_of(job: str) -> str:
    """The shell script of a job that has one step."""
    return textwrap.dedent(job.split("        run: |\n")[1])


def test_the_workflows() -> None:
    assert list(WORKFLOWS) == ["divergence.yml", "scheduled-checks.yml", "validate.yml"]


def test_make_gate_runs_what_the_workflow_runs() -> None:
    install, *checks = workflow_commands(GATE)
    assert install == INSTALL
    assert checks == make_recipe(MAKEFILE, "gate")


def test_gate_runs_every_tool_without_a_reason_not_to() -> None:
    tools = {path.name for path in (ROOT / "tools").glob("*.py")} - NOT_IN_THE_GATE.keys()
    called = re.findall(r"tools/(\w+\.py)", " ".join(make_recipe(MAKEFILE, "gate")))
    assert sorted(called) == sorted(tools)
    assert make_recipe(MAKEFILE, "gate")[-1] == "python3 -m pytest -q"
    assert SCHEDULE_ONLY not in MAKEFILE + VALIDATE


def test_scheduled_workflow_runs_the_checks_that_depend_on_the_day() -> None:
    assert workflow_commands(CHECKS) == [
        INSTALL,
        "python3 tools/check_snapshot_freshness.py",
        "python3 tools/check_recheck_dates.py",
        "python3 tools/vendor_snapshots.py --check",
        f'python3 tools/{SCHEDULE_ONLY} --output "$GITHUB_OUTPUT"',
        "python3 tools/gen_registry_release.py --check-newest-tag",
    ]
    # Without the tags, a repository with releases would look like one without.
    assert "          fetch-depth: 0\n" in CHECKS


def test_dependencies_are_audited_on_each_push_and_every_day() -> None:
    assert workflow_commands(AUDIT) == workflow_commands(DAILY_AUDIT) == PIP_AUDIT
    assert AUDIT.strip() == DAILY_AUDIT.strip()
    # The answer changes with the day, so a push without a change could fail the gate.
    inventory = (ROOT / "tools/sentinel_gates.json").read_text(encoding="utf-8")
    assert "audit" not in MAKEFILE + inventory


def test_weekly_workflow_runs_quantlib() -> None:
    assert workflow_commands(WEEKLY) == [
        INSTALL_QUANTLIB,
        "python3 tools/quantlib_oracle.py --check-live",
        "python3 -m pytest -q tests/test_properties.py",
    ]
    assert "\n          HYPOTHESIS_PROFILE: weekly\n" in WEEKLY
    assert all("HYPOTHESIS_PROFILE" not in text for text in (VALIDATE, CHECKS, MAKEFILE))


def test_quantlib_is_pinned_and_stays_out_of_the_gate() -> None:
    pins = (ROOT / "constraints-divergence.txt").read_text(encoding="utf-8")
    assert pins == f"quantlib=={QUANTLIB}\n"
    wanted = (ROOT / "requirements-divergence.txt").read_text(encoding="utf-8")
    assert wanted == "-r requirements-dev.txt\nquantlib\n"
    for name in ("requirements.txt", "requirements-dev.txt", "constraints.txt"):
        assert "quantlib" not in (ROOT / name).read_text(encoding="utf-8").lower()
    assert "divergence" not in GATE + CHECKS + MAKEFILE


@pytest.mark.parametrize(("text", "count"), [(CHECKS, 5), (WEEKLY, 2)])
def test_scheduled_checks_all_run_after_a_failure(text: str, count: int) -> None:
    steps = re.findall(r"^      - name: .+\n(?:        .+\n?)+", text, flags=re.MULTILINE)
    checks = [step for step in steps if re.search(r"run: python3 (tools/|-m pytest)", step)]
    assert len(checks) == count
    assert all("\n        if: ${{ !cancelled() }}\n" in step for step in checks)


def test_every_make_target_is_phony_and_points_to_existing_files() -> None:
    targets = re.findall(r"^(\w+):", MAKEFILE, flags=re.MULTILINE)
    phony = re.search(r"^\.PHONY: (.+)$", MAKEFILE, flags=re.MULTILINE)
    assert phony is not None and sorted(phony[1].split()) == sorted(targets)
    for path in re.findall(r"tools/\w+\.py", MAKEFILE):
        assert (ROOT / path).is_file(), path


@EVERY_WORKFLOW
def test_every_step_is_named(name: str) -> None:
    steps = re.findall(r"^      - (.+)$", WORKFLOWS[name], flags=re.MULTILINE)
    assert steps and all(step.startswith("name: ") for step in steps)
    does = re.findall(r"^        (?:uses|run): ", WORKFLOWS[name], flags=re.MULTILINE)
    assert len(steps) == len(does)


@EVERY_WORKFLOW
def test_actions_are_pinned_by_full_sha(name: str) -> None:
    uses = re.findall(r"uses: (.+)$", WORKFLOWS[name], flags=re.MULTILINE)
    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", action), action


@EVERY_WORKFLOW
def test_common_settings(name: str) -> None:
    text = WORKFLOWS[name]
    assert "\npermissions:\n  contents: read\n\njobs:\n" in text
    jobs = len(re.findall(r"^  \w+:\n(?=    )", text.split("\njobs:\n")[1], flags=re.MULTILINE))
    assert text.count("    runs-on: ubuntu-24.04\n") == jobs
    assert text.count("    timeout-minutes: 15\n") == jobs
    # The jobs that write issues need neither the repository nor Python.
    working = jobs - text.count("\n  report:\n") - text.count("\n  adopt:\n")
    assert text.count("persist-credentials: false") == text.count("actions/checkout@") == working
    assert text.count('python-version: "3.12"') == text.count("actions/setup-python@") == working


def test_when_the_workflows_run() -> None:
    assert "\non:\n  push:\n    branches: [main]\n  pull_request:\n\n" in VALIDATE
    assert '\non:\n  schedule:\n    - cron: "17 5 * * *"\n  workflow_dispatch:\n\n' in SCHEDULED
    assert '\non:\n  schedule:\n    - cron: "41 4 * * 1"\n  workflow_dispatch:\n\n' in DIVERGENCE


def test_only_the_two_issue_jobs_may_write_and_only_issues() -> None:
    writes = {name: re.findall(r"\S+: write", text) for name, text in WORKFLOWS.items()}
    assert writes == {
        "divergence.yml": ["issues: write"],
        "scheduled-checks.yml": ["issues: write", "issues: write"],
        "validate.yml": [],
    }
    for job in (ADOPT, REPORT):
        assert "    permissions:\n      issues: write\n    steps:\n" in job


def test_both_report_jobs_differ_only_in_their_words() -> None:
    expected = REPORT.replace("Scheduled checks failing", "QuantLib divergence check failing")
    expected = expected.replace("needs: [checks, audit, adopt]", "needs: checks")
    expected = expected.replace("The daily checks", "The weekly QuantLib comparison")
    assert WEEKLY_REPORT == expected != REPORT


def test_report_runs_only_after_a_scheduled_failure() -> None:
    assert REPORT.startswith(
        "    needs: [checks, audit, adopt]\n    if: ${{ failure() && github.event_name == 'schedule' }}\n"
    )
    assert "GH_TOKEN: ${{ github.token }}" in REPORT
    assert "uses:" not in REPORT


@EVERY_WORKFLOW
def test_nothing_hides_an_exit_code(name: str) -> None:
    text = WORKFLOWS[name]
    assert "continue-on-error" not in text and "|| true" not in text
    for command in [*workflow_commands(text), *make_recipe(MAKEFILE, "gate")]:
        assert not re.search(r"[|;&]", command), command
        assert not command.startswith("-"), command


def run_job(
    folder: Path, job: str, listing: str, viewing: str = "exit 9", **settings: str
) -> tuple[int, list[str]]:
    """Run the script of a job with a stand-in for gh. Returns its exit code and gh's calls."""
    log = folder / "calls"
    log.write_text("", encoding="utf-8")
    stub = folder / "gh"
    stub.write_text(
        '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$LOG"\n'
        f'if [ "$2" = list ]; then {listing}; fi\n'
        f'if [ "$2" = view ]; then {viewing}; fi\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    environment = {
        "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
        "LOG": str(log),
        "RUN_URL": RUN_URL,
        **settings,
    }
    # The options GitHub uses for `shell: bash`.
    command = ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script_of(job)]
    done = subprocess.run(command, env=environment, capture_output=True, check=False)
    return done.returncode, log.read_text(encoding="utf-8").splitlines()


def run_report(folder: Path, listing: str) -> tuple[int, list[str]]:
    words = {"TITLE": "Scheduled checks failing", "SUBJECT": "The daily checks"}
    return run_job(folder, REPORT, listing, **words)


def test_report_opens_an_issue_when_none_is_open(tmp_path: Path) -> None:
    code, calls = run_report(tmp_path, "true")
    assert code == 0
    assert calls[1:] == [
        "issue create --title Scheduled checks failing "
        "--body The daily checks failed: https://example.org/run/1"
    ]
    assert "        shell: bash\n" in REPORT
    assert "          TITLE: Scheduled checks failing\n" in REPORT
    assert "          SUBJECT: The daily checks\n" in REPORT


def test_report_comments_on_the_open_issue(tmp_path: Path) -> None:
    code, calls = run_report(tmp_path, "echo 7")
    assert code == 0
    assert calls[1:] == [
        "issue comment 7 --body The daily checks failed again: https://example.org/run/1"
    ]


def test_report_fails_when_the_issues_cannot_be_listed(tmp_path: Path) -> None:
    code, calls = run_report(tmp_path, "exit 4")
    assert code == 4
    assert len(calls) == 1


# --- the issue about sibling releases

WAITING = "settlement-calendar v0.6.0 (fails from 2027-02-10); iso4217 v2.1.0 (fails from 2027-02-14)"
ADOPT_TITLE = "A sibling registry has a release to adopt"
LIST_CALL = (
    "issue list --state open --limit 1000 --json number,title --jq "
    "map(select(.title == env.TITLE).number) | min // empty"
)


def body(siblings: str) -> str:
    return (
        "These releases of sibling registries change something that this registry copies, or "
        "cannot be used:\n\n"
        f"{siblings}\n\nThe output of the check says more: {RUN_URL}\n\n"
        "CONTRIBUTING.md says what to do. The daily checks fail from the day named above, and at "
        "once for a release that cannot be used."
    )


def run_adopt(
    folder: Path,
    siblings: str,
    listing: str = "true",
    current: str | None = None,
    checked: str = "true",
) -> tuple[int, str]:
    """current is the body of the open issue. Returns the exit code and gh's calls as one text."""
    viewing = "exit 9"
    if current is not None:
        (folder / "body").write_bytes(current.encode("utf-8"))
        viewing = f"cat '{folder / 'body'}'"
    settings = {"TITLE": ADOPT_TITLE, "SIBLINGS": siblings, "CHECKED": checked}
    code, calls = run_job(folder, ADOPT, listing, viewing, **settings)
    return code, "\n".join(calls)


@pytest.mark.parametrize("siblings", [WAITING, "settlement-calendar v0.7.0 (cannot be used)"])
def test_adopt_opens_an_issue(tmp_path: Path, siblings: str) -> None:
    code, calls = run_adopt(tmp_path, siblings)
    assert code == 0
    create = f"issue create --title {ADOPT_TITLE} --body {body(siblings)}"
    assert calls == f"{LIST_CALL}\n{create}"


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_adopt_says_nothing_twice(tmp_path: Path, newline: str) -> None:
    """The link to the run is another one every day, and does not count."""
    current = body(WAITING).replace("/run/1", "/run/0").replace("\n", newline)
    code, calls = run_adopt(tmp_path, WAITING, "echo 7", current)
    assert code == 0
    assert calls == f"{LIST_CALL}\nissue view 7 --json body --jq .body"


SHORTER = "iso4217 v2.1.0 (fails from 2027-02-14)"
UNUSABLE = "settlement-calendar v0.7.0 (cannot be used)"


@pytest.mark.parametrize(
    ("current", "siblings"),
    [
        (body(SHORTER), WAITING),
        # The list that is left is a part of the one before.
        (body(WAITING), SHORTER),
        # A change waits, and then a release comes that cannot be used. The issue stays open.
        (body(WAITING), UNUSABLE),
        (body(SHORTER), f"{UNUSABLE}; {SHORTER}"),
        ("", WAITING),
        ("Somebody wrote here.", "settlement-calendar v0.6.0 (fails from 2027-02-10) *"),
    ],
)
def test_adopt_updates_the_issue(tmp_path: Path, current: str, siblings: str) -> None:
    code, calls = run_adopt(tmp_path, siblings, "echo 7", current)
    assert code == 0
    assert calls == (
        f"{LIST_CALL}\nissue view 7 --json body --jq .body\n"
        f"issue edit 7 --body {body(siblings)}\n"
        f"issue comment 7 --body The list is now: {siblings}. See {RUN_URL}"
    )


def test_adopt_closes_the_issue_when_nothing_is_left(tmp_path: Path) -> None:
    code, calls = run_adopt(tmp_path, "", "echo 7", body(WAITING))
    assert code == 0
    close = "issue close 7 --comment No sibling release is to adopt any more, and none is "
    close += f"unusable: {RUN_URL}"
    assert calls == f"{LIST_CALL}\n{close}"


def test_adopt_does_nothing_without_a_release_and_an_issue(tmp_path: Path) -> None:
    assert run_adopt(tmp_path, "") == (0, LIST_CALL)


@pytest.mark.parametrize("siblings", ["", WAITING])
def test_adopt_fails_when_the_issues_cannot_be_listed(tmp_path: Path, siblings: str) -> None:
    assert run_adopt(tmp_path, siblings, "exit 4") == (4, LIST_CALL)


def test_adopt_fails_when_the_issue_cannot_be_read(tmp_path: Path) -> None:
    code, calls = run_adopt(tmp_path, WAITING, "echo 7")
    assert code == 9 and "issue edit" not in calls


def test_with_two_open_issues_the_older_one_is_used() -> None:
    """The query gives the smallest number of the issues that have exactly this title."""
    query = "--jq 'map(select(.title == env.TITLE).number) | min // empty'"
    assert query in ADOPT and query in REPORT


def test_adopt_refuses_to_run_without_a_check(tmp_path: Path) -> None:
    for checked in ("", "false"):
        assert run_adopt(tmp_path, "", "echo 7", body(WAITING), checked) == (1, "")


def test_when_adopt_runs() -> None:
    """On the schedule, also after a failed check, and only when the check gave an answer."""
    assert ADOPT.startswith(
        "    needs: checks\n    if: ${{ !cancelled() && github.event_name == 'schedule' && "
        "needs.checks.outputs.siblings_checked == 'true' }}\n"
    )
    outputs = re.search(r"^    outputs:\n((?:      .+\n)+)", CHECKS, flags=re.MULTILINE)
    assert outputs is not None
    assert outputs[1].splitlines() == [
        f"      {name}: ${{{{ steps.siblings.outputs.{name} }}}}"
        for name in ("siblings_checked", "siblings")
    ]
    step = CHECKS[CHECKS.index("        id: siblings\n") :].split("\n\n")[0]
    assert f"run: python3 tools/{SCHEDULE_ONLY} --output" in step


def test_the_values_reach_the_script_through_the_environment() -> None:
    assert f"          TITLE: {ADOPT_TITLE}\n" in ADOPT
    assert "          SIBLINGS: ${{ needs.checks.outputs.siblings }}\n" in ADOPT
    assert "          CHECKED: ${{ needs.checks.outputs.siblings_checked }}\n" in ADOPT
    assert "uses:" not in ADOPT and "        shell: bash\n" in ADOPT
    for job in (ADOPT, REPORT):
        assert "${{" not in script_of(job)
