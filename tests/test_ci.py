"""The workflow and `make gate` run the same checks, and nothing hides an exit code."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github/workflows/validate.yml").read_text(encoding="utf-8")
MAKEFILE = (ROOT / "Makefile").read_text(encoding="utf-8")
INSTALL = "python3 -m pip install -r requirements-dev.txt -c constraints.txt"


def workflow_commands(text: str) -> list[str]:
    return re.findall(r"^\s+(?:- )?run: (.+)$", text, flags=re.MULTILINE)


def make_recipe(text: str, target: str) -> list[str]:
    block = re.search(rf"^{target}:.*\n((?:\t.+\n)+)", text, flags=re.MULTILINE)
    assert block is not None, f"no recipe for {target}"
    return [line.strip().replace("$(PYTHON)", "python3") for line in block[1].splitlines()]


def test_make_gate_runs_what_the_workflow_runs() -> None:
    install, *checks = workflow_commands(WORKFLOW)
    assert install == INSTALL
    assert checks == make_recipe(MAKEFILE, "gate")


def test_gate_runs_every_tool() -> None:
    tools = {path.name for path in (ROOT / "tools").glob("*.py")} - {"common.py"}
    called = re.findall(r"tools/(\w+\.py)", " ".join(make_recipe(MAKEFILE, "gate")))
    assert sorted(called) == sorted(tools)
    assert make_recipe(MAKEFILE, "gate")[-1] == "python3 -m pytest -q"


def test_every_make_target_is_phony_and_points_to_existing_files() -> None:
    targets = re.findall(r"^(\w+):", MAKEFILE, flags=re.MULTILINE)
    phony = re.search(r"^\.PHONY: (.+)$", MAKEFILE, flags=re.MULTILINE)
    assert phony is not None and sorted(phony[1].split()) == sorted(targets)
    for path in re.findall(r"tools/\w+\.py", MAKEFILE):
        assert (ROOT / path).is_file(), path


def test_every_step_is_named() -> None:
    steps = re.findall(r"^      - (.+)$", WORKFLOW, flags=re.MULTILINE)
    assert steps and all(step.startswith("name: ") for step in steps)
    actions = re.findall(r"^\s+uses: ", WORKFLOW, flags=re.MULTILINE)
    assert len(steps) == len(actions) + len(workflow_commands(WORKFLOW))


def test_actions_are_pinned_by_full_sha() -> None:
    uses = re.findall(r"uses: (.+)$", WORKFLOW, flags=re.MULTILINE)
    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", action), action


@pytest.mark.parametrize(
    "setting",
    [
        "permissions:\n  contents: read\n\njobs:",
        "runs-on: ubuntu-24.04",
        "timeout-minutes: 15",
        "persist-credentials: false",
        'python-version: "3.12"',
        "on:\n  push:\n  pull_request:\n",
    ],
)
def test_workflow_settings(setting: str) -> None:
    assert setting in WORKFLOW


def test_nothing_hides_an_exit_code() -> None:
    assert "continue-on-error" not in WORKFLOW
    commands = workflow_commands(WORKFLOW) + make_recipe(MAKEFILE, "gate")
    for command in commands:
        assert not re.search(r"[|;&]", command), command
        assert not command.startswith("-"), command
