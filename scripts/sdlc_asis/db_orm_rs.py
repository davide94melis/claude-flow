"""Column-to-field mappings read from ``ResultSet`` code (plan 04a, Task 10; DP04a-12).

In a method body, ``<recv>.set<F>(..)`` is a mapping when its argument holds ONE source of a column: a single
``<rs>.get<X>("<COL>")`` (``X`` a JDBC type; the getter may be wrapped in calls: ``nonNullo(rs.getBigDecimal("COL"))``)
or a local variable that was initialized from one (``BigDecimal v = rs.getBigDecimal("COL"); .. x.setF(v ..)``, up to the
next assignment of the variable). Two sources in one argument, a numeric index, a name that is not a literal, a getter
that is no JDBC one (``getParameter``) give nothing. The type of ``<recv>`` is the one of its nearest declaration above
(``<Type> <recv> = ..``), else the one of a parameter of the method; any other receiver (a field, a call, ``this``) is not
read. ``line`` is the line of the literal. ``code_field`` is the setter name without ``set``, decapitalized as a bean
property is (``setURL`` is ``URL``).

The table of a column is the only table of the schema that has it; else the only one among those the class that holds the
method reads or writes (the tables of its statements: ``src`` ``M:<fqn>#..`` or ``T:<fqn>``); else the column is ambiguous
and counted once for each literal. A column that no table of the schema has gives nothing (not even an ambiguity).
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
    rf"(?<![\w$.])(?!{_NOT_TYPES}(?![\w$]))(?P<type>{_NAME}(?:\s*\.\s*{_NAME})*)(?:\s*<[\w$.,\s?\[\]<>&@]*>)?(?:\s*\[\s*\])*"
    rf"\s+(?P<name>{_NAME})\s*=(?!=)"
)
_VAR_INIT = re.compile(rf"\s*new\s+(?P<type>{_NAME}(?:\s*\.\s*{_NAME})*)")
_ASSIGN = re.compile(rf"(?<![\w$.])(?P<name>{_NAME})\s*=(?!=)")
_WORD = re.compile(rf"(?<![\w$.]){_NAME}")
_TYPE_ARGUMENTS = re.compile(r"<[^<>]*>")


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


class _Reader:
    """The mappings of one Java file."""

    def __init__(
        self, index: CodeIndex, file: JavaFile, owners: dict[str, tuple[str, ...]], tables: dict[str, frozenset[str]],
        repo: str, ambiguous: set[tuple[str, int]],
    ) -> None:
        self.index, self.file, self.owners, self.tables, self.repo, self.ambiguous = index, file, owners, tables, repo, ambiguous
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

    def _method(self, method: JavaMethod) -> list[ColumnMapping]:
        assert method.body is not None
        start, end = method.body[0], method.body[1] + 1
        masked = self.file.masked
        getters = self._getters(start, end)
        if not getters:
            return []
        starts = [getter[0] for getter in getters]
        declared: dict[str, list[tuple[int, str]]] = defaultdict(list)
        sources: dict[str, list[tuple[int, int, tuple[int, str]]]] = defaultdict(list)  # name -> (from, until, getter)
        assigned: dict[str, list[int]] = defaultdict(list)
        for assignment in _ASSIGN.finditer(masked, start, end):
            assigned[assignment.group("name")].append(assignment.start())
        for local in _LOCAL.finditer(masked, start, end):
            name, kind = local.group("name"), local.group("type")
            if kind == "var":
                init = _VAR_INIT.match(masked, local.end())
                kind = init.group("type") if init is not None else ""
            if kind:
                declared[name].append((local.start(), re.sub(r"\s+", "", kind)))
            semicolon = masked.find(";", local.end(), end)
            inside = getters[bisect_left(starts, local.end()) : bisect_left(starts, semicolon if semicolon >= 0 else end)]
            if len(inside) == 1:
                later = assigned[name][bisect_right(assigned[name], local.end()) :]
                sources[name].append((local.end(), later[0] if later else end, (inside[0][2], inside[0][3])))
        params = {name: kind for kind, name in method.params if name}
        found: list[ColumnMapping] = []
        for setter in _SETTER.finditer(masked, start, end):
            close = self.closers.get(setter.end() - 1)
            if close is None or close >= end:
                continue
            literal = self._single_source(setter, close, getters, starts, sources)
            if literal is None:
                continue
            kind = self._type_of(setter.group("recv"), setter.start(), declared, params)
            if kind is None:
                continue
            mapping = self._mapping(method, kind, setter.group("field"), literal)
            if mapping is not None:
                found.append(mapping)
        return found

    def _single_source(self, setter: re.Match[str], close: int, getters, starts, sources) -> tuple[int, str] | None:
        inside = getters[bisect_left(starts, setter.end()) : bisect_left(starts, close)]
        direct = [(getter[2], getter[3]) for getter in inside if getter[1] < close]
        carried = []
        for word in dict.fromkeys(name.group() for name in _WORD.finditer(self.file.masked, setter.end(), close)):
            for begin, until, getter in sources.get(word, ()):
                if begin <= setter.start() < until:
                    carried.append(getter)
        found = direct + carried
        return found[0] if len(found) == 1 else None

    def _type_of(self, recv: str, at: int, declared, params) -> str | None:
        places = declared.get(recv, ())
        before = [kind for offset, kind in places if offset < at]
        return before[-1] if before else params.get(recv)

    def _mapping(self, method: JavaMethod, kind: str, field: str, literal: tuple[int, str]) -> ColumnMapping | None:
        offset, column = literal
        line = self.lines.line(offset)
        owners = self.owners.get(column, ())
        if not owners:
            return None
        if len(owners) == 1:
            table = owners[0]
        else:
            read = self.tables.get(method.type_fqn, frozenset())
            among = [name for name in owners if name in read]
            if len(among) != 1:
                self.ambiguous.add((self.file.path, offset))
                return None
            table = among[0]
        bare = _bare_type(kind)
        fqn = self.index.resolve_type(bare, self.file, method.type_fqn)
        code_field = field if len(field) > 1 and field[1].isupper() else field[0].lower() + field[1:]
        return ColumnMapping(
            table, column, fqn or bare.rsplit(".", 1)[-1], code_field, match_of(column, code_field), "resultset",
            self.repo, self.file.path, line,
        )


def read_resultset(
    files: list[JavaFile], index: CodeIndex, schema: SchemaModel, statements: list[SqlStatement], repo: str
) -> tuple[list[ColumnMapping], int]:
    """The ``ResultSet`` mappings of ``files`` and the number of getter literals whose table is ambiguous."""
    owners, tables = column_owners(schema), class_tables(statements)
    ambiguous: set[tuple[str, int]] = set()
    found: list[ColumnMapping] = []
    for file in files:
        if file.methods and "get" in file.text:
            found.extend(_Reader(index, file, owners, tables, repo, ambiguous).read())
    return found, len(ambiguous)
