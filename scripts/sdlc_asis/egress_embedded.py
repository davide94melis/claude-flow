"""Limit (a) of the egress guard: data written in code (a table, a flat list, a CSV inside a literal) leaves as shape.

Seed data that is not an ``INSERT ... VALUES`` has the same weight as one (R41, invariant 3 point c): the names
of ``new String[][]{{"Mario","Rossi"},...}`` must not reach the model. :func:`embedded_spans` gives the spans of the
text to reduce to ``‹VALUES›``; ``egress`` adds them to the ``VALUES`` hits and reads the redacted text again with
the same function (the second layer). This module never imports ``egress`` (``egress -> egress_embedded -> lexing``
has no cycle, R04a-9): the measure of a *datum* is defined here, once, and ``egress`` takes it from here.

A *datum* literal is a string of at least ``MIN_DATA_STRING`` characters or a number of at least ``MIN_DATA_DIGITS``
digits (the measure of an ``INSERT`` tuple). Languages: ``java``, ``jsp``, ``javascript``, ``typescript``, ``csharp`` and
``json`` (read with the scanner of ``javascript``); any other, ``None`` included, has no embedded data (Python, Kotlin,
Go and PHP are not read). Every rule reads the text with comments and literals masked, so a bracket inside a string or a
comment counts for nothing, and a stack of ``{``, ``[`` and ``(`` gives the groups, in ONE lexical pass and ONE reading
(linear time: each character is read a bounded number of times, and no group deeper than ``_MAX_DEPTH`` is ever data).

* **A, a table of rows:** a *literal group* is a group whose leaves are only literals (strings, numbers, ``null``,
  ``true``, ``false``), alone, as ``key: literal`` pairs (a JSON object or a JavaScript one) or inside groups that are
  literal groups themselves, at most ``_MAX_ROW_HEIGHT`` levels deep (``{"name": "Mario", "address": {"city": "Roma"},
  "tags": ["a", "b"]}``). A *row* is a literal group of at least 2 elements; rows may differ in length. A group is a table
  when it has at least 3 rows, the rows are at least 2/3 of its children, and a datum sits in one of them. The whole outer
  group is reduced; a child that is not a row (a stray string, a call) is reduced with it.
* **B, a flat list:** a group of at least 5 elements, all strings, or all ``key: string`` pairs (an object that maps keys
  to names), at least 3 of the strings data that contain a SPACE (``{"Mario Rossi", ...}``): a digit is not enough, the
  numbers are the business of the personal-data detectors. A flat list of single words is NOT reduced
  (``{"Mario","Rossi","Luigi","Bianchi","Anna"}``): nothing tells it from a list of keywords.
* **C, a CSV inside a literal or a text block:** at least 3 consecutive lines of the content (``\\n`` escapes split a
  one-line literal too) with the same number, at least 1, of the same delimiter among ``,``, ``;``, tab and ``|``;
  every cell of every line of the run is non-empty (a trailing delimiter, as in the column list of a ``SELECT`` written
  one column per line, disqualifies the run, R04a-10), at least one cell is a datum, and no ``(``, ``)``, ``{``, ``}`` or
  ``=`` stands outside double quotes in those lines. The whole literal is reduced, quotes included: ``String c = ‹VALUES›;``.

Code is not data in A and B (R04a-11, R04a-105): a string that *looks like code* does not count as a datum there, because
the mapping tables the model of phase 2 reads, column to field, and the lists of routes, charsets and versions are exactly
these shapes: ``{{"ID_CLIENTE","idCliente"},{"RAG_SOC","ragSoc"}}`` stays as it is. Looks like code: UPPER_CASE with an
underscore (``CUSTOMER_ID``), camelCase (``dtInserimento``), snake_case and dotted names (``customer.id``); a string with no
whitespace that holds a ``/``, a ``*`` or a ``:`` (a path, a URL, ``/api/v1/**``, ``12:30``); kebab-case (``UTF-8``,
``ISO-8859-1``, ``en-US``); a version (``v1.0``, ``8.5``, ``es2015``, ``RCP8.5``). ``Mario``, ``Rossi``, ``ROSSI`` and
``Mario Rossi`` stay data. The cost is on purpose: a list of words in capitals with no underscore is reduced (a placeholder
too many); an identifier that is also a name is not (``mario.rossi``); a hyphenated surname is code.

Known limits of this module (the list is repeated in ``egress``): a table whose rows are calls or ``new`` expressions
(``List.of("Mario", "Rossi")``, ``new String[]{"Mario", "Rossi"}``, ``Arguments.of(...)``) is kept: the same shape is an
``enum`` with constructor arguments, which the model must read. A CSV written as adjacent literals
(``"Mario,Rossi\\n" + "Luigi,Bianchi\\n"``) or one ``sb.append`` per row has no literal with 3 rows, an ``@CsvSource`` of
single-word rows is a flat list of single words, a flat list under 5 items and a table of two rows are under the
thresholds. An object keyed by id whose values are records is not a table (its children are pairs). An accepted cost: rule C
also reduces 3 lines of prose or SQL with one comma each (``FROM customer c, orders o``). Rules A and B also reduce
non-personal fixtures with the same shape (an array of 3 route objects, an i18n object of 5 sentences), and a group beyond
``_MAX_DEPTH`` levels of nesting and a closer that does not match its opener are never data.
"""
from __future__ import annotations

import re

from .lexing import mask_with_literals

EMBEDDED_LANGUAGES: frozenset[str] = frozenset({"java", "jsp", "javascript", "typescript", "csharp", "json"})
MIN_DATA_STRING = 4
MIN_DATA_DIGITS = 5
NUMBER = re.compile(r"(?<![\w.])[0-9][0-9.]*")

_MAX_DEPTH = 32
_MAX_ROW_HEIGHT = 4  # levels of literal groups inside a row, the row itself included
_MIN_ROWS = 3
_MIN_ELEMENTS = 2
_MIN_LIST = 5
_MIN_SPACED = 3
_MIN_CSV_LINES = 3
_MEMO_LIMIT = 4096  # distinct short strings whose measure is remembered during one reading
_MEMO_LENGTH = 64

_PUNCTUATION = re.compile(r"[\[\]{}(),:]")
_OPENER_OF = {"}": "{", "]": "[", ")": "("}
_BARE_LITERAL = re.compile(r"[+-]?[0-9][0-9._]*[A-Za-z]?|null|true|false|undefined")
_KEY = re.compile(r"[A-Za-z_$][\w$]*")
_WHITESPACE = re.compile(r"\s")
_NON_DIGIT = re.compile(r"[^0-9]")
_UPPER_IDENTIFIER = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")
_CAMEL_IDENTIFIER = re.compile(r"[a-z]+(?:[A-Z][a-z0-9]*)+")
_SNAKE_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_.]*")
_PATH_LIKE = re.compile(r"[^\s/*:]*[/*:]\S*")
_KEBAB_CASE = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+")
_VERSION = re.compile(r"[A-Za-z]{0,4}[0-9]+(?:\.[0-9]+)*[A-Za-z]{0,2}")

# What the current item of a group is (a state of the reader): nothing yet, a string, a number or `null`, a bare word
# that may be a key, a key or string followed by `:`, a pair `key: literal` or `key: literal group`, a group, anything else.
_EMPTY, _STRING, _BARE, _KEY_WORD, _AWAITING, _PAIR, _GROUP, _OTHER = range(8)

_SEPARATORS = ",;\t|"
_LINE_BREAK = re.compile(r"(?:\\r)?\\n|\r?\n")
_QUOTED_CELL = re.compile(r'"[^"\n]*"')
_NOT_IN_A_ROW = re.compile(r"[(){}=]")

_Group = tuple[int, bool, int]  # a literal group: (elements, a datum inside, height)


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


def _looks_like_code(value: str) -> bool:
    """Whether the string ``value`` (no whitespace in it) is an identifier, a path, a kebab-case name or a version."""
    return bool(
        _is_identifier(value) or _PATH_LIKE.fullmatch(value) or _KEBAB_CASE.fullmatch(value) or _VERSION.fullmatch(value)
    )


def _measure(content: str) -> tuple[bool, bool]:
    """``(a datum, a datum with a space)`` for the content of a string literal."""
    if len(content) < MIN_DATA_STRING:
        return False, False
    if _WHITESPACE.search(content):
        return True, True  # whitespace in it: no identifier, path, name or version has any
    return not _looks_like_code(content), False


class _Frame:
    """One open group: what it holds so far, and what its current item is."""

    __slots__ = (
        "opener", "start", "state", "datum", "spaced", "is_string", "group", "items", "bad", "lit_ok", "lit_datum",
        "height", "rows", "rows_datum", "strings", "pairs", "spaced_count",
    )

    def __init__(self, opener: str, start: int) -> None:
        self.opener = opener
        self.start = start
        self.state = _EMPTY
        self.datum = False  # the current item is, or is a pair whose value is, a datum literal
        self.spaced = False  # ... a string with a space
        self.is_string = False  # the value of the current pair is a string
        self.group: _Group | None = None  # the current item is, or is a pair whose value is, a group: its literal-group info
        self.items = 0
        self.bad = False  # an empty item between two commas
        self.lit_ok = True  # every item so far is a literal, a pair or a literal group
        self.lit_datum = False
        self.height = 0  # of the tallest literal group among the items
        self.rows = 0  # items that are rows (literal groups of at least 2 elements)
        self.rows_datum = False
        self.strings = 0  # items that are strings
        self.pairs = 0  # items that are `key: string` pairs
        self.spaced_count = 0

    def atom(self, kind: int, datum: bool = False, spaced: bool = False, group: _Group | None = None) -> None:
        state = self.state
        if state == _EMPTY:
            self.state, self.datum, self.spaced, self.group = kind, datum, spaced, group
        elif state == _AWAITING and (kind == _STRING or kind == _BARE or (kind == _GROUP and group is not None)):
            self.state, self.datum, self.spaced, self.group, self.is_string = _PAIR, datum, spaced, group, kind == _STRING
        else:
            self.state = _OTHER

    def colon(self) -> None:
        if self.state in (_STRING, _KEY_WORD):
            self.state, self.datum = _AWAITING, False
        else:
            self.state = _OTHER

    def end_item(self) -> None:
        """A comma or the closer ends the current item (an empty one between two commas is ``bad``: see ``read``)."""
        state = self.state
        self.items += 1
        self.state = _EMPTY
        if state == _STRING:
            self.lit_datum = self.lit_datum or self.datum
            self.strings += 1
            self.spaced_count += self.spaced
        elif state == _BARE:
            self.lit_datum = self.lit_datum or self.datum
        elif state == _PAIR or state == _GROUP:
            group = self.group
            if group is None:
                if state == _GROUP:
                    self.lit_ok = False
                    return
                self.lit_datum = self.lit_datum or self.datum
                if self.is_string:
                    self.pairs += 1
                    self.spaced_count += self.spaced
                return
            self.lit_datum = self.lit_datum or group[1]
            self.height = max(self.height, group[2])
            if state == _GROUP and group[0] >= _MIN_ELEMENTS:
                self.rows += 1
                self.rows_datum = self.rows_datum or group[1]
        else:
            self.lit_ok = False

    def literal_group(self) -> _Group | None:
        """``(elements, has a datum, height)`` if the group holds literals only, alone or in literal groups."""
        if self.lit_ok and not self.bad and self.height < _MAX_ROW_HEIGHT:
            return self.items, self.lit_datum, self.height + 1
        return None

    def is_table(self) -> bool:
        return self.rows >= _MIN_ROWS and self.rows * 3 >= self.items * 2 and self.rows_datum and not self.bad

    def is_list(self) -> bool:
        return (
            self.items >= _MIN_LIST
            and not self.bad
            and (self.strings == self.items or self.pairs == self.items)
            and self.spaced_count >= _MIN_SPACED
        )


class _Reader:
    """Reads the events of the masked text in order (words, strings, brackets) and collects the spans to reduce."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.stack: list[_Frame] = []
        self.deeper = 0  # open groups beyond _MAX_DEPTH: counted, never read
        self.spans: list[tuple[int, int]] = []
        self.memo: dict[str, tuple[bool, bool]] = {}

    def emit(self, start: int, end: int) -> None:
        """Add a span; the spans inside it, found earlier, are part of it."""
        spans = self.spans
        while spans and spans[-1][0] >= start:
            spans.pop()
        spans.append((start, end))

    def word(self, gap: str) -> None:
        """The text between two events: one bare word, or something else (never empty or blank)."""
        if self.deeper or not self.stack:
            return
        word = gap.strip()
        frame = self.stack[-1]
        if _BARE_LITERAL.fullmatch(word):
            frame.atom(_BARE, datum=_digits(word) >= MIN_DATA_DIGITS)
        elif _KEY.fullmatch(word):
            frame.atom(_KEY_WORD)
        else:
            frame.atom(_OTHER)

    def string(self, start: int, end: int) -> None:
        content = _content(self.text, start, end)
        if ("\n" in content or "\\n" in content) and _is_csv(content):
            self.emit(start, end)
        if self.stack and not self.deeper:
            measure = self.memo.get(content)
            if measure is None:
                measure = _measure(content)
                if len(content) <= _MEMO_LENGTH and len(self.memo) < _MEMO_LIMIT:
                    self.memo[content] = measure
            self.stack[-1].atom(_STRING, measure[0], measure[1])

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
        stack = self.stack
        if not stack:
            return
        frame = stack.pop()
        if frame.state != _EMPTY:
            frame.end_item()
        parent = stack[-1] if stack else None
        if frame.opener != _OPENER_OF[char]:
            if parent is not None:
                parent.state = _OTHER  # a mismatched closer: the group is garbage, and so is the item it sat in
            return
        if frame.is_table() or frame.is_list():
            self.emit(frame.start, position + 1)
        if parent is not None:
            parent.atom(_GROUP, group=frame.literal_group())

    def read(self, masked: str, literals: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """Feed the events of ``masked`` (its punctuation) and of ``literals`` (blanked in it), in order of position."""
        count = len(literals)
        index = 0
        upcoming = literals[0][0] if count else len(masked)
        last = 0
        stack = self.stack
        for token in _PUNCTUATION.finditer(masked):
            position = token.start()
            while upcoming < position:
                start, end = literals[index]
                index += 1
                upcoming = literals[index][0] if index < count else len(masked)
                if start > last and not masked[last:start].isspace():
                    self.word(masked[last:start])
                self.string(start, end)
                last = end
            if position > last and not masked[last:position].isspace():
                self.word(masked[last:position])
            last = position + 1
            char = masked[position]
            if char == ",":
                if stack and not self.deeper:
                    frame = stack[-1]
                    if frame.state == _EMPTY:
                        frame.bad = True
                    else:
                        frame.end_item()
            elif char in "{[(":
                self._open(char, position)
            elif char in "}])":
                self._close(char, position)
            elif stack and not self.deeper:
                stack[-1].colon()
        for start, end in literals[index:]:
            self.string(start, end)
        return self.spans


def _content(text: str, start: int, end: int) -> str:
    """The text of the literal ``text[start:end]`` without its quotes (a text block has three on each side)."""
    width = 3 if text[start] == '"' and end - start >= 6 and text.startswith('"""', start) else 1
    closed = end - start >= 2 * width and text.endswith(text[start] * width, start + width, end)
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
    masked, literals = mask_with_literals(text, "javascript" if name == "json" else name)
    return _Reader(text).read(masked, literals)
