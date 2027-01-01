"""Column-to-field mappings read from ``ResultSet`` code (plan 04a, Task 10; DP04a-12, R04a-114).

In a method body, ``<recv>.set<F>(..)`` is a mapping when its ONE argument (no comma at the top level of its parentheses)
holds ONE source of a column: a single ``<rs>.get<X>("<COL>")`` (``X`` a JDBC type; the getter may be wrapped in calls:
``nonNullo(rs.getBigDecimal("COL"))``) or a local variable that was initialized from one (``BigDecimal v =
rs.getBigDecimal("COL"); .. x.setF(v ..)``, up to the next assignment of the variable). Two sources in one argument, a numeric
index, a name that is not a literal, a getter that is no JDBC one (``getParameter``) give nothing; a setter with two
arguments is a bind (``ps.setString(1, rs.getString("COL"))``), not a bean setter. The type of ``<recv>`` is the one of its
nearest declaration above (``<Type> <recv> = ..``), else the one of a parameter of the method, and it must be a class of the
repo: a receiver of any other type (``Calendar``, ``PreparedStatement``, ``Statement``) gives nothing. ``line`` is the line of
the literal. ``code_field`` is the setter name without ``set``, decapitalized as a bean property is (``setURL`` is ``URL``).

The table of a column is the only table of the schema that has it; else the only one among those the class that holds the
method reads or writes (the tables of its statements: ``src`` ``M:<fqn>#..`` or ``T:<fqn>``); else the column is ambiguous
and counted once for each literal. A column that no table of the schema has (an alias, a computed column, a column that a
partial DDL lacks) gives no row and is counted once for each literal in ``unresolved``.

Known limits (each is pinned by a test): the literal is the column name, the ``SELECT`` list is not read, so an alias that is
the name of another column of the schema (``SELECT RAG_SOC AS NOTE`` .. ``getString("NOTE")``) gives that column, a ``different``
row that is false; the receiver of the getter is not checked to be a ``ResultSet`` (``json.getString("RAG_SOC")`` maps when the
key is a column); a receiver declared by an enhanced ``for`` (``for (Cli d : list)``), a field, ``this`` or a call is not
read; a bean setter with two arguments is not read. The reads are bounded so that the time stays linear in the size of the
file, and what is beyond a bound is not read, in silence: the generic arguments of a local of more than 200 characters
(``Holder<..>``) leave the receiver untyped; a qualified type of more than 21 names is not a type; a setter whose argument holds
more than 2000 characters is not read (it bounds the cost of setters nested in setters: ``c.setX(c.setX(..))``). In the
argument count a ``<`` opens a bracket only after a ``.`` (the generic call ``Util.<A, B>conv(..)``) or inside one: a
comparison with a comma is still two arguments.
"""
from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable

from .backend import SqlStatement
from .backend_calls import CodeIndex, LineMap
from .backend_sql import sql_uses
from .db_model import SchemaModel
from .db_orm_model import ColumnMapping, close_parens, match_of
from .java import JavaFile, JavaMethod

_NAME = r"[A-Za-z_$][\w$]*"
_JDBC = (
    "String|NString|Int|Long|Short|Byte|Boolean|Float|Double|BigDecimal|Date|Time|Timestamp|Bytes|Object|Clob|NClob|Blob|"
    "Array|Ref|URL|SQLXML|RowId|AsciiStream|BinaryStream|CharacterStream|NCharacterStream"
)
_SETTER = re.compile(rf"(?<![\w$.])(?P<recv>{_NAME})\s*\.\s*set(?P<field>[A-Z][\w$]*)\s*\(")
_GETTER = re.compile(rf"(?<![\w$.]){_NAME}\s*\.\s*get(?:{_JDBC})(?![\w$])\s*\(")
_LITERAL = re.compile(r'\s*(?P<quote>")(?P<column>[A-Za-z_][\w$#]*)"\s*\)')  # read in the text: the masked one blanks it
_NOT_TYPES = r"(?:return|throw|else|new|case|yield|assert|do|goto|package|import)"
_LOCAL = re.compile(
    rf"(?<![\w$.])(?!{_NOT_TYPES}(?![\w$]))(?P<type>{_NAME}(?:\s*\.\s*{_NAME}){{0,20}})(?:\s*<[\w$.,\s?\[\]<>&@]{{0,200}}>)?(?:\s*\[\s*\])*"
    rf"\s+(?P<name>{_NAME})\s*=(?!=)"
)
_VAR_INIT = re.compile(rf"\s*new\s+(?P<type>{_NAME}(?:\s*\.\s*{_NAME})*)")
_ASSIGN = re.compile(rf"(?<![\w$.])(?P<name>{_NAME})\s*=(?!=)")
_WORD = re.compile(rf"(?<![\w$.]){_NAME}")
_SEMICOLON = re.compile(";")
_TYPE_ARGUMENTS = re.compile(r"<[^<>]*>")
_BRACKETS = re.compile(r"[()\[\]{},>]|(?P<generic>\.\s*<)|<")
_MAX_ARGUMENT = 2000  # characters between the parentheses of a setter: the reads of one setter cost this much at most


def _bare_type(text: str) -> str:
    previous = None
    while previous != text:
        previous, text = text, _TYPE_ARGUMENTS.sub("", text)
    return re.sub(r"\s+", "", text.replace("[]", "").replace("...", ""))


def class_tables(statements: Iterable[SqlStatement]) -> dict[str, frozenset[str]]:
    """The tables each class reads or writes, from the statements of its methods and of its class-level code."""
    tables: dict[str, set[str]] = defaultdict(set)
    for statement in statements:
        owner = statement.src[2 : statement.src.index("#")] if "#" in statement.src else statement.src[2:]
        reads, writes, _ = sql_uses(statement.text)
        tables[owner].update(reads, writes)
    return {owner: frozenset(found) for owner, found in tables.items()}


def column_owners(schema: SchemaModel) -> dict[str, tuple[str, ...]]:
    owners: dict[str, list[str]] = defaultdict(list)
    for name in sorted(schema.tables):
        for column in schema.tables[name].columns:
            owners[column.name].append(name)
    return {column: tuple(found) for column, found in owners.items()}


class _Tally:
    """The getter literals (``(path, offset)``) that gave no row, for the two reasons the result counts."""

    def __init__(self) -> None:
        self.ambiguous: set[tuple[str, int]] = set()
        self.unresolved: set[tuple[str, int]] = set()


class _Locals:
    """The types and the getter sources of the local variables of one method; both are filled in ascending offsets."""

    def __init__(self) -> None:
        self._types: dict[str, tuple[list[int], list[str]]] = defaultdict(lambda: ([], []))
        self._sources: dict[str, tuple[list[int], list[tuple[int, tuple[int, str]]]]] = defaultdict(lambda: ([], []))

    def declare(self, name: str, at: int, kind: str) -> None:
        self._types[name][0].append(at)
        self._types[name][1].append(kind)

    def carry(self, name: str, begin: int, until: int, getter: tuple[int, str]) -> None:
        """``name`` holds ``getter`` (offset of the literal, column) from ``begin`` up to ``until``."""
        self._sources[name][0].append(begin)
        self._sources[name][1].append((until, getter))

    def type_before(self, name: str, at: int) -> str | None:
        found = self._types.get(name)
        index = bisect_left(found[0], at) if found else 0
        return found[1][index - 1] if found and index else None

    def source_at(self, name: str, at: int) -> tuple[int, str] | None:
        found = self._sources.get(name)
        index = bisect_right(found[0], at) - 1 if found else -1
        return found[1][index][1] if found and index >= 0 and at < found[1][index][0] else None


def _one_argument(masked: str, start: int, end: int) -> bool:
    """Whether ``masked[start:end]`` (inside the parentheses of a call) has no comma at its top level. A ``<`` opens a bracket
    after a ``.`` (the type arguments of a generic call, ``Util.<A, B>conv(..)``) or inside one; any other ``<`` and a ``>``
    that closes none are operators."""
    stack: list[str] = []
    for mark in _BRACKETS.finditer(masked, start, end):
        kind = mark.group()[-1]
        if kind == ",":
            if not stack:
                return False
        elif kind in "([{":
            stack.append(kind)
        elif kind == "<":
            if mark.group("generic") or (stack and stack[-1] == "<"):
                stack.append(kind)
        elif kind == ">":
            if stack and stack[-1] == "<":
                stack.pop()
        else:
            while stack and stack[-1] == "<":  # type arguments that were never closed
                stack.pop()
            if stack:
                stack.pop()
    return True


class _Reader:
    """The mappings of one Java file."""

    def __init__(
        self, index: CodeIndex, file: JavaFile, owners: dict[str, tuple[str, ...]], tables: dict[str, frozenset[str]],
        repo: str, tally: _Tally,
    ) -> None:
        self.index, self.file, self.owners, self.tables, self.repo, self.tally = index, file, owners, tables, repo, tally
        self.closers = close_parens(file.masked)
        self.lines = LineMap(file.text)

    def read(self) -> list[ColumnMapping]:
        found: list[ColumnMapping] = []
        for method in self.file.methods:
            if method.body is not None:
                found.extend(self._method(method))
        return found

    def _getters(self, start: int, end: int) -> list[tuple[int, int, int, str]]:
        """``(start of the call, end of the call, offset of the literal, column)`` of each ``rs.get<X>("COL")``."""
        masked, text, getters = self.file.masked, self.file.text, []
        for call in _GETTER.finditer(masked, start, end):
            literal = _LITERAL.match(text, call.end())
            close = self.closers.get(call.end() - 1)
            if literal is not None and close is not None and close < end:
                getters.append((call.start(), close, literal.start("quote"), literal.group("column").upper()))
        return getters

    def _locals(self, start: int, end: int, getters: list[tuple[int, int, int, str]], starts: list[int]) -> _Locals:
        masked, found = self.file.masked, _Locals()
        assigned: dict[str, list[int]] = defaultdict(list)
        for assignment in _ASSIGN.finditer(masked, start, end):
            assigned[assignment.group("name")].append(assignment.start())
        semicolons = [mark.start() for mark in _SEMICOLON.finditer(masked, start, end)]
        for local in _LOCAL.finditer(masked, start, end):
            name, kind = local.group("name"), local.group("type")
            if kind == "var":
                init = _VAR_INIT.match(masked, local.end())
                kind = init.group("type") if init is not None else ""
            if kind:
                found.declare(name, local.start(), re.sub(r"\s+", "", kind))
            following = bisect_left(semicolons, local.end())  # the end of the statement, not a scan of the text for it
            semicolon = semicolons[following] if following < len(semicolons) else end
            inside = getters[bisect_left(starts, local.end()) : bisect_left(starts, semicolon)]
            if len(inside) == 1:
                later = bisect_right(assigned[name], local.end())
                found.carry(name, local.end(), assigned[name][later] if later < len(assigned[name]) else end, (inside[0][2], inside[0][3]))
        return found

    def _method(self, method: JavaMethod) -> list[ColumnMapping]:
        assert method.body is not None
        start, end = method.body[0], method.body[1] + 1
        getters = self._getters(start, end)
        if not getters:
            return []
        starts = [getter[0] for getter in getters]
        scope = self._locals(start, end, getters, starts)
        params = {name: kind for kind, name in method.params if name}
        found: list[ColumnMapping] = []
        for setter in _SETTER.finditer(self.file.masked, start, end):
            close = self.closers.get(setter.end() - 1)
            if close is None or close >= end or close - setter.end() > _MAX_ARGUMENT:
                continue
            literal = self._single_source(setter, close, getters, starts, scope)
            if literal is None or not _one_argument(self.file.masked, setter.end(), close):
                continue
            recv = setter.group("recv")
            kind = scope.type_before(recv, setter.start()) or params.get(recv)
            fqn = self.index.resolve_type(_bare_type(kind), self.file, method.type_fqn) if kind else None
            mapping = self._mapping(method, fqn, setter.group("field"), literal) if fqn is not None else None
            if mapping is not None:
                found.append(mapping)
        return found

    def _single_source(self, setter: re.Match[str], close: int, getters, starts, scope: _Locals) -> tuple[int, str] | None:
        inside = getters[bisect_left(starts, setter.end()) : bisect_left(starts, close)]
        direct = [(getter[2], getter[3]) for getter in inside if getter[1] < close]
        carried = []
        for word in dict.fromkeys(name.group() for name in _WORD.finditer(self.file.masked, setter.end(), close)):
            source = scope.source_at(word, setter.start())
            if source is not None:
                carried.append(source)
        found = direct + carried
        return found[0] if len(found) == 1 else None

    def _mapping(self, method: JavaMethod, fqn: str, field: str, literal: tuple[int, str]) -> ColumnMapping | None:
        offset, column = literal
        owners = self.owners.get(column, ())
        if not owners:
            self.tally.unresolved.add((self.file.path, offset))
            return None
        if len(owners) == 1:
            table = owners[0]
        else:
            read = self.tables.get(method.type_fqn, frozenset())
            among = [name for name in owners if name in read]
            if len(among) != 1:
                self.tally.ambiguous.add((self.file.path, offset))
                return None
            table = among[0]
        code_field = field if len(field) > 1 and field[1].isupper() else field[0].lower() + field[1:]
        return ColumnMapping(
            table, column, fqn, code_field, match_of(column, code_field), "resultset", self.repo, self.file.path,
            self.lines.line(offset),
        )


def read_resultset(
    files: list[JavaFile], index: CodeIndex, schema: SchemaModel, statements: list[SqlStatement], repo: str
) -> tuple[list[ColumnMapping], int, int]:
    """The ``ResultSet`` mappings of ``files``, the number of getter literals whose table is ambiguous and the number
    whose column no table of the schema has."""
    owners, tables, tally = column_owners(schema), class_tables(statements), _Tally()
    found: list[ColumnMapping] = []
    for file in files:
        if file.methods and "get" in file.text:
            found.extend(_Reader(index, file, owners, tables, repo, tally).read())
    return found, len(tally.ambiguous), len(tally.unresolved)
