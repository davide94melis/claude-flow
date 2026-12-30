"""Reading of a catalog export: CSV files exported from the catalog of a database and read by path (plan 04a: DP04a-3,
R04a-55 to R04a-59). The package never connects to a database: the DBA runs the queries and hands over the files.

:func:`read_catalog` reads the files of :data:`CATALOG_FILES` from a folder (``columns.csv`` is the only one required)
and returns the validated rows. Nothing is skipped in silence: a wrong header, a row of another width, a cell that is
not what its column says, a malformed quote, a file that is too big, a file that is not UTF-8 and a reference to a
constraint that is not in the export all raise a :class:`CatalogError` that names the file, the line (the first line of
the record) and the column. **A message never repeats a cell**: the cells of a catalog are free text of the customer.

* The bytes go through ``spans.normalize_text`` (BOM, CRLF and CR become LF), then through ``csv.reader`` with
  ``strict=True`` (RFC 4180: ``""`` escapes a quote, a quoted cell may hold commas and line breaks, an empty cell is
  NULL). Headers are compared without regard to case and written in lower case. Every cell is stripped of surrounding
  blanks; a blank line is not a record and is not counted.
* The integer columns hold an integer or, for ``data_length``, ``data_precision``, ``data_scale`` and ``position``,
  nothing (NULL: a ``CHECK`` has no ``position``, a ``DATE`` has no precision); they are canonicalized as
  ``str(int(x))``. ``nullable`` is ``Y`` or ``N``, ``uniqueness`` is ``UNIQUE`` or ``NONUNIQUE``, ``status`` is
  ``ENABLED``, ``DISABLED`` or empty, ``constraint_type`` is one of ``P U R C V O``.
* The free text columns (``comments`` of the two comment files, ``data_default``, ``search_condition``) go through
  ``discovery_screen.personal_data``: a match refuses the export, and the message names the detector, not the text.
  The identifier columns are never screened (a 16 character name can match the pattern of a tax code or an IBAN).
* ``max_bytes`` is checked on the size of the file before it is read, ``max_rows`` on the rows (blank lines and the
  header excluded) while they are read, for each file.
* A file that holds the rows of another one must come with it: ``constraint_columns.csv`` with ``constraints.csv`` and
  ``index_columns.csv`` with ``indexes.csv``, in both directions (a constraint or an index without its columns, or the
  columns of a constraint or an index that is not listed, is an incomplete export), and every ``P``, ``U`` or ``R``
  constraint and every index has at least one row of columns.
"""
from __future__ import annotations

import csv
import io
import re
from array import array
from dataclasses import dataclass, field
from pathlib import Path

from .discovery_screen import detector_list, personal_data
from .spans import normalize_text

MAX_BYTES = 50 * 1024 * 1024
MAX_ROWS = 2_000_000
FIELD_LIMIT = 131_072  # characters of a cell; the default of ``csv``, fixed here once
csv.field_size_limit(FIELD_LIMIT)

CATALOG_FILES: dict[str, tuple[str, ...]] = {
    "columns.csv": (
        "owner", "table_name", "column_name", "column_id", "data_type", "data_length", "data_precision",
        "data_scale", "nullable", "data_default",
    ),
    "constraints.csv": (
        "owner", "constraint_name", "constraint_type", "table_name", "r_owner", "r_constraint_name", "status",
        "search_condition",
    ),
    "constraint_columns.csv": ("owner", "constraint_name", "table_name", "column_name", "position"),
    "indexes.csv": ("owner", "index_name", "table_name", "uniqueness"),
    "index_columns.csv": ("index_owner", "index_name", "table_name", "column_name", "column_position"),
    "table_comments.csv": ("owner", "table_name", "comments"),
    "column_comments.csv": ("owner", "table_name", "column_name", "comments"),
}
REQUIRED_FILE = "columns.csv"
CONSTRAINT_TYPES = ("P", "U", "R", "C", "V", "O")

# The rule of a column: "id" a name that must not be empty, "int" an integer, "int?" an integer or nothing, "free" a
# free text to screen, a tuple the values allowed. A column that is not here is read as it is (stripped).
_RULES: dict[str, dict[str, str | tuple[str, ...]]] = {
    "columns.csv": {
        "table_name": "id", "column_name": "id", "column_id": "int", "data_type": "id", "data_length": "int?",
        "data_precision": "int?", "data_scale": "int?", "nullable": ("Y", "N"), "data_default": "free",
    },
    "constraints.csv": {
        "constraint_name": "id", "constraint_type": CONSTRAINT_TYPES, "table_name": "id",
        "status": ("ENABLED", "DISABLED", ""), "search_condition": "free",
    },
    "constraint_columns.csv": {"constraint_name": "id", "table_name": "id", "column_name": "id", "position": "int?"},
    "indexes.csv": {"index_name": "id", "table_name": "id", "uniqueness": ("UNIQUE", "NONUNIQUE")},
    "index_columns.csv": {"index_name": "id", "table_name": "id", "column_position": "int"},
    "table_comments.csv": {"table_name": "id", "comments": "free"},
    "column_comments.csv": {"table_name": "id", "column_name": "id", "comments": "free"},
}
# The columns that order a normalized file; a name with ``#`` in front is numeric (9 comes before 10).
_ORDER: dict[str, tuple[str, ...]] = {
    "columns.csv": ("owner", "table_name", "#column_id"),
    "constraints.csv": ("owner", "table_name", "constraint_name"),
    "constraint_columns.csv": ("owner", "constraint_name", "#position"),
    "indexes.csv": ("owner", "table_name", "index_name"),
    "index_columns.csv": ("index_owner", "index_name", "#column_position"),
    "table_comments.csv": ("owner", "table_name"),
    "column_comments.csv": ("owner", "table_name", "column_name"),
}
_INTEGER = re.compile(r"-?[0-9]{1,18}")  # a scale can be negative; the bound keeps ``int`` away from huge numbers

Rows = tuple[tuple[str, ...], ...]


class CatalogError(ValueError):
    """An export that cannot be read; the message names the file, the line and the column and repeats no cell."""


@dataclass(frozen=True)
class Catalog:
    """The validated rows of the seven files, in the order they were read (``files`` always has the seven names)."""

    files: dict[str, Rows] = field(repr=False)


class _Reader:
    """The records of one file: the line of the record that was read last, and the errors of ``csv`` as ours."""

    def __init__(self, name: str, text: str) -> None:
        self.name = name
        self._reader = csv.reader(io.StringIO(text, newline=""), strict=True)

    def next(self) -> tuple[int, list[str] | None]:
        """``(first line of the record, its cells)``; the cells are ``None`` at the end of the file."""
        line = self._reader.line_num + 1
        try:
            return line, next(self._reader)
        except StopIteration:
            return line, None
        except csv.Error as exc:
            reason = (
                f"a cell is longer than {FIELD_LIMIT} characters" if "field larger" in str(exc)
                else "malformed CSV (quotes that do not close or text after a closing quote)"
            )
            raise CatalogError(f"{self.name} line {line}: {reason}") from None


def _header_problem(header: list[str], expected: tuple[str, ...]) -> str | None:
    found = [cell.strip().casefold() for cell in header]
    if found == list(expected):
        return None
    if len(found) < len(expected) and found == list(expected[: len(found)]):
        return f"column {len(found) + 1} ('{expected[len(found)]}') is missing"
    if len(found) != len(expected):
        return f"{len(found)} columns, expected {len(expected)}"
    index = next(i for i, (a, b) in enumerate(zip(found, expected)) if a != b)
    return f"column {index + 1} must be '{expected[index]}'"


def _plan(name: str) -> list[tuple[int, str, str | tuple[str, ...]]]:
    header = CATALOG_FILES[name]
    return [(header.index(column), column, rule) for column, rule in _RULES[name].items()]


def _fail(name: str, line: int, column: str, reason: str) -> CatalogError:
    return CatalogError(f"{name} line {line}, column '{column}': {reason}")


def _check_cells(name: str, line: int, cells: list[str], plan: list[tuple[int, str, str | tuple[str, ...]]]) -> None:
    """Validate the cells of a record in place (integers are canonicalized); never repeats a cell."""
    for index, column, rule in plan:
        cell = cells[index]
        if isinstance(rule, tuple):
            if cell not in rule:
                allowed = ", ".join(repr(value) if value else "empty" for value in rule)
                raise _fail(name, line, column, f"must be one of {allowed}")
        elif rule == "id":
            if not cell:
                raise _fail(name, line, column, "must not be empty")
        elif rule == "free":
            found = personal_data(cell) if cell else {}
            if found:
                raise _fail(
                    name, line, column,
                    f"matches a detector of personal data or secrets ({detector_list(found)}); the value is not "
                    "repeated: remove it from the export",
                )
        elif cell or rule == "int":
            if not _INTEGER.fullmatch(cell):
                raise _fail(name, line, column, "is not an integer")
            cells[index] = str(int(cell))


def _read_rows(name: str, path: Path, max_bytes: int, max_rows: int) -> tuple[Rows, array]:
    """``(rows, first line of each row)`` of one file."""
    try:
        size = path.stat().st_size
        if size > max_bytes:
            raise CatalogError(f"{name}: the file is {size} bytes, over the limit of {max_bytes} bytes")
        raw = path.read_bytes()
    except OSError as exc:
        raise CatalogError(f"{name}: cannot be read ({type(exc).__name__})") from None
    try:
        text = normalize_text(raw)
    except UnicodeDecodeError:
        raise CatalogError(f"{name}: the file is not valid UTF-8: export as UTF-8") from None
    reader = _Reader(name, text)
    _, header = reader.next()
    if header is None:
        raise CatalogError(f"{name} line 1: the file is empty, the header row is missing")
    problem = _header_problem(header, CATALOG_FILES[name])
    if problem is not None:
        raise CatalogError(f"{name} line 1: header: {problem}")
    return _read_records(reader, len(header), _plan(name), max_rows)


def _read_records(reader: _Reader, width: int, plan: list, max_rows: int) -> tuple[Rows, array]:
    name = reader.name
    rows: list[tuple[str, ...]] = []
    lines = array("I")
    header = CATALOG_FILES[name]
    seen: dict[str, str] = {}  # the same owner, table and type come back thousands of times: keep one copy
    while True:
        line, record = reader.next()
        if record is None:
            return tuple(rows), lines
        if not record or (len(record) == 1 and not record[0].strip()):
            continue  # a blank line
        if len(record) != width:
            missing = f"; first missing column '{header[len(record)]}'" if len(record) < width else ""
            raise CatalogError(f"{name} line {line}: {len(record)} cells, the header has {width}{missing}")
        if len(rows) >= max_rows:
            raise CatalogError(f"{name}: more than {max_rows} rows")
        cells = [cell.strip() for cell in record]
        _check_cells(name, line, cells, plan)
        rows.append(tuple([seen.setdefault(cell, cell) for cell in cells]))
        lines.append(line)


def _check_references(rows: Rows, lines: array) -> None:
    """Every ``R`` row of ``constraints.csv`` names a constraint of the export (the parent key)."""
    known = {(row[0].upper(), row[1].upper()) for row in rows}
    for row, line in zip(rows, lines):
        if row[2] != "R":
            continue
        if (row[4].upper() or row[0].upper(), row[5].upper()) not in known:
            raise CatalogError(
                f"constraints.csv line {line}, column 'r_constraint_name': empty, or not a constraint of constraints.csv"
            )


def _check_pairs(files: dict[str, Rows]) -> None:
    """Constraints with their columns and indexes with theirs: one without the other is an incomplete export."""
    constraints = bool(files["constraints.csv"])
    has_keys = any(row[2] in ("P", "U", "R") for row in files["constraints.csv"])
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
    have = {(row[0].upper(), row[1].upper()) for row in files["constraint_columns.csv"]}
    for row, line in zip(files["constraints.csv"], lines.get("constraints.csv", ())):
        if row[2] in ("P", "U", "R") and (row[0].upper(), row[1].upper()) not in have:
            raise CatalogError(
                f"constraints.csv line {line}, column 'constraint_name': the constraint has no row in constraint_columns.csv"
            )
    have = {(row[0].upper(), row[1].upper()) for row in files["index_columns.csv"]}
    for row, line in zip(files["indexes.csv"], lines.get("indexes.csv", ())):
        if (row[0].upper(), row[1].upper()) not in have:
            raise CatalogError(f"indexes.csv line {line}, column 'index_name': the index has no row in index_columns.csv")


def _find_files(folder: Path) -> dict[str, Path]:
    if not folder.is_dir():
        raise CatalogError("the catalog folder does not exist or is not a folder")
    entries: dict[str, list[Path]] = {}
    for entry in folder.iterdir():
        entries.setdefault(entry.name.casefold(), []).append(entry)  # COLUMNS.CSV is columns.csv
    found: dict[str, Path] = {}
    for name in CATALOG_FILES:
        matches = entries.get(name, [])
        if len(matches) > 1:
            raise CatalogError(f"{name}: more than one file with this name (the case differs)")
        if matches and not matches[0].is_file():
            raise CatalogError(f"{name}: not a file")
        if matches:
            found[name] = matches[0]
    if REQUIRED_FILE not in found:
        raise CatalogError(f"{REQUIRED_FILE}: the file is required and is not in the catalog folder")
    return found


def read_catalog(folder: Path, *, max_bytes: int = MAX_BYTES, max_rows: int = MAX_ROWS) -> Catalog:
    """The validated rows of the export in ``folder`` (module docstring); raises :class:`CatalogError`."""
    found = _find_files(Path(folder))
    files: dict[str, Rows] = {}
    lines: dict[str, array] = {}
    for name in CATALOG_FILES:
        if name not in found:
            files[name] = ()
            continue
        files[name], lines[name] = _read_rows(name, found[name], max_bytes, max_rows)
        if name == "constraints.csv":
            _check_references(files[name], lines[name])
    _check_pairs(files)
    _check_listed(files, lines)
    return Catalog(files)


def _number(cell: str) -> tuple[int, int]:
    return (1, int(cell)) if cell else (0, 0)  # an empty number sorts first


def _sort_key(name: str):
    header = CATALOG_FILES[name]
    parts = [(header.index(column.lstrip("#")), column.startswith("#")) for column in _ORDER[name]]

    def key(row: tuple[str, ...]):
        return tuple(_number(row[i]) if number else row[i] for i, number in parts) + (row,)  # the row breaks ties

    return key


def ordered_rows(name: str, rows: Rows) -> list[tuple[str, ...]]:
    """The rows of a file in the order of its normalized text (the numbers in numeric order)."""
    return sorted(rows, key=_sort_key(name))


def first_lines(rows: list[tuple[str, ...]]) -> list[int]:
    """The first line of each row in the normalized text, where the header is line 1 (a cell may hold line breaks)."""
    lines: list[int] = []
    line = 2
    for row in rows:
        lines.append(line)
        line += 1 + sum(cell.count("\n") for cell in row)
    return lines
