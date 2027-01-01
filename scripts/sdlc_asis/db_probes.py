"""Phase 2, the probes: the anti-join queries a DBA runs, the import of their counts, and the file that records them
(plan 04a, Task 12; DP04a-7, R04a-79).

The package never opens a connection and never runs a query. For each candidate foreign key of a database that may be probed
it writes the text of ONE query (``probe_sql``) into ``as-is/.work/db/probes.sql``; a human runs it and hands the counts back
as a CSV file (``read_probe_results``); ``relations.probes.csv`` records, for each candidate that has a database, the status of
its probe and the counts (``probes_csv``).

* ``probe_status`` is the rule of DP04a-7 as amended by R04a-118: a database is probed only when its access is ``granted``,
  ``probe_allowed`` is ``true``, ``env`` is a non-empty string with at least one word, and no word of ``env`` (lower case, split
  on ``[^a-z0-9]+``) is a ``PRODUCTION_TOKENS`` word followed by digits (``prod2``, ``prd01`` and ``pre-produzione`` are
  blocked, ``preprod`` and ``prodotti`` are not). It fails closed: a missing, empty or non-string ``env`` is refused. The
  values are ``not-allowed: access``, ``not-allowed: probe_allowed``, ``not-allowed: env``, ``not-allowed: production`` (in this
  order of precedence), ``pending`` and ``done``.
* The query returns counts only: no value of the customer's data leaves the database, and the text holds names only. Every
  identifier (schema, table, column) is written between double quotes and only when it is ``[A-Za-z_][A-Za-z0-9_$#]*``;
  for any other name ``probe_sql`` raises ``IdentifierRefused`` and the candidate stays ``pending`` with no query, listed in
  ``probes.refused`` of the report. The literal that labels the row is built from the names that passed, never from an id.
* An import accepts only non-negative integers of 1 to ``MAX_DIGITS`` digits (0-9), and counts that can be true
  (``orphan_rows <= child_nonnull <= child_rows`` and ``parent_distinct <= parent_rows``). ``parent_rows`` counts the parent
  rows whose key is not null, so that a unique key that allows NULLs can still be ``probe-clean``. A refusal is a :class:`ProbeError` (a
  ``ScanRefused``: the command line closes with exit 1) that names the file, the line and the column and never repeats a
  cell, an id or any text of the file. It is refused too: an unknown or repeated candidate, a candidate whose database may not
  be probed (the message gives the status), and a missing or invalid ``--date``.
"""
from __future__ import annotations

import csv
import datetime
import io
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .db_candidates import Candidate
from .scan import ScanRefused

__all__ = [
    "HEADER", "MAX_DIGITS", "PRODUCTION_TOKENS", "IdentifierRefused", "ProbeError", "ProbePlan", "ProbeResult", "import_blocks", "plan_probes",
    "probe_date", "probe_sql", "probe_status", "probes_csv", "read_probe_results", "read_stored_results",
]

PRODUCTION_TOKENS = ("prod", "produzione", "production", "prd")
MAX_DIGITS = 18
PENDING, DONE = "pending", "done"
NOT_ALLOWED = "not-allowed: "
HEADER = (
    "candidate", "database", "status", "child_rows", "child_nonnull", "orphan_rows", "parent_rows", "parent_distinct", "run_date",
)
_COUNTS = HEADER[3:8]
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_$#]*")
_WORDS = re.compile(r"[^a-z0-9]+")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NUMBER = re.compile(rf"[0-9]{{1,{MAX_DIGITS}}}")
_PRODUCTION_WORD = re.compile(rf"(?:{'|'.join(PRODUCTION_TOKENS)})[0-9]*")
_DATABASE_CHARS = re.compile(r"[^A-Za-z0-9_.-]")
_SCRIPT_HEADER = (
    "-- Phase 2 probe queries: read-only (SELECT only), counts only, no data value leaves the database.",
    "-- Run the block of each database on that database and save the result sets as a CSV file with the header",
    "--   candidate,child_rows,child_nonnull,orphan_rows,parent_rows,parent_distinct",
    "-- (ONE comma-separated file for all the result sets of all the queries: the import refuses a semicolon-separated export)",
    "-- then hand it back with: db-extract --probes <file> --date <YYYY-MM-DD>",
    "-- Names are quoted in upper case, as Oracle stores a name created without quotes: adapt them for an engine that stores lower case.",
)


class ProbeError(ScanRefused):
    """An import of probe results, or the file of the stored ones, that cannot be accepted (module docstring)."""


class IdentifierRefused(ValueError):
    """A name of a candidate that cannot be written as a quoted identifier: no query is made for the candidate."""


@dataclass(frozen=True)
class ProbeResult:
    """The counts the query of a candidate returned, and the day (``--date``) they were taken."""

    candidate: str
    child_rows: int
    child_nonnull: int
    orphan_rows: int
    parent_rows: int
    parent_distinct: int
    run_date: str


# -- which database may be probed ----------------------------------------------------------------------------------------


def probe_status(asset: Mapping | None) -> str:
    """``pending`` when the database of ``asset`` (``access``, ``probe_allowed``, ``env``) may be probed, else the reason."""
    if asset is None or asset.get("access") != "granted":
        return f"{NOT_ALLOWED}access"
    if asset.get("probe_allowed") is not True:
        return f"{NOT_ALLOWED}probe_allowed"
    env = asset.get("env")
    words = [word for word in _WORDS.split(env.lower()) if word] if isinstance(env, str) else []
    if not words:
        return f"{NOT_ALLOWED}env"
    if any(_PRODUCTION_WORD.fullmatch(word) for word in words):
        return f"{NOT_ALLOWED}production"
    return PENDING


# -- the query -------------------------------------------------------------------------------------------------------------


def _quote(name: str) -> str:
    if not isinstance(name, str) or not _IDENTIFIER.fullmatch(name):
        raise IdentifierRefused("a name of the candidate is not [A-Za-z_][A-Za-z0-9_$#]*")
    return f'"{name}"'


def _qualified(table: str, schema_of: Mapping[str, str]) -> str:
    schema = schema_of.get(table, "")
    return f"{_quote(schema)}.{_quote(table)}" if schema else _quote(table)


def _not_null(alias: str, columns: Sequence[str]) -> str:
    return " AND ".join(f"{alias}.{column} IS NOT NULL" if alias else f"{column} IS NOT NULL" for column in columns)


def probe_sql(candidate: Candidate, schema_of: Mapping[str, str]) -> str:
    """The anti-join query of ``candidate``: one row ``candidate, child_rows, child_nonnull, orphan_rows, parent_rows,
    parent_distinct``. A child row is an orphan when all its columns are non-null and no parent row has those values (the
    ``NOT EXISTS`` with the null-safe clause; ``parent_rows`` and ``parent_distinct`` both leave out the parent rows whose
    key is null). ``schema_of`` maps a table to its schema (``""`` or absent: none).

    Raises:
        IdentifierRefused: a schema, table or column name is not ``[A-Za-z_][A-Za-z0-9_$#]*``.
    """
    child = _qualified(candidate.table, schema_of)
    parent = _qualified(candidate.parent_table, schema_of)
    columns = [_quote(name) for name in candidate.columns]
    keys = [_quote(name) for name in candidate.parent_columns]
    if not columns or len(columns) != len(keys):
        raise IdentifierRefused("the columns of the candidate and of its parent are not as many")
    label = f"{candidate.table}.{'+'.join(candidate.columns)}={candidate.parent_table}.{'+'.join(candidate.parent_columns)}"
    same = " AND ".join(f"p.{key} = o.{column}" for column, key in zip(columns, keys))
    return (
        f"SELECT '{label}' AS candidate,\n"
        f"       COUNT(*) AS child_rows,\n"
        f"       COUNT(CASE WHEN {_not_null('c', columns)} THEN 1 END) AS child_nonnull,\n"
        f"       (SELECT COUNT(*) FROM {child} o WHERE {_not_null('o', columns)} AND NOT EXISTS "
        f"(SELECT 1 FROM {parent} p WHERE {same})) AS orphan_rows,\n"
        f"       (SELECT COUNT(*) FROM {parent} WHERE {_not_null('', keys)}) AS parent_rows,\n"
        f"       (SELECT COUNT(*) FROM (SELECT DISTINCT {', '.join(keys)} FROM {parent} WHERE {_not_null('', keys)}) d) "
        f"AS parent_distinct\n"
        f"FROM {child} c;"
    )


# -- reading a CSV file ----------------------------------------------------------------------------------------------------


def probe_date(date: str | None) -> str:
    """``date`` when it is ``YYYY-MM-DD`` and a real day.

    Raises:
        ProbeError: the date is missing, empty or not a day (an import needs the day the queries ran: ``--date``).
    """
    if isinstance(date, str) and _DATE.fullmatch(date):
        try:
            datetime.date.fromisoformat(date)
            return date
        except ValueError:
            pass
    raise ProbeError("importing probe results needs --date YYYY-MM-DD, the day the queries ran")


def _read_rows(path: Path, required: Sequence[str]) -> tuple[dict[str, int], list[tuple[int, list[str]]]]:
    """The header (names in lower case to their position) and the non-blank rows with their line numbers; the header must
    hold every name in ``required``."""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except OSError as exc:
        raise ProbeError(f"{path.name}: cannot be read ({exc.strerror or 'I/O error'})") from exc
    except UnicodeDecodeError:
        raise ProbeError(f"{path.name}: is not UTF-8 text") from None
    reader = csv.reader(io.StringIO(text, newline=""))
    rows: list[tuple[int, list[str]]] = []
    try:
        header = next(reader, None)
        for row in reader:
            if any(cell.strip() for cell in row):
                rows.append((reader.line_num, row))
    except csv.Error:
        raise ProbeError(f"{path.name}, line {reader.line_num}: is not a CSV file") from None
    if header is None:
        raise ProbeError(f"{path.name}: has no header line")
    index: dict[str, int] = {}
    for position, name in enumerate(header):
        index.setdefault(name.strip().lower(), position)
    hint = " (the file must be comma-separated)" if any(";" in name for name in header) else ""
    for name in required:
        if name not in index:
            raise ProbeError(f"{path.name}, line 1: the header has no column {name}{hint}")
    return index, rows


def _cell(path: Path, line: int, column: str, row: Sequence[str], index: Mapping[str, int]) -> str:
    position = index[column]
    if position >= len(row):
        raise ProbeError(f"{path.name}, line {line}, column {column}: the row has no such cell")
    return row[position].strip()


def _counts(path: Path, line: int, row: Sequence[str], index: Mapping[str, int]) -> list[int]:
    values: list[int] = []
    for column in _COUNTS:
        cell = _cell(path, line, column, row, index)
        if not _NUMBER.fullmatch(cell):
            raise ProbeError(
                f"{path.name}, line {line}, column {column}: not a non-negative integer of at most {MAX_DIGITS} digits"
            )
        values.append(int(cell))
    child_rows, child_nonnull, orphan_rows, parent_rows, parent_distinct = values
    if not (orphan_rows <= child_nonnull <= child_rows and parent_distinct <= parent_rows):
        raise ProbeError(
            f"{path.name}, line {line}: the counts cannot be true "
            "(orphan_rows <= child_nonnull <= child_rows and parent_distinct <= parent_rows)"
        )
    return values


def read_probe_results(
    path: Path, known: Collection[str], *, date: str | None, blocked: Mapping[str, str] | None = None
) -> dict[str, ProbeResult]:
    """The results of the probes in the CSV file at ``path`` (the header of the query, any case and order, other columns
    ignored), each with ``run_date`` = ``date``. ``known`` are the ids of the candidates of this extraction; ``blocked`` maps
    the id of a candidate that may not be probed to the reason, and an import for it is refused.

    Raises:
        ProbeError: no valid ``date`` (checked first), a file that cannot be read or has no ``candidate`` or count column,
            a cell that is not a non-negative integer, a candidate that is unknown, blocked or given twice.
    """
    run_date = probe_date(date)
    path = Path(path)
    index, rows = _read_rows(path, ("candidate", *_COUNTS))
    found: dict[str, ProbeResult] = {}
    first_line: dict[str, int] = {}
    for line, row in rows:
        ident = _cell(path, line, "candidate", row, index)
        if ident not in known:
            raise ProbeError(f"{path.name}, line {line}, column candidate: not a candidate of this extraction")
        if blocked and ident in blocked:
            raise ProbeError(
                f"{path.name}, line {line}, column candidate: probes are not allowed for this candidate ({blocked[ident]})"
            )
        if ident in found:
            raise ProbeError(
                f"{path.name}, line {line}, column candidate: the candidate was already given at line {first_line[ident]}"
            )
        found[ident] = ProbeResult(ident, *_counts(path, line, row, index), run_date)
        first_line[ident] = line
    return found


def read_stored_results(path: Path) -> dict[str, ProbeResult]:
    """The ``done`` rows of a ``relations.probes.csv`` written by an earlier extraction (``{}`` when there is no file, or an
    empty one: a write that was cut short).

    Raises:
        ProbeError: a ``done`` row that cannot be read (better to stop than to lose the results at the next write).
    """
    path = Path(path)
    try:
        if not path.is_file() or not path.read_bytes().strip():
            return {}
    except OSError as exc:
        raise ProbeError(f"{path.name}: cannot be read ({exc.strerror or 'I/O error'})") from exc
    index, rows = _read_rows(path, ("candidate", "status", *_COUNTS, "run_date"))
    stored: dict[str, ProbeResult] = {}
    for line, row in rows:
        if _cell(path, line, "status", row, index) != DONE:
            continue
        ident = _cell(path, line, "candidate", row, index)
        run_date = _cell(path, line, "run_date", row, index)
        try:
            probe_date(run_date)
        except ProbeError:
            raise ProbeError(f"{path.name}, line {line}, column run_date: not a date YYYY-MM-DD") from None
        stored[ident] = ProbeResult(ident, *_counts(path, line, row, index), run_date)
    return stored


# -- the file that records them --------------------------------------------------------------------------------------------


def probes_csv(candidates: Iterable[Candidate], statuses: Mapping[str, str], results: Mapping[str, ProbeResult]) -> str:
    """``relations.probes.csv``: one row per candidate that has a status (a candidate with no database has one only when it
    holds a result, with an empty database), ordered by
    id; the counts and the date only on a ``done`` row. UTF-8 text with LF line ends (the caller writes the bytes)."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    for item in sorted(candidates, key=lambda candidate: candidate.id):
        status = statuses.get(item.id)
        if status is None:
            continue
        found = results.get(item.id) if status == DONE else None
        cells = (
            [found.child_rows, found.child_nonnull, found.orphan_rows, found.parent_rows, found.parent_distinct, found.run_date]
            if found is not None
            else [""] * 6
        )
        writer.writerow([item.id, item.database, status, *cells])
    return buffer.getvalue()


# -- the plan --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ProbePlan:
    """``statuses``: the status of every candidate that has a database (``done`` when it has a result); ``results``: the
    results of those candidates; ``script``: the text of ``probes.sql`` (``""`` when there is no query); ``refused``: the
    sorted ids of the pending candidates that have no query for a name they cannot quote."""

    statuses: dict[str, str]
    results: dict[str, ProbeResult]
    script: str
    refused: list[str]

    def counts(self) -> dict[str, object]:
        """The ``probes`` entry of the extraction report; a refused candidate is counted among the pending ones."""
        values = list(self.statuses.values())
        return {
            "not_allowed": sum(1 for status in values if status.startswith(NOT_ALLOWED)),
            "pending": values.count(PENDING),
            "done": values.count(DONE),
            "refused": list(self.refused),
        }


def _script(queries: Mapping[str, Sequence[str]]) -> str:
    if not queries:
        return ""
    lines = list(_SCRIPT_HEADER)
    for database in sorted(queries):
        lines += ["", f"-- database: {_DATABASE_CHARS.sub('?', database)}", ""]
        for number, query in enumerate(queries[database]):
            lines += ([""] if number else []) + [query]
    return "\n".join(lines) + "\n"


def plan_probes(
    items: Iterable[Candidate], assets: Mapping[str, Mapping], results: Mapping[str, ProbeResult], schema_of: Mapping[str, str]
) -> ProbePlan:
    """Status, query and refusal of each candidate: ``done`` with a result in ``results`` (even with no database any more:
    R04a-118), else, for a candidate that has a database, the status ``probe_status`` gives for it in ``assets``, and a query
    when that is ``pending``."""
    statuses: dict[str, str] = {}
    found: dict[str, ProbeResult] = {}
    queries: dict[str, list[str]] = defaultdict(list)
    refused: list[str] = []
    for item in sorted(items, key=lambda candidate: candidate.id):
        if item.id in results:  # a result is never lost, whatever the database of its candidate has become
            statuses[item.id] = DONE
            found[item.id] = results[item.id]
            continue
        if not item.database:
            continue
        statuses[item.id] = status = probe_status(assets.get(item.database))
        if status != PENDING:
            continue
        try:
            query = probe_sql(item, schema_of)
        except IdentifierRefused:
            refused.append(item.id)
        else:
            queries[item.database].append(query)
    return ProbePlan(statuses, found, _script(queries), sorted(refused))


def import_blocks(items: Iterable[Candidate], assets: Mapping[str, Mapping]) -> dict[str, str]:
    """The candidates an import must refuse, with the reason: those with no database (``no database``) and those whose
    database may not be probed (its ``not-allowed: ...`` status)."""
    blocked: dict[str, str] = {}
    for item in items:
        status = probe_status(assets.get(item.database)) if item.database else "no database"
        if status != PENDING:
            blocked[item.id] = status
    return blocked
