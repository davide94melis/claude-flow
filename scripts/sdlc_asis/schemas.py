"""Loading of the as-is JSON Schemas and validation of documents against them.

The schemas live in ``<plugin root>/templates/asis/<name>.schema.json`` and are found
from this file, so the lookup works wherever the plugin is installed. In the
claude-flow mirror the plugin root is the repository root and the same path holds.
"""
from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator

SCHEMA_NAMES = ("claim", "evidence", "landscape", "manifest", "phase", "discovery-items")
SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "templates" / "asis"
ROOT_PATH = "<root>"


def _check_name(name: object) -> None:
    if name not in SCHEMA_NAMES:
        raise ValueError(f"unknown schema name {name!r}; expected one of {', '.join(SCHEMA_NAMES)}")


@lru_cache(maxsize=None)
def _load_checked(name: str) -> dict:
    """Read ``<name>.schema.json`` and verify it is a valid draft-07 schema (once per name)."""
    path = SCHEMAS_DIR / f"{name}.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    Draft7Validator.check_schema(schema)
    return schema


@lru_cache(maxsize=None)
def _validator(name: str) -> Draft7Validator:
    return Draft7Validator(_load_checked(name))


def load_schema(name: str) -> dict:
    """Return the schema ``name``, one of claim, evidence, landscape, manifest, phase, discovery-items.

    The result is a private copy: mutating it does not affect later loads.

    Raises:
        ValueError: ``name`` is not one of the known schema names.
        FileNotFoundError: the schema file is missing from ``templates/asis`` (a broken install).
    """
    _check_name(name)
    return copy.deepcopy(_load_checked(name))


def validate_document(name: str, instance: Any) -> list[str]:
    """Validate ``instance`` against the schema ``name``.

    Returns the sorted error messages, each as ``"at '<json/path>': <message>"``; the
    root of the document is rendered as ``<root>``. An empty list means the document is valid.
    """
    _check_name(name)
    return sorted(
        f"at '{_render_path(error.absolute_path)}': {error.message}"
        for error in _validator(name).iter_errors(instance)
    )


def _render_path(path: Any) -> str:
    return "/".join(str(part) for part in path) or ROOT_PATH
