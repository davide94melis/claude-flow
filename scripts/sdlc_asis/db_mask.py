"""Masking of SQL text: the scanner shared by the statement splitter and the token readers (plan 04a: DP04a-4).

:func:`mask_sql` blanks comments and literals (same length, line breaks kept) and keeps quoted identifiers. It has its
own scanner because ``lexing.mask(text, 'sql')`` does not know ``"a'b"``, ``[a'b]``, ``$$ it's $$`` or the SQL*Plus
``REM``/``PROMPT`` lines, and an apostrophe in any of them would swallow the rest of the file. The four alternatives of
``lexing._SQL`` are copied (``_SQL`` is private); on a text without the new constructs the two functions agree.
A ``$$`` span (empty tag) never crosses a line with only ``/`` or ``GO``: ``$$PLSQL_UNIT`` and ``$$PLSQL_LINE`` of two
units are directives, not the two ends of a PostgreSQL body.
"""
from __future__ import annotations

import re
from collections.abc import Iterator

from .db_tokens import Q_CLOSERS

__all__ = ["LONE", "iter_spans", "mask_sql", "scan"]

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
LONE = re.compile(r"^[ \t]*(?:/|GO)[ \t\r]*$", re.MULTILINE | re.IGNORECASE)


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


def iter_spans(text: str, pos: int, endpos: int) -> Iterator[tuple[int, int, str]]:
    """``(start, end, kind)`` of every comment, literal, REM/PROMPT line, quoted identifier and ``$tag$`` body."""
    while True:
        found = _SPAN.search(text, pos, endpos)
        if found is None:
            return
        if found.group("dollar") is not None and not found.group("tag"):
            # `$$PLSQL_UNIT .. $$PLSQL_LINE` of two units is no body: a `$$` span never crosses a `/` or `GO` line
            if LONE.search(text, found.start(), found.end()) is not None:
                pos = found.start() + 2
                continue
        end = _span_end(text, found, endpos)
        yield found.start(), end, _kind(found)
        pos = end


def scan(text: str, with_visible: bool) -> tuple[str, str]:
    """``(masked, visible)``: ``masked`` blanks comments, literals and ``$tag$`` bodies; ``visible`` blanks only the
    comments and the REM/PROMPT lines (so the last character of a statement that ends with a literal is found).
    Both have the length of ``text``. ``visible`` is empty unless asked for."""
    masked: list[str] = []
    visible: list[str] = []
    pos = 0
    for start, end, kind in iter_spans(text, 0, len(text)):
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
    return scan(text, False)[0]
