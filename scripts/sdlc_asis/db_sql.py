"""SQL lexicon of phase 2: masking, statement splitting, tokens and names (plan 04a: DP04a-3, DP04a-4).

The lexicon tolerates Oracle (``--``, ``/* */`` not nested, ``'..'`` with ``''``, ``q'[..]'`` and ``nq'..'``, ``".."``)
and, so that a script is split where it should be, SQL Server (``[..]``, a line with only ``GO``) and PostgreSQL
(``$tag$ .. $tag$``). The semantics are Oracle's. Nothing here parses SQL: it finds where a statement starts and ends,
what its first words are, and which tokens it holds.

* :func:`mask_sql` blanks comments and literals (same length, line breaks kept) and keeps quoted identifiers. It has
  its own scanner because ``lexing.mask(text, 'sql')`` does not know ``"a'b"``, ``[a'b]``, ``$$ it's $$`` or the
  SQL*Plus ``REM``/``PROMPT`` lines, and an apostrophe in any of them would swallow the rest of the file. The four
  alternatives of ``lexing._SQL`` are copied (``_SQL`` is private); on a text without the new constructs the two
  functions give the same result.
* :func:`split_statements` cuts a text into statements. A statement ends at a ``;`` outside literals, comments and
  quoted identifiers, or before a line that holds only ``/`` or ``GO``. A PL/SQL unit (``CREATE PACKAGE``, ``PROCEDURE``,
  ``FUNCTION``, ``TRIGGER`` and ``TYPE``, ``DECLARE``, ``BEGIN``) holds ``;`` inside and ends only at such a line; an
  unterminated unit, and a unit whose body is a PostgreSQL ``$tag$`` literal or a SQL Server batch, are reported as a
  :class:`Problem`. SQL*Plus commands (``SET``, ``PROMPT``, ``SPOOL``, ``@file``, ...) are skipped by line, and a lone
  ``/`` outside a unit is dropped.
* :func:`tokens` reads one statement into the :class:`Token` objects of ``db_tokens`` (which also holds the names and
  the helpers that walk a token list); this module re-exports them, so the DDL readers import everything from here.

Lines are always computed as ``text.count('\\n', 0, offset) + 1`` (never ``splitlines()``, which also breaks on a form
feed or U+2028 and would move the line of every later fact). Free text is redacted by :func:`free_text`.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from itertools import islice

from .db_tokens import (
    Q_CLOSERS,
    QName,
    Token,
    ident_name,
    is_symbol,
    is_word,
    match_paren,
    normalize_name,
    raw_text,
    read_qname,
    skip_if_exists,
    split_top_level,
    tokenize,
)
from .egress import redact

__all__ = [
    "PROBLEM_PGSQL", "PROBLEM_TSQL", "PROBLEM_UNTERMINATED", "SQLPLUS_COMMANDS", "UNIT_KEYWORDS", "Problem", "QName",
    "Statement", "Token", "body_not_read", "free_text", "header_length", "ident_name", "is_symbol", "is_word",
    "mask_sql", "match_paren", "normalize_name", "raw_text", "read_qname", "skip_if_exists", "split_statements",
    "split_top_level", "tokenize", "tokens",
]

_NOT_A_BREAK = re.compile(r"[^\r\n]")
# One scanner for masking, splitting and the unit-body check. Order matters: the first four are `lexing._SQL`.
_SPAN = re.compile(
    r"(?P<comment>--[^\n]*|/\*.*?(?:\*/|\Z))"
    r"|(?P<q>(?<![\w$#])[nN]?[qQ]'(?P<qdelim>[^\s']))"
    r"|(?P<string>'(?:''|[^'])*(?:'|\Z))"
    r"|(?P<line>^[ \t]*(?:REM(?:ARK)?|PROMPT)\b[^\n]*)"
    r"|(?P<keep>\"(?:\"\"|[^\"\n])*\"|\[[^\]\n]*\])"
    r"|(?P<dollar>(?<![\w$#])\$(?P<tag>\w*)\$.*?\$(?P=tag)\$)",
    re.DOTALL | re.MULTILINE | re.IGNORECASE,
)
_KINDS = ("comment", "q", "string", "line", "keep", "dollar")

_NON_SPACE = re.compile(r"\S")
_WORD = re.compile(r"[A-Za-z_][\w$#]*")
_LONE = re.compile(r"^[ \t]*(?:/|GO)[ \t\r]*$", re.MULTILINE | re.IGNORECASE)
_LONE_HERE = re.compile(r"(?:/|GO)[ \t\r]*(?=\n|\Z)", re.IGNORECASE)
_TERMINATOR = re.compile(
    r"\"(?:\"\"|[^\"\n])*\"|\[[^\]\n]*\]|(?P<semi>;)|(?P<lone>^[ \t]*(?:/|GO)[ \t\r]*$)",
    re.MULTILINE | re.IGNORECASE,
)
_SEMICOLON = re.compile(r"\"(?:\"\"|[^\"\n])*\"|\[[^\]\n]*\]|(?P<semi>;)")
_BEGIN_BLOCK = re.compile(r"BEGIN\s*(?:;|(?:TRAN|TRANSACTION|WORK|ISOLATION)\b)", re.IGNORECASE)

SQLPLUS_COMMANDS = frozenset("SET PROMPT SPOOL WHENEVER DEFINE REM REMARK EXEC EXECUTE CONNECT".split())
UNIT_KEYWORDS = frozenset(
    {
        "CREATE PACKAGE", "CREATE PACKAGE BODY", "CREATE PROCEDURE", "CREATE FUNCTION", "CREATE TRIGGER",
        "CREATE TYPE", "CREATE TYPE BODY", "DECLARE", "BEGIN",
    }
)
_MODIFIERS = frozenset(
    "OR REPLACE FORCE NOFORCE EDITIONABLE NONEDITIONABLE UNIQUE BITMAP PUBLIC SHARED GLOBAL TEMPORARY TEMP UNLOGGED "
    "PRIVATE CLUSTERED NONCLUSTERED RECURSIVE".split()
)
_TWO_WORD_OBJECTS = frozenset(
    {("PACKAGE", "BODY"), ("TYPE", "BODY"), ("MATERIALIZED", "VIEW"), ("DATABASE", "LINK"), ("PLUGGABLE", "DATABASE")}
)
_HEADER_WORDS = 8

PROBLEM_UNTERMINATED = "unterminated PL/SQL unit"
PROBLEM_PGSQL = "PL/pgSQL body not read"
PROBLEM_TSQL = "T-SQL body not read"
_BODY_NOT_READ = frozenset({PROBLEM_PGSQL, PROBLEM_TSQL})


@dataclass(frozen=True)
class Statement:
    """One statement. ``text`` starts at its first character that is neither comment nor blank and ends at the last
    one before the terminator (the ``;`` is not part of it); ``start_line`` is the line of that first character and
    ``end_line`` the line of the terminating ``;`` (or of the last character before a line with only ``/`` or ``GO``).
    ``keyword`` is the first word in upper case, or the composite form for ``CREATE``, ``ALTER`` and ``DROP``
    (``CREATE TABLE``, ``CREATE PACKAGE BODY``, ``DROP TABLE``). The text is not part of ``repr``: a unit can be a
    whole package."""

    text: str = field(repr=False)
    start_line: int
    end_line: int
    keyword: str


@dataclass(frozen=True)
class Problem:
    """A statement that could not be read whole. ``reason`` is always a fixed phrase, never text of the statement."""

    line: int
    reason: str


def free_text(text: str) -> str:
    """Free text of the customer as it may be written (DP04a-5): personal data and secrets become placeholders."""
    return redact(text, language=None).text


# ---------------------------------------------------------------------------
# masking
# ---------------------------------------------------------------------------


def _kind(found: re.Match[str]) -> str:
    for name in _KINDS:
        if found.group(name) is not None:
            return name
    raise AssertionError("a match of _SPAN always belongs to one alternative")  # pragma: no cover


def _span_end(text: str, found: re.Match[str], endpos: int) -> int:
    if found.group("q") is None:
        return found.end()
    closer = Q_CLOSERS.get(found.group("qdelim"), found.group("qdelim")) + "'"
    end = text.find(closer, found.end(), endpos)
    return endpos if end < 0 else end + 2


def _iter_spans(text: str, pos: int, endpos: int) -> Iterator[tuple[int, int, str]]:
    """``(start, end, kind)`` of every comment, literal, REM/PROMPT line, quoted identifier and ``$tag$`` body."""
    while True:
        found = _SPAN.search(text, pos, endpos)
        if found is None:
            return
        end = _span_end(text, found, endpos)
        yield found.start(), end, _kind(found)
        pos = end


def _scan(text: str, with_visible: bool) -> tuple[str, str]:
    """``(masked, visible)``: ``masked`` blanks comments, literals and ``$tag$`` bodies; ``visible`` blanks only the
    comments and the REM/PROMPT lines (so the last character of a statement that ends with a literal is found).
    Both have the length of ``text``. ``visible`` is empty unless asked for."""
    masked: list[str] = []
    visible: list[str] = []
    pos = 0
    for start, end, kind in _iter_spans(text, 0, len(text)):
        gap = text[pos:start]
        masked.append(gap)
        if with_visible:
            visible.append(gap)
        piece = text[start:end]
        blank = _NOT_A_BREAK.sub(" ", piece)
        masked.append(piece if kind == "keep" else blank)
        if with_visible:
            visible.append(blank if kind in ("comment", "line") else piece)
        pos = end
    masked.append(text[pos:])
    if with_visible:
        visible.append(text[pos:])
    return "".join(masked), "".join(visible)


def mask_sql(text: str) -> str:
    """``text`` with comments, literals, ``$tag$`` bodies and ``REM``/``PROMPT`` lines blanked.

    Same length, every line break kept, every other character unchanged or a space. Identifiers between double
    quotes or square brackets stay (their content is not blanked). A literal or a comment that is not closed ends at
    the end of the text (a quoted identifier that is not closed on its line is not one).
    """
    return _scan(text, False)[0]


# ---------------------------------------------------------------------------
# statements
# ---------------------------------------------------------------------------


class _Lines:
    """Line of an offset, as ``text.count('\\n', 0, offset) + 1``, counted from the last offset asked (they grow)."""

    def __init__(self, text: str) -> None:
        self._text = text
        self._offset = 0
        self._line = 1

    def at(self, offset: int) -> int:
        if offset < self._offset:
            self._offset, self._line = 0, 1
        self._line += self._text.count("\n", self._offset, offset)
        self._offset = offset
        return self._line


def _header(words: Sequence[str]) -> tuple[str, int]:
    """``(keyword, number of words it takes)`` for the upper case ``words`` that open a statement."""
    first = words[0]
    if first not in ("CREATE", "ALTER", "DROP"):
        return first, 1
    i = 1
    while i < len(words) and (words[i] in _MODIFIERS or (words[i] == "ALTER" and words[i - 1] == "OR")):
        i += 1
    if i >= len(words):
        return first, i
    kind = words[i]
    i += 1
    if i < len(words) and (kind, words[i]) in _TWO_WORD_OBJECTS:
        kind = f"{kind} {words[i]}"
        i += 1
    return f"{first} {kind}", i


def _keyword(masked: str, start: int) -> str:
    if _WORD.match(masked, start) is None:
        return masked[start]
    words = [found.group().upper() for found in islice(_WORD.finditer(masked, start), _HEADER_WORDS)]
    return _header(words)[0]


def header_length(toks: Sequence[Token]) -> int:
    """How many leading tokens form the keyword of the statement (``CREATE OR REPLACE VIEW`` is four)."""
    words = [tok.value.upper() if tok.kind == "ident" else "" for tok in toks[:_HEADER_WORDS]]
    return _header(words)[1] if words else 0


def _trim_end(visible: str, start: int, stop: int) -> int:
    """The offset after the last character of ``visible[start:stop]`` that is not a blank."""
    end = stop
    while end > start and visible[end - 1].isspace():
        end -= 1
    return end


def _is_unit(keyword: str, masked: str, start: int) -> bool:
    if keyword not in UNIT_KEYWORDS:
        return False
    return not (keyword == "BEGIN" and _BEGIN_BLOCK.match(masked, start))


def _body_literal_end(text: str, masked: str, start: int, stop: int) -> int | None:
    """Where the body literal ends, if the unit is ``... AS $tag$ .. $tag$`` or ``... AS '..'`` (PostgreSQL)."""
    for span_start, span_end, kind in _iter_spans(text, start, stop):
        if kind not in ("string", "q", "dollar"):
            continue
        before = span_start
        while before > start and masked[before - 1].isspace():
            before -= 1
        if before - start >= 2 and masked[before - 2 : before].upper() == "AS":
            if before - 2 == start or not (masked[before - 3].isalnum() or masked[before - 3] in "_$#"):
                return span_end
    return None


def _first_semicolon(masked: str, pos: int) -> int | None:
    for found in _SEMICOLON.finditer(masked, pos):
        if found.group("semi"):
            return found.start()
    return None


def _statement(text: str, lines: _Lines, start: int, stop: int, end_at: int, keyword: str) -> Statement:
    """The statement ``text[start:stop]`` (``stop`` after its last character), ended on the line of ``end_at``."""
    return Statement(text[start:stop], lines.at(start), lines.at(end_at), keyword)


class _LoneLines:
    """The lines of a text that hold only ``/`` or ``GO``, found once: ``(start, end, is_go)`` of each."""

    def __init__(self, masked: str) -> None:
        self._found = [(m.start(), m.end(), m.group().strip().upper() == "GO") for m in _LONE.finditer(masked)]
        self._starts = [found[0] for found in self._found]

    def after(self, offset: int) -> tuple[int, int, bool] | None:
        index = bisect_right(self._starts, offset)
        return self._found[index] if index < len(self._found) else None


def _read_unit(
    text: str, masked: str, visible: str, lines: _Lines, start: int, keyword: str,
    statements: list[Statement], problems: list[Problem], lone_lines: _LoneLines,
) -> int:
    """Read the PL/SQL unit that starts at ``start``; returns the offset where the scan goes on."""
    size = len(text)
    lone = lone_lines.after(start)
    stop_at = lone[0] if lone is not None else size
    body_end = _body_literal_end(text, masked, start, stop_at)
    if body_end is not None:
        semi = _first_semicolon(masked, body_end)
        stop = _trim_end(visible, start, semi if semi is not None else size)
        statements.append(_statement(text, lines, start, stop, semi if semi is not None else stop - 1, keyword))
        problems.append(Problem(statements[-1].start_line, PROBLEM_PGSQL))
        return size if semi is None else semi + 1
    stop = _trim_end(visible, start, stop_at)
    statements.append(_statement(text, lines, start, stop, stop - 1, keyword))
    if lone is None:
        problems.append(Problem(statements[-1].start_line, PROBLEM_UNTERMINATED))
        return size
    if lone[2] and keyword in ("CREATE PROCEDURE", "CREATE FUNCTION", "CREATE TRIGGER"):
        problems.append(Problem(statements[-1].start_line, PROBLEM_TSQL))
    return lone[1]


def _read_plain(
    text: str, masked: str, visible: str, lines: _Lines, start: int, keyword: str, statements: list[Statement],
) -> int:
    for found in _TERMINATOR.finditer(masked, start):
        if found.group("semi"):
            stop = _trim_end(visible, start, found.start())
            statements.append(_statement(text, lines, start, stop, found.start(), keyword))
            return found.end()
        if found.group("lone"):
            stop = _trim_end(visible, start, found.start())
            statements.append(_statement(text, lines, start, stop, stop - 1, keyword))
            return found.end()
    stop = _trim_end(visible, start, len(text))
    statements.append(_statement(text, lines, start, stop, stop - 1, keyword))
    return len(text)


def split_statements(text: str) -> tuple[list[Statement], list[Problem]]:
    """The statements of ``text`` and the problems found while reading them (module docstring for the rules).

    ``text`` is already LF-normalized (``spans.normalize_text``); lines start at 1. A statement without a terminator
    at the end of the text is returned as it is. An unterminated unit is returned too, up to the end of the text,
    together with its problem, so that what can be read of it is not lost.
    """
    masked, visible = _scan(text, True)
    lone_lines = _LoneLines(masked)
    lines = _Lines(text)
    statements: list[Statement] = []
    problems: list[Problem] = []
    pos = 0
    while True:
        first = _NON_SPACE.search(visible, pos)
        if first is None:
            return statements, problems
        start = first.start()
        lone = _LONE_HERE.match(masked, start)
        if lone is not None:  # a `/` or `GO` that ends nothing
            pos = lone.end()
            continue
        word = _WORD.match(masked, start)
        if masked[start] == "@" or (word is not None and word.group().upper() in SQLPLUS_COMMANDS):
            end_of_line = masked.find("\n", start)
            pos = len(text) if end_of_line < 0 else end_of_line
            continue
        keyword = _keyword(masked, start)
        if _is_unit(keyword, masked, start):
            pos = _read_unit(text, masked, visible, lines, start, keyword, statements, problems, lone_lines)
        else:
            pos = _read_plain(text, masked, visible, lines, start, keyword, statements)


def body_not_read(problems: Sequence[Problem]) -> frozenset[int]:
    """The start lines of the units whose body was not read (PostgreSQL, SQL Server): not PL/SQL, not for the CRUD."""
    return frozenset(problem.line for problem in problems if problem.reason in _BODY_NOT_READ)


# ---------------------------------------------------------------------------
# tokens
# ---------------------------------------------------------------------------


def tokens(statement: Statement) -> list[Token]:
    """The tokens of ``statement``, with the lines of the file."""
    return tokenize(statement.text, statement.start_line)
