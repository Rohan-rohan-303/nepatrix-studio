"""Load and validate JSON documents against schemas/ in the data repo."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


class SchemaValidationError(ValueError):
    def __init__(self, schema_name: str, errors: list[str]):
        self.schema_name = schema_name
        self.errors = errors
        super().__init__(f"{schema_name}: " + "; ".join(errors))


def validate_with_schema(instance: Any, schema_path: Path) -> None:
    schema_path = Path(schema_path)
    if not schema_path.is_file():
        raise SchemaValidationError(schema_path.name, [f"schema file not found: {schema_path}"])
    with open(schema_path, encoding="utf-8") as fh:
        schema = json.load(fh)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(instance), key=lambda e: (e.json_path, e.message))
    if errors:
        formatted = [f"{e.json_path}: {e.message}" for e in errors]
        raise SchemaValidationError(schema_path.name, formatted)
