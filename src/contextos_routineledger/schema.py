"""A small, offline JSON Schema (draft 2020-12 subset) evaluator.

Keeping the evaluator local makes validation deterministic and dependency-light. It
supports only the keywords used by the bundled schemas; anything else fails fast
rather than silently passing.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple


class SchemaValidator:
    SUPPORTED = {
        "$schema",
        "$id",
        "$defs",
        "$ref",
        "title",
        "description",
        "type",
        "additionalProperties",
        "required",
        "properties",
        "const",
        "enum",
        "pattern",
        "minLength",
        "minItems",
        "uniqueItems",
        "items",
        "anyOf",
    }

    def __init__(self, schema: Dict[str, Any]):
        self.schema = schema
        self._assert_supported(schema)

    def _assert_supported(self, node: Any) -> None:
        if not isinstance(node, dict):
            return
        unsupported = set(node) - self.SUPPORTED
        if unsupported:
            names = ", ".join(sorted(unsupported))
            raise ValueError(f"unsupported JSON Schema keyword(s): {names}")
        for key in ("properties", "$defs"):
            for child in node.get(key, {}).values():
                self._assert_supported(child)
        if isinstance(node.get("items"), dict):
            self._assert_supported(node["items"])
        for child in node.get("anyOf", []):
            self._assert_supported(child)

    def validate(self, instance: Any) -> List[Tuple[str, str]]:
        return self._validate(instance, self.schema, "$")

    def _resolve(self, ref: str) -> Dict[str, Any]:
        if not ref.startswith("#/"):
            raise ValueError(f"only local schema references are supported: {ref}")
        node: Any = self.schema
        for token in ref[2:].split("/"):
            node = node[token.replace("~1", "/").replace("~0", "~")]
        if not isinstance(node, dict):
            raise ValueError(f"schema reference does not resolve to an object: {ref}")
        return node

    def _validate(self, instance: Any, schema: Dict[str, Any], location: str) -> List[Tuple[str, str]]:
        if "$ref" in schema:
            return self._validate(instance, self._resolve(schema["$ref"]), location)

        errors: List[Tuple[str, str]] = []
        if "anyOf" in schema:
            branches = [self._validate(instance, branch, location) for branch in schema["anyOf"]]
            if not any(not branch for branch in branches):
                errors.append((location, "does not match any allowed schema"))
            return errors

        expected = schema.get("type")
        if expected is not None and not _matches_type(instance, expected):
            return [(location, f"expected {expected}, got {_type_name(instance)}")]

        if "const" in schema and instance != schema["const"]:
            errors.append((location, f"must equal {schema['const']!r}"))
        if "enum" in schema and instance not in schema["enum"]:
            errors.append((location, f"must be one of {schema['enum']!r}"))

        if isinstance(instance, str):
            if len(instance) < schema.get("minLength", 0):
                errors.append((location, "must not be empty"))
            if "pattern" in schema and re.search(schema["pattern"], instance) is None:
                errors.append((location, f"does not match {schema['pattern']}"))

        if isinstance(instance, list):
            if len(instance) < schema.get("minItems", 0):
                errors.append((location, f"must contain at least {schema['minItems']} item(s)"))
            if schema.get("uniqueItems"):
                encoded = [json.dumps(item, sort_keys=True) for item in instance]
                if len(encoded) != len(set(encoded)):
                    errors.append((location, "must contain unique items"))
            if "items" in schema:
                for index, item in enumerate(instance):
                    errors.extend(self._validate(item, schema["items"], f"{location}[{index}]"))

        if isinstance(instance, dict):
            for key in schema.get("required", []):
                if key not in instance:
                    errors.append((f"{location}.{key}", "is required"))
            properties = schema.get("properties", {})
            if schema.get("additionalProperties") is False:
                for key in instance:
                    if key not in properties:
                        errors.append((f"{location}.{key}", "is not an allowed property"))
            for key, child_schema in properties.items():
                if key in instance:
                    errors.extend(self._validate(instance[key], child_schema, f"{location}.{key}"))

        return errors


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    raise ValueError(f"unsupported JSON Schema type: {expected}")


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    return type(value).__name__


def load_schema(path) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("schema root must be an object")
    return value
