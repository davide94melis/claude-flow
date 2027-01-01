"""Reading of a catalog export: CSV files read by path (plan 04a: DP04a-3, R04a-55 to R04a-59, R04a-109). The package
never connects to a database: the DBA runs the queries and hands over the files.

:func:`read_catalog` reads the files of :data:`CATALOG_FILES` from a folder (``columns.csv`` is the only one required)
and returns the validated rows. Nothing is skipped in silence: a wrong header, a row of another width, a cell that is
not what its column says, a repeated key, a control character, a malformed quote, a file that is too big or not UTF-8,
and every reference that does not hold between the files (``db_catalog_checks``) raise a :class:`CatalogError` that
names the file, the line (the first line of the record) and the column. **A message never repeats a cell**: the cells
of a catalog are free text of the customer.

* The bytes go through ``spans.normalize_text`` (BOM, CRLF and CR become LF), then a control character (anything below
  space except tab and line feed, and DEL; a NUL byte above all) refuses the file, then ``csv.reader`` with
  ``strict=True`` (RFC 4180: ``""`` escapes a quote, a quoted cell may hold commas and line breaks, an empty cell is
  NULL). Headers are compared without regard to case and written in lower case. Every cell is stripped of surrounding
  blanks. A line of blanks, or with nothing on it, is not a record and is not counted; ``""`` is a record of one cell.
* The integer columns hold an integer or, for ``data_length``, ``data_precision``, ``data_scale`` and ``position``,
  nothing (NULL: a ``CHECK`` has no ``position``, a ``DATE`` has no precision); they are canonicalized as
  ``str(int(x))``. ``nullable`` is ``Y`` or ``N``, ``uniqueness`` is ``UNIQUE`` or ``NONUNIQUE``, ``status`` is
  ``ENABLED``, ``DISABLED`` or empty, ``constraint_type`` is one of ``P U R C V O``.
* The free text columns (``comments`` of the two comment files, ``data_default``, ``search_condition``) are put on
  one line first (R04a-112): every run of whitespace, line breaks, tabs and no-break spaces included, becomes one
  space, so that a value a line break splits (``+39 333<LF>1234567``, an IBAN on two lines) is read by the detectors
  as it would be on one. The text then goes through ``discovery_screen.personal_data``: a match refuses the export,
  and the message names the detector, not the text. What passes (a phone number does: the screen does not refuse
  ``PHONE``) is redacted here, once, with ``egress.redact``: the rows, the model and the normalized files hold the
  same one-line text, and reading it again changes nothing. (An e-mail or a tax code split by a line break is joined
  by a space, and no detector reads it so: a limit of ``egress``.) The identifier columns are never screened (a 16 character name can match the pattern of a tax code or an
  IBAN).
* A key is never repeated, whatever the letter case: ``columns.csv`` by (owner, table, column), ``constraints.csv`` by
  (owner, constraint), ``constraint_columns.csv`` by (owner, constraint, column), ``indexes.csv`` by (owner, index),
  ``index_columns.csv`` by (owner, index, column), the comment files by (owner, table[, column]).
* ``max_bytes`` is checked on the size of the file before it is read, ``max_rows`` on the rows (blank lines and the
  header excluded) while they are read, for each file.
"""
from __future__ import annotations

import csv
import io
import re
from array import array
from dataclasses import dataclass, field
from pathlib import Path

from .db_catalog_checks import CatalogError, Rows, check_files, fail
from .discovery_screen import detector_list, personal_data
from .egress import redact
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
    "index_columns.csv": {"index_name": "id", "table_name": "id", "column_name": "id", "column_position": "int"},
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
# The columns whose values (upper case) make the key of a row; the message names the last one.
_KEYS: dict[str, tuple[str, ...]] = {
    "columns.csv": ("owner", "table_name", "column_name"),
    "constraints.csv": ("owner", "constraint_name"),
    "constraint_columns.csv": ("owner", "constraint_name", "column_name"),
    "indexes.csv": ("owner", "index_name"),
    "index_columns.csv": ("index_owner", "index_name", "column_name"),
    "table_comments.csv": ("owner", "table_name"),
    "column_comments.csv": ("owner", "table_name", "column_name"),
}
_INTEGER = re.compile(r"-?[0-9]{1,18}")  # a scale can be negative; the bound keeps ``int`` away from huge numbers
_WHITESPACE = re.compile(r"\s+")  # for ``str``: line breaks, tabs, no-break and other Unicode spaces
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")  # not the tab, the line feed (the CR is gone)

Plan = list[tuple[int, str, str | tuple[str, ...]]]  # (index of the cell, name of the column, its rule)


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
            # the limit is the one thing the text of the limit error holds that no other csv error does; an unclosed
            # quote in a big file reads on up to the limit, so the two cannot be told apart and the message says both
            reason = (
                f"a cell is longer than {FIELD_LIMIT} characters, or a quote on this line never closes"
                if str(FIELD_LIMIT) in str(exc)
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


def _plan(name: str) -> Plan:
    header = CATALOG_FILES[name]
    return [(header.index(column), column, rule) for column, rule in _RULES[name].items()]


def _one_line(text: str) -> str:
    """Every run of whitespace (line breaks, tabs, no-break spaces included) as one space, the ends stripped."""
    return _WHITESPACE.sub(" ", text).strip()


def _free_text(name: str, line: int, column: str, cell: str, memo: dict[str, str]) -> str:
    """``cell`` on one line, screened (personal data or a secret refuses the export), then redacted; once per text."""
    if cell not in memo:
        # the detectors read a value that a line break, a tab or a no-break space splits as two words: they see it
        # only on one line (the text of a catalog has no line break that means something)
        text = _one_line(cell)
        found = personal_data(text)
        if found:
            raise fail(
                name, line, column,
                f"matches a detector of personal data or secrets ({detector_list(found)}); the value is not "
                "repeated: remove it from the export",
            )
        # on one line again: a data tuple on two lines leaves a line break, which a second read would take away
        memo[cell] = _one_line(redact(text, language=None).text)
    return memo[cell]


def _check_cells(name: str, line: int, cells: list[str], plan: Plan, memo: dict[str, str]) -> None:
    """Validate the cells of a record in place (integers canonicalized, free text redacted); never repeats a cell."""
    for index, column, rule in plan:
        cell = cells[index]
        if isinstance(rule, tuple):
            if cell not in rule:
                allowed = ", ".join(repr(value) if value else "empty" for value in rule)
                raise fail(name, line, column, f"must be one of {allowed}")
        elif rule == "id":
            if not cell:
                raise fail(name, line, column, "must not be empty")
        elif rule == "free":
            if cell:
                cells[index] = _free_text(name, line, column, cell, memo)
        elif cell or rule == "int":
            if not _INTEGER.fullmatch(cell):
                raise fail(name, line, column, "is not an integer")
            cells[index] = str(int(cell))


def _read_rows(name: str, path: Path, max_bytes: int, max_rows: int, memo: dict[str, str]) -> tuple[Rows, array]:
    """``(rows, first line of each row)`` of one file; ``memo`` holds the redacted free texts of the export."""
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
    control = _CONTROL.search(text)  # since Python 3.11 csv takes a NUL without a word: look for it here, once
    if control:
        line = text.count("\n", 0, control.start()) + 1
        raise CatalogError(f"{name} line {line}: the file holds a control character (a NUL byte?): export UTF-8 text")
    reader = _Reader(name, text)
    _, header = reader.next()
    if header is None:
        raise CatalogError(f"{name} line 1: the file is empty, the header row is missing")
    problem = _header_problem(header, CATALOG_FILES[name])
    if problem is not None:
        raise CatalogError(f"{name} line 1: header: {problem}")
    return _read_records(reader, len(header), _plan(name), max_rows, memo)


def _read_records(reader: _Reader, width: int, plan: Plan, max_rows: int, memo: dict[str, str]) -> tuple[Rows, array]:
    name = reader.name
    rows: list[tuple[str, ...]] = []
    lines = array("I")
    header = CATALOG_FILES[name]
    key_columns = _KEYS[name]
    key_at = [header.index(column) for column in key_columns]
    first: dict[str, int] = {}  # key -> line; a NUL cannot be in a cell, so it joins the cells of a key without doubt
    seen: dict[str, str] = {}  # the same owner, table and type come back thousands of times: keep one copy
    while True:
        line, record = reader.next()
        if record is None:
            return tuple(rows), lines
        if not record or (len(record) == 1 and record[0] and not record[0].strip()):
            continue  # a blank line: nothing on it, or blanks (``""`` is a record of one empty cell)
        if len(record) != width:
            missing = f"; first missing column '{header[len(record)]}'" if len(record) < width else ""
            raise CatalogError(f"{name} line {line}: {len(record)} cells, the header has {width}{missing}")
        if len(rows) >= max_rows:
            raise CatalogError(f"{name}: more than {max_rows} rows")
        cells = [cell.strip() for cell in record]
        _check_cells(name, line, cells, plan, memo)
        key = "\0".join([cells[i] for i in key_at]).upper()
        if key in first:
            raise fail(
                name, line, key_columns[-1],
                f"the key ({', '.join(key_columns)}) is repeated (first on line {first[key]})",
            )
        first[key] = line
        rows.append(tuple([seen.setdefault(cell, cell) for cell in cells]))
        lines.append(line)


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
    memo: dict[str, str] = {}  # the free texts screened and redacted (one default comes back thousands of times)
    for name in CATALOG_FILES:
        if name in found:
            files[name], lines[name] = _read_rows(name, found[name], max_bytes, max_rows, memo)
        else:
            files[name] = ()
    check_files(files, lines)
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
