"""The schema of a database as phase 2 reads it from DDL and, later, from a catalog export (plan 04a: DP04a-2, DP04a-3).

Plain frozen data, no behavior: ``db_ddl`` builds a :class:`SchemaModel` from the DDL files of the repositories, the
catalog reader merges an export into it, and ``db_extract`` writes it as ``schema.json`` and as the ``db`` layer of the
graph. Every name is normalized the way a ``TBL:`` id is: upper case, no schema prefix, no quotes or brackets.

Free text of the customer (a ``COMMENT ON``, a ``DEFAULT``, a ``CHECK`` condition, the text of an index expression)
is already redacted when it reaches a model object (DP04a-5): nothing here repeats a personal literal or a secret.

* ``Column.default`` is the raw text of the default expression, quotes included (``'RB'``), and ``Column.type`` is the
  normalized type text: upper case words, no blank around the parentheses or the commas (``NUMBER(12,2)``,
  ``VARCHAR2(80 CHAR)``, ``TIMESTAMP(6) WITH TIME ZONE``).
* ``Table.repo``, ``Table.path``, ``Table.line`` and ``Column.line`` are ``None`` for a table or a column that comes
  only from the catalog. ``Table.kind`` is ``table`` or ``view``, ``Table.source`` is ``ddl``, ``catalog`` or
  ``ddl+catalog``. A view that only the DDL declares has no columns in the model: its base tables are in
  ``SchemaModel.views``. A view that a catalog export also lists takes the columns of the catalog (``db_catalog``:
  the catalog wins on columns), and stays a ``view``.
* ``ForeignKey.status`` is ``ENABLED`` or ``DISABLED``; the foreign keys of the DDL are ``ENABLED`` unless the
  statement says ``DISABLE``. ``ForeignKey.parent_columns`` is empty only when the parent table is unknown or has no
  primary key (``REFERENCES t`` without columns points at the primary key of ``t``).
* ``SchemaModel.collisions`` is a list of ``{"name": ..., "schemas": [...]}`` (a name declared with two different
  schema or spelling pairs, ``''`` for no schema) and ``SchemaModel.duplicates`` a list of
  ``{"name": ..., "repo": ..., "path": ..., "line": ...}``, one for every ``CREATE`` that repeats a table already
  created with the same schema and spelling (the last one wins).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

TABLE_KINDS: tuple[str, ...] = ("table", "view")
TABLE_SOURCES: tuple[str, ...] = ("ddl", "catalog", "ddl+catalog")


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    nullable: bool
    default: str | None
    line: int | None
    comment: str | None


@dataclass(frozen=True)
class Constraint:
    """A primary key or a unique constraint; ``name`` is ``None`` when the DDL does not name it."""

    name: str | None
    columns: tuple[str, ...]


@dataclass(frozen=True)
class Check:
    """A ``CHECK`` constraint: the condition is the text between the outer parentheses, redacted."""

    name: str | None
    condition: str


@dataclass(frozen=True)
class ForeignKey:
    name: str | None
    columns: tuple[str, ...]
    parent_table: str
    parent_columns: tuple[str, ...]
    status: str


@dataclass(frozen=True)
class Index:
    """An index; an element that is an expression and not a column stays in ``columns`` as its (redacted) text."""

    name: str | None
    columns: tuple[str, ...]
    unique: bool
    line: int | None


@dataclass(frozen=True)
class Grant:
    """The privileges (``SELECT``, ``INSERT``, ...) one grantee holds on a table, in order of appearance."""

    grantee: str
    privileges: tuple[str, ...]


@dataclass(frozen=True)
class Table:
    name: str
    schema: str
    kind: str
    columns: tuple[Column, ...]
    primary_key: Constraint | None
    unique: tuple[Constraint, ...]
    foreign_keys: tuple[ForeignKey, ...]
    indexes: tuple[Index, ...]
    checks: tuple[Check, ...]
    grants: tuple[Grant, ...]
    comment: str | None
    repo: str | None
    path: str | None
    line: int | None
    source: str
    database: str | None
    seed_rows: int


@dataclass(frozen=True)
class SchemaModel:
    """Tables and views by name, the base tables of each view, and the other objects the DDL declares.

    ``synonyms`` are ``(name, target)`` pairs (the target keeps ``@LINK`` when there is one); ``links`` hold the name
    of a database link and nothing else (never the user or the password). ``only_in_ddl`` and ``only_in_catalog``
    are filled by the catalog merge.
    """

    tables: dict[str, Table] = field(default_factory=dict)
    views: dict[str, tuple[str, ...]] = field(default_factory=dict)
    sequences: tuple[str, ...] = ()
    synonyms: tuple[tuple[str, str], ...] = ()
    links: tuple[str, ...] = ()
    collisions: list[dict[str, Any]] = field(default_factory=list)
    duplicates: list[dict[str, Any]] = field(default_factory=list)
    only_in_ddl: tuple[str, ...] = ()
    only_in_catalog: tuple[str, ...] = ()
