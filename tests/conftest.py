"""Shared pytest setup.

tools/ and the engine are on the import path. Tests have no network access and do not see
personal git settings.

The property tests have two profiles, chosen by the variable HYPOTHESIS_PROFILE. gate, the
default, tries the same examples on every run. weekly tries many more, at random.
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path
from typing import Any, NoReturn

import pytest
from hypothesis import settings

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]

settings.register_profile("gate", derandomize=True, database=None, deadline=None, max_examples=300)
settings.register_profile(
    "weekly", derandomize=False, database=None, deadline=None, max_examples=20_000
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "gate"))


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every attempt to open a connection or resolve a name fail."""

    def refuse(*args: Any, **kwargs: Any) -> NoReturn:
        raise RuntimeError("the test suite must not use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture(autouse=True)
def ignore_git_settings(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: Any) -> None:
    """Keep the user's git settings, such as commit signing, out of the test repositories."""
    empty = tmp_path_factory.getbasetemp() / "empty.gitconfig"
    empty.touch()
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
