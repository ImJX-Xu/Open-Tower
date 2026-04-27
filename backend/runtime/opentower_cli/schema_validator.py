from __future__ import annotations

import json
from pathlib import Path
from typing import Any


TYPE_CHECKERS = {
    "string": lambda value: isinstance(value, str),
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
}


def _schema_path(root: Path, schema_name: str) -> Path:
    return root / "docs" / "platform" / "schemas" / f"{schema_name}.json"


def load_schema(root: Path, schema_name: str) -> dict[str, Any]:
    return json.loads(_schema_path(root, schema_name).read_text(encoding="utf-8"))


def _format_path(path: tuple[str, ...]) -> str:
    if not path:
        return "<root>"
    rendered = path[0]
    for component in path[1:]:
        if component.startswith("["):
            rendered += component
        else:
            rendered += f".{component}"
    return rendered


def _fail(schema_name: str, path: tuple[str, ...], message: str) -> None:
    raise ValueError(
        f"Schema validation failed for {schema_name} at {_format_path(path)}: {message}"
    )


def _validate_type(*, schema_name: str, path: tuple[str, ...], schema: dict[str, Any], value: Any) -> None:
    expected_type = schema.get("type")
    if expected_type and expected_type in TYPE_CHECKERS and not TYPE_CHECKERS[expected_type](value):
        _fail(schema_name, path, f"expected type {expected_type}")


def _validate_scalar_rules(*, schema_name: str, path: tuple[str, ...], schema: dict[str, Any], value: Any) -> None:
    if "enum" in schema and value not in schema["enum"]:
        _fail(schema_name, path, f"value {value!r} is not in enum {schema['enum']!r}")
    if "const" in schema and value != schema["const"]:
        _fail(schema_name, path, f"value {value!r} does not match const {schema['const']!r}")
    if isinstance(value, str) and "minLength" in schema and len(value) < int(schema["minLength"]):
        _fail(schema_name, path, f"string length must be >= {schema['minLength']}")
    if isinstance(value, list) and "minItems" in schema and len(value) < int(schema["minItems"]):
        _fail(schema_name, path, f"array length must be >= {schema['minItems']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            _fail(schema_name, path, f"number must be >= {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            _fail(schema_name, path, f"number must be <= {schema['maximum']}")


def _validate_object(*, schema_name: str, path: tuple[str, ...], schema: dict[str, Any], value: dict[str, Any]) -> None:
    required = schema.get("required", [])
    missing = [field for field in required if field not in value]
    if missing:
        _fail(schema_name, path, f"missing required fields {', '.join(missing)}")

    properties = schema.get("properties", {})
    additional_properties = schema.get("additionalProperties", True)
    if additional_properties is False:
        extras = sorted(field for field in value if field not in properties)
        if extras:
            _fail(schema_name, path, f"unexpected fields {', '.join(extras)}")

    for name, rules in properties.items():
        if name not in value:
            continue
        _validate_against_schema(
            schema_name=schema_name,
            path=path + (name,),
            schema=rules,
            value=value[name],
        )


def _validate_array(*, schema_name: str, path: tuple[str, ...], schema: dict[str, Any], value: list[Any]) -> None:
    item_schema = schema.get("items")
    if not isinstance(item_schema, dict):
        return
    for index, item in enumerate(value):
        _validate_against_schema(
            schema_name=schema_name,
            path=path + (f"[{index}]",),
            schema=item_schema,
            value=item,
        )


def _validate_against_schema(
    *,
    schema_name: str,
    path: tuple[str, ...],
    schema: dict[str, Any],
    value: Any,
) -> None:
    _validate_type(schema_name=schema_name, path=path, schema=schema, value=value)
    _validate_scalar_rules(schema_name=schema_name, path=path, schema=schema, value=value)

    expected_type = schema.get("type")
    if expected_type == "object" and isinstance(value, dict):
        _validate_object(schema_name=schema_name, path=path, schema=schema, value=value)
    if expected_type == "array" and isinstance(value, list):
        _validate_array(schema_name=schema_name, path=path, schema=schema, value=value)


def validate_payload(root: Path, schema_name: str, payload: dict[str, Any]) -> None:
    schema = load_schema(root, schema_name)
    _validate_against_schema(schema_name=schema_name, path=(), schema=schema, value=payload)
