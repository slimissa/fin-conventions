"""Invalid fixtures, stored as one change each to a layer's valid fixture.

tests/fixtures/<layer>/invalid.json is a list of cases sorted by name. Each case has a name, one
change, and the one error the schema must then report. The change is one of:

  {"op": "remove", "path": [...]}                delete a key or a list item
  {"op": "set", "path": [...], "value": ...}     replace a value, or add a key to an object
  {"op": "append", "path": [...], "value": ...}  add an item to the list at path
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class BadChange(Exception):
    """The change does not fit the document, or leaves it as it was."""


def valid(layer: str) -> Any:
    path = FIXTURES / layer / "valid" / "complete.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_cases(layer: str) -> list[dict[str, Any]]:
    return json.loads((FIXTURES / layer / "invalid.json").read_text(encoding="utf-8"))


def step(node: Any, key: Any, path: list[Any]) -> Any:
    """The child of node under key. The key must exist."""
    fits = (isinstance(node, dict) and isinstance(key, str) and key in node) or (
        isinstance(node, list) and type(key) is int and 0 <= key < len(node)
    )
    if not fits:
        raise BadChange(f"{path}: nothing at {key!r}")
    return node[key]


def apply(document: Any, change: dict[str, Any]) -> Any:
    """A changed deep copy of the document."""
    op, path = change.get("op"), change.get("path")
    if set(change) != ({"op", "path"} if op == "remove" else {"op", "path", "value"}):
        raise BadChange(f"wrong keys for {op!r}: {sorted(change)}")
    if not isinstance(path, list) or not path:
        raise BadChange("path is not a list with at least one step")
    result = copy.deepcopy(document)
    parent = result
    for key in path[:-1]:
        parent = step(parent, key, path)
    last = path[-1]
    if op == "remove":
        step(parent, last, path)
        del parent[last]
    elif op == "set":
        if not (isinstance(parent, dict) and isinstance(last, str)):
            step(parent, last, path)
        parent[last] = copy.deepcopy(change["value"])
    elif op == "append":
        target = step(parent, last, path)
        if not isinstance(target, list):
            raise BadChange(f"{path}: is not a list")
        target.append(copy.deepcopy(change["value"]))
    else:
        raise BadChange(f"unknown op {op!r}")
    # Compared as text, because Python takes 1 and true for equal.
    if json.dumps(result, sort_keys=True) == json.dumps(document, sort_keys=True):
        raise BadChange(f"{path}: changes nothing")
    return result


def render(cases: list[dict[str, Any]]) -> str:
    """The layout of invalid.json: one line per part of a case."""
    blocks = []
    for case in cases:
        parts = [f"    {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in case.items()]
        blocks.append("  {\n" + ",\n".join(parts) + "\n  }")
    return "[\n" + ",\n".join(blocks) + "\n]\n"
