"""schema.json: the data files and valid fixtures pass, and every rule has a fixture that breaks it."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from cases import BadChange, apply, load_cases, render, valid
from schema_rules import LAYERS, follow, rules, rules_broken_by, validator

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
SCHEMA: dict[str, Any] = json.loads((ROOT / "schema.json").read_text(encoding="utf-8"))
SCHEMA_ID = "https://github.com/slimissa/fin-conventions/schema/"
CASES = [(layer, case) for layer in LAYERS for case in load_cases(layer)]


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def errors(layer: str, data: Any) -> list[jsonschema.ValidationError]:
    return list(validator(SCHEMA, layer).iter_errors(data))


def test_schema_is_valid_draft_07() -> None:
    assert SCHEMA["$schema"] == "http://json-schema.org/draft-07/schema#"
    jsonschema.Draft7Validator.check_schema(SCHEMA)


def without_texts(node: Any) -> Any:
    """A schema without its descriptions. A field that is named description stays."""
    if isinstance(node, dict):
        return {
            key: without_texts(child)
            for key, child in node.items()
            if key != "description" or not isinstance(child, str)
        }
    return [without_texts(child) for child in node] if isinstance(node, list) else node


def when(field: str, value: dict[str, Any], then: dict[str, Any]) -> dict[str, Any]:
    return {"if": {"required": [field], "properties": {field: value}}, "then": then}


def without(field: str) -> dict[str, Any]:
    return {"properties": {field: {"not": {}}}}


def test_what_changed_since_version_1_1_0() -> None:
    """Every rule that schema 1.2.0 adds. The fixture is the schema of release 0.2.0."""
    expected = load(FIXTURES / "schema_v0.2.0.json")
    adjustment = expected["definitions"]["business_day_adjustment"]
    adjustment["properties"]["following_weekdays"] = {
        "type": "array",
        "minItems": 1,
        "uniqueItems": True,
        "items": {"$ref": "#/definitions/weekday"},
    }
    adjustment["properties"]["chained"] = {"const": True}
    others = {"enum": ["none", "following", "preceding"]}
    adjustment["allOf"] += [
        when("direction", {"enum": ["nearest"]}, {"required": ["following_weekdays"]}),
        when("direction", others, without("following_weekdays")),
        when("direction", {"enum": ["none", "preceding", "nearest"]}, without("chained")),
        when("stay_in_month", {"const": False}, without("chained")),
    ]
    roll = expected["definitions"]["roll_rule"]
    kinds = roll["properties"]["kind"]["enum"]
    roll["properties"]["after_day"] = {"type": "integer", "minimum": 1, "maximum": 24}
    # The new kind takes no other field, so it joins every list that forbids one.
    for part in roll["allOf"]:
        listed = part["if"]["properties"]["kind"]["enum"]
        if "none" in listed:
            listed.append("chained")
    kinds.append("chained")
    not_counted = {"enum": [kind for kind in kinds if kind != "nth_weekday_of_month"]}
    roll["allOf"].insert(-1, when("kind", not_counted, without("after_day")))
    rules_now = without_texts({key: value for key, value in SCHEMA.items() if key != "$id"})
    assert SCHEMA["$id"] == f"{SCHEMA_ID}1.2.0"
    assert rules_now == expected
    assert "description" in rules_now["definitions"]["meta"]["properties"]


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
    assert SCHEMA["$id"] == f"{SCHEMA_ID}{data['meta']['schema_version']}"
    assert SCHEMA["description"].startswith(f"Schema {data['meta']['schema_version']} ")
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
    check(valid(layer), root, "$")


@pytest.mark.parametrize("layer", LAYERS)
def test_valid_fixture_passes(layer: str) -> None:
    data = valid(layer)
    assert errors(layer, data) == []
    # The root oneOf, which editors use, accepts it too.
    assert list(jsonschema.Draft7Validator(SCHEMA).iter_errors(data)) == []


@pytest.mark.parametrize(
    ("layer", "case"), CASES, ids=[f"{layer}-{case['name']}" for layer, case in CASES]
)
def test_invalid_case_breaks_exactly_one_rule(layer: str, case: dict[str, Any]) -> None:
    found = errors(layer, apply(valid(layer), case["change"]))
    assert [{"path": e.json_path, "message": e.message} for e in found] == [case["error"]]


@pytest.mark.parametrize("layer", LAYERS)
def test_invalid_cases_are_sorted_unique_and_laid_out(layer: str) -> None:
    cases = load_cases(layer)
    names = [case["name"] for case in cases]
    assert names == sorted(set(names))
    assert all(list(case) == ["name", "change", "error"] for case in cases)
    text = (FIXTURES / layer / "invalid.json").read_text(encoding="utf-8")
    assert text == render(cases)


def test_fixture_folders_hold_only_the_files_the_tests_read() -> None:
    for layer in LAYERS:
        found = {
            p.relative_to(FIXTURES / layer).as_posix() for p in (FIXTURES / layer).rglob("*.*")
        }
        assert found == {"invalid.json", "valid/complete.json"}


@pytest.mark.parametrize(
    ("concept", "field", "value"),
    [
        ("business_day", "adjustment", {"direction": "following", "stay_in_month": True}),
        (
            "business_day",
            "adjustment",
            {"direction": "following", "stay_in_month": True, "chained": True},
        ),
        ("roll", "rule", {"kind": "chained"}),
        ("roll", "rule", {"kind": "none"}),
        ("roll", "rule", {"kind": "nth_weekday_of_month", "weekday": "friday", "nth": 2}),
    ],
)
def test_other_valid_rules(concept: str, field: str, value: dict[str, Any]) -> None:
    data = valid("conventions")
    data["records"][concept][0][field] = value
    assert errors("conventions", data) == []


@pytest.mark.parametrize("layer", LAYERS)
def test_every_rule_has_an_invalid_case(layer: str) -> None:
    broken = {
        rule
        for case in load_cases(layer)
        for error in errors(layer, apply(valid(layer), case["change"]))
        for rule in rules_broken_by(SCHEMA, layer, error)
    }
    wanted = rules(SCHEMA, layer)
    assert {rule[0] for rule in wanted} >= {"enum", "const", "required", "conditional"}
    assert sorted(wanted - broken) == []


def test_a_new_rule_without_a_case_is_noticed() -> None:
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
    data = valid("conventions")
    assert any(len(r["aliases"]["fpml"]) > 1 for r in data["records"]["day_count"])


DOCUMENT = {"a": [1, {"b": True}], "c": "text"}


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"op": "remove", "path": ["a", 0]}, {"a": [{"b": True}], "c": "text"}),
        ({"op": "remove", "path": ["c"]}, {"a": [1, {"b": True}]}),
        ({"op": "set", "path": ["a", 1, "b"], "value": 1}, {"a": [1, {"b": 1}], "c": "text"}),
        ({"op": "set", "path": ["d"], "value": None}, {**DOCUMENT, "d": None}),
        ({"op": "append", "path": ["a"], "value": 2}, {"a": [1, {"b": True}, 2], "c": "text"}),
    ],
)
def test_change_is_applied_to_a_copy(change: dict[str, Any], expected: Any) -> None:
    before = copy.deepcopy(DOCUMENT)
    assert apply(DOCUMENT, change) == expected
    assert DOCUMENT == before


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"op": "remove", "path": ["z"]}, "nothing at 'z'"),
        ({"op": "remove", "path": ["a", 2]}, "nothing at 2"),
        ({"op": "remove", "path": ["a", -1]}, "nothing at -1"),
        ({"op": "set", "path": ["z", "b"], "value": 1}, "nothing at 'z'"),
        ({"op": "set", "path": ["a", 2], "value": 1}, "nothing at 2"),
        ({"op": "set", "path": ["c", "x"], "value": 1}, "nothing at 'x'"),
        ({"op": "append", "path": ["c"], "value": 1}, "is not a list"),
        ({"op": "append", "path": ["z"], "value": 1}, "nothing at 'z'"),
        ({"op": "set", "path": ["c"], "value": "text"}, "changes nothing"),
        ({"op": "move", "path": ["c"], "value": 1}, "unknown op 'move'"),
        ({"op": "set", "path": ["c"]}, "wrong keys"),
        ({"op": "remove", "path": ["c"], "value": 1}, "wrong keys"),
        ({"op": "remove", "path": []}, "at least one step"),
    ],
)
def test_bad_change_is_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(BadChange, match=message):
        apply(DOCUMENT, change)
