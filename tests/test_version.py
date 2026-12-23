"""VERSION is one SemVer line, and the test suite cannot reach the network."""

from __future__ import annotations

import re
import socket
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_semver_with_one_trailing_newline() -> None:
    text = (ROOT / "VERSION").read_bytes().decode("utf-8")
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert re.fullmatch(r"\d+\.\d+\.\d+", text[:-1])


def test_network_is_blocked() -> None:
    with pytest.raises(RuntimeError, match="must not use the network"):
        socket.create_connection(("127.0.0.1", 9))
