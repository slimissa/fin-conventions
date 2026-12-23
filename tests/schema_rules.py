"""Read the testable rules out of schema.json, and name the rule an error broke.

A rule is one enum, one const, one required field, one forbidden field (a field
whose schema is {"not": {}}, which nothing satisfies) or one conditional. Rules are identified by their place in the schema after following every $ref, so a shared
definition counts once however many places refer to it.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import jsonschema

LAYERS = ("conventions", "markets", "fixings")

Rule = tuple[str, ...]

# Preferred to the schema false, whose errors do not name the field.
FORBIDDEN: dict[str, Any] = {"not": {}}


def pointer(path: list[str]) -> str:
    return "/" + "/".join(path)


def follow(schema: dict[str, Any], node: Any, path: list[str]) -> tuple[Any, list[str]]:
    """Follow a $ref to the definition it names."""
    while isinstance(node, dict) and "$ref" in node:
        path = node["$ref"].removeprefix("#/").split("/")
        node = schema
        for key in path:
            node = node[key]
    return node, path


def layer_schema(schema: dict[str, Any], layer: str) -> dict[str, Any]:
    """The schema for one data file."""
    return {
        "$schema": schema["$schema"],
        "$ref": f"#/definitions/{layer}_file",
        "definitions": schema["definitions"],
    }


def validator(schema: dict[str, Any], layer: str) -> jsonschema.Draft7Validator:
    return jsonschema.Draft7Validator(
        layer_schema(schema, layer),
        format_checker=jsonschema.Draft7Validator.FORMAT_CHECKER,
    )


def rules(schema: dict[str, Any], layer: str) -> set[Rule]:
    """Every rule reachable from one layer's file definition."""
    found: set[Rule] = set()
    seen: set[str] = set()

    def visit(node: Any, path: list[str]) -> None:
        node, path = follow(schema, node, path)
        here = pointer(path)
        if node == FORBIDDEN:
            found.add(("forbidden", here))
        if not isinstance(node, dict) or here in seen:
            return
        seen.add(here)
        for field in node.get("required", []):
            found.add(("required", here, field))
        for keyword in ("enum", "const"):
            if keyword in node:
                found.add((keyword, here))
        if "if" in node:
            found.add(("conditional", here))
        for name, child in node.get("properties", {}).items():
            visit(child, [*path, "properties", name])
        if "items" in node:
            visit(node["items"], [*path, "items"])
        for index, child in enumerate(node.get("allOf", [])):
            visit(child, [*path, "allOf", str(index)])
        for branch in ("then", "else"):
            if branch in node:
                visit(node[branch], [*path, branch])

    visit({"$ref": f"#/definitions/{layer}_file"}, [])
    return found


def rules_broken_by(
    schema: dict[str, Any], layer: str, error: jsonschema.ValidationError
) -> Iterator[Rule]:
    """The rule an error reports, and any conditional it sits inside."""
    node: Any = layer_schema(schema, layer)
    path: list[str] = []
    # The library leaves $ref out of its paths, so follow references before each step.
    for step in [s for s in error.absolute_schema_path if s != "$ref"][:-1]:
        node, path = follow(schema, node, path)
        if step == "if":
            continue
        if step in ("then", "else") and "if" in node:
            yield ("conditional", pointer(path))
        node = node[step]
        path = [*path, str(step)]
    node, path = follow(schema, node, path)
    keyword = str(error.validator)
    if keyword == "required":
        for field in error.validator_value:
            if field not in error.instance and f"'{field}'" in error.message:
                yield ("required", pointer(path), field)
    elif keyword == "not":
        yield ("forbidden", pointer(path))
    elif keyword in ("enum", "const"):
        yield (keyword, pointer(path))
