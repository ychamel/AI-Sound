"""Authoring JSON Schema (package data) and strict per-kind document validation."""

from tide.schemas.documents import KINDS, load_schema, schema_errors, validate_document

__all__ = ["KINDS", "load_schema", "schema_errors", "validate_document"]
