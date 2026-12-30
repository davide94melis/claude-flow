"""The checks that look across the files of a catalog export (plan 04a: DP04a-3, R04a-59, R04a-109).

``db_catalog_csv`` validates a file at a time; this module holds what only the files together can tell, and the error
they all raise. Like the reader it never repeats a cell: a message names the file, the line, and the column.

* Every ``R`` row of ``constraints.csv`` names, as its parent key, a ``P`` or ``U`` constraint of the export.
* ``constraint_columns.csv`` goes with ``constraints.csv`` and ``index_columns.csv`` with ``indexes.csv``, in both
  directions, and every ``P``, ``U`` or ``R`` constraint and every index has at least one row of columns.
* The column of a ``P``, ``U`` or ``R`` constraint has a ``position`` (the order of a composite key is not the
  alphabet) and is a column of its table in ``columns.csv``. A table that ``columns.csv`` does not list at all is not
  checked: its rows are not in the model.
* ``columns.csv`` has at least one row.
"""
from __future__ import annotations

from array import array

Rows = tuple[tuple[str, ...], ...]
KEY_TYPES = ("P", "U", "R")  # the constraints whose columns make a key


class CatalogError(ValueError):
    """An export that cannot be read; the message names the file, the line and the column and repeats no cell."""


def fail(name: str, line: int, column: str, reason: str) -> CatalogError:
    return CatalogError(f"{name} line {line}, column '{column}': {reason}")


def _upper(row: tuple[str, ...], *indexes: int) -> tuple[str, ...]:
    return tuple(row[i].upper() for i in indexes)


def _check_references(files: dict[str, Rows], lines: dict[str, array]) -> None:
    kinds = {_upper(row, 0, 1): row[2] for row in files["constraints.csv"]}
    for row, line in zip(files["constraints.csv"], lines.get("constraints.csv", ())):
        if row[2] == "R" and kinds.get((row[4].upper() or row[0].upper(), row[5].upper())) not in ("P", "U"):
            raise fail(
                "constraints.csv", line, "r_constraint_name", "empty, or not a P or U constraint of constraints.csv"
            )


def _check_pairs(files: dict[str, Rows]) -> None:
    """Constraints with their columns and indexes with theirs: one without the other is an incomplete export."""
    constraints = bool(files["constraints.csv"])
    has_keys = any(row[2] in KEY_TYPES for row in files["constraints.csv"])
    if has_keys and not files["constraint_columns.csv"]:
        raise CatalogError("constraint_columns.csv: no rows, but constraints.csv has P, U or R constraints")
    if files["constraint_columns.csv"] and not constraints:
        raise CatalogError("constraints.csv: no rows, but constraint_columns.csv has columns of constraints")
    if files["indexes.csv"] and not files["index_columns.csv"]:
        raise CatalogError("index_columns.csv: no rows, but indexes.csv has indexes")
    if files["index_columns.csv"] and not files["indexes.csv"]:
        raise CatalogError("indexes.csv: no rows, but index_columns.csv has columns of indexes")


def _check_listed(files: dict[str, Rows], lines: dict[str, array]) -> None:
    """Every ``P``, ``U`` or ``R`` constraint and every index has a row in the file of its columns."""
    have = {_upper(row, 0, 1) for row in files["constraint_columns.csv"]}
    for row, line in zip(files["constraints.csv"], lines.get("constraints.csv", ())):
        if row[2] in KEY_TYPES and _upper(row, 0, 1) not in have:
            raise fail(
                "constraints.csv", line, "constraint_name", "the constraint has no row in constraint_columns.csv"
            )
    have = {_upper(row, 0, 1) for row in files["index_columns.csv"]}
    for row, line in zip(files["indexes.csv"], lines.get("indexes.csv", ())):
        if _upper(row, 0, 1) not in have:
            raise fail("indexes.csv", line, "index_name", "the index has no row in index_columns.csv")


def _check_key_columns(files: dict[str, Rows], lines: dict[str, array]) -> None:
    """The columns of the ``P``, ``U`` and ``R`` constraints: a position, and a column of their table."""
    table_of = {_upper(row, 0, 1): row[3].upper() for row in files["constraints.csv"] if row[2] in KEY_TYPES}
    wanted: dict[tuple[str, str, str], int] = {}  # (owner, table, column) -> the first line that names it
    for row, line in zip(files["constraint_columns.csv"], lines.get("constraint_columns.csv", ())):
        table = table_of.get(_upper(row, 0, 1))
        if table is None:
            continue  # a check, a view, a constraint that is not a key
        if not row[4]:
            raise fail("constraint_columns.csv", line, "position", "required for the column of a P, U or R constraint")
        wanted.setdefault((row[0].upper(), table, row[3].upper()), line)
    if not wanted:
        return
    tables: set[tuple[str, str]] = set()
    present: set[tuple[str, str, str]] = set()
    for row in files["columns.csv"]:
        table = _upper(row, 0, 1)
        tables.add(table)
        key = (*table, row[2].upper())
        if key in wanted:
            present.add(key)
    for (owner, table, column), line in wanted.items():  # in the order of the file: the first line that is wrong
        if (owner, table) in tables and (owner, table, column) not in present:
            raise fail("constraint_columns.csv", line, "column_name", "not a column of the table in columns.csv")


def check_files(files: dict[str, Rows], lines: dict[str, array]) -> None:
    """Run every check across the files; the row level errors of each file have been raised before."""
    if not files["columns.csv"]:
        raise CatalogError("columns.csv: no rows, the export lists no column")
    _check_references(files, lines)
    _check_pairs(files)
    _check_listed(files, lines)
    _check_key_columns(files, lines)
