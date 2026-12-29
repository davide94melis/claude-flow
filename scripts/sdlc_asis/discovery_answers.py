"""Block 1 of phase 0: the perimeter form, its canonical answers and the perimeter items (plan 03: DP03-9).

The perimeter of the system is asked with a form: one Markdown table per landscape section, with the columns
of the fields of the landscape plus ``authorization`` (the line of a file in ``authorizations/`` that grants
the access) and ``said`` (how the person knows it). A person fills it in as Markdown or in Word; the package
reads only ``.md``, and a Word file is read by :func:`form_from_docx` (``docx_text``, standard library only).

The path of the data::

    render_form  ->  (filled in)  ->  parse_form  ->  render_answers  ->  answers-<batch>.md  ->  answer_items

* :func:`parse_form` reads the rows, by column name (the order of the columns is free), and refuses with
  :class:`AnswersError`, naming section, row, line and column, whatever the landscape could not take later: it
  never drops a row and never lets a bad value go through to a message that no longer says where it came from.
  It also refuses what must not be committed: a free-text cell that matches a detector of personal data or secrets
  (``discovery_screen``), and a repo ``url`` that a census would refuse. The form is refused, not cleaned: the
  answers file is not redacted. A refusal repeats a cell only for the closed vocabularies, as ``ascii()`` cut at
  40 characters; for any other column it names the place and, for a screened cell, the detector.
* :func:`render_answers` writes the canonical file: fixed front matter (R03-46), the columns of each section in
  the canonical order, one line per row, only the sections that have rows. ``source_sha256`` is the digest of the
  input: of the UTF-8 bytes of the filled form after LF-normalisation (``spans.normalize_text``) for a Markdown
  input, of the raw bytes of the file for a DOCX input (R03-50); the caller says which, this function only writes it.
* :func:`answer_items` re-reads the canonical text and gives one ``perimeter`` item per asset row, anchored on
  its line of ``as-is/discovery/answers-<batch>.md`` (R03-52). The questions of the form (``domande``) are not
  items: the interview sessions are where a claim is made of an answer.

Text handling (R03-50, R03-53): every text is read after the normalisation of ``spans.normalize_text`` (BOM
dropped, CRLF and lone CR turned into LF). A cell is split on the pipes that are not escaped; a pipe inside a
cell is written ``\\|`` and read back. The closed vocabularies of ``access``, ``probe_allowed``, ``direction``
and ``said`` are read without regard to case: Word capitalises the first letter of a table cell as one types it,
and the canonical file always has them in lower case.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple, NoReturn

from .discovery_landscape import PERIMETER_SECTIONS
from .discovery_questionnaire import QuestionnaireError, questionnaire_path
from .discovery_screen import detector_list, personal_data, url_problem
from .discovery_transcript import TranscriptError, _check_date, _check_name, _check_role
from .docx_text import docx_blocks
from .rules import AUTHORIZATIONS_DIR
from .schemas import load_schema, validate_document
from .spans import normalize_text
from .writer import validate_date

DOMANDE = "domande"
FORM_COLUMNS: dict[str, tuple[str, ...]] = {
    "repos": ("id", "url", "commit_pin", "language", "owner", "access", "probe_allowed", "blocker", "authorization", "said"),
    "databases": ("id", "engine", "env", "owner", "access", "probe_allowed", "blocker", "authorization", "said"),
    "interfaces": (
        "id", "kind", "protocol", "direction", "counterparty", "env", "owner", "access", "probe_allowed",
        "blocker", "authorization", "said",
    ),
    "batch": ("id", "scheduler", "declared_cadence", "owner", "access", "probe_allowed", "blocker", "authorization", "said"),
    "out_of_scope": ("id", "reason", "said"),
    DOMANDE: ("id", "domanda", "risposta", "said"),
}
ASSET_SECTIONS: tuple[str, ...] = tuple(section for section in PERIMETER_SECTIONS if section != "out_of_scope")
ANSWERS_PREFIX = "as-is/discovery/answers-"

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")  # the grammar of landscape.schema.json
_COMMIT_PIN = re.compile(r"[0-9a-f]{7,40}")
_AUTHORIZATION = re.compile(r"([a-z0-9][a-z0-9-]*)#(L[1-9][0-9]*)")
_KEY = re.compile(r"[a-z0-9][a-z0-9-]*")  # the grammar of the key of an item
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SEPARATOR_CELL = re.compile(r":?-+:?")
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_NOT_KEY_CHAR = re.compile(r"[^A-Za-z0-9-]")
_CLOSED_VOCABULARIES = ("access", "probe_allowed", "direction", "said")
# What a person may write in a column is checked by its grammar (id, commit_pin, authorization), by its vocabulary or by
# the url check; every other column is free text and goes through the detectors of personal data and secrets (E1).
_CHECKED_COLUMNS = frozenset(("id", "commit_pin", "authorization", "url", *_CLOSED_VOCABULARIES))
_FREE_COLUMNS: tuple[str, ...] = tuple(dict.fromkeys(
    column for columns in FORM_COLUMNS.values() for column in columns if column not in _CHECKED_COLUMNS
))
# The two columns that name a row or the line that authorizes it: a grammar checks them, but a refusal repeats the id of
# the row, so a datum typed into one of them goes through the detectors first, before any other refusal.
_IDENTIFIER_COLUMNS = ("id", "authorization")
_ECHOED = 40  # the most a refusal repeats of a cell, and only of a cell of a closed vocabulary
_QUOTED = 60  # the most a refusal repeats of a line of the form that it could not read as a row
_PIPE, _ESCAPED_PIPE = "|", "\\|"

_QUESTION_IDS = ("Q-P1", "Q-P2")
_LAYOUT: dict[str, dict] = {
    "it": {
        "title": "# Questionario {batch}: perimetro e accessi",
        "sent": "Inviato il {date} a {to}.",
        "fill": (
            "Compila le tabelle: una riga per asset, una colonna per campo. Lascia vuota la cella che non conosci; "
            "una riga del tutto vuota viene ignorata."
        ),
        "allowed": "Valori ammessi: access = {access}; probe_allowed = {probe_allowed}; direction = {direction}; said = {said}.",
        "needs": (
            "authorization = <nome-file>#L<riga> di un file in {folder}/. Ogni repo richiede url; un asset con access "
            "granted richiede anche authorization, e un repo granted anche commit_pin."
        ),
        "warn": (
            "Non scrivere dati personali né segreti (email, IBAN, codice fiscale, carta, password, token) in nessuna "
            "colonna di testo libero ({columns}): il modulo con una cella così viene rifiutato, non ripulito. "
            "L'url di un repo è senza credenziali, query o frammento."
        ),
        "questions": (
            "Quali vincoli valgono (on-prem, finestre di rilascio, change control)?",
            "Chi firma le autorizzazioni di accesso, e per quali asset?",
        ),
    },
    "en": {
        "title": "# Questionnaire {batch}: perimeter and access",
        "sent": "Sent on {date} to {to}.",
        "fill": (
            "Fill in the tables: one row per asset, one column per field. Leave a cell empty when you do not know it; "
            "a row that is completely empty is ignored."
        ),
        "allowed": "Allowed values: access = {access}; probe_allowed = {probe_allowed}; direction = {direction}; said = {said}.",
        "needs": (
            "authorization = <file-name>#L<line> of a file in {folder}/. Every repo needs url; an asset with access "
            "granted also needs authorization, and a granted repo also commit_pin."
        ),
        "warn": (
            "Do not write personal data or secrets (email, IBAN, tax code, card, password, token) in any free-text "
            "column ({columns}): a form with such a cell is refused, not cleaned. "
            "The url of a repo has no credentials, query string or fragment."
        ),
        "questions": (
            "Which constraints apply (on-prem, release windows, change control)?",
            "Who signs the access authorizations, and for which assets?",
        ),
    },
}


class AnswersError(ValueError):
    """The form, its answers or an argument is not valid; the message names the section, row, line and column."""


@dataclass(frozen=True)
class FormRow:
    """One row of a form: its section, its 1-based line in the text that was read, and its cells by column name.

    ``cells`` has every column of the section (:data:`FORM_COLUMNS`) in the canonical order, ``""`` for an empty
    cell or a column the header leaves out; the cells of the closed vocabularies are in lower case.
    """

    section: str
    line: int
    cells: dict[str, str]


@dataclass
class _Table:
    """What the reader knows about the table of the section it is in."""

    name: str
    columns: tuple[str, ...] | None = None
    header_line: int = 0
    rows: int = 0  # the data rows seen so far, empty ones included: what a person counts
    ended: bool = False  # a line that is not a table row came after the header
    ids: dict[str, int] = field(default_factory=dict)


class _Place(NamedTuple):
    section: str
    row: int
    line: int


@lru_cache(maxsize=None)
def _vocabulary() -> dict[str, tuple[str, ...]]:
    """The closed vocabularies, taken from the schemas so that they cannot drift from them (R03-47)."""
    perimeter = load_schema("landscape")["properties"]["perimeter"]["properties"]
    said = load_schema("discovery-items")["properties"]["items"]["items"]["properties"]["said"]["enum"]
    return {
        "access": tuple(perimeter["repos"]["items"]["properties"]["access"]["enum"]),
        "probe_allowed": ("true", "false"),
        "direction": tuple(perimeter["interfaces"]["items"]["properties"]["direction"]["enum"]),
        "said": tuple(said),
    }


# ---------------------------------------------------------------------------
# keys and paths
# ---------------------------------------------------------------------------


def _check_batch(batch: str) -> str:
    try:
        questionnaire_path(batch)
    except QuestionnaireError as exc:
        raise AnswersError(str(exc)) from exc
    return batch


def answers_path(batch: str) -> str:
    """The path of the canonical answers of ``batch`` relative to the folder that holds ``as-is/`` (the anchor file).

    Raises:
        AnswersError: ``batch`` is not a capital letter followed by capital letters or digits.
    """
    return f"{ANSWERS_PREFIX}{_check_batch(batch)}.md"


def item_key(prefix: str, *parts: str) -> str:
    """The key of an item: ``prefix`` and ``parts`` joined by ``-``, every character outside ``[A-Za-z0-9-]``
    replaced by ``-``, then lower-cased (so ``out_of_scope`` gives ``out-of-scope``).

    One helper for every producer of items (the answers here, the census of the sources): two keys that differ only
    in what the normalisation erases are the same key, and the caller must refuse the collision.

    Raises:
        AnswersError: the result does not start with a letter or a digit.
    """
    key = _NOT_KEY_CHAR.sub("-", "-".join((prefix, *parts))).lower()
    if _KEY.fullmatch(key) is None:
        raise AnswersError(f"the key {key!r} of an item must start with a letter or a digit")
    return key


# ---------------------------------------------------------------------------
# the cells of a table
# ---------------------------------------------------------------------------


def _escape_cell(value: str) -> str:
    return value.replace(_PIPE, _ESCAPED_PIPE)


def _row_text(cells: Sequence[str]) -> str:
    return "| " + " | ".join(_escape_cell(cell) for cell in cells) + " |"


def _separator_text(width: int) -> str:
    return "|" + "---|" * width


def _split_cells(line: str) -> list[str]:
    """The cells of a table line: split on the pipes that are not escaped, trimmed, with ``\\|`` read as ``|``."""
    body = line.strip()
    body = body[1:] if body.startswith(_PIPE) else body
    if body.endswith(_PIPE) and not body.endswith(_ESCAPED_PIPE):
        body = body[:-1]
    return [cell.strip().replace(_ESCAPED_PIPE, _PIPE) for cell in _UNESCAPED_PIPE.split(body)]


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


# ---------------------------------------------------------------------------
# the form
# ---------------------------------------------------------------------------


def _check_recipients(to: str) -> str:
    if not isinstance(to, str) or not to.strip() or "\r" in to or "\n" in to:
        raise AnswersError(f"the recipients ('to') must be one line of text, found {to!r}")
    return to.strip()


def _check_form_date(date: str) -> str:
    try:
        return validate_date(date)
    except ValueError as exc:
        raise AnswersError(str(exc)) from exc


def _instructions(layout: dict) -> str:
    vocabulary = {name: ", ".join(values) for name, values in _vocabulary().items()}
    return "\n".join((
        layout["fill"],
        layout["allowed"].format(**vocabulary),
        layout["needs"].format(folder=AUTHORIZATIONS_DIR),
        layout["warn"].format(columns=", ".join(_FREE_COLUMNS)),
    ))


def _section_block(section: str, questions: Sequence[str]) -> str:
    columns = FORM_COLUMNS[section]
    lines = [f"## {section}", _row_text(columns), _separator_text(len(columns))]
    if section == DOMANDE:
        lines.extend(_row_text((qid, question, "", "")) for qid, question in zip(_QUESTION_IDS, questions))
    return "\n".join(lines)


def render_form(*, batch: str, date: str, to: str, language: str = "it") -> str:
    """The perimeter questionnaire of ``batch``: the title, the line that says when and to whom it was sent, the
    instructions with the allowed values, and one table (header and separator) per section of :data:`FORM_COLUMNS`.

    The two questions of the perimeter are the rows of ``domande``, with ``risposta`` and ``said`` empty. The names
    of the sections and of the columns are the same in both languages (they are what :func:`parse_form` reads). The
    caller writes the form to ``questionnaire_path(batch)`` with a batch that starts with ``P``; a core questionnaire
    has the same file name pattern, and ``discovery_questionnaire`` refuses this form as one because the rows of
    ``domande`` have no outcome.

    Raises:
        AnswersError: unknown ``language``, bad ``batch``, ``date`` or ``to``.
    """
    layout = _LAYOUT.get(language) if isinstance(language, str) else None
    if layout is None:
        raise AnswersError(f"unknown language {language!r}: expected one of {', '.join(_LAYOUT)}")
    _check_batch(batch)
    sent = layout["sent"].format(date=_check_form_date(date), to=_check_recipients(to))
    blocks = [layout["title"].format(batch=batch), sent, _instructions(layout)]
    blocks.extend(_section_block(section, layout["questions"]) for section in FORM_COLUMNS)
    return "\n\n".join(blocks) + "\n"


def _lines(text: str) -> list[str]:
    try:
        return normalize_text(text.encode("utf-8")).split("\n")
    except UnicodeEncodeError as exc:
        raise AnswersError(f"the text is not valid UTF-8 text ({exc.reason})") from exc


def _front_matter_length(lines: list[str]) -> int:
    """The number of lines of the front matter at the top (0 when there is none)."""
    if lines[0].rstrip() != "---":
        return 0
    closing = next((index for index in range(1, len(lines)) if lines[index].rstrip() == "---"), None)
    if closing is None:
        raise AnswersError("line 1: the front matter is not closed by a second '---' line")
    return closing + 1


def _safe_excerpt(text: str, render: Callable[[str], str]) -> str:
    """What a refusal says of a text somebody typed: ``render(text)``, or ``not repeated: EMAIL=1`` if it holds a datum.

    The detectors run on the whole text (``strip``), not on the excerpt ``render`` cuts: a cut in the middle of an
    email would hide the match, and the part that was cut is not what a message repeats.
    """
    found = personal_data(text.strip())
    return f"not repeated: {detector_list(found)}" if found else render(text)


def _open_section(line: str, number: int, sections: dict[str, int]) -> _Table:
    name = line[3:].strip()
    if name not in FORM_COLUMNS:
        shown = _safe_excerpt(name, repr)
        raise AnswersError(f"line {number}: unknown section {shown} (expected one of {', '.join(FORM_COLUMNS)})")
    if name in sections:
        raise AnswersError(f"line {number}: section {name!r} appears twice (first at line {sections[name]})")
    sections[name] = number
    return _Table(name)


def _read_header(table: _Table, cells: list[str], number: int) -> tuple[str, ...]:
    section = table.name
    where = f"section '{section}', header (line {number}), column"
    allowed = FORM_COLUMNS[section]
    for column in cells:
        shown = _safe_excerpt(column, _quoted)
        if column not in allowed:
            raise AnswersError(f"{where} {shown}: unknown column (expected: {', '.join(allowed)})")
        if cells.count(column) > 1:
            raise AnswersError(f"{where} {shown}: it appears twice")
    required = ["id"]
    if section in ASSET_SECTIONS:
        required.append("access")
    elif section == "out_of_scope":
        required.append("reason")
    for column in required:
        if column not in cells:
            raise AnswersError(f"{where} '{column}': missing, and the header must have it")
    return tuple(cells)


def _quoted(text: str) -> str:
    return f"'{text}'"


def _ascii_cut(value: str) -> str:
    shown = ascii(value)
    return shown if len(shown) <= _ECHOED else shown[: _ECHOED - 3] + "..."


def _echo(value: str) -> str:
    """``ascii(value)`` cut at :data:`_ECHOED` characters: all a refusal repeats of a cell (closed vocabularies only).

    A cell that holds personal data or a secret is not repeated at all (see :func:`_safe_excerpt`).
    """
    return _safe_excerpt(value, _ascii_cut)


def _excerpt_of_line(line: str) -> str:
    """The line of the form a refusal quotes: its first :data:`_QUOTED` characters, or the detectors if it holds a datum."""
    return _safe_excerpt(line, lambda text: repr(text.strip()[:_QUOTED]))


def _refuse(place: _Place, values: dict[str, str], column: str, why: str) -> NoReturn:
    ident = values.get("id", "")
    who = f", id {ident!r}" if ident and _ID.fullmatch(ident) else ""  # an id that breaks its grammar is not repeated
    raise AnswersError(f"section '{place.section}', row {place.row} (line {place.line}{who}), column '{column}': {why}")


def _check_vocabularies(place: _Place, values: dict[str, str]) -> None:
    for column, allowed in _vocabulary().items():
        value = values.get(column, "")
        if value and value.lower() not in allowed:
            _refuse(place, values, column, f"{_echo(value)} is not one of {', '.join(allowed)}")


def _check_repo(place: _Place, values: dict[str, str]) -> None:
    if not values["url"]:
        _refuse(place, values, "url", "is empty: a repo needs its url")
    problem = url_problem(values["url"])  # the check of the census: no user information, query, fragment or secret
    if problem is not None:
        _refuse(place, values, "url", problem)
    pin = values["commit_pin"]
    if pin and _COMMIT_PIN.fullmatch(pin) is None:
        _refuse(place, values, "commit_pin", "is not a commit (7 to 40 lower-case hexadecimal digits)")
    if not pin and values["access"].lower() == "granted":
        _refuse(place, values, "commit_pin", "is empty, but a granted repo pins the commit the map describes")


def _screen_free_cells(place: _Place, values: dict[str, str]) -> None:
    """Refuse a free-text cell that matches a detector of personal data or secrets; it is never repeated (E1)."""
    for column, cell in values.items():
        found = personal_data(cell) if cell and column not in _CHECKED_COLUMNS else {}
        if found:
            _refuse(
                place, values, column,
                f"the cell matches a detector of personal data or secrets ({detector_list(found)}); "
                "it is not repeated: take the data out of the form",
            )


def _screen_identifier_cells(place: _Place, values: dict[str, str]) -> None:
    """Refuse a datum or a secret typed into ``id`` or ``authorization``, before any other refusal of the row.

    A refusal repeats the id of the row when it is a valid one; this one is emitted with an empty id, so that
    neither this refusal nor any other of the row repeats what was typed.
    """
    for column in _IDENTIFIER_COLUMNS:
        found = personal_data(values.get(column, ""))
        if found:
            _refuse(
                place, {**values, "id": ""}, column,
                f"the cell matches a detector ({detector_list(found)}); it is not repeated: take the data out of the form",
            )


def _check_values(place: _Place, values: dict[str, str]) -> None:
    _screen_identifier_cells(place, values)
    section, ident = place.section, values["id"]
    if not ident:
        _refuse(place, values, "id", "is empty")
    if _ID.fullmatch(ident) is None:
        _refuse(place, values, "id", "is not an id: letters, digits, '_', '.' and '-', starting with a letter or digit")
    if section in ASSET_SECTIONS and not values["access"]:
        _refuse(place, values, "access", f"is empty: expected one of {', '.join(_vocabulary()['access'])}")
    if section == "out_of_scope" and not values["reason"]:
        _refuse(place, values, "reason", "is empty: say why the asset is out of scope")
    _check_vocabularies(place, values)
    if section == "repos":
        _check_repo(place, values)
    authorization = values.get("authorization", "")
    if authorization and _AUTHORIZATION.fullmatch(authorization) is None:
        _refuse(place, values, "authorization", "is not <slug>#L<n>, as in accesso-repo#L6 (lower-case slug)")
    if section in ASSET_SECTIONS and values["access"].lower() == "granted" and not authorization:
        _refuse(place, values, "authorization", "is empty, but a granted asset needs the line that authorizes the access")
    _screen_free_cells(place, values)


def _read_row(table: _Table, cells: list[str], number: int) -> FormRow:
    columns = table.columns or ()
    place = _Place(table.name, table.rows, number)
    if len(cells) != len(columns):
        raise AnswersError(
            f"section '{table.name}', row {table.rows} (line {number}): {_count(len(cells), 'cell')}, "
            f"but the header (line {table.header_line}) has {_count(len(columns), 'column')}"
        )
    values = {column: "" for column in FORM_COLUMNS[table.name]}
    values.update(zip(columns, cells))
    _check_values(place, values)
    ident = values["id"]
    if ident in table.ids:
        _refuse(place, values, "id", f"{ident!r} repeats the row of line {table.ids[ident]}")
    table.ids[ident] = number
    for column in _CLOSED_VOCABULARIES:
        if column in values:
            values[column] = values[column].lower()
    return FormRow(table.name, number, values)


def _table_line(table: _Table, cells: list[str], number: int) -> FormRow | None:
    """What a table line is in the table of the section: the header, the separator, an empty row or a data row."""
    if table.columns is None:
        table.columns = _read_header(table, cells, number)
        table.header_line = number
        return None
    if table.ended:
        raise AnswersError(
            f"section '{table.name}', line {number}: a second table; a section has one table "
            "(a blank line or a paragraph ended the first one)"
        )
    if table.rows == 0 and all(_SEPARATOR_CELL.fullmatch(cell) for cell in cells):
        table.rows = -1  # the separator: the next line is the first data row
        return None
    table.rows = 1 if table.rows < 0 else table.rows + 1
    return None if not any(cells) else _read_row(table, cells, number)


def parse_form(text: str) -> list[FormRow]:
    """The rows of a perimeter form (or of its canonical answers), in the order they are written.

    Only the lines that start with ``## `` (a section) and ``|`` (a table row) count: the front matter, the title
    and the prose are skipped. The first line of a table is its header, whose columns may come in any order; a row
    that is completely empty is ignored; every other row is checked (see :class:`AnswersError`). A row is never
    dropped as prose: inside a section, a line that holds an unescaped ``|`` but does not start with one is
    refused (a row typed without its leading pipe, or a table without outer pipes).

    Raises:
        AnswersError: a table row before the first section, an unknown or repeated section, a second table in a
            section, a row without its leading pipe, an unknown, repeated or missing column, a row with another
            number of cells than the header, or a cell the landscape would refuse: an ``id`` that is empty,
            outside the grammar or repeated; an ``access`` that is empty or outside the enum; ``probe_allowed``,
            ``direction`` or ``said`` outside theirs; a repo without ``url``, or ``granted`` without a valid
            ``commit_pin``; any asset ``granted`` without an ``authorization``; a ``reason`` that is empty; an
            ``authorization`` that is not ``<slug>#L<n>``; a repo ``url`` with user information (also in the scp
            form), a query string, a fragment or a secret; any other cell that matches ``SECRET``, ``EMAIL``,
            ``IBAN``, ``CF`` or ``CARD`` (``PHONE`` is not refused: prose and ticket numbers look like it).
    """
    lines = _lines(text)
    rows: list[FormRow] = []
    sections: dict[str, int] = {}
    table: _Table | None = None
    for number in range(_front_matter_length(lines) + 1, len(lines) + 1):
        line = lines[number - 1]
        if line.startswith("## "):
            table = _open_section(line, number, sections)
        elif line.strip().startswith(_PIPE):
            if table is None:
                raise AnswersError(f"line {number}: the table row {_excerpt_of_line(line)} comes before any '## ' section")
            row = _table_line(table, _split_cells(line), number)
            if row is not None:
                rows.append(row)
        elif table is not None:
            if _UNESCAPED_PIPE.search(line):  # a blank line or plain prose has none
                raise AnswersError(
                    f"section '{table.name}', line {number}: {_excerpt_of_line(line)} "
                    "looks like a table row without its leading pipe"
                )
            if table.columns is not None:
                table.ended = True
    return rows


def form_from_docx(path: Path) -> str:
    """The text of the form in the DOCX file at ``path``, ready for :func:`parse_form`.

    A heading is ``#`` as many times as its level, except that a level 2 heading, and a heading whose text is the
    name of a section of the form, is ``##`` (so a title in Heading 1 stays a title, and a section named in
    Heading 1 is still a section); a table is a pipe table (the first row is the header, a pipe in a cell is
    written ``\\|``); a paragraph is a line of text; the blocks are separated by a blank line. The line numbers of
    the rows are lines of this text, which is what the messages of :func:`parse_form` say.

    Raises:
        DocxError: the file cannot be read (see ``docx_text``).
    """
    parts: list[str] = []
    for block in docx_blocks(path):
        if block.kind == "heading":
            is_section = block.level == 2 or block.text in FORM_COLUMNS
            parts.append(("##" if is_section else "#" * max(block.level, 1)) + " " + block.text)
        elif block.kind == "table":
            rows = [row for row in block.rows if row]
            if rows:
                head, *body = rows
                parts.append("\n".join([_row_text(head), _separator_text(len(head)), *(_row_text(row) for row in body)]))
        else:
            parts.append(block.text)
    return "\n\n".join(parts) + "\n" if parts else ""


# ---------------------------------------------------------------------------
# the canonical answers
# ---------------------------------------------------------------------------


def _answer_cells(row: FormRow) -> list[str]:
    columns = FORM_COLUMNS.get(row.section)
    if columns is None:
        raise AnswersError(f"section {row.section!r} is not a section of the form (expected one of {', '.join(FORM_COLUMNS)})")
    where = f"section '{row.section}', line {row.line}"
    for column in row.cells:
        if column not in columns:
            raise AnswersError(f"{where}: cell '{column}' is not a column of the section")
    cells: list[str] = []
    for column in columns:
        value = row.cells.get(column, "")
        if not isinstance(value, str) or "\n" in value or "\r" in value:
            raise AnswersError(f"{where}, column '{column}': a cell is one line of text, it cannot hold a line break")
        cells.append(value.strip())
    return cells


def _front_matter_values(role: str, name: str, date: str) -> tuple[str, str, str]:
    try:
        return _check_role(role), _check_name(name), _check_date(date)
    except TranscriptError as exc:
        raise AnswersError(str(exc)) from exc


def render_answers(rows: Sequence[FormRow], *, batch: str, role: str, name: str, date: str, source_sha256: str) -> str:
    """The canonical ``answers-<batch>.md``: the fixed front matter, the title and the sections that have rows.

    The front matter is these lines, in this order (R03-46): ``---``, ``batch: <batch>``, ``role: <role>``,
    ``name: "<name>"``, ``date: <date>``, ``contaminated: []`` (the perimeter is not an interview: nothing in it
    is contaminated), ``source_sha256: <hex>``, ``---``. ``discovery_transcript.read_front_matter`` reads it.
    The sections come in the order of :data:`FORM_COLUMNS`, each with all its columns in that order; the rows of a
    section keep the order they have in ``rows``. The same rows give the same bytes.

    Raises:
        AnswersError: bad ``batch``, ``role``, ``name``, ``date`` or ``source_sha256``, a row of an unknown
            section or with a cell that is not a column of it or that holds a line break.
    """
    _check_batch(batch)
    role, name, date = _front_matter_values(role, name, date)
    if not isinstance(source_sha256, str) or _SHA256.fullmatch(source_sha256) is None:
        raise AnswersError(f"invalid source_sha256 {source_sha256!r}: expected 64 lower-case hexadecimal digits")
    lines = [
        "---",
        f"batch: {batch}",
        f"role: {role}",
        f"name: {json.dumps(name, ensure_ascii=False)}",
        f"date: {date}",
        "contaminated: []",
        f"source_sha256: {source_sha256}",
        "---",
        "",
        f"# Risposte {batch}: perimetro e accessi",
    ]
    cells_of = [(row.section, _answer_cells(row)) for row in rows]
    for section, columns in FORM_COLUMNS.items():
        body = [_row_text(cells) for owner, cells in cells_of if owner == section]
        if body:
            lines.extend(["", f"## {section}", _row_text(columns), _separator_text(len(columns)), *body])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# the items
# ---------------------------------------------------------------------------


def _item(key: str, row: FormRow, anchor_file: str) -> dict:
    cells = row.cells
    asset: dict = {"section": row.section}
    for column in FORM_COLUMNS[row.section]:
        if column in ("authorization", "said"):
            continue
        if column == "probe_allowed":
            asset[column] = cells[column] == "true"  # absent in the form: false (R03-84)
        elif cells[column]:
            asset[column] = cells[column]
    item: dict = {"key": key, "topic": "perimeter", "anchor": {"file": anchor_file, "locator": f"L{row.line}"}}
    if cells.get("said"):
        item["said"] = cells["said"]
    item["asset"] = asset
    if cells.get("authorization"):
        slug, locator = cells["authorization"].split("#")
        item["authorization"] = {"file": f"{AUTHORIZATIONS_DIR}/{slug}.md", "locator": locator}
    return item


def answer_items(canonical_text: str, batch: str) -> list[dict]:
    """One ``perimeter`` item per asset row of the canonical answers (``render_answers``), valid for ``discovery-items``.

    The text is read again with :func:`parse_form`, so the locators are lines of ``canonical_text``, the file the
    anchors name (``answers_path(batch)``), and not of the form that was filled in. The key is
    ``item_key("p", batch, section, id)``; an empty cell is left out of the asset, except ``probe_allowed``, which is
    false when the form does not say; ``authorization`` ``<slug>#L<n>`` becomes the file under ``authorizations/``
    and the locator. The rows of ``domande`` are not items.

    Raises:
        AnswersError: bad ``batch``, a text that is not a valid form, or two rows with the same key.
    """
    anchor_file = answers_path(batch)
    items: list[dict] = []
    first: dict[str, FormRow] = {}
    for row in parse_form(canonical_text):
        if row.section == DOMANDE:
            continue
        key = item_key("p", batch, row.section, row.cells["id"])
        if key in first:
            other = first[key]
            raise AnswersError(
                f"the rows {other.cells['id']!r} (section '{other.section}', line {other.line}) and "
                f"{row.cells['id']!r} (section '{row.section}', line {row.line}) give the same key {key!r}: rename one"
            )
        first[key] = row
        items.append(_item(key, row, anchor_file))
    errors = validate_document("discovery-items", {"items": items})
    if errors:
        raise AnswersError(f"the answers do not make valid items: {'; '.join(errors)}")
    return items
