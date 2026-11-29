"""Small JSON Schema subset validator for tool arguments."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from llm_cli.tools.errors import ToolErrorCode, ToolValidationError

_TYPE_MAP: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
}


def validate_arguments(schema: Mapping[str, Any], arguments: Mapping[str, Any]) -> None:
    """Validate a small JSON Schema subset used by built-in tools."""
    if schema.get("type") != "object":
        raise ToolValidationError("Tool schema must be an object.")
    if not isinstance(arguments, Mapping):
        raise ToolValidationError("Arguments must be an object.")

    properties = schema.get("properties", {})
    required = set(schema.get("required", []))

    for name in required:
        if name not in arguments:
            raise ToolValidationError(f"Missing required argument: {name}")

    if schema.get("additionalProperties") is False:
        extras = sorted(set(arguments) - set(properties))
        if extras:
            raise ToolValidationError(f"Unexpected argument: {extras[0]}")

    for name, value in arguments.items():
        prop = properties.get(name)
        if prop is None:
            continue
        _validate_value(name, value, prop)


def _validate_value(name: str, value: Any, schema: Mapping[str, Any]) -> None:
    expected = schema.get("type")
    if expected:
        py_types = _TYPE_MAP.get(expected)
        if py_types is None:
            raise ToolValidationError(f"Unsupported schema type for {name}: {expected}")
        if expected in {"integer", "number"} and isinstance(value, bool):
            raise ToolValidationError(f"Argument {name} must be {expected}.")
        if not isinstance(value, py_types):
            raise ToolValidationError(f"Argument {name} must be {expected}.")

    if "minimum" in schema and value < schema["minimum"]:
        raise ToolValidationError(f"Argument {name} must be >= {schema['minimum']}.")
    if "maximum" in schema and value > schema["maximum"]:
        raise ToolValidationError(f"Argument {name} must be <= {schema['maximum']}.")


def error_metadata(code: ToolErrorCode, **extra: Any) -> dict[str, Any]:
    metadata: dict[str, Any] = {"error_code": code.value}
    metadata.update(extra)
    return metadata
