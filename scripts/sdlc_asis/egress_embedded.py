"""Limit (a) of the egress guard: data written in code (a table, a flat list, a CSV inside a literal) leaves as shape.

Seed data that is not an ``INSERT ... VALUES`` has the same weight as one (R41, invariant 3 point c): the names
of ``new String[][]{{"Mario","Rossi"},...}`` must not reach the model. :func:`embedded_spans` gives the spans of the
text to reduce to ``‹VALUES›``; ``egress`` adds them to the ``VALUES`` hits and reads the redacted text again with
the same function (the second layer). This module never imports ``egress`` (``egress -> egress_embedded -> lexing``
has no cycle, R04a-9): the measure of a *datum* is defined here, once, and ``egress`` takes it from here.

A *datum* literal is a string of at least ``MIN_DATA_STRING`` characters or a number of at least ``MIN_DATA_DIGITS``
digits (the measure of an ``INSERT`` tuple). Languages: ``java``, ``jsp``, ``javascript``, ``typescript``, ``csharp`` and
``json`` (read with the scanner of ``javascript``); any other, ``None`` included, has no embedded data. Every rule reads
the text with comments and literals masked, so a bracket inside a string or a comment counts for nothing, and a stack
of ``{``, ``[`` and ``(`` gives the groups, in ONE pass (linear time: each character is read a bounded number of times,
and no group deeper than ``_MAX_DEPTH`` is ever data).

* **A, a table of literals:** a group of at least 3 children, each a group of literals only (strings, numbers, ``null``,
  ``true``, ``false``, or ``key: literal`` pairs, as a JSON object or a JavaScript one), all with the same number of
  elements (at least 2), at least one of them a datum. The whole outer group is reduced.
* **B, a flat list:** a group of at least 5 elements, all strings, at least 3 of them data with a space or a digit
  (``{"Mario Rossi", ...}``). A flat list of single words is NOT reduced (``{"Mario","Rossi","Luigi","Bianchi","Anna"}``):
  nothing tells it from a list of keywords, and it is a documented limit of the guard.
* **C, a CSV inside a literal or a text block:** at least 3 consecutive lines of the content (``\\n`` escapes split a
  one-line literal too) with the same number, at least 1, of the same delimiter among ``,``, ``;``, tab and ``|``;
  every cell of every line of the run is non-empty (a trailing delimiter, as in the column list of a ``SELECT`` written
  one column per line, disqualifies the run, R04a-10), at least one cell is a datum, and no ``(``, ``)``, ``{``, ``}`` or
  ``=`` stands outside double quotes in those lines. The whole literal is reduced, quotes included: ``String c = ‹VALUES›;``.

Identifiers are not data in A and B (R04a-11), because the mapping tables that the model of phase 2 reads, column to
field, are exactly this shape: ``{{"ID_CLIENTE","idCliente"},{"RAG_SOC","ragSoc"}}`` stays as it is. A literal that looks
like a code identifier does not count as a datum there: UPPER_CASE with an underscore (``CUSTOMER_ID``), camelCase
(``dtInserimento``), or snake_case and dotted names (``customer.id``) with an underscore or a dot. ``Mario``, ``Rossi``,
``ROSSI`` and ``Mario Rossi`` stay data. The cost is on purpose: a list of words in capitals with no underscore is
reduced (a placeholder too many); an identifier that is also a name is not (``mario.rossi``). The strings of the three
that make a flat list must also be at least ``MIN_DATA_STRING`` characters, so a list of month codes is code.

What is not read, on purpose: a row that is a call or a ``new`` expression (``List.of("Mario", "Rossi")``,
``new String[]{"Mario", "Rossi"}``, ``Arguments.of(...)``) is not a group of literals, and a table of them is kept:
the same shape is an ``enum`` with constructor arguments, which the model must read. A group beyond ``_MAX_DEPTH``
levels of nesting and a closer that does not match its opener are never data.
"""
from __future__ import annotations

import re

from .lexing import literal_spans, mask

EMBEDDED_LANGUAGES: frozenset[str] = frozenset({"java", "jsp", "javascript", "typescript", "csharp", "json"})
MIN_DATA_STRING = 4
MIN_DATA_DIGITS = 5
NUMBER = re.compile(r"(?<![\w.])[0-9][0-9.]*")

_MAX_DEPTH = 32
_MIN_ROWS = 3
_MIN_ELEMENTS = 2
_MIN_LIST = 5
_MIN_SPACED = 3
_MIN_CSV_LINES = 3

_PUNCTUATION = re.compile(r"[\[\]{}(),:]")
_OPENER_OF = {"}": "{", "]": "[", ")": "("}
_BARE_LITERAL = re.compile(r"[+-]?[0-9][0-9._]*[A-Za-z]?|null|true|false|undefined")
_KEY = re.compile(r"[A-Za-z_$][\w$]*")
_SPACE_OR_DIGIT = re.compile(r"[\s0-9]")
_NON_DIGIT = re.compile(r"[^0-9]")
_UPPER_IDENTIFIER = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")
_CAMEL_IDENTIFIER = re.compile(r"[a-z]+(?:[A-Z][a-z0-9]*)+")
_SNAKE_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_.]*")

# What the current item of a group is (a state of the reader): nothing yet, a string, a number or `null`, a bare word
# that may be a key, a key or string followed by `:`, a pair `key: literal`, a group, anything else.
_EMPTY, _STRING, _BARE, _KEY_WORD, _AWAITING, _PAIR, _GROUP, _OTHER = range(8)
_LITERAL_ITEMS = (_STRING, _BARE, _PAIR)

_SEPARATORS = ",;\t|"
_LINE_BREAK = re.compile(r"(?:\\r)?\\n|\r?\n")
_QUOTED_CELL = re.compile(r'"[^"\n]*"')
_NOT_IN_A_ROW = re.compile(r"[(){}=]")


def _digits(word: str) -> int:
    found = NUMBER.search(word)
    return 0 if found is None else len(_NON_DIGIT.sub("", found.group()))


def _is_identifier(value: str) -> bool:
    """Whether ``value`` looks like an identifier of code (R04a-11): it is then never counted as a datum."""
    return bool(
        _UPPER_IDENTIFIER.fullmatch(value)
        or _CAMEL_IDENTIFIER.fullmatch(value)
        or ("_" in value or "." in value) and _SNAKE_IDENTIFIER.fullmatch(value)
    )


class _Frame:
    """One open group: what it holds so far, and what its current item is."""

    __slots__ = (
        "opener", "start", "state", "datum", "spaced", "group", "items", "bad", "lit_ok", "lit_datum",
        "rows_ok", "rows_size", "rows_datum", "strings_ok", "spaced_count",
    )

    def __init__(self, opener: str, start: int) -> None:
        self.opener = opener
        self.start = start
        self.state = _EMPTY
        self.datum = False  # the current item holds a datum literal (the value of a pair)
        self.spaced = False  # the current item is a string that counts for the flat list
        self.group: tuple[int, bool] | None = None  # the current item is a group: (elements, datum) if it is a row
        self.items = 0
        self.bad = False  # an empty item between two commas
        self.lit_ok = True  # every item so far is a literal or a pair
        self.lit_datum = False
        self.rows_ok = True  # every item so far is a row (a group of literals), all of the same size
        self.rows_size = -1
        self.rows_datum = False
        self.strings_ok = True  # every item so far is a string
        self.spaced_count = 0

    def atom(self, kind: int, datum: bool = False, spaced: bool = False, group: tuple[int, bool] | None = None) -> None:
        if self.state == _EMPTY:
            self.state, self.datum, self.spaced, self.group = kind, datum, spaced, group
        elif self.state == _AWAITING and kind in (_STRING, _BARE):
            self.state, self.datum = _PAIR, datum
        else:
            self.state = _OTHER

    def colon(self) -> None:
        if self.state in (_STRING, _KEY_WORD):
            self.state, self.datum = _AWAITING, False
        else:
            self.state = _OTHER

    def comma(self) -> None:
        if self.state == _EMPTY:
            self.bad = True
        else:
            self.end_item()

    def end_item(self) -> None:
        state = self.state
        self.items += 1
        if state in _LITERAL_ITEMS:
            self.lit_datum = self.lit_datum or self.datum
        else:
            self.lit_ok = False
        if state == _GROUP and self.group is not None:
            size, datum = self.group
            if self.rows_size < 0:
                self.rows_size = size
            elif self.rows_size != size:
                self.rows_ok = False
            self.rows_datum = self.rows_datum or datum
        else:
            self.rows_ok = False
        if state == _STRING:
            self.spaced_count += self.spaced
        else:
            self.strings_ok = False
        self.state = _EMPTY

    def row(self) -> tuple[int, bool] | None:
        """``(elements, has a datum)`` if the group holds literals only, at least 2 of them."""
        if self.lit_ok and not self.bad and self.items >= _MIN_ELEMENTS:
            return self.items, self.lit_datum
        return None

    def is_table(self) -> bool:
        return (
            self.items >= _MIN_ROWS and self.rows_ok and not self.bad and self.rows_size >= _MIN_ELEMENTS and self.rows_datum
        )

    def is_list(self) -> bool:
        return self.items >= _MIN_LIST and self.strings_ok and not self.bad and self.spaced_count >= _MIN_SPACED


class _Reader:
    """Reads the events of the masked text in order (words, strings, brackets) and collects the spans to reduce."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.stack: list[_Frame] = []
        self.deeper = 0  # open groups beyond _MAX_DEPTH: counted, never read
        self.spans: list[tuple[int, int]] = []

    def _top(self) -> _Frame | None:
        return self.stack[-1] if self.stack and not self.deeper else None

    def emit(self, start: int, end: int) -> None:
        """Add a span; the spans inside it, found earlier, are part of it."""
        spans = self.spans
        while spans and spans[-1][0] >= start:
            spans.pop()
        spans.append((start, end))

    def word(self, gap: str) -> None:
        """The text between two events: nothing, or one bare word, or something else."""
        frame = self._top()
        if frame is None:
            return
        word = gap.strip()
        if _BARE_LITERAL.fullmatch(word):
            frame.atom(_BARE, datum=_digits(word) >= MIN_DATA_DIGITS)
        elif _KEY.fullmatch(word):
            frame.atom(_KEY_WORD)
        else:
            frame.atom(_OTHER)

    def string(self, start: int, end: int) -> None:
        content = _content(self.text, start, end)
        if _is_csv(content):
            self.emit(start, end)
        frame = self._top()
        if frame is not None:
            datum = len(content) >= MIN_DATA_STRING and not _is_identifier(content)
            frame.atom(_STRING, datum=datum, spaced=datum and _SPACE_OR_DIGIT.search(content) is not None)

    def punctuation(self, char: str, position: int) -> None:
        if char in "{[(":
            self._open(char, position)
        elif char in "}])":
            self._close(char, position)
        elif (frame := self._top()) is not None:
            if char == ",":
                frame.comma()
            else:
                frame.colon()

    def _open(self, char: str, position: int) -> None:
        if self.deeper or len(self.stack) >= _MAX_DEPTH:
            self.deeper += 1
            if self.stack and self.deeper == 1:
                self.stack[-1].state = _OTHER
            return
        self.stack.append(_Frame(char, position))

    def _close(self, char: str, position: int) -> None:
        if self.deeper:
            self.deeper -= 1
            return
        if not self.stack:
            return
        frame = self.stack.pop()
        if frame.state != _EMPTY:
            frame.end_item()
        parent = self.stack[-1] if self.stack else None
        if frame.opener != _OPENER_OF[char]:
            if parent is not None:
                parent.state = _OTHER  # a mismatched closer: the group is garbage, and so is the item it sat in
            return
        if frame.is_table() or frame.is_list():
            self.emit(frame.start, position + 1)
        if parent is not None:
            parent.atom(_GROUP, group=frame.row())


def _content(text: str, start: int, end: int) -> str:
    """The text of the literal ``text[start:end]`` without its quotes (a text block has three on each side)."""
    quote = text[start]
    width = 3 if text.startswith('"""', start) and end - start >= 6 else 1
    closed = end - start >= 2 * width and text.endswith(quote * width, start + width, end)
    return text[start + width:end - width if closed else end]


def _csv_row(line: str) -> dict[str, tuple[int, bool]]:
    """``{delimiter: (delimiters, has a datum)}`` for each delimiter that splits ``line`` into non-empty cells.

    A line with a ``(``, ``)``, ``{``, ``}`` or ``=`` outside double quotes is not a row of a CSV: ``{}``.
    """
    plain = _QUOTED_CELL.sub(lambda quoted: '"' + "_" * (len(quoted.group()) - 2) + '"', line) if '"' in line else line
    if len(plain) < 3 or _NOT_IN_A_ROW.search(plain):
        return {}
    row: dict[str, tuple[int, bool]] = {}
    for separator in _SEPARATORS:
        if separator not in plain:
            continue
        cells = [cell.strip() for cell in plain.split(separator)]
        if all(cells):
            row[separator] = (len(cells) - 1, any(_is_datum_cell(cell) for cell in cells))
    return row


def _is_datum_cell(cell: str) -> bool:
    if NUMBER.fullmatch(cell):
        return _digits(cell) >= MIN_DATA_DIGITS
    return len(cell.strip('"')) >= MIN_DATA_STRING


def _is_csv(content: str) -> bool:
    """Whether the lines of ``content`` hold a run of 3 rows of a CSV (see the module docstring, rule C)."""
    if content.count("\n") + content.count("\\n") < _MIN_CSV_LINES - 1:
        return False
    run: dict[str, tuple[int, int, bool]] = {}  # delimiter -> (delimiters per row, rows in the run, a datum seen)
    for line in _LINE_BREAK.split(content.replace('\\"', '"').replace("\\t", "\t")):
        row = _csv_row(line)
        follow: dict[str, tuple[int, int, bool]] = {}
        for separator, (count, datum) in row.items():
            before = run.get(separator)
            rows, seen = (before[1], before[2]) if before is not None and before[0] == count else (0, False)
            follow[separator] = (count, rows + 1, seen or datum)
            if rows + 1 >= _MIN_CSV_LINES and (seen or datum):
                return True
        run = follow
    return False


def embedded_spans(text: str, language: str | None) -> list[tuple[int, int]]:
    """The spans of ``text`` to reduce to shape: sorted, disjoint, each a table, a flat list or a CSV literal.

    ``language`` is read in any case; one outside :data:`EMBEDDED_LANGUAGES` (``None`` included) gives ``[]``.
    """
    name = language.lower() if language else None
    if name not in EMBEDDED_LANGUAGES:
        return []
    scanner = "javascript" if name == "json" else name
    masked = mask(text, scanner)
    literals = literal_spans(text, scanner)
    reader = _Reader(text)
    last = 0
    index = 0
    for token in _PUNCTUATION.finditer(masked):
        position = token.start()
        while index < len(literals) and literals[index][0] < position:
            start, end = literals[index]
            index += 1
            _word_between(reader, masked, last, start)
            reader.string(start, end)
            last = end
        _word_between(reader, masked, last, position)
        reader.punctuation(token.group(), position)
        last = token.end()
    for start, end in literals[index:]:
        reader.string(start, end)
    return reader.spans


def _word_between(reader: _Reader, masked: str, start: int, end: int) -> None:
    gap = masked[start:end]
    if gap and not gap.isspace():
        reader.word(gap)
