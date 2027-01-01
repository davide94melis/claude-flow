"""The paths and the texts of the files phase 2 writes under ``as-is/db`` (plan 04a, Task 11; DP04a-10 to DP04a-13).

A leaf module: it imports no other ``db_*`` module that writes (never ``db_extract``, ``db_render`` or ``db_prepare``),
so that the extraction and the renderers of the later tasks both read the constants from here without a cycle.

* the constants are the paths relative to the project root;
* ``schema_document`` builds the JSON document of ``schema.json`` from a :class:`SchemaModel`, and ``json_text`` writes it
  (``indent=2``, key order as the model builds it, LF, final newline);
* ``crud_text``, ``mapping_table`` and ``mapping_text``, ``frontier_text`` write the three CSV files, as UTF-8 text with
  LF line ends (the caller writes the bytes);
* ``column_anchor`` is the evidence pointer of a column: the DDL line when the DDL declares the column, else the line of
  the column in the normalized ``as-is/db/catalog/columns.csv``.

No text of a statement, no value of a seed and no comment block of the DDL comes through here: the inputs are names,
verbs, lines and the free text that ``db_ddl`` and ``db_catalog`` already redacted.
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

from .db_model import Column, Constraint, SchemaModel, Table
from .graph import evidence_ref

if TYPE_CHECKING:
    from .db_code import CrudRow
    from .db_orm_model import ColumnMapping
    from .db_plsql import Routine

__all__ = [
    "CANDIDATES_PATH", "CATALOG_DIR", "CLAIM_NAME", "CLASSIFICATION_PATH", "CRUD_PATH", "DB_DIR", "ERD_PATH", "FRONTIER_PATH",
    "MAPPING_PATH", "PROBES_PATH", "PROBES_SQL_PATH", "REPORT_PATH", "SCHEMA_PATH", "WORK_DIR", "column_anchor",
    "crud_text", "frontier_text", "json_text", "mapping_table", "mapping_text", "schema_document",
]

DB_DIR = "as-is/db"
SCHEMA_PATH = f"{DB_DIR}/schema.json"
CANDIDATES_PATH = f"{DB_DIR}/relations.candidates.jsonl"
PROBES_PATH = f"{DB_DIR}/relations.probes.csv"
CLASSIFICATION_PATH = f"{DB_DIR}/table-classification.csv"
CRUD_PATH = f"{DB_DIR}/crud-matrix.csv"
MAPPING_PATH = f"{DB_DIR}/column-mapping.csv"
ERD_PATH = f"{DB_DIR}/erd.mmd"
REPORT_PATH = f"{DB_DIR}/extraction-report.json"
CATALOG_DIR = f"{DB_DIR}/catalog"
FRONTIER_PATH = "as-is/graph/layers/db.frontier.csv"
WORK_DIR = "as-is/.work/db"
PROBES_SQL_PATH = f"{WORK_DIR}/probes.sql"

SCHEMA_VERSION = 1
CRUD_HEADER = ("unit", "table", "C", "R", "U", "D", "repo", "path", "evidence")
MAPPING_HEADER = ("table", "column", "code_type", "code_field", "match", "source", "evidence")
FRONTIER_HEADER = ("node", "reason", "evidence")
_CATALOG_COLUMNS = f"{CATALOG_DIR}/columns.csv"
CLAIM_NAME = re.compile(r"[A-Z0-9_$#]+")  # the grammar of a table or column name in a claim (claim.schema.json)


def json_text(document: Any) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def _csv_text(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


# -- schema.json -----------------------------------------------------------------------------------------


def column_anchor(table: Table, column: Column, in_ddl: bool) -> str:
    """The evidence pointer of ``column``: ``@<repo>/<path>#L<line>`` when the DDL declares it (``in_ddl``), else
    ``as-is/db/catalog/columns.csv#L<line>``, the line the column has in the normalized export (``Column.line``).
    A column with no line of its own points at the line of its table, or at the first line of the export."""
    if in_ddl and table.repo and table.path:
        return evidence_ref(table.repo, table.path, column.line or table.line or 1)
    if column.line:
        return f"{_CATALOG_COLUMNS}#L{column.line}"
    if table.repo and table.path:
        return evidence_ref(table.repo, table.path, table.line or 1)
    return f"{_CATALOG_COLUMNS}#L1"


def _constraint(item: Constraint | None) -> dict | None:
    return None if item is None else {"name": item.name, "columns": list(item.columns)}


def _table(table: Table, single_database: str, declared: frozenset[str] | None) -> dict:
    """``declared``: the columns the DDL declares for the table (``None``: all of them)."""
    return {
        "name": table.name,
        "schema": table.schema,
        "kind": table.kind,
        "database": table.database or single_database,
        "source": table.source,
        "repo": table.repo or "",
        "path": table.path or "",
        "line": table.line,
        "comment": table.comment,
        "columns": [
            {
                "name": c.name, "type": c.type, "nullable": c.nullable, "default": c.default,
                "line": c.line if declared is None or c.name in declared else None, "comment": c.comment,
            }
            for c in table.columns
        ],
        "primary_key": _constraint(table.primary_key),
        "unique": [_constraint(c) for c in table.unique],
        "foreign_keys": [
            {
                "name": fk.name, "columns": list(fk.columns), "parent_table": fk.parent_table,
                "parent_columns": list(fk.parent_columns), "status": fk.status,
            }
            for fk in table.foreign_keys
        ],
        "indexes": [{"name": i.name, "columns": list(i.columns), "unique": i.unique} for i in table.indexes],
        "checks": [{"name": c.name, "condition": c.condition} for c in table.checks],
        "grants": [{"grantee": g.grantee, "privileges": list(g.privileges)} for g in table.grants],
        "seed_rows": table.seed_rows,
    }


def _routine(routine: Routine) -> dict:
    return {
        "name": routine.id[2:], "schema": "", "package": routine.package, "kind": routine.kind, "repo": routine.repo,
        "path": routine.path, "line": routine.line, "end_line": routine.end_line,
    }


def _by_schema_and_name(items: Iterable[dict]) -> list[dict]:
    return sorted(items, key=lambda item: (item["schema"], item["name"]))


def _declared(ddl_schema: SchemaModel | None, table: Table) -> frozenset[str] | None:
    if ddl_schema is None:
        return None
    known = ddl_schema.tables.get(table.name)
    return frozenset(c.name for c in known.columns) if known is not None else frozenset()


def schema_document(
    schema: SchemaModel, routines: Sequence[Routine], *, dialect: str, databases: Sequence[str], single_database: str,
    ddl_schema: SchemaModel | None = None,
) -> dict:
    """The ``schema.json`` document (DP04a-3, task 11): every list ordered by ``(schema, name)``.

    ``single_database`` is the id of the only database of the landscape, or ``""``: a table that no export names takes
    it as its ``database``. Sequences, synonyms and links have no schema in the model, so their ``schema`` is empty; the
    target of a synonym keeps its ``@LINK`` when it has one, a link is its name alone.

    ``ddl_schema`` is the schema of the DDL before the catalog was merged: the ``line`` of a column is a line of the DDL,
    so it is ``null`` for a column that the DDL does not declare (its anchor is ``column_anchor``, in the graph and the
    evidence). Without it every column is taken as declared by the DDL."""
    return {
        "schema_version": SCHEMA_VERSION,
        "dialect": dialect,
        "databases": list(databases),
        "tables": _by_schema_and_name(_table(t, single_database, _declared(ddl_schema, t)) for t in schema.tables.values()),
        "routines": _by_schema_and_name(_routine(r) for r in routines),
        "sequences": _by_schema_and_name({"name": name, "schema": ""} for name in schema.sequences),
        "synonyms": _by_schema_and_name({"name": n, "schema": "", "target": t} for n, t in schema.synonyms),
        "links": _by_schema_and_name({"name": name, "schema": ""} for name in schema.links),
    }


# -- the CSV files -----------------------------------------------------------------------------------------


def crud_text(rows: Iterable[CrudRow]) -> str:
    """``crud-matrix.csv``: one row per (unit, table), ordered by (table, unit); a cell holds its letter or nothing;
    ``evidence`` is the pointers of the lines of the unit's statements on the table, in line order, joined by ``;``."""
    body = []
    for row in sorted(rows, key=lambda item: (item.table, item.unit)):
        cells = [letter if letter in row.verbs else "" for letter in "CRUD"]
        evidence = ";".join(evidence_ref(row.repo, row.path, line) for line in sorted(set(row.lines)))
        body.append([row.unit, row.table, *cells, row.repo, row.path, evidence])
    return _csv_text(CRUD_HEADER, body)


def mapping_table(mappings: Iterable[ColumnMapping]) -> tuple[list[list[str]], int]:
    """The rows of ``column-mapping.csv`` and the number of keys left out.

    One row per (table, column, code_type, code_field, source), ordered by that key; ``evidence`` is the distinct
    pointers of its places ordered by (repo, path, line as a number), joined by ``;``. A key whose table or column is
    outside the grammar of the names of a claim is left out and counted: a later claim could not name it."""
    places: dict[tuple[str, str, str, str, str], tuple[str, set[tuple[str, str, int]]]] = {}
    for item in mappings:
        key = (item.table, item.column, item.code_type, item.code_field, item.source)
        match, found = places.setdefault(key, (item.match, set()))
        found.add((item.repo, item.path, item.line))
    rows: list[list[str]] = []
    skipped = 0
    for key in sorted(places):
        table, column, code_type, code_field, source = key
        if not (CLAIM_NAME.fullmatch(table) and CLAIM_NAME.fullmatch(column)):
            skipped += 1
            continue
        match, found = places[key]
        pointers = ";".join(evidence_ref(repo, path, line) for repo, path, line in sorted(found))
        rows.append([table, column, code_type, code_field, match, source, pointers])
    return rows, skipped


def mapping_text(rows: Iterable[Sequence[str]]) -> str:
    return _csv_text(MAPPING_HEADER, rows)


def frontier_text(rows: Iterable[tuple[str, str, str]]) -> str:
    """``db.frontier.csv``: ``node,reason,evidence``, ordered by those three, a row given twice written once."""
    return _csv_text(FRONTIER_HEADER, sorted(set(rows)))

