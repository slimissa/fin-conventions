"""Shared helpers for the tools in this directory: strict JSON, safe writes, exit codes.

This is a library, not a check, so it has no command line.

Exit codes used by every tool:
  0  the check passed
  1  the check ran and found a problem
  2  the check could not run (missing file, bad JSON, no network, bad arguments)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any, NoReturn

PASSED = 0
PROBLEM = 1
CANNOT_RUN = 2

DEFAULT_ROOT = Path(__file__).resolve().parent.parent

LAYER_FILES = ("conventions.json", "markets.json", "fixings.json")


class CannotRun(Exception):
    """The check could not run. Reported with exit code 2."""


class ForbiddenValue(CannotRun):
    """The file is JSON, but holds something this registry forbids. Reported with exit code 1."""


class Report:
    """Collects every problem, so that a tool prints all of them and not only the first."""

    def __init__(self, tool: str) -> None:
        self.tool = tool
        self.problems: list[str] = []
        self.blockers: list[str] = []

    def problem(self, file: str, where: str, what: str) -> None:
        self.problems.append(f"{file}: {where}: {what}")

    def blocked(self, message: str) -> None:
        self.blockers.append(message)

    def failed(self, error: CannotRun) -> None:
        """Record an exception under the exit code it stands for."""
        if isinstance(error, ForbiddenValue):
            self.problems.append(str(error))
        else:
            self.blockers.append(str(error))

    def finish(self, passed: str) -> int:
        """Print the failures and one summary line, and return the exit code."""
        for line in [*self.problems, *self.blockers]:
            print(line, file=sys.stderr)
        if self.blockers:
            print(
                f"{self.tool}: CANNOT RUN ({len(self.blockers)} blocker(s), "
                f"{len(self.problems)} problem(s))"
            )
            return CANNOT_RUN
        if self.problems:
            print(f"{self.tool}: FAILED ({len(self.problems)} problem(s))")
            return PROBLEM
        print(f"{self.tool}: OK ({passed})")
        return PASSED


def read_bytes(path: Path, name: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise CannotRun(f"{name}: $: cannot read the file ({error.strerror})") from error


def parse_json(raw: bytes, name: str) -> Any:
    """Parse JSON, refusing floats, NaN, Infinity and duplicate keys."""

    def refuse_number(literal: str) -> NoReturn:
        raise ForbiddenValue(f"{name}: $: the number {literal} is not an integer")

    def refuse_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ForbiddenValue(f"{name}: $: the key {key!r} appears twice in one object")
            result[key] = value
        return result

    try:
        return json.loads(
            raw.decode("utf-8"),
            parse_float=refuse_number,
            parse_constant=refuse_number,
            object_pairs_hook=refuse_duplicates,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CannotRun(f"{name}: $: not valid JSON ({error})") from error


def load_json(root: Path, name: str) -> Any:
    """Read a JSON file named relative to the root."""
    return parse_json(read_bytes(root / name, name), name)


def run_git(arguments: list[str], root: Path) -> bytes:
    """The output of one git command. Any failure of git becomes CannotRun."""
    command = ["git", *arguments]
    shown = " ".join(command)
    # A private or missing remote must fail, not wait for a password. LC_ALL=C keeps the
    # messages of git in English, whatever the language of the machine.
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        done = subprocess.run(
            command, cwd=root, env=environment, capture_output=True, check=True, timeout=60
        )
    except subprocess.CalledProcessError as error:
        lines = error.stderr.decode("utf-8", "replace").strip().splitlines()
        reason = lines[0] if lines else f"exit code {error.returncode}"
        raise CannotRun(f"{shown}: $: {reason}") from error
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CannotRun(f"{shown}: $: {error}") from error
    return done.stdout


def tracked_files(root: Path) -> list[str]:
    """Every file git tracks under the root, as paths relative to it."""
    return sorted(run_git(["ls-files", "-z"], root).decode("utf-8").split("\0")[:-1])


def generated_json(data: Any) -> bytes:
    """The one layout every generated file uses."""
    text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    return text.encode("utf-8")


def write_file(path: Path, content: bytes) -> None:
    """Replace a file in one step, so that a failure never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        temporary.write_bytes(content)
        os.replace(temporary, path)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        raise CannotRun(f"{path.name}: $: cannot write the file ({error.strerror})") from error


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def parse_date(text: Any) -> date | None:
    """A date written exactly YYYY-MM-DD, or None."""
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def date_argument(text: str) -> str:
    """argparse type for a YYYY-MM-DD date. A bad date exits 2, like any bad argument."""
    if parse_date(text) is None:
        raise argparse.ArgumentTypeError(f"{text!r} is not a YYYY-MM-DD date")
    return text


def argument_parser(doc: str | None) -> argparse.ArgumentParser:
    """A parser that shows the module docstring and accepts --root."""
    parser = argparse.ArgumentParser(
        description=doc, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--root", type=Path, default=DEFAULT_ROOT, help="repository root (default: this one)"
    )
    return parser
