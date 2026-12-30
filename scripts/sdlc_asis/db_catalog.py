"""The catalog export of a database, as the phase 2 engine reads it (plan 04a: DP04a-3, DP04a-5, R04a-55 to R04a-59).

The reading and the validation of the CSV files are in ``db_catalog_csv``; this module re-exports them and adds the two
things a caller does with a validated :class:`Catalog`:

* :func:`normalized_files` writes the canonical text of the seven files (lower case header, rows in a fixed order, LF),
  always the seven names (an absent optional file is its header alone), so two imports of the same export in a different
  order give the same bytes. The caller writes each text with ``write_bytes(text.encode("utf-8"))``.
* :func:`merge_catalog` merges the export into the schema of the DDL. The catalog wins on columns, types, nullability and
  constraints; ``repo``, ``path``, ``line``, the grants and the seed counts stay those of the DDL, and so do the comment
  blocks of :class:`DdlResult`. A table of only one source is listed in ``only_in_ddl`` or ``only_in_catalog``.

What the merge does with the export (every rule is tested):

* ``Table.source`` is ``catalog`` or ``ddl+catalog`` (``ddl`` stays for a table of the DDL alone) and ``Table.database``
  is the database of the export. A name the DDL declares as a view stays a ``view`` and takes the columns of the catalog;
  a view that only the catalog knows is read as a table (the export does not say which one it is).
* ``Column.line`` is the line of the DDL when the DDL knows the column, else the line of the column in the normalized
  ``columns.csv`` (the header is line 1). ``Column.type`` is ``<TYPE>(data_length)`` for ``VARCHAR2``, ``NVARCHAR2``,
  ``CHAR``, ``NCHAR`` and ``RAW``, ``NUMBER``, ``NUMBER(p)`` or ``NUMBER(p,s)`` for ``NUMBER`` (``NUMBER(*,s)`` when only
  the scale is there), else the ``data_type`` in upper case.
* Constraints: ``P`` is the primary key, ``U`` the unique constraints, ``R`` the foreign keys (the parent table and its
  columns come from the constraint ``r_constraint_name``; a status that is empty means ``ENABLED``), ``C`` the checks
  except ``"COL" IS NOT NULL`` (nullability comes from ``columns.csv``). ``V`` and ``O`` are accepted and ignored.
  When ``constraints.csv`` has no rows the DDL keeps its constraints, and so for ``indexes.csv`` and the indexes.
* Indexes: one that carries the name of a ``P`` or ``U`` constraint is dropped (the constraint holds it), and so is one
  that has a column that is not a column of the table (a functional index: the export does not say what its
  expressions are, and a unique index on ``ID`` and an expression is not a unique index on ``ID``).
* Free text: the default of a column and the condition of a check go through ``egress.redact`` (as in ``db_ddl``); a
  comment was screened when the export was read and is kept as it is (the screen does not refuse a phone number). A name that two owners of the export share is one table (the last
  owner in order wins) and one entry of ``collisions``.
* The rows of a table that ``columns.csv`` does not list (the constraints of a view, say) are not in the model.
"""
from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable, Mapping
from dataclasses import replace

from .db_catalog_csv import (
    CATALOG_FILES,
    MAX_BYTES,
    MAX_ROWS,
    Catalog,
    CatalogError,
    first_lines,
    ordered_rows,
    read_catalog,
)
from .db_ddl import DdlResult
from .db_model import Check, Column, Constraint, ForeignKey, Index, SchemaModel, Table
from .egress import redact

__all__ = [
    "CATALOG_FILES", "MAX_BYTES", "MAX_ROWS", "Catalog", "CatalogError", "merge_catalog", "normalized_files",
    "read_catalog",
]

_SIZED_TYPES = frozenset(("VARCHAR2", "NVARCHAR2", "CHAR", "NCHAR", "RAW"))
_NOT_NULL = re.compile(r'"?[\w$#]+"?\s+IS\s+NOT\s+NULL', re.IGNORECASE)

Key = tuple[str, ...]


def normalized_files(catalog: Catalog) -> dict[str, str]:
    """The canonical CSV text of each of the seven files (module docstring)."""
    texts: dict[str, str] = {}
    for name, header in CATALOG_FILES.items():
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(ordered_rows(name, catalog.files.get(name, ())))
        texts[name] = buffer.getvalue()
    return texts


def column_type(data_type: str, length: str, precision: str, scale: str) -> str:
    """The type text of a column: ``VARCHAR2(30)``, ``NUMBER``, ``NUMBER(10)``, ``NUMBER(10,2)``, else ``data_type``."""
    base = data_type.upper()
    if base in _SIZED_TYPES and length:
        return f"{base}({length})"
    if base != "NUMBER":
        return base
    if precision:
        return f"NUMBER({precision},{scale})" if scale not in ("", "0") else f"NUMBER({precision})"
    return f"NUMBER(*,{scale})" if scale not in ("", "0") else "NUMBER"


def _redactor() -> Callable[[str], str]:
    """``egress.redact`` of a free text, with a memory (the same defaults come back thousands of times)."""
    seen: dict[str, str] = {}

    def apply(text: str) -> str:
        if text not in seen:
            seen[text] = redact(text, language=None).text
        return seen[text]

    return apply


def _group(rows: list[tuple[str, ...]], key_columns: tuple[int, ...]) -> dict[Key, list[tuple[str, ...]]]:
    grouped: dict[Key, list[tuple[str, ...]]] = {}
    for row in rows:
        grouped.setdefault(tuple(row[i].upper() for i in key_columns), []).append(row)
    return grouped


class _Export:
    """The rows of the export, in the order of the normalized files, grouped the way the merge asks for them."""

    def __init__(self, catalog: Catalog) -> None:
        files = catalog.files
        self.columns = ordered_rows("columns.csv", files["columns.csv"])
        self.column_lines = first_lines(self.columns)
        self.constraints = ordered_rows("constraints.csv", files["constraints.csv"])
        self.indexes = ordered_rows("indexes.csv", files["indexes.csv"])
        self.constraint_columns = {
            key: [row[3].upper() for row in rows]
            for key, rows in _group(ordered_rows("constraint_columns.csv", files["constraint_columns.csv"]), (0, 1)).items()
        }
        self.index_columns = {
            key: [row[3].upper() for row in rows]
            for key, rows in _group(ordered_rows("index_columns.csv", files["index_columns.csv"]), (0, 1)).items()
        }
        self.constraint_by_key = {(row[0].upper(), row[1].upper()): row for row in self.constraints}
        self.constraints_of = _group(self.constraints, (0, 3))
        self.indexes_of = _group(self.indexes, (0, 2))
        self.held_by_constraint = {key for key, row in self.constraint_by_key.items() if row[2] in ("P", "U")}
        self.table_comments = {
            (row[0].upper(), row[1].upper()): row[2] for row in files["table_comments.csv"] if row[2]
        }
        self.column_comments = {
            (row[0].upper(), row[1].upper(), row[2].upper()): row[3] for row in files["column_comments.csv"] if row[3]
        }

    def columns_of_tables(self) -> dict[Key, list[tuple[tuple[str, ...], int]]]:
        grouped: dict[Key, list[tuple[tuple[str, ...], int]]] = {}
        for row, line in zip(self.columns, self.column_lines):
            grouped.setdefault((row[0].upper(), row[1].upper()), []).append((row, line))
        return grouped


def _columns(
    owner: str, name: str, rows: list[tuple[tuple[str, ...], int]], export: _Export, known: Mapping[str, int | None],
    old: Mapping[str, str | None], redacted: Callable[[str], str],
) -> tuple[Column, ...]:
    built = []
    for row, line in rows:
        column = row[2].upper()
        comment = export.column_comments.get((owner, name, column))
        built.append(Column(
            name=column,
            type=column_type(row[4], row[5], row[6], row[7]),
            nullable=row[8] == "Y",
            default=redacted(row[9]) if row[9] else None,
            line=known[column] if column in known else line,
            comment=comment or old.get(column),
        ))
    return tuple(built)


def _constraints(
    owner: str, name: str, export: _Export, redacted: Callable[[str], str],
) -> tuple[Constraint | None, tuple[Constraint, ...], tuple[ForeignKey, ...], tuple[Check, ...]]:
    primary: Constraint | None = None
    unique: list[Constraint] = []
    foreign: list[ForeignKey] = []
    checks: list[Check] = []
    for row in export.constraints_of.get((owner, name), ()):
        cname, kind = row[1].upper(), row[2]
        columns = tuple(export.constraint_columns.get((owner, cname), ()))
        if kind == "P":
            primary = Constraint(cname, columns)
        elif kind == "U":
            unique.append(Constraint(cname, columns))
        elif kind == "R":
            parent_key = ((row[4] or row[0]).upper(), row[5].upper())
            parent = export.constraint_by_key[parent_key]
            foreign.append(ForeignKey(
                cname, columns, parent[3].upper(), tuple(export.constraint_columns.get(parent_key, ())),
                "DISABLED" if row[6] == "DISABLED" else "ENABLED",
            ))
        elif kind == "C" and not _NOT_NULL.fullmatch(row[7]):
            checks.append(Check(cname, redacted(row[7])))
    return primary, tuple(unique), tuple(foreign), tuple(checks)


def _indexes(owner: str, name: str, names: set[str], export: _Export, lines: Mapping[str, int | None]) -> tuple[Index, ...]:
    built = []
    for row in export.indexes_of.get((owner, name), ()):
        index = row[1].upper()
        columns = export.index_columns[(owner, index)]
        if (owner, index) in export.held_by_constraint or not names.issuperset(columns):
            continue
        built.append(Index(index, tuple(columns), row[3] == "UNIQUE", lines.get(index)))
    return tuple(built)


def _table(
    owner: str, name: str, rows: list[tuple[tuple[str, ...], int]], old: Table | None, export: _Export,
    database: str, seeds: Mapping[str, int], redacted: Callable[[str], str],
) -> Table:
    base = old if old is not None else Table(
        name=name, schema=owner, kind="table", columns=(), primary_key=None, unique=(), foreign_keys=(), indexes=(),
        checks=(), grants=(), comment=None, repo=None, path=None, line=None, source="catalog", database=None,
        seed_rows=seeds.get(name, 0),
    )
    known = {c.name: c.line for c in base.columns}
    columns = _columns(owner, name, rows, export, known, {c.name: c.comment for c in base.columns}, redacted)
    comment = export.table_comments.get((owner, name))
    changes: dict[str, object] = {
        "schema": owner or base.schema, "columns": columns, "database": database,
        "source": "ddl+catalog" if old is not None else "catalog",
        "comment": comment or base.comment,
    }
    if export.constraints:
        primary, unique, foreign, checks = _constraints(owner, name, export, redacted)
        changes.update(primary_key=primary, unique=unique, foreign_keys=foreign, checks=checks)
    if export.indexes:
        lines = {index.name: index.line for index in base.indexes if index.name}
        changes["indexes"] = _indexes(owner, name, {c.name for c in columns}, export, lines)
    return replace(base, **changes)


def _collisions(
    existing: list[dict], owners: Mapping[str, set[str]],
) -> list[dict]:
    """The collisions of the DDL plus the names that two owners of the export share (their schemas are united)."""
    schemas = {item["name"]: set(item["schemas"]) for item in existing}
    for name, found in owners.items():
        if len(found) > 1:
            schemas[name] = schemas.get(name, set()) | found
    return [{"name": name, "schemas": sorted(found)} for name, found in sorted(schemas.items())]


def merge_catalog(ddl: DdlResult, catalog: Catalog, database: str) -> SchemaModel:
    """The schema of ``ddl`` merged with the export ``catalog`` of ``database`` (module docstring)."""
    export = _Export(catalog)
    redacted = _redactor()
    owners: dict[str, set[str]] = {}
    chosen: dict[str, tuple[str, list[tuple[tuple[str, ...], int]]]] = {}
    for (owner, name), rows in sorted(export.columns_of_tables().items()):
        owners.setdefault(name, set()).add(owner)
        chosen[name] = (owner, rows)  # sorted by owner: the last owner wins
    declared = ddl.schema.tables
    tables = dict(declared)
    for name, (owner, rows) in chosen.items():
        tables[name] = _table(owner, name, rows, declared.get(name), export, database, ddl.seed_counts, redacted)
    return replace(
        ddl.schema,
        tables=dict(sorted(tables.items())),
        collisions=_collisions(ddl.schema.collisions, owners),
        only_in_ddl=tuple(sorted(set(declared) - set(chosen))),
        only_in_catalog=tuple(sorted(set(chosen) - set(declared))),
    )
