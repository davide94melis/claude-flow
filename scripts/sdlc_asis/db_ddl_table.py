"""``CREATE TABLE`` and ``ALTER TABLE``: columns and constraints (plan 04a: DP04a-3, DP04a-5).

Pure readers over the tokens of one statement (``db_sql``); they build frozen objects of ``db_model`` and touch no
state: ``db_ddl`` replays what they return. Names come out normalized (upper case, no quotes); the text of a
``DEFAULT`` and of a ``CHECK`` is the raw text of the expression, redacted (``free_text``).

* :func:`parse_create_table` reads the parenthesized body: the columns (name, type, ``NOT NULL``, ``DEFAULT``) and the
  constraints, inline or out of line (``PRIMARY KEY``, ``UNIQUE``, ``FOREIGN KEY .. REFERENCES``, ``REFERENCES`` inline,
  ``CHECK``). A ``REFERENCES t`` without columns has empty ``parent_columns``: ``db_ddl`` points it at the primary key
  of ``t`` once every table is known. Whatever follows the closing parenthesis (storage, partitions) is ignored; a
  ``CREATE TABLE .. AS SELECT`` and a table without a parenthesized body have no columns.
* :func:`parse_alter_table` reads the actions of an ``ALTER TABLE``: ``ADD`` (columns, with or without parentheses, or
  a constraint), ``DROP COLUMN``, ``DROP CONSTRAINT``, ``DROP PRIMARY KEY`` and ``RENAME COLUMN``. Any other action
  (``MODIFY``, ``RENAME TO``, ``ENABLE``, ...) comes back as an ``unsupported`` op that names the action.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .db_model import Check, Column, Constraint, ForeignKey
from .db_sql import (
    Statement,
    Token,
    free_text,
    ident_name as column_name,
    is_symbol,
    is_word,
    match_paren,
    raw_text,
    read_qname,
    split_top_level,
)

# Words that end the type of a column and open the rest of its definition.
_AFTER_TYPE = frozenset(
    "DEFAULT NOT NULL CONSTRAINT PRIMARY UNIQUE CHECK REFERENCES GENERATED ENABLE DISABLE ENCRYPT AS IDENTITY "
    "COLLATE VISIBLE INVISIBLE".split()
)
# Words that end a DEFAULT expression (NULL only after its first token: `DEFAULT NULL` is an expression).
_AFTER_DEFAULT = _AFTER_TYPE - {"DEFAULT", "AS"}
_CONSTRAINT_STARTS = frozenset({"PRIMARY", "UNIQUE", "FOREIGN", "CHECK"})
# Words that end a REFERENCES clause: the next inline constraint or the rest of the column definition.
_AFTER_REFERENCES = (_AFTER_TYPE | _CONSTRAINT_STARTS) - {"ENABLE", "DISABLE"}
_OTHER_ACTIONS = frozenset("MODIFY ALTER ENABLE DISABLE VALIDATE SET OWNER MOVE READ REPLICA".split())
_OTHER_DROPS = frozenset("UNIQUE INDEX PARTITION SUBPARTITION UNUSED SUPPLEMENTAL".split())


@dataclass(frozen=True)
class Constraints:
    primary_key: Constraint | None = None
    unique: tuple[Constraint, ...] = ()
    foreign_keys: tuple[ForeignKey, ...] = ()
    checks: tuple[Check, ...] = ()

    def merged(self, other: Constraints) -> Constraints:
        """These constraints followed by ``other`` (the primary key of ``other`` wins when it has one)."""
        return Constraints(
            other.primary_key or self.primary_key,
            self.unique + other.unique,
            self.foreign_keys + other.foreign_keys,
            self.checks + other.checks,
        )


@dataclass(frozen=True)
class TableBody:
    columns: tuple[Column, ...]
    constraints: Constraints


@dataclass(frozen=True)
class AlterOp:
    """``kind``: ``add``, ``drop_column``, ``drop_constraint``, ``drop_primary_key``, ``rename_column`` or
    ``unsupported``. ``names`` are the dropped columns, the dropped constraint, ``(old, new)``, or the action word."""

    kind: str
    columns: tuple[Column, ...] = ()
    constraints: Constraints = Constraints()
    names: tuple[str, ...] = ()


def _paren_names(toks: Sequence[Token], i: int) -> tuple[tuple[str, ...], int]:
    """Names inside the parentheses at ``toks[i]`` (a direction word after a name is dropped); next index."""
    if not is_symbol(toks[i] if i < len(toks) else None, "("):
        return (), i
    close = match_paren(toks, i)
    names = tuple(
        column_name(toks[lo]) for lo, hi in split_top_level(toks, i + 1, close) if toks[lo].kind in ("ident", "quoted")
    )
    return names, min(close + 1, len(toks))


def _type_text(toks: Sequence[Token]) -> str:
    """``NUMBER(12,2)``, ``VARCHAR2(80 CHAR)``, ``TIMESTAMP(6) WITH TIME ZONE``: upper case, no blank near ``(``."""
    out = ""
    for tok in toks:
        if tok.kind in ("ident", "number") and out and out[-1] not in "(,.":
            out += " "
        out += tok.value.upper() if tok.kind == "ident" else tok.value
    return out


def _word_at(toks: Sequence[Token], i: int) -> str:
    return toks[i].value.upper() if i < len(toks) and toks[i].kind == "ident" else ""


def _references(toks: Sequence[Token], i: int) -> tuple[str, tuple[str, ...], str, int]:
    """Read ``REFERENCES [schema.]t [(cols)] [ON DELETE ..] [ENABLE|DISABLE ..]`` at ``toks[i]`` (the word itself).

    Returns ``(parent table, parent columns, status, next index)``.
    """
    parent, j = read_qname(toks, i + 1)
    columns, j = _paren_names(toks, j)
    status = "ENABLED"
    while j < len(toks) and not is_symbol(toks[j], ","):
        word = _word_at(toks, j)
        if word == "ON" and _word_at(toks, j + 1) in ("DELETE", "UPDATE"):  # ON DELETE SET NULL is no NULL of the column
            j += 3 if _word_at(toks, j + 2) not in ("SET", "NO") else 4
            continue
        if word == "DISABLE":
            status = "DISABLED"
        elif word in _AFTER_REFERENCES:
            break
        j = match_paren(toks, j) + 1 if is_symbol(toks[j], "(") else j + 1
    return (parent.name if parent else ""), columns, status, j


def _check(stmt: Statement, toks: Sequence[Token], i: int, name: str | None) -> tuple[Check | None, int]:
    """Read ``CHECK (condition)`` at ``toks[i]`` (the word itself)."""
    if not is_symbol(toks[i + 1] if i + 1 < len(toks) else None, "("):
        return None, i + 1
    close = match_paren(toks, i + 1)
    return Check(name, free_text(raw_text(stmt.text, toks[i + 2 : close]))), min(close + 1, len(toks))


def _out_of_line(stmt: Statement, toks: Sequence[Token], lo: int, hi: int) -> Constraints:
    """One element of the body (or the tail of an ``ADD``) that is a constraint, with its optional name."""
    name: str | None = None
    if is_word(toks[lo], "CONSTRAINT"):
        name = column_name(toks[lo + 1]) if lo + 1 < hi else None
        lo += 2
    word = _word_at(toks, lo) if lo < hi else ""
    sub = toks[:hi]
    if word == "PRIMARY":
        columns, _ = _paren_names(sub, lo + 2)
        return Constraints(primary_key=Constraint(name, columns))
    if word == "UNIQUE":
        columns, _ = _paren_names(sub, lo + 1 + (1 if _word_at(sub, lo + 1) == "KEY" else 0))
        return Constraints(unique=(Constraint(name, columns),))
    if word == "FOREIGN":
        columns, j = _paren_names(sub, lo + 2)
        if _word_at(sub, j) != "REFERENCES":
            return Constraints()
        parent, parent_columns, status, _ = _references(sub, j)
        return Constraints(foreign_keys=(ForeignKey(name, columns, parent, parent_columns, status),))
    if word == "CHECK":
        found, _ = _check(stmt, sub, lo, name)
        return Constraints(checks=(found,) if found else ())
    return Constraints()


def _default(stmt: Statement, toks: Sequence[Token], i: int, hi: int) -> tuple[str, int]:
    """Read the expression after ``DEFAULT`` at ``toks[i]`` (``DEFAULT ON NULL`` too); returns its text and the next index."""
    j = i + 1
    if _word_at(toks, j) == "ON" and _word_at(toks, j + 1) == "NULL":
        j += 2
    begin, depth = j, 0
    while j < hi:
        tok = toks[j]
        if is_symbol(tok, "("):
            depth += 1
        elif is_symbol(tok, ")"):
            depth -= 1
        elif depth == 0 and j > begin and tok.kind == "ident" and tok.value.upper() in _AFTER_DEFAULT:
            break
        j += 1
    return free_text(raw_text(stmt.text, toks[begin:j])), j


def _column(stmt: Statement, toks: Sequence[Token], lo: int, hi: int) -> tuple[Column, Constraints]:
    """A column definition: ``name type [DEFAULT ..] [inline constraints]``."""
    name = column_name(toks[lo])
    j = lo + 1
    while j < hi and not (toks[j].kind == "ident" and toks[j].value.upper() in _AFTER_TYPE):
        j = match_paren(toks, j) + 1 if is_symbol(toks[j], "(") else j + 1
    kind = _type_text(toks[lo + 1 : min(j, hi)])
    nullable, default, constraints = True, None, Constraints()
    pending: str | None = None
    while j < hi:
        word = _word_at(toks, j)
        if word == "DEFAULT":
            default, j = _default(stmt, toks, j, hi)
        elif word == "CONSTRAINT":
            pending = column_name(toks[j + 1]) if j + 1 < hi else None
            j += 2
            continue
        elif word == "NOT" and _word_at(toks, j + 1) == "NULL":
            nullable, j = False, j + 2
        elif word == "NULL":
            nullable, j = True, j + 1
        elif word == "PRIMARY":
            constraints = constraints.merged(Constraints(primary_key=Constraint(pending, (name,))))
            nullable, j = False, j + 2
        elif word == "UNIQUE":
            constraints = constraints.merged(Constraints(unique=(Constraint(pending, (name,)),)))
            j += 1
        elif word == "CHECK":
            found, j = _check(stmt, toks[:hi], j, pending)
            constraints = constraints.merged(Constraints(checks=(found,) if found else ()))
        elif word == "REFERENCES":
            parent, parent_columns, status, j = _references(toks[:hi], j)
            fk = ForeignKey(pending, (name,), parent, parent_columns, status)
            constraints = constraints.merged(Constraints(foreign_keys=(fk,)))
        else:
            j = match_paren(toks, j) + 1 if is_symbol(toks[j], "(") else j + 1
            continue
        pending = None
    return Column(name, kind, nullable, default, toks[lo].line, None), constraints


def _element(stmt: Statement, toks: Sequence[Token], lo: int, hi: int) -> tuple[Column | None, Constraints]:
    first = _word_at(toks, lo)
    if first == "CONSTRAINT" or first in _CONSTRAINT_STARTS:
        return None, _out_of_line(stmt, toks, lo, hi)
    second = _word_at(toks, lo + 1) if lo + 1 < hi else ""
    skipped = first in ("LIKE", "INDEX") or (first, second) in (("PERIOD", "FOR"), ("SUPPLEMENTAL", "LOG"))
    if skipped or toks[lo].kind not in ("ident", "quoted"):
        return None, Constraints()
    return _column(stmt, toks, lo, hi)


def _elements(
    stmt: Statement, toks: Sequence[Token], ranges: Sequence[tuple[int, int]]
) -> tuple[tuple[Column, ...], Constraints]:
    columns: list[Column] = []
    constraints = Constraints()
    for lo, hi in ranges:
        column, found = _element(stmt, toks, lo, hi)
        if column is not None:
            columns.append(column)
        constraints = constraints.merged(found)
    return tuple(columns), constraints


def parse_create_table(stmt: Statement, toks: Sequence[Token], i: int) -> TableBody:
    """Read the body of a ``CREATE TABLE``; ``toks[i]`` is the first token after the table name."""
    empty = TableBody((), Constraints())
    j = i
    while j < len(toks) and not is_symbol(toks[j], "("):
        if is_word(toks[j], "AS", "OF", "LIKE"):
            return empty
        j += 1
    if j >= len(toks):
        return empty
    close = match_paren(toks, j)
    if is_word(toks[close + 1] if close + 1 < len(toks) else None, "AS"):
        return empty
    columns, constraints = _elements(stmt, toks, split_top_level(toks, j + 1, close))
    return TableBody(columns, constraints)


def _add(stmt: Statement, toks: Sequence[Token], lo: int, hi: int) -> AlterOp:
    """The part after ``ADD``: a constraint, or one or more column definitions."""
    word = _word_at(toks, lo)
    if word == "CONSTRAINT" or word in _CONSTRAINT_STARTS:
        return AlterOp("add", constraints=_out_of_line(stmt, toks, lo, hi))
    if word == "COLUMN":
        lo += 1
        lo = lo + 3 if _word_at(toks, lo) == "IF" else lo
    if lo < hi and is_symbol(toks[lo], "("):
        close = match_paren(toks, lo)
        columns, constraints = _elements(stmt, toks, split_top_level(toks, lo + 1, close))
        return AlterOp("add", columns, constraints)
    columns, constraints = _elements(stmt, toks, [(lo, hi)])
    return AlterOp("add", columns, constraints)


def _drop(toks: Sequence[Token], lo: int, hi: int) -> AlterOp:
    word = _word_at(toks, lo)
    if word == "PRIMARY":
        return AlterOp("drop_primary_key")
    if word in _OTHER_DROPS:
        return AlterOp("unsupported", names=("DROP " + word,))
    if word == "CONSTRAINT":
        j = lo + 1 + (2 if _word_at(toks, lo + 1) == "IF" else 0)
        return AlterOp("drop_constraint", names=(column_name(toks[j]),) if j < hi else ())
    if word == "COLUMN":
        lo += 1 + (2 if _word_at(toks, lo + 1) == "IF" else 0)
    if lo < hi and is_symbol(toks[lo], "("):
        names, _ = _paren_names(toks[:hi], lo)
        return AlterOp("drop_column", names=names)
    return AlterOp("drop_column", names=(column_name(toks[lo]),) if lo < hi else ())


def _rename(toks: Sequence[Token], lo: int, hi: int) -> AlterOp:
    """``RENAME COLUMN a TO b`` (the part after ``RENAME``)."""
    if _word_at(toks, lo) == "COLUMN" and lo + 3 < hi and _word_at(toks, lo + 2) == "TO":
        return AlterOp("rename_column", names=(column_name(toks[lo + 1]), column_name(toks[lo + 3])))
    return AlterOp("unsupported", names=("RENAME",))


def parse_alter_table(stmt: Statement, toks: Sequence[Token], i: int) -> list[AlterOp]:
    """The actions of an ``ALTER TABLE``; ``toks[i]`` is the first token after the table name.

    Elements between commas that are outside parentheses are actions (PostgreSQL: ``ADD COLUMN a .., ADD COLUMN b ..``)
    or, after an ``ADD``, more columns (SQL Server: ``ADD a int, b int``): an element that starts with no action
    word continues the previous one.
    """
    if is_word(toks[i] if i < len(toks) else None, "WITH") and is_word(
        toks[i + 1] if i + 1 < len(toks) else None, "CHECK", "NOCHECK"
    ):
        i += 2  # SQL Server: ALTER TABLE t WITH CHECK ADD CONSTRAINT ..
    ops: list[AlterOp] = []
    mode = ""
    for lo, hi in split_top_level(toks, i, len(toks)):
        word = _word_at(toks, lo)
        if word in ("ADD", "DROP", "RENAME"):
            mode, lo = word, lo + 1
            if lo >= hi:
                continue
        elif word in _OTHER_ACTIONS:
            mode = ""
            ops.append(AlterOp("unsupported", names=(word,)))
            continue
        if mode == "ADD":
            ops.append(_add(stmt, toks, lo, hi))
        elif mode == "DROP":
            ops.append(_drop(toks, lo, hi))
        elif mode == "RENAME":
            ops.append(_rename(toks, lo, hi))
        else:
            ops.append(AlterOp("unsupported", names=(word or "?",)))
    return ops
