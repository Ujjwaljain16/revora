"""Strict JSON Schema validation against official starter-kit schemas."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


class SchemaValidationError(ValueError):
    """Raised when an input thread or output ticket violates official JSON schema."""

    def __init__(self, schema_name: str, errors: list[str]) -> None:
        self.schema_name = schema_name
        self.errors = errors
        super().__init__(f"{schema_name} validation failed: {'; '.join(errors[:5])}")


class OfficialSchemaValidator:
    """Validates payloads strictly against thread.schema.json and ticket.schema.json."""

    def __init__(self, schema_dir: Path) -> None:
        thread_schema = json.loads((schema_dir / "thread.schema.json").read_text(encoding="utf-8"))
        ticket_schema = json.loads((schema_dir / "ticket.schema.json").read_text(encoding="utf-8"))
        self._thread_validator = Draft202012Validator(thread_schema)
        self._ticket_validator = Draft202012Validator(ticket_schema)

    def validate_thread(self, payload: dict[str, Any]) -> None:
        errors = [
            f"{list(err.path)}: {err.message}"
            for err in self._thread_validator.iter_errors(payload)
        ]
        if errors:
            raise SchemaValidationError("thread.schema.json", errors)

    def validate_ticket(self, payload: dict[str, Any]) -> None:
        errors = [
            f"{list(err.path)}: {err.message}"
            for err in self._ticket_validator.iter_errors(payload)
        ]
        if errors:
            raise SchemaValidationError("ticket.schema.json", errors)
