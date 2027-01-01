"""SQL of the application code in phase 2: the CRUD rows and the joins the code makes (plan 04a, Task 9).

* ``crud_rows`` puts the statements of the Java code (``backend.sql_statements_of``) and the accesses of the PL/SQL
  routines (``db_plsql.PlsqlResult``) in one matrix: one row per (unit, table), where the unit is the node that holds the
  SQL (``M:<fqn>#<name>/<arity>``, ``T:<fqn>`` for the class-level code, ``M:<PKG>.<ROUTINE>`` for a routine), with the verbs
  (``C``, ``R``, ``U``, ``D``) of all its statements on that table and the lines of those statements. The verbs come from
  ``backend_sql.sql_verbs``. The name of a CTE that a statement defines (``WITH v AS (SELECT ..)``) and only reads is no
  table: it gives no row (the frozen ``sql_uses`` reads it as one), unless the body of its own definition reads that name
  (``WITH ORDINI AS (SELECT * FROM ORDINI ..)``: a CTE that shadows a table reads it) and the statement is not
  ``WITH RECURSIVE``. Any other name that is not a table of the schema stays: the matrix does not know the schema, the
  caller does.
* ``sql_joins`` reads the equalities between two qualified columns of two different elements of the query (``FROM`` and
  ``JOIN`` items, the target of an ``UPDATE`` or of a ``MERGE``, a ``MERGE .. USING`` table), with the aliases resolved
  and, for a subquery, the elements of the outer query in sight; ``USING (c)`` is the join of the element before the
  ``JOIN`` with the one it joins. Names are normalized (upper case, no schema) and the order of each quadruple is the one
  written: ``c.ID_CLIENTE = o.COD_CLI`` gives ``(CLIENTI, ID_CLIENTE, ORDINI, COD_CLI)``. A derived table (``(SELECT ..) v``)
  and a CTE are elements that name no table, and an equality that involves one is not read; nor is one with a literal, a
  bind variable, an expression (``a.x = b.y + 1``) or a function, nor an assignment of a ``SET`` clause (``SET o.X = c.Y``);
  the ``(+)`` of an outer join is skipped. Parenthesis that do not balance are read as far as they go. Two aliases of one
  table are two elements: ``a.ID_PADRE = p.ID_ARTICOLO`` over ``ARTICOLI a JOIN ARTICOLI p`` is a join. Each branch of a
  set operation (``UNION [ALL]``, ``INTERSECT``, ``MINUS``, ``EXCEPT``) and each statement after a ``;`` has its own
  aliases (the elements of an enclosing query stay in sight). A database link (``ORDINI@LNK o``) is skipped. A quoted name
  (``"Ordini"``) is a table for the joins but not for ``sql_verbs`` (frozen), so a statement that quotes its tables has
  joins and no CRUD row.
* ``code_joins`` gathers the joins of the Java statements and of the PL/SQL statements with the line of the statement.

No function here returns the text of a statement: ``crud_rows`` and ``code_joins`` give names, verbs and lines.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from .backend import SqlStatement
from .backend_sql import sql_verbs
from .db_mask import mask_sql
from .db_plsql import PlsqlResult
from .db_tokens import tokenize

__all__ = ["CrudRow", "JoinEvidence", "code_joins", "crud_rows", "sql_joins"]

_READ_ONLY = frozenset("R")
_CTE = re.compile(  # `name [(columns)] AS [[NOT] MATERIALIZED] (SELECT` or `.. (WITH`: only a CTE is written so
    r"(?<![\w$#.])(?P<n>[A-Za-z_][\w$#]*)(?![\w$#])\s*(?:\([^()]*\)\s*)?(?i:AS)\s*(?:(?i:NOT\s+)?(?i:MATERIALIZED)\s*)?"
    r"(?P<open>\()\s*(?i:SELECT|WITH)(?![\w$#])"
)
_PAREN = re.compile(r"[()]")
_RECURSIVE = re.compile(r"(?<![\w$#])WITH\s+RECURSIVE(?![\w$#])", re.IGNORECASE)


def _cte_names(masked: str) -> frozenset[str]:
    """The names a statement defines with ``WITH name AS (..)`` and that name no table: not the name whose own body reads
    it (``WITH ORDINI AS (SELECT * FROM ORDINI ..)`` reads the table, unless the statement is ``WITH RECURSIVE``, where
    the body may name the CTE itself)."""
    bodies: dict[str, list[str]] = defaultdict(list)
    for found in _CTE.finditer(masked):
        depth, end = 0, len(masked)
        for paren in _PAREN.finditer(masked, found.start("open")):
            depth += 1 if paren.group() == "(" else -1
            if depth == 0:
                end = paren.start()
                break
        bodies[found.group("n").upper()].append(masked[found.end("open") : end])
    recursive = bool(bodies) and _RECURSIVE.search(masked) is not None
    return frozenset(
        name for name, texts in bodies.items() if recursive or not any(name in sql_verbs(text) for text in texts)
    )


# ---------------------------------------------------------------------------
# CRUD rows
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CrudRow:
    """What the code of ``unit`` does to ``table``: ``verbs`` is a subset of ``C``, ``R``, ``U``, ``D``; ``repo`` and
    ``path`` are the file of the unit and ``lines`` the (distinct, ascending) lines of its statements on the table."""

    unit: str
    table: str
    verbs: frozenset[str]
    repo: str
    path: str
    lines: tuple[int, ...]


@dataclass
class _Cell:
    verbs: set[str] = field(default_factory=set)
    places: set[tuple[str, str]] = field(default_factory=set)
    lines: set[int] = field(default_factory=set)


def _tables_of(text: str) -> dict[str, frozenset[str]]:
    """The tables of one statement with their verbs, without the CTEs it defines and only reads."""
    ctes = _cte_names(mask_sql(text))
    return {table: verbs for table, verbs in sql_verbs(text).items() if not (table in ctes and verbs <= _READ_ONLY)}


def crud_rows(statements: Iterable[SqlStatement], plsql: PlsqlResult) -> list[CrudRow]:
    """The rows of the CRUD matrix of the Java ``statements`` and of the routines of ``plsql``, merged by (unit, table)
    and sorted by (table, unit)."""
    cells: dict[tuple[str, str], _Cell] = defaultdict(_Cell)

    def add(unit: str, table: str, verbs: Iterable[str], repo: str, path: str, line: int) -> None:
        cell = cells[unit, table]
        cell.verbs.update(verbs)
        cell.places.add((repo, path))
        cell.lines.add(line)

    for statement in statements:
        for table, verbs in _tables_of(statement.text).items():
            add(statement.src, table, verbs, statement.repo, statement.path, statement.line)
    defined: dict[tuple[str, str, int], set[str]] = defaultdict(set)  # the CTEs of the PL/SQL statements, by place
    for repo, path, line, text in plsql.statements:
        defined[repo, path, line] |= _cte_names(mask_sql(text))
    routines = {routine.id: routine for routine in plsql.routines}
    for access in plsql.accesses:
        routine = routines[access.routine_id]
        if access.table in defined.get((routine.repo, routine.path, access.line), ()) and access.verbs <= _READ_ONLY:
            continue
        add(access.routine_id, access.table, access.verbs, routine.repo, routine.path, access.line)
    rows = [
        CrudRow(unit, table, frozenset(cell.verbs), *min(cell.places), tuple(sorted(cell.lines)))
        for (unit, table), cell in cells.items()
    ]
    return sorted(rows, key=lambda row: (row.table, row.unit))


# ---------------------------------------------------------------------------
# joins
# ---------------------------------------------------------------------------

_WORDS = ("ident", "quoted")
_OPERATORS = frozenset({"+", "-", "*", "/", "%", "||", ":"})
# the words that end a FROM list; a word that follows a FROM/JOIN item and is one of these is no alias
_CLAUSE_END = frozenset(
    "WHERE GROUP ORDER HAVING UNION INTERSECT MINUS EXCEPT CONNECT START FETCH LIMIT OFFSET FOR WINDOW SET RETURNING".split()
)
_END_OF_SET = frozenset("WHERE WHEN FROM RETURNING INSERT ON".split())
_SET_OPERATORS = frozenset("UNION INTERSECT MINUS EXCEPT".split())
_NOT_ALIAS = _CLAUSE_END | frozenset(
    "ON USING JOIN LEFT RIGHT INNER OUTER CROSS FULL NATURAL SELECT FROM WITH VALUES INSERT UPDATE DELETE MERGE WHEN "
    "AND OR NOT".split()
)
_Token = tuple[str, str]


@dataclass(eq=False)
class _Scope:
    """The elements of one query: ``items`` maps the name a column is qualified with (the alias, else the table) to the
    table (``None`` for a derived table or a CTE). The other fields follow the ``FROM`` list being read."""

    parent: _Scope | None
    items: dict[str, str | None] = field(default_factory=dict)
    in_from: bool = False
    expect: bool = False  # the next word is the table of an item
    in_set: bool = False  # inside the SET clause of an UPDATE or a MERGE: ``a.x = b.y`` assigns, it joins nothing
    last: str | None = None
    joined_to: str | None = None  # the element before the last item: the one ``USING (c)`` joins it to


@dataclass(eq=False)
class _Frame:
    """An open parenthesis: ``flat`` when a clause can begin in it (a query, not the arguments of a function)."""

    scope: _Scope
    flat: bool
    derived: bool = False  # a derived table: its alias follows the closing parenthesis


_Pair = tuple[_Scope, str, str, str, str]  # scope, qualifier and column of each side


class _Reader:
    """One pass over the tokens of a masked statement: the elements of each query and the column equalities."""

    def __init__(self, toks: list[_Token], ctes: frozenset[str]) -> None:
        self.toks = toks
        self.ctes = ctes
        self.stack = [_Frame(_Scope(None), True)]
        self.pairs: list[_Pair] = []

    def at(self, i: int) -> _Token:
        return self.toks[i] if 0 <= i < len(self.toks) else ("", "")

    def is_word(self, i: int, *names: str) -> bool:
        kind, value = self.at(i)
        return kind == "ident" and value in names

    def is_symbol(self, i: int, value: str) -> bool:
        return self.at(i) == ("symbol", value)

    def chain(self, i: int) -> tuple[list[str], int]:
        """The parts of the dotted name at ``i`` and the index after it."""
        parts = [self.at(i)[1]]
        j = i + 1
        while self.is_symbol(j, ".") and self.at(j + 1)[0] in _WORDS:
            parts.append(self.at(j + 1)[1])
            j += 2
        return parts, j

    def after_outer_join_mark(self, i: int) -> int:
        """``i``, or the index after the ``(+)`` that stands at ``i``."""
        marked = self.is_symbol(i, "(") and self.is_symbol(i + 1, "+") and self.is_symbol(i + 2, ")")
        return i + 3 if marked else i

    def run(self) -> list[_Pair]:
        i = 0
        while i < len(self.toks):
            kind, value = self.toks[i]
            if kind == "symbol":
                i = self.symbol(i, value)
            elif kind in _WORDS:
                i = self.word(i)
            else:
                i += 1
        return self.pairs

    # -- parentheses and commas

    def symbol(self, i: int, value: str) -> int:
        frame = self.stack[-1]
        if value == "(":
            return self.open_paren(i)
        if value == ")":
            return self.close_paren(i)
        if value == "," and frame.flat and frame.scope.in_from:
            frame.scope.expect = True
        elif value == ";" and frame.flat:
            self.next_branch(frame)
        return i + 1

    @staticmethod
    def next_branch(frame: _Frame) -> None:
        """A set operation or a ``;`` starts another query: its own aliases, the same enclosing query. The pairs already
        read keep the scope they were read in, so each branch resolves its aliases against its own elements."""
        frame.scope = _Scope(frame.scope.parent)

    def open_paren(self, i: int) -> int:
        skipped = self.after_outer_join_mark(i)
        if skipped != i:
            return skipped
        scope = self.stack[-1].scope
        if self.is_word(i + 1, "SELECT", "WITH"):
            self.stack.append(_Frame(_Scope(scope), True, derived=scope.expect))
            scope.expect = False
        else:  # a group of joined items keeps looking for items; the arguments of a function and a condition do not
            self.stack.append(_Frame(scope, scope.expect))
        return i + 1

    def close_paren(self, i: int) -> int:
        if len(self.stack) == 1:
            return i + 1
        done = self.stack.pop()
        if not done.derived:
            return i + 1
        scope = self.stack[-1].scope
        j = i + 2 if self.is_word(i + 1, "AS") else i + 1
        kind, value = self.at(j)
        if kind in _WORDS and not (kind == "ident" and value in _NOT_ALIAS):
            self.register(scope, value, None)
            return j + 1
        return j

    # -- words

    def register(self, scope: _Scope, key: str, table: str | None) -> None:
        scope.items[key] = table
        scope.joined_to, scope.last = scope.last, key
        scope.expect = False

    def word(self, i: int) -> int:
        scope = self.stack[-1].scope
        kind, value = self.toks[i]
        parts, j = self.chain(i)
        if scope.expect:
            if kind == "ident" and value in ("ONLY", "LATERAL"):
                return i + 1
            if not (kind == "ident" and value in _NOT_ALIAS):
                return self.item(parts, j)
            scope.expect = False
        if len(parts) > 1:
            return self.equality(i, parts, j)
        return self.keyword(i, value) if kind == "ident" else j

    def keyword(self, i: int, value: str) -> int:
        frame = self.stack[-1]
        scope = frame.scope
        if value == "USING":
            return self.using(i)
        if not frame.flat:  # EXTRACT(YEAR FROM d), TRIM(BOTH ' ' FROM x), OVER (ORDER BY ..)
            return i + 1
        if value in _SET_OPERATORS:
            self.next_branch(frame)
            return i + 1
        if value == "SET":
            scope.in_set = True
        elif value in _END_OF_SET:
            scope.in_set = False
        if value in ("FROM", "JOIN"):
            scope.in_from = scope.expect = True
        elif value == "UPDATE" and not self.is_word(i - 1, "FOR"):  # ``FOR UPDATE OF o.X`` names no table
            scope.in_from, scope.expect = False, True
        elif value == "MERGE" and self.is_word(i + 1, "INTO"):
            scope.in_from, scope.expect = False, True
            return i + 2
        elif value in _CLAUSE_END:
            scope.in_from = False
        return i + 1

    def item(self, parts: list[str], j: int) -> int:
        """A ``FROM``/``JOIN`` item whose name is ``parts``, then its alias; ``j`` is the index after the name."""
        scope = self.stack[-1].scope
        if self.is_symbol(j, "@") and self.at(j + 1)[0] in _WORDS:  # a database link: ORDINI@LNK o
            j = self.chain(j + 1)[1]
        if self.is_symbol(j, "("):  # a table function
            scope.expect = False
            return j
        k = j + 1 if self.is_word(j, "AS") else j
        kind, value = self.at(k)
        alias = None
        if kind in _WORDS and not (kind == "ident" and value in _NOT_ALIAS):
            alias, k = value, k + 1
        table = parts[-1]
        is_cte = len(parts) == 1 and table in self.ctes
        self.register(scope, alias or table, None if is_cte else table)
        return k

    def using(self, i: int) -> int:
        """``JOIN b USING (c, ..)``, or the table that follows ``MERGE INTO t USING``."""
        scope = self.stack[-1].scope
        if not (self.is_symbol(i + 1, "(") and not self.is_word(i + 2, "SELECT", "WITH")):
            scope.expect = True
            return i + 1
        j = i + 2
        while self.at(j)[0] in _WORDS or self.is_symbol(j, ","):
            column = self.at(j)[1]
            if self.at(j)[0] in _WORDS and scope.joined_to is not None and scope.last is not None:
                self.pairs.append((scope, scope.joined_to, column, scope.last, column))
            j += 1
        return j + 1 if self.is_symbol(j, ")") else j

    def equality(self, i: int, parts: list[str], j: int) -> int:
        """``a.x = b.y`` where ``i`` is the first word of the left name and ``j`` the index after it."""
        before = self.at(i - 1)
        sign = self.after_outer_join_mark(j)
        if self.stack[-1].scope.in_set or not self.is_symbol(sign, "=") or (before[0] == "symbol" and before[1] in _OPERATORS):
            return j
        if self.at(sign + 1)[0] not in _WORDS:
            return j
        right, end = self.chain(sign + 1)
        after = self.at(self.after_outer_join_mark(end))
        if len(right) > 1 and not (after[0] == "symbol" and (after[1] in _OPERATORS or after[1] == "(")):
            self.pairs.append((self.stack[-1].scope, parts[-2], parts[-1], right[-2], right[-1]))
            return end
        return j


def _lookup(scope: _Scope | None, name: str) -> tuple[_Scope, str | None] | None:
    while scope is not None:
        if name in scope.items:
            return scope, scope.items[name]
        scope = scope.parent
    return None


def sql_joins(statement: str) -> list[tuple[str, str, str, str]]:
    """``(table_a, col_a, table_b, col_b)`` for each equality between columns of two different elements of the query,
    in the order they are written (module docstring for the rules). Comments and string literals are ignored."""
    masked = mask_sql(statement)
    toks = [(tok.kind, tok.value.upper() if tok.kind in _WORDS else tok.value) for tok in tokenize(masked)]
    found: list[tuple[str, str, str, str]] = []
    for scope, qualifier_a, col_a, qualifier_b, col_b in _Reader(toks, _cte_names(masked)).run():
        a, b = _lookup(scope, qualifier_a), _lookup(scope, qualifier_b)
        if a is None or b is None or a[1] is None or b[1] is None:
            continue
        if qualifier_a == qualifier_b:  # two columns of one element
            continue
        found.append((a[1], col_a, b[1], col_b))
    return found


@dataclass(frozen=True, order=True)
class JoinEvidence:
    """One equality of two columns in the code, as written, with the place of its statement (``line`` is the line of the
    statement, as phase 3 anchors it)."""

    table_a: str
    col_a: str
    table_b: str
    col_b: str
    repo: str
    path: str
    line: int


def code_joins(
    statements: Iterable[SqlStatement], plsql: Iterable[tuple[str, str, int, str]]
) -> list[JoinEvidence]:
    """The joins of the Java ``statements`` and of the PL/SQL ones (``PlsqlResult.statements``: ``(repo, path, line,
    text)``), each once per place, sorted by (names, repo, path, line)."""
    found = {
        JoinEvidence(*join, s.repo, s.path, s.line) for s in statements for join in sql_joins(s.text)
    }
    found.update(
        JoinEvidence(*join, repo, path, line) for repo, path, line, text in plsql for join in sql_joins(text)
    )
    return sorted(found)
