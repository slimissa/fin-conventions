"""The inventories qlf-sentinel reads: tools/sentinel_gates.json and tools/sentinel_sources.json.

The gate inventory follows client contract CC-3 and the schema vendored from qlf-sentinel. For
the source inventory, CC-4 defines only the top-level `sources` array today. The keys of its
entries are this registry's own, and may change when qlf-sentinel publishes a schema for them.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from common import sha256
from quantlib_oracle import VERSION as QUANTLIB
from vendor_fpml import SCHEMA, SCHEMES
from vendor_snapshots import SOURCES as RELEASES

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_SHA256 = "4720fdbdf4982920d2a5cad82a8ecdc34077738561c88faf337ad8aac416e495"


def read(name: str) -> Any:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


GATES: list[dict[str, Any]] = read("tools/sentinel_gates.json")["gates"]
SOURCES: list[dict[str, Any]] = read("tools/sentinel_sources.json")["sources"]


def errors(inventory: Any) -> list[str]:
    """What the vendored schema says, read in the dialect the schema names."""
    schema = read("tools/sentinel_gates.schema.json")
    dialect = jsonschema.validators.validator_for(schema, default=None)
    assert dialect is jsonschema.Draft202012Validator
    dialect.check_schema(schema)
    return [error.json_path for error in dialect(schema).iter_errors(inventory)]


def test_vendored_schema_is_the_pinned_file() -> None:
    meta = read("tools/sentinel_gates.schema.meta.json")["meta"]
    actual = sha256((ROOT / "tools/sentinel_gates.schema.json").read_bytes())
    assert actual == meta["source_sha256"] == meta["snapshot_sha256"] == SCHEMA_SHA256
    assert {"source", "source_version", "vendored_at", "review_by", "refresh_cadence"} <= set(meta)
    assert meta["source_commit"] in meta["source_url"]


def test_gate_inventory_is_valid() -> None:
    assert errors({"gates": GATES}) == []


@pytest.mark.parametrize("shell", ["sh", "bash", "/bin/bash", "powershell.exe"])
def test_shell_is_refused(shell: str) -> None:
    gates = copy.deepcopy(GATES)
    gates[0]["argv"][0] = shell
    assert errors({"gates": gates}) == ["$.gates[0].argv[0]"]


def test_inventory_makefile_and_workflow_list_the_same_commands() -> None:
    inventory = [" ".join(gate["argv"]) for gate in GATES]
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = makefile.split("\ngate:\n")[1].replace("$(PYTHON)", "python3")
    workflow = (ROOT / ".github/workflows/validate.yml").read_text(encoding="utf-8")
    # The audit needs the network and its answer changes with the day.
    workflow = workflow.split("\n  audit:\n")[0]
    install, *checks = re.findall(r"^\s+run: (.+)$", workflow, flags=re.MULTILINE)
    assert "pip install" in install
    assert inventory == [*checks, "python3 tools/check_siblings_current.py --release"]
    assert checks == [line.strip() for line in recipe.splitlines()]


def test_gate_settings() -> None:
    assert len({gate["id"] for gate in GATES}) == len(GATES)
    assert all(gate["argv"][0] == "python3" for gate in GATES)
    assert all(gate["ok_exit_codes"] == [0] for gate in GATES)
    network = [gate["id"] for gate in GATES if gate["network"]]
    assert network == ["vendor_snapshots", "check_siblings_current"]


def test_sources_match_what_the_vendoring_tools_use() -> None:
    expected = {
        "fpml_coding_schemes": (SCHEMES.url, SCHEMES.version),
        "fpml_schema": (SCHEMA.url, SCHEMA.version),
        "quantlib": (f"https://pypi.org/project/quantlib/{QUANTLIB}/", QUANTLIB),
        **{sibling.name: (sibling.url, sibling.version) for sibling in RELEASES},
    }
    assert {s["id"]: (s["url"], s["version"]) for s in SOURCES} == expected
    assert len(SOURCES) == len(expected)


def test_source_entries_are_complete() -> None:
    keys = ["id", "publisher", "url", "version", "used_for", "licence", "access"]
    for source in SOURCES:
        assert list(source) == keys
        assert all(isinstance(value, str) and value.strip() for value in source.values())
    access = {source["id"]: source["access"] for source in SOURCES}
    assert set(access.values()) == {"public", "sign_in"}
    assert [name for name, value in access.items() if value == "sign_in"] == ["fpml_schema"]


@pytest.mark.parametrize("name", ["sentinel_gates.json", "sentinel_sources.json"])
def test_authored_json_has_canonical_layout(name: str) -> None:
    raw = (ROOT / "tools" / name).read_bytes()
    assert raw.decode() == json.dumps(json.loads(raw), indent=2, ensure_ascii=False) + "\n"
