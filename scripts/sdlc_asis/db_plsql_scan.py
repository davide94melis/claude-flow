"""Where the routines of a PL/SQL unit begin and end (plan 04a, Task 7: DP04a-11, R04a-43).

``scan_unit`` reads one unit of ``DdlResult.statements`` (a ``PACKAGE BODY`` or a ``CREATE PROCEDURE|FUNCTION``) into a
:class:`UnitScan`: its tokens, the masked text, the package name and the :class:`Span` of each routine. It does not parse
PL/SQL, it counts blocks over the tokens (comments and literals are never tokens that matter):

* a block is opened by ``BEGIN`` (a routine's own ``BEGIN`` follows its declaration part, so it does not open a second one)
  and by ``CASE``, in both forms; the ``CASE`` after ``END`` is not an opening. Every ``END`` that is not followed by ``IF``
  or ``LOOP`` closes a block, and ``END CASE`` closes the ``CASE``. A ``CASE`` expression that ends with a plain ``END``
  therefore does not unbalance the count.
* the preferred anchor of the end of a routine is ``END <its name>;``; the depth reaching zero is the fallback.
* a subprogram declared inside a routine opens its own block, so its ``END`` does not end the routine that holds it; the
  routine owns everything up to its own end (the nested bodies belong to it, they are no node of their own).
* a header whose tokens end before an ``IS``/``AS`` or a ``;`` (an unclosed parenthesis), or that meets a ``BEGIN`` or an
  ``END`` before them (``PROCEDURE B (p NUMBER) BEGIN ..``: the ``IS`` is missing; a forward declaration holds neither word),
  is a problem of the unit and the scan of the package body stops there: the routines after it cannot be told apart.
* a ``DECLARE .. BEGIN .. END;`` block in a body is one block with a declaration part of its own: its variables are
  declared names of the routine that holds it.
* Oracle inquiry directives (``$$PLSQL_UNIT``) are blanked first: two of them in one unit would otherwise look like the
  two ends of a ``$$`` literal, and the code between them would disappear.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .db_sql import Statement, Token, is_word, mask_sql, match_paren, read_qname, split_top_level, tokenize

__all__ = ["NAMES", "PROBLEM_ROUTINE_HEADER", "SQL_VERBS", "SUBPROGRAMS", "Span", "UnitScan", "scan_unit"]

SUBPROGRAMS = ("PROCEDURE", "FUNCTION")
KEYWORD_PACKAGE_BODY = "CREATE PACKAGE BODY"
PROBLEM_NO_END = "PL/SQL routine end not found"
PROBLEM_BODY_HEADER = "PL/SQL unit not read: package body header"
PROBLEM_ROUTINE_HEADER = "PL/SQL unit not read: routine header"
PROBLEM_INITIALIZATION = "PL/SQL unit not read: package initialization"
PROBLEM_PACKAGE_SQL = "PL/SQL unit not read: package-level SQL"  # a cursor declared outside any routine

_DIRECTIVE = re.compile(r"(?<![\w$#])\$\$(?=[A-Za-z_])")
_CALL_SPEC = ("LANGUAGE", "EXTERNAL")  # `AS LANGUAGE JAVA NAME '..';`: no body, the routine ends at the `;`
_NAMED_SECOND = ("CURSOR", "TYPE", "SUBTYPE")  # the name of these declarations is the second word
_NO_NAME = ("PRAGMA", "PROCEDURE", "FUNCTION", "BEGIN", "END")  # an item that begins with one of these declares no variable
_HEAD_TOKENS = 10  # `CREATE OR REPLACE EDITIONABLE PACKAGE BODY`: how far to look for the word that tells the unit
NAMES = ("ident", "quoted")
SQL_VERBS = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE", "MERGE"})
_LOOP_VARIABLES = ("FOR", "FORALL")  # `FOR r IN ..` and `FORALL i IN ..` declare `r` and `i`
_NO_BODY = -1  # a declaration without body: it ends at a `;`
_UNTERMINATED = -2  # the tokens end inside a header


@dataclass(frozen=True)
class Span:
    """One routine: ``first`` is the index of its ``PROCEDURE|FUNCTION`` token, ``body`` of the first token after the
    ``IS``/``AS`` of its header, ``last`` of the ``;`` that closes it (the last token when ``closed`` is false).
    ``declared`` are its parameters, its declarations, those of the ``DECLARE`` blocks of its body, the subprograms
    declared in it with their parameters and declarations, and the variables of its ``FOR``/``FORALL`` loops, upper case."""

    kind: str
    name: str
    first: int
    body: int
    last: int
    declared: frozenset[str]
    closed: bool


@dataclass(frozen=True)
class UnitScan:
    toks: list[Token] = field(repr=False)
    words: list[str] = field(repr=False)  # upper case word of an unquoted identifier, the text of a symbol, else ''
    masked: str = field(repr=False)  # the unit text with comments and literals blanked (same offsets as the tokens)
    package: str = ""
    spans: list[Span] = field(default_factory=list)
    declared: frozenset[str] = frozenset()  # what the package body declares outside its routines
    problems: list[tuple[int, str]] = field(default_factory=list)  # (line, reason)


def _words(toks: list[Token]) -> list[str]:
    return [t.value.upper() if t.kind == "ident" else (t.value if t.kind == "symbol" else "") for t in toks]


def _semicolon(words: list[str], i: int) -> int:
    """Index of the first ``;`` at or after ``i`` (the last token when there is none)."""
    for j in range(i, len(words)):
        if words[j] == ";":
            return j
    return len(words) - 1


def _declared_name(toks: list[Token], words: list[str], i: int) -> str:
    """The variable, constant, cursor, type or exception that the declaration item starting at ``i`` names."""
    if words[i] in _NO_NAME:
        return ""
    if words[i] in _NAMED_SECOND:
        i += 1
    return toks[i].value.upper() if i < len(toks) and toks[i].kind in NAMES else ""


def _read_header(toks: list[Token], words: list[str], i: int) -> tuple[str, set[str], int, int]:
    """Read ``PROCEDURE|FUNCTION [schema.]name [(params)] .. IS|AS`` at ``i``.

    Returns ``(name, parameters, index of the IS/AS, next index)``; the index of the IS/AS is ``_NO_BODY`` for a
    declaration without body (it ends at a ``;``) and ``_UNTERMINATED`` when the header cannot be read to its end: the
    tokens end inside it (an unclosed parenthesis, no ``IS``/``AS``, no ``;``) or a ``BEGIN``/``END`` comes before any
    ``IS``/``AS`` or ``;`` (the ``IS`` is missing, the text after it is a body, not another declaration).
    """
    n = len(toks)
    j = i + 1
    name = toks[j].value.upper() if j < n and toks[j].kind in NAMES else ""
    j += 1
    while j + 1 < n and words[j] == "." and toks[j + 1].kind in NAMES:
        name = toks[j + 1].value.upper()
        j += 2
    params: set[str] = set()
    if j < n and words[j] == "(":
        close = match_paren(toks, j)
        params = {toks[lo].value.upper() for lo, _ in split_top_level(toks, j + 1, close) if toks[lo].kind in NAMES}
        j = close + 1
    depth = 0
    while j < n:
        word = words[j]
        if word == "(":
            depth += 1
        elif word == ")":
            depth -= 1
        elif depth <= 0 and word == ";":
            return name, params, _NO_BODY, j + 1
        elif depth <= 0 and word in ("IS", "AS"):
            return name, params, j, j + 1
        elif depth <= 0 and word in ("BEGIN", "END"):  # a forward declaration holds neither: the `IS` is missing
            return name, params, _UNTERMINATED, j
        j += 1
    return name, params, _UNTERMINATED, n


def _loop_variable(toks: list[Token], words: list[str], i: int) -> list[str]:
    """The implicit variable of ``FOR r IN ..`` / ``FORALL i IN ..`` at ``i`` (``FOR UPDATE``, ``OPEN c FOR SELECT``: none)."""
    if i + 2 < len(toks) and toks[i + 1].kind in NAMES and words[i + 2] == "IN":
        return [toks[i + 1].value.upper()]
    return []


def _enter_subprogram(toks: list[Token], words: list[str], i: int, stack: list[str], declared: set[str]) -> int:
    """The subprogram declared in a declaration part, header at ``i``: its name and parameters are declared names of the
    routine, a body opens a block of its own (a call specification or a forward declaration opens none).
    Returns the index to go on from."""
    inner, params, is_at, nxt = _read_header(toks, words, i)
    declared.update(params)
    if inner:
        declared.add(inner)
    if is_at < 0:
        return nxt
    if words[is_at + 1 : is_at + 2] and words[is_at + 1] in _CALL_SPEC:
        return _semicolon(words, is_at + 1) + 1
    stack.append("decl")
    return nxt


def _walk_body(toks: list[Token], words: list[str], name: str, start: int) -> tuple[int, bool, set[str]]:
    """Walk a subprogram body from ``start`` (after the ``IS``/``AS`` of its header).

    Returns ``(index of the ';' that ends it, whether the end was found, the names it declares)``: the declarations of
    the routine and of the subprograms nested in it, their parameters, and the variables of its ``FOR`` loops.
    """
    n = len(toks)
    declared: set[str] = set()
    if start < n and words[start] in _CALL_SPEC:
        return _semicolon(words, start), True, declared
    stack = ["decl"]  # "decl": declaration part, waiting for its BEGIN; "body", "block" and "case": open blocks
    item_start = True
    i = start
    while i < n:
        word = words[i]
        top = stack[-1]
        if item_start and top == "decl" and (found := _declared_name(toks, words, i)):
            declared.add(found)
        if word in _LOOP_VARIABLES:
            declared.update(_loop_variable(toks, words, i))
        item_start = False
        if word == ";":
            item_start = top == "decl"
        elif word in SUBPROGRAMS and top == "decl":
            i = _enter_subprogram(toks, words, i, stack, declared)
            item_start = stack[-1] == "decl"
            continue
        elif word == "DECLARE":  # `DECLARE .. BEGIN .. END;` in a body: a declaration part of its own, one block
            stack.append("decl")
            item_start = True
        elif word == "BEGIN":
            if top == "decl":
                stack[-1] = "body"
            else:
                stack.append("block")
        elif word == "CASE" and words[i - 1 : i] != ["END"]:
            stack.append("case")
        elif word == "END" and words[i - 1 : i] != ["$"]:  # `$END` closes a conditional compilation
            following = words[i + 1] if i + 1 < n else ""
            if following in ("IF", "LOOP"):
                i += 2
                continue
            anchored = bool(name) and following == name and words[i + 2 : i + 3] == [";"]
            stack.pop()
            if anchored or not stack:
                return _semicolon(words, i), True, declared
        i += 1
    return n - 1, False, declared


def _package_spans(
    toks: list[Token], words: list[str], start: int, package: str
) -> tuple[list[Span], frozenset[str], list[tuple[int, str]]]:
    """The routines of a package body that begins at ``start`` (after its ``IS``/``AS``), what it declares outside
    them and the problems (a body without end, an initialization block)."""
    spans: list[Span] = []
    declared: set[str] = set()
    problems: list[tuple[int, str]] = []
    n = len(toks)
    cases = 0  # a CASE of a cursor query, at package level
    item_start = True
    reported = False  # the SQL statement being read at package level has its problem
    i = start
    while i < n:
        word = words[i]
        if item_start and cases == 0 and (found := _declared_name(toks, words, i)):
            declared.add(found)
        item_start = False
        if word in SUBPROGRAMS and cases == 0:
            name, params, is_at, nxt = _read_header(toks, words, i)
            if is_at == _UNTERMINATED:  # the unit ends inside the header: nothing after it can be told apart
                problems.append((toks[i].line, PROBLEM_ROUTINE_HEADER))
                break
            if is_at >= 0:
                last, closed, local = _walk_body(toks, words, name, is_at + 1)
                spans.append(Span(word.lower(), name, i, is_at + 1, last, frozenset(params | local), closed))
                nxt = last + 1
                if not closed:
                    problems.append((toks[i].line, PROBLEM_NO_END))
            i, item_start = nxt, True
            continue
        if word == "BEGIN" and cases == 0:
            problems.append((toks[i].line, PROBLEM_INITIALIZATION))
            break
        if word == "CASE" and words[i - 1 : i] != ["END"]:
            cases += 1
        elif word == "END" and words[i - 1 : i] != ["$"]:
            if cases == 0:
                break  # END [name]; of the package body
            cases -= 1
        elif word == ";":
            item_start = cases == 0
            reported = False
        elif word in SQL_VERBS and not reported and words[i - 1] != ".":
            problems.append((toks[i].line, PROBLEM_PACKAGE_SQL))  # no routine to attribute its tables to
            reported = True
        i += 1
    return spans, frozenset(declared), problems


def _head_index(words: list[str], wanted: tuple[str, ...]) -> int:
    return next((j for j, word in enumerate(words[:_HEAD_TOKENS]) if word in wanted), -1)


def scan_unit(stmt: Statement) -> UnitScan:
    """The routines of ``stmt`` (a ``CREATE PACKAGE BODY``, ``CREATE PROCEDURE`` or ``CREATE FUNCTION``)."""
    text = _DIRECTIVE.sub("  ", stmt.text)
    toks = tokenize(text, stmt.start_line)
    words = _words(toks)
    masked = mask_sql(text)
    line = stmt.start_line
    if stmt.keyword == KEYWORD_PACKAGE_BODY:
        at = _head_index(words, ("BODY",))
        qname, j = read_qname(toks, at + 1) if at >= 0 else (None, 0)
        if qname is None or not is_word(toks[j] if j < len(toks) else None, "IS", "AS"):
            return UnitScan(toks, words, masked, problems=[(line, PROBLEM_BODY_HEADER)])
        spans, declared, problems = _package_spans(toks, words, j + 1, qname.name)
        return UnitScan(toks, words, masked, qname.name, spans, declared, problems)
    at = _head_index(words, SUBPROGRAMS)
    name, params, is_at, _ = _read_header(toks, words, at) if at >= 0 else ("", set(), -1, 0)
    if is_at < 0 or not name:
        return UnitScan(toks, words, masked, problems=[(line, PROBLEM_ROUTINE_HEADER)])
    last, closed, local = _walk_body(toks, words, name, is_at + 1)
    span = Span(words[at].lower(), name, at, is_at + 1, last, frozenset(params | local), closed)
    return UnitScan(toks, words, masked, "", [span], problems=[] if closed else [(toks[at].line, PROBLEM_NO_END)])
