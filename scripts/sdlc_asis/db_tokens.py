"""Tokens and names of the SQL of phase 2: what the DDL readers share (plan 04a: DP04a-3).

:func:`tokenize` reads the text of one statement into :class:`Token` objects (comments and blanks are skipped);
:func:`read_qname` reads a possibly qualified name into a :class:`QName` (normalized, plus the spelling that tells
``"Clienti"`` from ``CLIENTI``); the other functions walk a token list (parentheses, commas at the top level, the raw text
of a stretch of tokens, ``IF NOT EXISTS``). ``db_sql`` re-exports all of it: the readers import from ``db_sql``.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

Q_CLOSERS = {"[": "]", "(": ")", "{": "}", "<": ">"}

@dataclass(frozen=True)
class Token:
    """``kind`` is ``ident``, ``quoted``, ``string``, ``number`` or ``symbol``. ``value`` is the word as written for an
    ``ident``, the name without quotes for a ``quoted``, the decoded content for a ``string`` (``''`` is ``'``) and the
    text for the others. ``line`` is the line in the file. ``start`` and ``end`` are offsets in the text of the
    statement (they do not take part in comparison)."""

    kind: str
    value: str
    line: int
    start: int = field(default=-1, compare=False, repr=False)
    end: int = field(default=-1, compare=False, repr=False)


@dataclass(frozen=True)
class QName:
    """A (possibly qualified) name: ``schema`` and ``name`` normalized, upper case; the ``*_spelling`` fields keep the
    exact spelling of a quoted part (and the upper case of an unquoted one), so that ``"Clienti"`` and ``CLIENTI``
    differ. ``parts`` are all the normalized parts (``server.db.schema.obj`` has four), without a ``@link``."""

    schema: str
    name: str
    schema_spelling: str
    name_spelling: str
    parts: tuple[str, ...]


_TOKEN = re.compile(
    r"(?P<space>\s+)"
    r"|(?P<comment>--[^\n]*|/\*.*?(?:\*/|\Z))"
    r"|(?P<q>(?<![\w$#])[nN]?[qQ]'(?P<qdelim>[^\s']))"
    r"|(?P<string>'(?:''|[^'])*(?:'|\Z))"
    r"|(?P<quoted>\"(?:\"\"|[^\"\n])*\"|\[[^\]\n]*\])"
    r"|(?P<dollar>(?<![\w$#])\$(?P<tag>\w*)\$.*?\$(?P=tag)\$)"
    r"|(?P<number>[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"
    r"|(?P<ident>[^\W\d][\w$#]*)"
    r"|(?P<symbol>:=|\|\||=>|<>|<=|>=|!=|.)",
    re.DOTALL,
)


def _string_value(raw: str) -> str:
    inner = raw[1:-1] if len(raw) >= 2 and raw.endswith("'") else raw[1:]
    return inner.replace("''", "'")


def _q_value(raw: str) -> str:
    body = raw[raw.index("'") + 2 :]
    closer = Q_CLOSERS.get(raw[raw.index("'") + 1], raw[raw.index("'") + 1]) + "'"
    return body[: -len(closer)] if body.endswith(closer) else body


def tokenize(text: str, first_line: int = 1) -> list[Token]:
    """The tokens of ``text`` (comments and blanks are skipped); the first line of ``text`` is ``first_line``."""
    out: list[Token] = []
    pos = 0
    line = first_line
    line_pos = 0
    size = len(text)
    while pos < size:
        found = _TOKEN.match(text, pos)
        assert found is not None  # the last alternative takes any character
        start, kind = found.start(), found.lastgroup
        end = found.end()
        if kind == "q":
            closer = Q_CLOSERS.get(found.group("qdelim"), found.group("qdelim")) + "'"
            close = text.find(closer, end)
            end = size if close < 0 else close + 2
        pos = end
        if kind in ("space", "comment"):
            continue
        line += text.count("\n", line_pos, start)
        line_pos = start
        raw = text[start:end]
        if kind == "q":
            out.append(Token("string", _q_value(raw), line, start, end))
        elif kind == "string":
            out.append(Token("string", _string_value(raw), line, start, end))
        elif kind == "dollar":
            tag = len(found.group("tag")) + 2
            out.append(Token("string", raw[tag:-tag], line, start, end))
        elif kind == "quoted":
            value = raw[1:-1].replace('""', '"') if raw[0] == '"' else raw[1:-1]
            out.append(Token("quoted", value, line, start, end))
        else:
            out.append(Token(kind, raw, line, start, end))
    return out


def is_word(tok: Token | None, *words: str) -> bool:
    """Whether ``tok`` is an unquoted word equal, in any case, to one of ``words``."""
    return tok is not None and tok.kind == "ident" and tok.value.upper() in words


def is_symbol(tok: Token | None, value: str) -> bool:
    return tok is not None and tok.kind == "symbol" and tok.value == value


def match_paren(toks: Sequence[Token], i: int) -> int:
    """Index of the ``)`` that closes the ``(`` at ``toks[i]``; ``len(toks)`` when it is never closed."""
    depth = 0
    for j in range(i, len(toks)):
        if is_symbol(toks[j], "("):
            depth += 1
        elif is_symbol(toks[j], ")"):
            depth -= 1
            if depth == 0:
                return j
    return len(toks)


def split_top_level(toks: Sequence[Token], lo: int, hi: int) -> list[tuple[int, int]]:
    """The non-empty ``[start, stop)`` ranges of ``toks[lo:hi]`` between commas that are outside parentheses."""
    ranges: list[tuple[int, int]] = []
    depth = 0
    begin = lo
    for j in range(lo, hi):
        if is_symbol(toks[j], "("):
            depth += 1
        elif is_symbol(toks[j], ")"):
            depth -= 1
        elif depth == 0 and is_symbol(toks[j], ","):
            if j > begin:
                ranges.append((begin, j))
            begin = j + 1
    if hi > begin:
        ranges.append((begin, hi))
    return ranges


_COMMENT = re.compile(r"--[^\n]*|/\*.*?(?:\*/|\Z)", re.DOTALL)


def raw_text(text: str, toks: Sequence[Token]) -> str:
    """The text of ``text`` from the first to the last of ``toks``, without comments.

    The tokens are copied as written (a literal keeps what is inside it) and so are the blanks between them,
    except that a gap that holds a comment or a line break becomes one blank (none next to a parenthesis, a comma
    or a dot): a ``--`` or ``/* */`` comment is never part of a text that is written to a file (DP04a-5).
    """
    if not toks:
        return ""
    parts = [text[toks[0].start : toks[0].end]]
    for before, tok in zip(toks, toks[1:]):
        gap = text[before.end : tok.start]
        if "\n" in gap or _COMMENT.search(gap) is not None:
            tight = is_symbol(before, "(") or is_symbol(before, ".") or any(is_symbol(tok, s) for s in "),.")
            gap = "" if tight else " "
        parts.append(gap)
        parts.append(text[tok.start : tok.end])
    return "".join(parts)


def skip_if_exists(toks: Sequence[Token], i: int) -> int:
    """Skip ``IF NOT EXISTS`` or ``IF EXISTS`` at ``toks[i]`` (PostgreSQL, SQL Server)."""
    if is_word(toks[i] if i < len(toks) else None, "IF"):
        j = i + 1
        if is_word(toks[j] if j < len(toks) else None, "NOT"):
            j += 1
        if is_word(toks[j] if j < len(toks) else None, "EXISTS"):
            return j + 1
    return i


def ident_name(tok: Token) -> str:
    """Normalized name of a column, constraint or grantee: upper case, no quotes."""
    return tok.value.upper()


def _part(tok: Token) -> tuple[str, str]:
    """``(normalized, spelling)`` of an identifier: unquoted is upper case, quoted keeps its spelling."""
    return (tok.value.upper(), tok.value.upper()) if tok.kind == "ident" else (tok.value.upper(), tok.value)


def read_qname(toks: Sequence[Token], i: int) -> tuple[QName | None, int]:
    """Read ``[schema.]name`` (any number of parts, ``@link`` kept in the name) at ``toks[i]``.

    Returns the name and the index of the next token; ``(None, i)`` when there is no identifier at ``i``.
    """
    parts: list[tuple[str, str]] = []
    j = i
    while j < len(toks) and toks[j].kind in ("ident", "quoted"):
        parts.append(_part(toks[j]))
        j += 1
        if j + 1 < len(toks) and is_symbol(toks[j], ".") and toks[j + 1].kind in ("ident", "quoted"):
            j += 1
            continue
        break
    if not parts:
        return None, i
    name, name_spelling = parts[-1]
    normalized = tuple(part[0] for part in parts)
    if j + 1 < len(toks) and is_symbol(toks[j], "@") and toks[j + 1].kind in ("ident", "quoted"):
        link, link_spelling = _part(toks[j + 1])
        name, name_spelling = f"{name}@{link}", f"{name_spelling}@{link_spelling}"
        j += 2
    schema, schema_spelling = parts[-2] if len(parts) > 1 else ("", "")
    return QName(schema, name, schema_spelling, name_spelling, normalized), j


def normalize_name(raw: str) -> tuple[str, str]:
    """``(schema, name)`` of a raw name, as a ``TBL:`` id writes it: upper case, quotes and brackets removed.

    ``OFAPP.clienti`` is ``('OFAPP', 'CLIENTI')``, ``[dbo].[T]`` is ``('DBO', 'T')``, a bare name has the schema ``''``;
    of ``server.db.schema.obj`` the last two parts are kept.

    Raises:
        ValueError: ``raw`` holds no identifier.
    """
    found, _ = read_qname(tokenize(raw), 0)
    if found is None:
        raise ValueError("normalize_name: the text holds no identifier")
    return found.schema, found.name
