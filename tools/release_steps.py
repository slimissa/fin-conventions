#!/usr/bin/env python3
"""The parts of scripts/release.sh that need more than a few lines of shell.

  environment                       the installed packages are those constraints.txt pins
  workflows                         every workflow that a push to main starts, by name
  gates --log FILE                  run every gate of tools/sentinel_gates.json and the manifest
                                    check, one by one, and stop at the first that fails; FILE
                                    gets each command with its exit code and its DEFERRED lines
  ci --commit SHA --runs FILE       judge the runs `gh run list` wrote to FILE: every workflow
                                    above must have succeeded for exactly this commit
  notes --version X.Y.Z --out FILE  write the changelog section of a version to FILE
  tag --version X.Y.Z --notes FILE  the message of the tag vX.Y.Z is exactly FILE
  report --version X.Y.Z --log FILE --runs FILE
                                    write docs/vX.Y.Z-verification.md, and its SHA-256 beside it.
                                    The DEFERRED lines go into its section "Not adopted yet"

Exits 1 when the answer is no: a wrong package, a failed gate, a failed or cancelled run, a tag
message that differs. Exits 2 when there is no answer. For `ci` that means a run is missing or
not finished, so the release script asks again until its time is up.

Usage:
  python3 tools/release_steps.py workflows
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import threading
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

from common import (
    CannotRun,
    Report,
    argument_parser,
    canonical_json,
    changelog_sections,
    load_json,
    parse_json,
    read_bytes,
    run_git,
    sha256,
    version_argument,
    write_file,
)

CONSTRAINTS = "constraints.txt"
GATES = "tools/sentinel_gates.json"
MANIFEST_CHECK = ["python3", "tools/gen_registry_release.py", "--check"]
WORKFLOWS = ".github/workflows"
TIMED_OUT = 124
DEFERRED = "DEFERRED: "
# How long to wait for the rest of the output when a program that a gate started still holds it.
REST_OF_THE_OUTPUT_S = 10


def environment(args: Any, report: Report) -> str:
    """Compare what is installed with every pin that applies to this Python."""
    count = 0
    lines = read_bytes(args.root / CONSTRAINTS, CONSTRAINTS).decode("utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        pin = re.fullmatch(
            r"([\w.-]+)==([\w.]+)(?: ; python_full_version < \"(\d+)\.(\d+)\")?", line.strip()
        )
        if pin is None:
            raise CannotRun(f"{CONSTRAINTS}: line {number}: {line!r} is not understood")
        name, wanted, major, minor = pin.groups()
        if major is not None and sys.version_info[:2] >= (int(major), int(minor)):
            continue
        count += 1
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            report.problem(CONSTRAINTS, f"line {number}", f"{name} is not installed")
            continue
        if actual != wanted:
            report.problem(CONSTRAINTS, f"line {number}", f"{name} is {actual}, not {wanted}")
    return f"{count} packages as pinned"


def push_workflow(name: str, text: str) -> str | None:
    """The name of a workflow that a push to main starts, or None when a push does not start it.

    Reads the layouts this repository uses, and refuses any other: a workflow that nobody waits
    for is worse than a release that does not start.
    """
    title = re.search(r"^name: (\S.*)$", text, flags=re.MULTILINE)
    trigger = re.search(r"^on:[ \t]*(.*)\n((?:[ \t].*\n|[ \t]*\n)*)", text, flags=re.MULTILINE)
    if title is None or trigger is None:
        raise CannotRun(f"{name}: $: has no name or no `on` that can be read")
    inline, block = trigger.groups()
    if inline:
        events = re.fullmatch(r"\[?([\w, ]+)\]?", inline)
        if events is None:
            raise CannotRun(f"{name}: on: {inline!r} is not understood")
        return title[1] if "push" in re.split(r"[ ,]+", events[1]) else None
    push = re.search(r"^  push:[ \t]*(.*)\n((?:    .*\n)*)", block, flags=re.MULTILINE)
    if push is None:
        if re.search(r"\bpush\b", block):
            raise CannotRun(f"{name}: on: names push in a way that is not understood")
        return None
    if push[1] or push[2] not in ("", "    branches: [main]\n"):
        raise CannotRun(f"{name}: on.push: it is not clear that every push to main starts it")
    return title[1]


def push_workflows(root: Path) -> list[str]:
    folder = root / WORKFLOWS
    names = sorted(path.name for path in folder.glob("*.y*ml"))
    texts = {f"{WORKFLOWS}/{name}": read_bytes(folder / name, name).decode() for name in names}
    found = [push_workflow(name, text) for name, text in texts.items()]
    started = [name for name in found if name is not None]
    if not started:
        raise CannotRun(f"{WORKFLOWS}: $: no workflow runs on a push to main")
    return started


def workflows(args: Any, report: Report) -> str:
    return f"a push to main starts: {', '.join(push_workflows(args.root))}"


def run_gate(argv: list[str], root: Path, timeout: int) -> tuple[int, str]:
    """The exit code and the standard output of a command. The output is shown as it arrives."""
    # Python would keep its output until the end when nobody looks at it directly.
    environment = {**os.environ, "PYTHONUNBUFFERED": "1"}
    readable, writable = os.pipe()
    try:
        process = subprocess.Popen(argv, cwd=root, env=environment, stdout=writable)
    except OSError:
        os.close(readable)
        raise
    finally:
        os.close(writable)
    parts: list[bytes] = []

    def show() -> None:
        while chunk := os.read(readable, 65536):
            parts.append(chunk)
            sys.stdout.buffer.write(chunk)
            sys.stdout.flush()
        os.close(readable)

    # A thread, so that a gate that prints nothing runs out of time too.
    reader = threading.Thread(target=show, daemon=True)
    reader.start()
    try:
        code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        code = TIMED_OUT
    reader.join(REST_OF_THE_OUTPUT_S)
    return code, b"".join(parts).decode("utf-8", "replace")


def gates(args: Any, report: Report) -> str:
    log: list[dict[str, Any]] = []
    try:
        inventory = [
            (gate["argv"], gate["timeout_s"], gate["ok_exit_codes"])
            for gate in load_json(args.root, GATES)["gates"]
        ]
    except (KeyError, TypeError) as error:
        raise CannotRun(f"{GATES}: $: has an unexpected structure") from error
    for argv, timeout, passing in [*inventory, (MANIFEST_CHECK, 60, [0])]:
        command = " ".join(argv)
        print(f"-- {command}", flush=True)
        try:
            code, output = run_gate(argv, args.root, timeout)
        except OSError as error:
            raise CannotRun(f"{command}: $: cannot start ({error})") from error
        deferred = [line for line in output.splitlines() if line.startswith(DEFERRED)]
        log.append({"command": command, "exit_code": code, "deferred": deferred})
        if code not in passing:
            report.problem(command, "exit code", str(code))
            break
    write_file(args.log, canonical_json(log))
    return f"{len(log)} commands, every one exited 0"


def newest_runs(args: Any) -> dict[str, dict[str, Any]]:
    """For each workflow, its newest run that a push of this commit started."""
    runs = parse_json(read_bytes(args.runs, args.runs.name), args.runs.name)
    newest: dict[str, dict[str, Any]] = {}
    try:
        for run in sorted(runs, key=lambda run: run["databaseId"]):
            if run["headSha"] == args.commit and run["event"] == "push":
                newest[run["workflowName"]] = run
    except (KeyError, TypeError) as error:
        raise CannotRun(f"{args.runs.name}: $: is not a list of runs") from error
    return newest


def ci(args: Any, report: Report) -> str:
    newest = newest_runs(args)
    # A push run of a workflow that is not in the folder counts too, once it exists.
    for name in sorted({*push_workflows(args.root), *newest}):
        run = newest.get(name)
        if run is None:
            report.blocked(f"{name}: no run for {args.commit} yet")
        elif run.get("status") != "completed":
            report.blocked(f"{name}: {run.get('status')}, {run.get('url')}")
        elif run.get("conclusion") != "success":
            report.problem(name, "conclusion", f"{run.get('conclusion')}, {run.get('url')}")
    if report.problems:
        # One failure decides, whatever the other runs still do.
        report.blockers.clear()
    return f"{', '.join(sorted(newest))} succeeded for {args.commit}"


def section(root: Path, version: str) -> bytes:
    """The heading and body of one changelog section, ending with one newline."""
    text = read_bytes(root / "CHANGELOG.md", "CHANGELOG.md").decode("utf-8")
    found = changelog_sections(text).get(version, [])
    if len(found) != 1 or not found[0][1].strip():
        raise CannotRun(f"CHANGELOG.md: [{version}]: is not there exactly once with a text")
    rest, body = found[0]
    return f"## [{version}] {rest}\n{body.rstrip()}\n".encode()


def notes(args: Any, report: Report) -> str:
    write_file(args.out, section(args.root, args.version))
    return f"wrote the changelog section of {args.version}"


def tag(args: Any, report: Report) -> str:
    """Read the tag object itself. A signature, when the user signs tags, is not the message."""
    name = f"refs/tags/v{args.version}"
    raw = run_git(["cat-file", "tag", name], args.root)
    message = raw.partition(b"\n\n")[2]
    message = re.split(rb"^-----BEGIN [A-Z ]+-----$", message, flags=re.MULTILINE)[0]
    if message != read_bytes(args.notes, args.notes.name):
        report.problem(name, "message", "differs from the changelog section")
    return f"the message of v{args.version} is the changelog section"


def not_adopted(log: list[dict[str, Any]]) -> list[str]:
    """What the sibling registries have and the release does not, as Markdown."""
    if not any("deferred" in entry for entry in log):
        return ["Not recorded: the log of the gates does not say it."]
    lines = [line for entry in log for line in entry.get("deferred", [])]
    if not lines:
        return ["Nothing"]
    return [
        "Newer releases of the sibling registries have these changes. None of them changes or",
        "withdraws an answer of this release.",
        "",
        *(f"- {line.removeprefix(DEFERRED)}" for line in lines),
    ]


def verification(args: Any, report: Report) -> str:
    version = args.version
    commit, tag_object = (
        run_git(["rev-parse", "--verify", f"refs/tags/v{version}{suffix}"], args.root)
        .decode()
        .strip()
        for suffix in ("^{commit}", "")
    )
    args.commit = commit
    log = parse_json(read_bytes(args.log, args.log.name), args.log.name)
    lines = [
        f"# v{version} verification",
        "",
        "Written by `scripts/release.sh` after the tag was pushed.",
        "",
        "| | |",
        "| --- | --- |",
        f"| Version | {version} |",
        f"| Commit | `{commit}` |",
        f"| Tag object | `{tag_object}` |",
        f"| Date (UTC) | {datetime.now(timezone.utc).date().isoformat()} |",
    ]
    lines += [f"| CI: {name} | <{run['url']}> |" for name, run in newest_runs(args).items()]
    lines += [
        "",
        "## Gates",
        "",
        "These commands ran on the release commit's files, in this order, before it was tagged.",
        "One that failed would have stopped the release.",
        "",
        "| Command | Exit code |",
        "| --- | --- |",
        *(f"| `{entry['command']}` | {entry['exit_code']} |" for entry in log),
        "",
        "## Not adopted yet",
        "",
        *not_adopted(log),
        "",
        "## Check it yourself",
        "",
        "To check the release from its tag alone:",
        "",
        "```bash",
        f"python3 tools/gen_registry_release.py --check-tag v{version}",
        "```",
    ]
    name = f"docs/v{version}-verification.md"
    content = ("\n".join(lines) + "\n").encode("utf-8")
    write_file(args.root / name, content)
    # The format of sha256sum, so that `sha256sum --check` reads it from the root.
    write_file(args.root / f"{name}.sha256", f"{sha256(content)}  {name}\n".encode())
    return f"wrote {name} and {name}.sha256"


def commit_argument(text: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a full commit hash")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    steps = parser.add_subparsers(dest="step", required=True)
    options: dict[str, tuple[Any, dict[str, Any]]] = {
        "environment": (environment, {}),
        "workflows": (workflows, {}),
        "gates": (gates, {"--log": Path}),
        "ci": (ci, {"--commit": commit_argument, "--runs": Path}),
        "notes": (notes, {"--version": version_argument, "--out": Path}),
        "tag": (tag, {"--version": version_argument, "--notes": Path}),
        "report": (verification, {"--version": version_argument, "--log": Path, "--runs": Path}),
    }
    for name, (_, wanted) in options.items():
        step = steps.add_parser(name)
        for option, kind in wanted.items():
            step.add_argument(option, type=kind, required=True)
    args = parser.parse_args(argv)
    report = Report(f"release_steps {args.step}")
    done = ""
    try:
        done = options[args.step][0](args, report)
    except CannotRun as error:
        report.failed(error)
    return report.finish(done)


if __name__ == "__main__":
    raise SystemExit(main())
