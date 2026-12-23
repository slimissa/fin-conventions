"""schema.json: the data files and valid fixtures pass, and every rule has a fixture that breaks it."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from schema_rules import LAYERS, follow, rules, rules_broken_by, validator

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
SCHEMA: dict[str, Any] = json.loads((ROOT / "schema.json").read_text(encoding="utf-8"))
EXPECTED: dict[str, dict[str, str]] = json.loads(
    (FIXTURES / "expected_errors.json").read_text(encoding="utf-8")
)


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def fixture_files(kind: str) -> list[str]:
    return sorted(
        path.relative_to(FIXTURES).as_posix()
        for layer in LAYERS
        for path in (FIXTURES / layer / kind).iterdir()
    )


def errors(layer: str, data: Any) -> list[jsonschema.ValidationError]:
    return list(validator(SCHEMA, layer).iter_errors(data))


def test_schema_is_valid_draft_07() -> None:
    assert SCHEMA["$schema"] == "http://json-schema.org/draft-07/schema#"
    jsonschema.Draft7Validator.check_schema(SCHEMA)


def test_every_object_refuses_unknown_keys() -> None:
    def objects(node: Any, path: str) -> Iterator[tuple[str, dict[str, Any]]]:
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield path, node
            for key, child in node.items():
                yield from objects(child, f"{path}/{key}")
        elif isinstance(node, list):
            for index, child in enumerate(node):
                yield from objects(child, f"{path}/{index}")

    found = list(objects(SCHEMA["definitions"], "/definitions"))
    assert found
    assert [path for path, node in found if node.get("additionalProperties") is not False] == []


def test_no_number_field_accepts_a_float() -> None:
    assert '"number"' not in (ROOT / "schema.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("layer", LAYERS)
def test_data_file_is_valid(layer: str) -> None:
    data = load(ROOT / f"{layer}.json")
    assert errors(layer, data) == []
    assert data["meta"]["schema_version"] == "1.0.0"
    assert data["meta"]["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()


@pytest.mark.parametrize("name", ["schema", *LAYERS])
def test_authored_json_has_canonical_layout(name: str) -> None:
    raw = (ROOT / f"{name}.json").read_bytes()
    text = json.dumps(json.loads(raw), indent=2, ensure_ascii=False) + "\n"
    assert raw == text.encode("utf-8")


@pytest.mark.parametrize("layer", LAYERS)
def test_data_file_keys_follow_schema_order(layer: str) -> None:
    def check(node: Any, schema: Any, path: str) -> None:
        schema, _ = follow(SCHEMA, schema, [])
        if isinstance(node, dict):
            declared = [key for key in schema["properties"] if key in node]
            assert list(node) == declared, path
            for key, child in node.items():
                check(child, schema["properties"][key], f"{path}.{key}")
        elif isinstance(node, list):
            for index, child in enumerate(node):
                check(child, schema["items"], f"{path}[{index}]")

    root = {"$ref": f"#/definitions/{layer}_file"}
    check(load(ROOT / f"{layer}.json"), root, "$")
    check(load(FIXTURES / layer / "valid" / "complete.json"), root, "$")


@pytest.mark.parametrize("name", fixture_files("valid"))
def test_valid_fixture_passes(name: str) -> None:
    data = load(FIXTURES / name)
    assert errors(name.split("/")[0], data) == []
    # The root oneOf, which editors use, accepts it too.
    assert list(jsonschema.Draft7Validator(SCHEMA).iter_errors(data)) == []


@pytest.mark.parametrize("name", fixture_files("invalid"))
def test_invalid_fixture_breaks_exactly_one_rule(name: str) -> None:
    found = errors(name.split("/")[0], load(FIXTURES / name))
    assert [{"path": e.json_path, "message": e.message} for e in found] == [EXPECTED[name]]


def test_expected_errors_lists_exactly_the_invalid_fixtures() -> None:
    assert sorted(EXPECTED) == fixture_files("invalid")


@pytest.mark.parametrize("layer", LAYERS)
def test_every_rule_has_an_invalid_fixture(layer: str) -> None:
    broken = {
        rule
        for path in (FIXTURES / layer / "invalid").iterdir()
        for error in errors(layer, load(path))
        for rule in rules_broken_by(SCHEMA, layer, error)
    }
    wanted = rules(SCHEMA, layer)
    assert {rule[0] for rule in wanted} >= {"enum", "const", "required", "conditional"}
    assert sorted(wanted - broken) == []


def test_a_new_rule_without_a_fixture_is_noticed() -> None:
    schema = copy.deepcopy(SCHEMA)
    schema["definitions"]["meta"]["required"].append("maintainer")
    new = rules(schema, "fixings") - rules(SCHEMA, "fixings")
    assert new == {("required", "/definitions/meta", "maintainer")}


@pytest.mark.parametrize("layer", LAYERS)
def test_impossible_date_is_refused(layer: str) -> None:
    data = load(ROOT / f"{layer}.json")
    data["meta"]["updated"] = "2026-02-30"
    assert [e.json_path for e in errors(layer, data)] == ["$.meta.updated"]


def test_one_record_may_cover_several_fpml_codes() -> None:
    data = load(FIXTURES / "conventions" / "valid" / "complete.json")
    assert any(len(r["aliases"]["fpml"]) > 1 for r in data["records"]["day_count"])
