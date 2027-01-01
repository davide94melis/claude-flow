"""The data ``db_orm`` returns, and the few helpers its readers share (plan 04a, Task 10).

* ``OrmRelation`` is a foreign key that the mapping of an ORM declares (``source`` is ``jpa`` or ``hbm``): ``columns`` of
  ``table`` point at ``parent_columns`` of ``parent_table`` (empty when the parent table is unknown or has no primary key).
* ``ColumnMapping`` is one place where a column is tied to a field of a class: ``code_type`` is the qualified name of the
  class (a ``ResultSet`` mapping needs a class of the repo; an hbm class is named as the file writes it), ``match`` is
  ``same`` when the column without ``_``, in lower case, is the field in lower case and ``different`` otherwise; ``source``
  is ``resultset``, ``jpa`` or ``hbm`` and ``line`` the line of the place (the literal ``rs.get<X>("<COL>")``, the annotated
  field, the XML element).
* ``OrmResult`` holds both lists sorted, the entities (qualified class name to table), the frameworks it does not read
  (``mybatis``), the problems ``(repo, path, line, reason)`` (a fixed sentence, never text of the file) and two counts of
  ``ResultSet`` getter literals that give no row: ``ambiguous`` (the column is in several tables and the class does not tell
  which) and ``unresolved`` (the column is in no table of the schema: an alias, a computed column, a partial DDL).
  ``jpa_entities``, ``hbm_classes`` and ``orm_files`` are the counters of the extraction report.

Every name is normalized the way a ``TBL:`` id is: upper case, no schema prefix, no quotes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .db_model import SchemaModel

__all__ = ["ColumnMapping", "OrmRelation", "OrmResult"]

_ESCAPE = re.compile(r"\\(.)", re.DOTALL)
_QUOTES = re.compile(r"[\"`\[\]\s]")
_PARENS = re.compile(r"[()]")


@dataclass(frozen=True)
class OrmRelation:
    table: str
    columns: tuple[str, ...]
    parent_table: str
    parent_columns: tuple[str, ...]
    repo: str
    path: str
    line: int
    source: str


@dataclass(frozen=True)
class ColumnMapping:
    table: str
    column: str
    code_type: str
    code_field: str
    match: str
    source: str
    repo: str
    path: str
    line: int


@dataclass(frozen=True)
class OrmResult:
    relations: list[OrmRelation]
    mappings: list[ColumnMapping]
    entities: dict[str, str]
    unsupported: tuple[str, ...]
    problems: list[tuple[str, str, int, str]]
    ambiguous: int
    jpa_entities: int = 0
    hbm_classes: int = 0
    orm_files: int = 0
    unresolved: int = 0


def normalize_name(raw: str) -> str:
    """``"S"."ordini"`` (or ``\\"ordini\\"``, a backquoted or bracketed name) as ``ORDINI``: no schema, no quotes."""
    return _QUOTES.sub("", _ESCAPE.sub(r"\1", raw)).rsplit(".", 1)[-1].upper()


def match_of(column: str, field: str) -> str:
    return "same" if column.replace("_", "").lower() == field.lower() else "different"


def parent_columns(schema: SchemaModel, parent_table: str, referenced: tuple[str, ...], arity: int) -> tuple[str, ...]:
    """The columns a foreign key of ``arity`` columns points at: the ones the mapping names, else the primary key of
    ``parent_table`` in ``schema`` when it has as many columns, else none."""
    if referenced and len(referenced) == arity:
        return referenced
    table = schema.tables.get(parent_table)
    key = table.primary_key.columns if table is not None and table.primary_key is not None else ()
    return tuple(key) if len(key) == arity else ()


def close_parens(masked: str) -> dict[int, int]:
    """Offset of every ``(`` of ``masked`` to the offset of its ``)``; a parenthesis that does not pair is left out."""
    closers: dict[int, int] = {}
    stack: list[int] = []
    for found in _PARENS.finditer(masked):
        if found.group() == "(":
            stack.append(found.start())
        elif stack:
            closers[stack.pop()] = found.start()
    return closers
