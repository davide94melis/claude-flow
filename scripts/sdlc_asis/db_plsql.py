"""PL/SQL routines of phase 2: the tables each one touches with the verb, and the routines it calls (plan 04a, Task 7).

``parse_plsql`` reads the PL/SQL units that ``db_ddl.parse_ddl`` returns (``DdlResult.statements``):

* the routines are those of a ``PACKAGE BODY`` and the stand-alone ``CREATE PROCEDURE|FUNCTION``; a package specification
  gives none. Their id is ``M:<PKG>.<ROUTINE>`` (``M:<ROUTINE>`` outside a package), the id that phase 3 gives to the stored
  routine a Java ``{call ..}`` names. An overload has one id, with the lines of the first. ``loc`` of a routine node is
  ``end_line - line + 1`` (physical lines, as for the Java methods). A trigger, a ``TYPE BODY`` and an anonymous block are
  not read, and each gives a ``Problem`` (never a silence); so does a package initialization block.
* the SQL of a routine is cut into the statements that begin at a ``SELECT``, ``INSERT``, ``UPDATE``, ``DELETE`` or ``MERGE``
  (the first of them in a ``;`` chunk, and each ``INSERT``/``UPDATE``/``DELETE``/``MERGE`` after it).
  The line of a statement, and of every access it gives, is the line of that verb, the "start of the statement"
  convention of the Java string literals; not the line of ``BEGIN`` and not the one of the ``FROM``. The text of a
  statement is the masked text (comments and literals blank, blanks collapsed), so it carries no data of the customer.
  The verbs come from ``backend_sql.sql_verbs``.
* a call is ``NAME(`` against the routines of the same package body (or the stand-alone ones), or ``PKG.R(`` against
  every routine read; the search starts after the ``IS``/``AS`` of the header, so that the header of a recursive routine
  is no call. ``PKG.R(`` that finds no routine is *unresolved*, unless ``PKG`` is a variable or parameter declared in
  the routine or the package, has a system prefix (``SYS``, ``DBMS_``, ``UTL_``, ``APEX_``, ``OWA_``, ``HTP``, ``HTF``) or
  ``R`` is a collection method (``l_tab.EXTEND(1)``). A call written twice is two calls.
* ``EXECUTE IMMEDIATE``, ``DBMS_SQL.`` and ``OPEN c FOR <not a SELECT>`` are dynamic SQL: ``(routine id, line)``.
"""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from .backend_sql import sql_verbs
from .db_ddl import DdlFile
from .db_plsql_scan import Span, UnitScan, scan_unit
from .db_sql import Problem, Statement

__all__ = [
    "PROBLEM_ANONYMOUS", "PROBLEM_TRIGGER", "PROBLEM_TYPE_BODY", "PlsqlResult", "Routine", "RoutineAccess",
    "RoutineCall", "parse_plsql",
]

PROBLEM_TRIGGER = "PL/SQL unit not read: trigger"
PROBLEM_TYPE_BODY = "PL/SQL unit not read: type body"
PROBLEM_ANONYMOUS = "PL/SQL unit not read: anonymous block"
_NOT_READ = {
    "CREATE TRIGGER": PROBLEM_TRIGGER, "CREATE TYPE BODY": PROBLEM_TYPE_BODY,
    "DECLARE": PROBLEM_ANONYMOUS, "BEGIN": PROBLEM_ANONYMOUS,
}
_READ = frozenset({"CREATE PACKAGE BODY", "CREATE PROCEDURE", "CREATE FUNCTION"})
_VERBS = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE", "MERGE"})
_SPLITTING_VERBS = frozenset({"INSERT", "UPDATE", "DELETE", "MERGE"})
_COLLECTION_METHODS = frozenset("EXTEND DELETE COUNT FIRST LAST NEXT PRIOR EXISTS TRIM LIMIT".split())
_SYSTEM_PACKAGES = frozenset({"SYS", "HTP", "HTF"})
_SYSTEM_PREFIXES = ("DBMS_", "UTL_", "APEX_", "OWA_")
# A name that follows one of these words is a table, a type or a declaration, not a call: `INSERT INTO sch.t (a, b)`.
_NOT_AFTER = frozenset("INTO FROM JOIN UPDATE USING TABLE ONLY REFERENCES PROCEDURE FUNCTION CURSOR".split())
_NAMES = ("ident", "quoted")
_MAX_QUALIFIED = 3  # owner.package.routine


@dataclass(frozen=True)
class Routine:
    """``line`` is the line of the ``PROCEDURE|FUNCTION`` word, ``end_line`` the one of the ``;`` that closes it;
    ``package`` is empty for a stand-alone routine."""

    id: str
    package: str
    name: str
    kind: str  # procedure | function
    repo: str
    path: str
    line: int
    end_line: int


@dataclass(frozen=True)
class RoutineAccess:
    """What one SQL statement of a routine does to one table: a subset of ``C``, ``R``, ``U``, ``D``; ``line`` is the
    line of the statement's verb."""

    routine_id: str
    table: str
    verbs: frozenset[str]
    line: int


@dataclass(frozen=True)
class RoutineCall:
    src: str
    dst: str
    line: int


@dataclass(frozen=True)
class PlsqlResult:
    """``statements`` are ``(repo, path, line, masked text)``; ``dynamic`` is ``(routine id, line)`` and ``unresolved`` is
    ``(routine id, id of the routine called, line)``; ``problems`` are the units not read (as in ``DdlResult``)."""

    routines: list[Routine]
    accesses: list[RoutineAccess]
    calls: list[RoutineCall]
    statements: list[tuple[str, str, int, str]] = field(repr=False)
    dynamic: list[tuple[str, int]]
    unresolved: list[tuple[str, str, int]]
    problems: list[tuple[DdlFile, Problem]]


def _routine_id(package: str, name: str) -> str:
    return f"M:{package}.{name}" if package else f"M:{name}"


def _fragments(words: list[str], lo: int, hi: int) -> Iterator[tuple[int, int]]:
    """``[first, stop)`` token ranges of the SQL statements in ``words[lo:hi]``: the first verb of a ``;`` chunk starts
    one, and so does an ``INSERT``/``UPDATE``/``DELETE``/``MERGE`` that follows (``FOR r IN (SELECT ..) LOOP UPDATE ..``);
    never inside a ``MERGE``, which holds ``UPDATE`` and ``INSERT`` clauses, and never ``FOR UPDATE`` or the ``.DELETE``
    of a collection."""
    begin = -1
    verb = ""
    for k in range(lo, hi):
        word = words[k]
        if word == ";":
            if begin >= 0:
                yield begin, k
            begin, verb = -1, ""
        elif word in _VERBS and words[k - 1] != "." and not (word == "UPDATE" and words[k - 1] == "FOR"):
            if begin < 0:
                begin, verb = k, word
            elif word in _SPLITTING_VERBS and verb != "MERGE":
                yield begin, k
                begin, verb = k, word
    if begin >= 0:
        yield begin, hi


def _dynamic_lines(unit: UnitScan, lo: int, hi: int) -> Iterator[int]:
    words, toks = unit.words, unit.toks
    for k in range(lo, hi):
        word = words[k]
        if word == "EXECUTE" and words[k + 1 : k + 2] == ["IMMEDIATE"]:
            yield toks[k].line
        elif word == "DBMS_SQL" and words[k + 1 : k + 2] == ["."]:
            yield toks[k].line
        elif word == "OPEN" and words[k + 2 : k + 3] == ["FOR"] and k + 3 < hi:
            query = toks[k + 3]
            if query.kind == "string" or (query.kind in _NAMES and words[k + 3] not in ("SELECT", "WITH")):
                yield toks[k].line


def _is_system(name: str) -> bool:
    return name in _SYSTEM_PACKAGES or name.startswith(_SYSTEM_PREFIXES)


def _call_targets(unit: UnitScan, lo: int, hi: int) -> Iterator[tuple[list[str], int]]:
    """``(the parts of the name, line)`` of each ``name(`` or ``a.b(`` or ``a.b.c(`` in ``toks[lo:hi]``."""
    toks, words = unit.toks, unit.words
    k = lo
    while k < hi:
        if toks[k].kind not in _NAMES or words[k - 1] == ".":
            k += 1
            continue
        parts = [toks[k].value.upper()]
        j = k + 1
        while len(parts) < _MAX_QUALIFIED and words[j : j + 1] == ["."] and j + 1 < len(toks) and toks[j + 1].kind in _NAMES:
            parts.append(toks[j + 1].value.upper())
            j += 2
        if words[j : j + 1] == ["("] and words[k - 1] not in _NOT_AFTER:
            yield parts, toks[k].line
        k = j


def _resolve(
    parts: list[str], line: int, rid: str, package: str, declared: frozenset[str], ids: frozenset[str],
    calls: list[RoutineCall], unresolved: list[tuple[str, str, int]],
) -> None:
    *qualifiers, name = parts
    if not qualifiers:
        if name not in declared:
            target = next((c for c in (_routine_id(package, name), _routine_id("", name)) if c in ids), None)
            if target is not None:
                calls.append(RoutineCall(rid, target, line))
        return
    if name in _COLLECTION_METHODS or qualifiers[0] in declared or any(_is_system(q) for q in qualifiers):
        return
    target = _routine_id(qualifiers[-1], name)
    if target in ids:
        calls.append(RoutineCall(rid, target, line))
    else:
        unresolved.append((rid, target, line))


def _analyse(file: DdlFile, unit: UnitScan, span: Span, ids: frozenset[str], out: PlsqlResult) -> None:
    rid = _routine_id(unit.package, span.name)
    lo, hi = span.body, span.last + 1
    declared = span.declared | unit.declared
    for first, stop in _fragments(unit.words, lo, hi):
        text = " ".join(unit.masked[unit.toks[first].start : unit.toks[stop - 1].end].split())
        line = unit.toks[first].line
        out.statements.append((file.repo, file.path, line, text))
        out.accesses.extend(RoutineAccess(rid, table, verbs, line) for table, verbs in sql_verbs(text).items())
    out.dynamic.extend((rid, line) for line in _dynamic_lines(unit, lo, hi))
    for parts, line in _call_targets(unit, lo, hi):
        _resolve(parts, line, rid, unit.package, declared, ids, out.calls, out.unresolved)


def _routines_of(file: DdlFile, unit: UnitScan) -> Iterator[Routine]:
    for span in unit.spans:
        first, last = unit.toks[span.first], unit.toks[span.last]
        yield Routine(
            _routine_id(unit.package, span.name), unit.package, span.name, span.kind, file.repo, file.path,
            first.line, last.line,
        )


def parse_plsql(statements: Sequence[tuple[DdlFile, Statement]]) -> PlsqlResult:
    """The routines of the PL/SQL units ``statements``, what they access and call (module docstring for the rules).

    ``statements`` are the units of ``DdlResult.statements``; a statement that is no unit of a kind that has routines
    (a package specification, a ``CREATE TYPE``, anything else) is ignored. The result lists follow the input order.
    Every unit is scanned twice, so that a call can be resolved against the routines of the units that come after it
    without keeping the tokens of the whole codebase in memory.
    """
    out = PlsqlResult([], [], [], [], [], [], [])
    known: dict[str, Routine] = {}
    with_routines: list[tuple[DdlFile, Statement]] = []
    for file, stmt in statements:
        reason = _NOT_READ.get(stmt.keyword)
        if reason is not None:
            out.problems.append((file, Problem(stmt.start_line, reason)))
        elif stmt.keyword in _READ:
            unit = scan_unit(stmt)
            out.problems.extend((file, Problem(line, why)) for line, why in unit.problems)
            for routine in _routines_of(file, unit):
                known.setdefault(routine.id, routine)
            if unit.spans:
                with_routines.append((file, stmt))
    out.routines.extend(known.values())
    ids = frozenset(known)
    for file, stmt in with_routines:
        unit = scan_unit(stmt)
        for span in unit.spans:
            _analyse(file, unit, span, ids, out)
    return out
