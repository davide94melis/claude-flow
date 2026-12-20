"""Reading ``claims.jsonl`` and projecting the last revision of each claim.

The ledger is append-only: a claim is revised by appending a row with the same ``id`` and a
higher ``rev``. ``read_jsonl`` turns the file into rows, ``project_last_rev`` gives the
current state of each claim and ``revision_errors`` checks that revisions only move forward.

Schema conformance of a row is not checked here: rows whose ``id`` or ``rev`` are missing or
of the wrong type are skipped by the two functions below and left to the schema validation.
The one exception is an integer-valued float ``rev`` (``2.0``): the draft-07 schema accepts it
as an integer, so it is ordered and projected as ``2`` and ``revision_errors`` reports it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .spans import normalize_text

_JSON_TYPE_NAMES = ((bool, "boolean"), (int, "number"), (float, "number"), (str, "string"), (list, "array"))


@dataclass(frozen=True)
class Row:
    """One JSON object of a ledger file and its 1-based physical line number."""

    line: int
    data: dict


class _NonStandardConstant(ValueError):
    """``NaN``, ``Infinity`` or ``-Infinity``: accepted by ``json`` but not valid JSON."""


def _reject_constant(name: str) -> None:
    raise _NonStandardConstant(name)


def _json_type_name(value: object) -> str:
    if value is None:
        return "null"
    for python_type, name in _JSON_TYPE_NAMES:
        if isinstance(value, python_type):
            return name
    return type(value).__name__


def read_jsonl(path: Path) -> tuple[list[Row], list[tuple[int, str]]]:
    """Read a JSON-lines file into ``(rows, errors)``.

    The text is normalized first (UTF-8, BOM and CRLF/CR tolerated). Blank and
    whitespace-only lines are ignored but still counted, so line numbers are the physical
    ones. A line that is not valid JSON (this includes the non-standard constants ``NaN``,
    ``Infinity`` and ``-Infinity`` and integers too long for Python to read), or is valid JSON
    but not an object, is reported as ``(line number, message)`` and the remaining lines are
    still read.

    Raises:
        UnicodeDecodeError: the file is not valid UTF-8.
    """
    rows: list[Row] = []
    errors: list[tuple[int, str]] = []
    text = normalize_text(Path(path).read_bytes())
    # split("\n"), never splitlines(): U+2028 and friends are legal inside JSON strings.
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line, parse_constant=_reject_constant)
        except json.JSONDecodeError as exc:
            errors.append((number, f"invalid JSON: {exc.msg} (column {exc.colno})"))
            continue
        except _NonStandardConstant as exc:
            errors.append((number, f"invalid JSON: non-standard constant {exc}"))
            continue
        except ValueError as exc:  # e.g. an integer literal over the interpreter's digit limit
            errors.append((number, f"invalid JSON: {exc}"))
            continue
        except RecursionError:
            errors.append((number, "invalid JSON: nesting is too deep"))
            continue
        if not isinstance(value, dict):
            errors.append((number, f"expected a JSON object, found {_json_type_name(value)}"))
            continue
        rows.append(Row(line=number, data=value))
    return rows, errors


def _id_and_rev(row: Row) -> tuple[str, int] | None:
    """``(id, rev)`` of a row, or ``None`` when either is missing or not (str, int).

    An integer-valued float ``rev`` (``2.0``) counts as its integer, because the draft-07
    schema accepts it as an integer and dropping it would make a newer revision vanish.
    """
    claim_id = row.data.get("id")
    rev = row.data.get("rev")
    if not isinstance(claim_id, str) or isinstance(rev, bool):
        return None
    if isinstance(rev, float) and rev.is_integer():
        return claim_id, int(rev)
    if not isinstance(rev, int):
        return None
    return claim_id, rev


def project_last_rev(rows: list[Row]) -> dict[str, dict]:
    """Per claim ``id``, the data of the row with the highest ``rev``.

    On a tie (a duplicate revision, which ``revision_errors`` reports) the later row wins.
    Rows without a usable ``id`` and ``rev`` are skipped.
    """
    best: dict[str, tuple[int, dict]] = {}
    for row in rows:
        key = _id_and_rev(row)
        if key is None:
            continue
        claim_id, rev = key
        current = best.get(claim_id)
        if current is None or rev >= current[0]:
            best[claim_id] = (rev, row.data)
    return {claim_id: data for claim_id, (_, data) in best.items()}


def revision_errors(rows: list[Row]) -> list[tuple[int, str]]:
    """Errors in the revision order: per ``id``, ``rev`` must strictly increase in file order.

    A duplicate or a regression is reported as ``(line number of the offending row, message)``;
    each row is compared with the highest ``rev`` seen so far for its ``id``. An integer-valued
    float ``rev`` (``2.0``) is ordered as its integer and also reported, because ``rev`` must be
    an integer literal. Rows without a usable ``id`` and ``rev`` are skipped.
    """
    highest: dict[str, int] = {}
    errors: list[tuple[int, str]] = []
    for row in rows:
        key = _id_and_rev(row)
        if key is None:
            continue
        claim_id, rev = key
        raw_rev = row.data["rev"]
        if isinstance(raw_rev, float):
            errors.append((row.line, f"rev must be an integer literal, got {raw_rev!r}"))
        seen = highest.get(claim_id)
        if seen is not None and rev <= seen:
            errors.append((
                row.line,
                f"claim {claim_id!r}: rev {rev} does not exceed rev {seen} of an earlier row"
                " (revisions must strictly increase in file order)",
            ))
            continue
        highest[claim_id] = rev
    return errors
