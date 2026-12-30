"""The DDL objects around the tables: indexes, comments, views, sequences, synonyms, database links, grants (DP04a-3).

Pure readers over the tokens of one statement, like ``db_ddl_table``: each returns a small frozen object, or ``None``
when the statement is not of the shape the reader knows (``db_ddl`` counts it in ``ignored`` and never loses it
silently). Names come out normalized (upper case, no schema prefix, no quotes).

* :func:`parse_view` reads ``CREATE [OR REPLACE] [FORCE] VIEW v [(cols)] AS SELECT ..`` (and ``MATERIALIZED VIEW``). The
  body starts after the first ``AS`` that is outside parentheses and follows the name or the column list; it goes through
  ``mask_sql`` and then ``backend_sql.sql_uses``, the names defined by ``WITH <name> AS (`` are dropped, and the base
  tables keep the order of the text, once each. Limit of ``sql_uses`` (its ``_NOT_TABLES``): a base table whose name is
  an SQL or English word of that list (``A``, ``IT``, ``THE``, ``DUAL``, ...) is not found.
* :func:`parse_comment` reads ``COMMENT ON TABLE|COLUMN|MATERIALIZED VIEW .. IS '..'``; the text is redacted.
* :func:`parse_grant` reads ``GRANT p1, p2 ON [TABLE] t TO u1, u2``: privileges by name (a column list is dropped).
* :func:`parse_link` keeps the name of a ``CREATE DATABASE LINK`` and nothing else: the user and the password of
  ``CONNECT TO .. IDENTIFIED BY ..`` are never read into any object.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .backend_sql import sql_uses
from .db_sql import (
    QName,
    Statement,
    Token,
    free_text,
    header_length,
    ident_name as column_name,
    is_symbol,
    is_word,
    mask_sql,
    match_paren,
    raw_text,
    read_qname,
    skip_if_exists,
    split_top_level,
)

_CTE = re.compile(
    r"(?:(?<![\w$#])WITH|,)\s*(?:RECURSIVE\s+)?(?P<name>[A-Za-z_][\w$#]*)(?:\s*\([^)]*\))?\s+AS\s*\(", re.IGNORECASE
)
# What `GRANT .. ON <kind> x` can name that is not a table or a view.
_NOT_A_TABLE = frozenset(
    "DIRECTORY JAVA EDITION SEQUENCE SCHEMA DATABASE FUNCTION PROCEDURE DOMAIN LANGUAGE TYPE MINING SQL USER".split()
)


@dataclass(frozen=True)
class IndexDef:
    name: str | None
    table: str
    columns: tuple[str, ...]
    unique: bool
    line: int


@dataclass(frozen=True)
class CommentDef:
    table: str
    column: str | None
    text: str | None


@dataclass(frozen=True)
class ViewDef:
    name: QName
    bases: tuple[str, ...]


@dataclass(frozen=True)
class GrantDef:
    table: str
    privileges: tuple[str, ...]
    grantees: tuple[str, ...]


def _name_after_header(toks: Sequence[Token]) -> tuple[QName | None, int]:
    return read_qname(toks, skip_if_exists(toks, header_length(toks)))


def _index_element(stmt: Statement, toks: Sequence[Token], lo: int, hi: int) -> str:
    """A column (``ASC``/``DESC`` dropped) or, for an expression, its redacted text."""
    words = [tok for tok in toks[lo:hi]]
    if words[0].kind in ("ident", "quoted") and all(is_word(tok, "ASC", "DESC") for tok in words[1:]):
        return column_name(words[0])
    return free_text(raw_text(stmt.text, words))


def parse_index(stmt: Statement, toks: Sequence[Token]) -> IndexDef | None:
    """``CREATE [UNIQUE|BITMAP] INDEX [name] ON [schema.]t [USING m] (elements)``."""
    head = header_length(toks)
    unique = any(is_word(tok, "UNIQUE") for tok in toks[:head])
    i = skip_if_exists(toks, head)
    name: str | None = None
    if not is_word(toks[i] if i < len(toks) else None, "ON"):
        found, i = read_qname(toks, i)
        name = found.name if found else None
    if not is_word(toks[i] if i < len(toks) else None, "ON"):
        return None
    table, i = read_qname(toks, i + 1)
    while table is not None and i < len(toks) and not is_symbol(toks[i], "("):
        i += 1
    if table is None or i >= len(toks):
        return None
    close = match_paren(toks, i)
    columns = tuple(_index_element(stmt, toks, lo, hi) for lo, hi in split_top_level(toks, i + 1, close))
    return IndexDef(name, table.name, columns, unique, stmt.start_line)


def parse_comment(stmt: Statement, toks: Sequence[Token]) -> CommentDef | None:
    """``COMMENT ON TABLE|COLUMN|MATERIALIZED VIEW name IS '..'``; any other target is not read."""
    if not is_word(toks[1] if len(toks) > 1 else None, "ON"):
        return None
    i = 2
    target = toks[i].value.upper() if i < len(toks) and toks[i].kind == "ident" else ""
    if target == "MATERIALIZED" and is_word(toks[i + 1] if i + 1 < len(toks) else None, "VIEW"):
        target, i = "TABLE", i + 1
    if target not in ("TABLE", "COLUMN"):
        return None
    name, i = read_qname(toks, i + 1)
    if name is None or not is_word(toks[i] if i < len(toks) else None, "IS"):
        return None
    value = toks[i + 1] if i + 1 < len(toks) else None
    text = free_text(value.value) if value is not None and value.kind == "string" else None
    if target == "TABLE":
        return CommentDef(name.name, None, text)
    return CommentDef(name.parts[-2], name.parts[-1], text) if len(name.parts) >= 2 else None


def parse_view(stmt: Statement, toks: Sequence[Token]) -> ViewDef | None:
    """``CREATE [OR REPLACE] [FORCE] [MATERIALIZED] VIEW v [(cols)] AS select``: the view and its base tables."""
    name, i = _name_after_header(toks)
    if name is None:
        return None
    if is_symbol(toks[i] if i < len(toks) else None, "("):
        i = match_paren(toks, i) + 1
    depth = 0
    for j in range(i, len(toks)):
        if is_symbol(toks[j], "("):
            depth += 1
        elif is_symbol(toks[j], ")"):
            depth -= 1
        elif depth == 0 and is_word(toks[j], "AS"):
            return ViewDef(name, _base_tables(stmt.text[toks[j].end :], name.name))
    return ViewDef(name, ())


def _base_tables(body: str, own_name: str) -> tuple[str, ...]:
    masked = mask_sql(body)
    defined = {found.group("name").upper() for found in _CTE.finditer(masked)}
    reads, _, _ = sql_uses(masked)
    return tuple(dict.fromkeys(table for table in reads if table not in defined and table != own_name))


def parse_sequence(toks: Sequence[Token]) -> QName | None:
    return _name_after_header(toks)[0]


def parse_synonym(toks: Sequence[Token]) -> tuple[str, str] | None:
    """``CREATE [PUBLIC] SYNONYM s FOR [schema.]obj[@link]``: ``(s, obj)``."""
    name, i = _name_after_header(toks)
    if name is None or not is_word(toks[i] if i < len(toks) else None, "FOR"):
        return None
    target, _ = read_qname(toks, i + 1)
    return None if target is None else (name.name, target.name)


def parse_link(toks: Sequence[Token]) -> str | None:
    """The name of a ``CREATE DATABASE LINK`` (dots kept); the credentials are not read."""
    name, _ = _name_after_header(toks)
    return None if name is None else ".".join(name.parts)


def _privilege(toks: Sequence[Token], lo: int, hi: int) -> str:
    words = []
    for tok in toks[lo:hi]:
        if is_symbol(tok, "("):
            break
        words.append(tok.value.upper())
    return " ".join(words)


def parse_grant(toks: Sequence[Token]) -> GrantDef | None:
    """``GRANT priv[, priv] ON [TABLE] [schema.]t TO grantee[, grantee]``; ``None`` for a system privilege, a role or
    an object that is not a table (a directory, a Java source, a schema)."""
    on = next((j for j, tok in enumerate(toks) if is_word(tok, "ON")), None)
    if on is None:
        return None
    privileges = tuple(
        dict.fromkeys(p for p in (_privilege(toks, lo, hi) for lo, hi in split_top_level(toks, 1, on)) if p)
    )
    i = on + 1
    if is_word(toks[i] if i < len(toks) else None, "TABLE"):
        i += 1
    elif is_word(toks[i] if i < len(toks) else None, *_NOT_A_TABLE):
        return None
    table, i = read_qname(toks, i)
    if table is None or not privileges or not is_word(toks[i] if i < len(toks) else None, "TO"):
        return None
    end = next((j for j in range(i + 1, len(toks)) if is_word(toks[j], "WITH")), len(toks))
    grantees = tuple(
        column_name(toks[lo]) for lo, hi in split_top_level(toks, i + 1, end) if toks[lo].kind in ("ident", "quoted")
    )
    return GrantDef(table.name, privileges, grantees) if grantees else None
