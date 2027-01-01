"""JPA (``javax`` or ``jakarta``): entities, column mappings and foreign keys read from the annotations (plan 04a, Task 10).

* An entity is a type with ``@Entity`` and ``@Table(name = ..[, schema = ..])``; without ``@Table`` (or without a ``name``)
  it gives no row at all. The annotation is JPA when it is written with the ``javax.persistence`` / ``jakarta.persistence``
  package or the file imports it from there (an ``Entity`` of another library is none).
* The annotations of a field are read from the MASKED text (a comment is no annotation) between the end of the previous
  member and the name of the field; the strings they hold are read from the text, at the same offsets.
  ``@Column(name = "X")`` is a mapping (``code_type`` is the entity, ``code_field`` the field).
* ``@ManyToOne`` / ``@OneToOne`` with ``@JoinColumn`` (or ``@JoinColumns``), on a field whose type is an entity of the repo,
  is a relation from the table of the owner to the table of that entity; the parent columns are the ``referencedColumnName``
  of every join column, else the primary key of the parent table in the schema. ``@JoinTable`` gives two relations (the join
  table to the owner, the join table to the entity of the generic argument of the field). ``@OneToMany(mappedBy = ..)`` is
  not read, nor is the mapping of a superclass.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import NamedTuple

from .backend_calls import CodeIndex, LineMap
from .db_model import SchemaModel
from .db_orm_model import ColumnMapping, OrmRelation, close_parens, match_of, normalize_name, parent_columns
from .java import JavaField, JavaFile, JavaType

_NAME = r"[A-Za-z_$][\w$]*"
_AT = re.compile(rf"@\s*(?!interface(?![\w$]))(?P<name>{_NAME}(?:\s*\.\s*{_NAME})*)")
_OPEN = re.compile(r"\s*\(")
_KEY = re.compile(rf"\s*(?P<key>{_NAME})\s*=(?!=)")  # no blank after the `=`: ``masked`` blanks a literal that follows
_SEPARATORS = re.compile(r"[(){}\[\],]")
_STRING = re.compile(r'\s*"(?P<text>(?:[^"\\\n]|\\.)*)"\s*', re.DOTALL)
_GENERIC_ARGUMENT = re.compile(r"([\w$.]{1,200})\s{0,200}>\s{0,200}$")  # bounded: a long run must not be scanned again and again
_JPA_PACKAGES = ("javax.persistence", "jakarta.persistence")
_RELATION_ANNOTATIONS = frozenset({"ManyToOne", "OneToOne"})


class _Annotation(NamedTuple):
    name: str
    qualifier: str
    args: dict[str, tuple[int, int]]  # argument name -> (start, end) of its value in the text; ``value`` when unnamed
    start: int
    end: int


class JpaScan(NamedTuple):
    entities: dict[str, str]
    mappings: list[ColumnMapping]
    relations: list[OrmRelation]
    files: int  # the Java files with an @Entity of JPA, whether or not it names a table


def _arguments(masked: str, open_at: int, close_at: int) -> dict[str, tuple[int, int]]:
    args: dict[str, tuple[int, int]] = {}
    depth, begin = 0, open_at + 1

    def piece(start: int, stop: int) -> None:
        if not masked[start:stop].strip():
            return
        keyed = _KEY.match(masked, start, stop)
        args.setdefault(keyed.group("key") if keyed else "value", (keyed.end() if keyed else start, stop))

    for found in _SEPARATORS.finditer(masked, open_at + 1, close_at):
        mark = found.group()
        if mark in "({[":
            depth += 1
        elif mark in ")}]":
            depth -= 1
        elif depth == 0:
            piece(begin, found.start())
            begin = found.end()
    piece(begin, close_at)
    return args


def _annotations(masked: str, closers: dict[int, int], start: int, end: int) -> list[_Annotation]:
    """The annotations of ``masked[start:end]`` that are not inside another one's arguments, in order."""
    found: list[_Annotation] = []
    cursor = start
    while True:
        at = _AT.search(masked, cursor, end)
        if at is None:
            return found
        parts = re.sub(r"\s+", "", at.group("name")).rsplit(".", 1)
        name, qualifier = parts[-1], (parts[0] if len(parts) == 2 else "")
        cursor, args = at.end(), {}
        opening = _OPEN.match(masked, at.end(), end)
        if opening is not None:
            close = closers.get(opening.end() - 1)
            if close is not None and close < end:
                args, cursor = _arguments(masked, opening.end() - 1, close), close + 1
        found.append(_Annotation(name, qualifier, args, at.start(), cursor))


def _string(text: str, span: tuple[int, int] | None) -> str | None:
    if span is None:
        return None
    literal = _STRING.fullmatch(text, span[0], span[1])
    return literal.group("text") if literal is not None else None


def _named(text: str, annotation: _Annotation) -> str | None:
    value = _string(text, annotation.args.get("name"))
    return (normalize_name(value) or None) if value else None  # a name of blanks or quotes is no name


class _FileReader:
    def __init__(self, file: JavaFile, index: CodeIndex, schema: SchemaModel, entities: dict[str, str], repo: str) -> None:
        self.file, self.index, self.schema, self.entities, self.repo = file, index, schema, entities, repo
        self.closers = close_parens(file.masked)
        self.lines = LineMap(file.text)
        imported = [name for name in file.imports if not name.startswith("static ")]
        self.star = any(f"{package}.*" in imported for package in _JPA_PACKAGES)
        self.names = {
            name.rsplit(".", 1)[1] for name in imported if name.rsplit(".", 1)[0] in _JPA_PACKAGES and not name.endswith("*")
        }

    def is_jpa(self, annotation: _Annotation) -> bool:
        if annotation.qualifier:
            return annotation.qualifier in _JPA_PACKAGES
        return self.star or annotation.name in self.names

    def _region(self, line_start: int, header: re.Pattern[str]) -> list[_Annotation]:
        masked = self.file.masked
        begin = self.lines.offset(line_start)
        found = header.search(masked, begin)
        return _annotations(masked, self.closers, begin, found.start() if found else begin)

    def type_annotations(self, jtype: JavaType) -> list[_Annotation]:
        header = re.compile(rf"(?<![\w$.])(?:class|interface|enum|record)\s+{re.escape(jtype.name)}(?![\w$])")
        return [a for a in self._region(jtype.line_start, header) if self.is_jpa(a)]

    def field_annotations(self, member: JavaField) -> list[_Annotation]:
        masked = self.file.masked
        line_start, line_end = self.lines.offset(member.line), self.lines.offset(member.line + 1)
        names = list(re.finditer(rf"(?<![\w$.]){re.escape(member.name)}(?![\w$])\s*(?:[=;,\[]|\Z)", masked[line_start:line_end]))
        if not names:
            return []
        at, depth = line_start + names[-1].start(), 0  # the last one: an annotation of the line may have an argument of that name
        begin = at
        while begin > 0:
            begin -= 1
            mark = masked[begin]
            if mark == ")":
                depth += 1
            elif mark == "(":
                depth -= 1
            elif depth <= 0 and mark in ";{}":
                begin += 1
                break
        return [a for a in _annotations(masked, self.closers, begin, at) if self.is_jpa(a)]

    def table_of(self, jtype: JavaType) -> tuple[str | None, bool]:
        """``(table, is an entity)`` of a type: the table is ``None`` when the entity names none."""
        annotations = self.type_annotations(jtype)
        if not any(a.name == "Entity" for a in annotations):
            return None, False
        tables = [_named(self.file.text, a) for a in annotations if a.name == "Table"]
        return (tables[0] if tables else None), True

    def _join_columns(self, annotations: list[_Annotation], span: tuple[int, int] | None = None) -> list[_Annotation]:
        masked = self.file.masked
        if span is not None:
            return [a for a in _annotations(masked, self.closers, span[0], span[1]) if a.name == "JoinColumn"]
        found: list[_Annotation] = []
        for annotation in annotations:
            if annotation.name == "JoinColumn":
                found.append(annotation)
            elif annotation.name == "JoinColumns" and "value" in annotation.args:
                found.extend(self._join_columns([], annotation.args["value"]))
        return found

    def _foreign_key(self, table: str, joins: list[_Annotation], parent: str, member: JavaField) -> OrmRelation | None:
        names = [_named(self.file.text, join) for join in joins]
        if not joins or None in names:
            return None
        referenced = [_string(self.file.text, join.args.get("referencedColumnName")) for join in joins]
        explicit = tuple(normalize_name(r) for r in referenced if r)  # a partial list is shorter: the key stands in
        columns = tuple(n for n in names if n)
        return OrmRelation(
            table, columns, parent, parent_columns(self.schema, parent, explicit, len(columns)), self.repo, self.file.path,
            member.line, "jpa",
        )

    def _target(self, text: str, jtype: JavaType) -> str | None:
        fqn = self.index.resolve_type(text, self.file, jtype.fqn)
        return self.entities.get(fqn) if fqn is not None else None

    def relations(self, jtype: JavaType, table: str, member: JavaField, annotations: list[_Annotation]) -> list[OrmRelation]:
        names = {a.name for a in annotations}
        found: list[OrmRelation | None] = []
        if names & _RELATION_ANNOTATIONS:
            parent = self._target(member.field_type, jtype)
            if parent is not None:
                found.append(self._foreign_key(table, self._join_columns(annotations), parent, member))
        for join_table in (a for a in annotations if a.name == "JoinTable"):
            joined = _named(self.file.text, join_table)
            if joined is None:
                continue
            owner = self._join_columns([], join_table.args.get("joinColumns"))
            found.append(self._foreign_key(joined, owner, table, member))
            argument = _GENERIC_ARGUMENT.search(member.field_type)
            parent = self._target(argument.group(1), jtype) if argument else None
            if parent is not None:
                found.append(self._foreign_key(joined, self._join_columns([], join_table.args.get("inverseJoinColumns")), parent, member))
        return [relation for relation in found if relation is not None]


def read_jpa(files: list[JavaFile], index: CodeIndex, schema: SchemaModel, repo: str) -> JpaScan:
    """The entities of ``files`` (qualified class name to table), their mappings and their relations."""
    readers: dict[str, _FileReader] = {}
    entities: dict[str, str] = {}
    entity_types: list[tuple[JavaFile, JavaType, str]] = []
    counted = 0
    for file in files:
        if not any(a[0].rsplit(".", 1)[-1] == "Entity" for t in file.types for a in t.annotations):
            continue
        reader = readers[file.path] = _FileReader(file, index, schema, entities, repo)
        marked = False
        for jtype in file.types:
            table, is_entity = reader.table_of(jtype)
            marked = marked or is_entity
            if table is not None:
                entities.setdefault(jtype.fqn, table)
                entity_types.append((file, jtype, table))
        counted += marked
    mappings: list[ColumnMapping] = []
    relations: list[OrmRelation] = []
    fields_of: dict[str, list[JavaField]] = defaultdict(list)
    for file in {file.path: file for file, _, _ in entity_types}.values():
        for member in file.fields:
            fields_of[member.type_fqn].append(member)
    for file, jtype, table in entity_types:
        reader = readers[file.path]
        for member in fields_of.get(jtype.fqn, ()):
            annotations = reader.field_annotations(member)
            for column in (a for a in annotations if a.name == "Column"):
                name = _named(file.text, column)
                if name:
                    mappings.append(
                        ColumnMapping(table, name, jtype.fqn, member.name, match_of(name, member.name), "jpa", repo, file.path, member.line)
                    )
            relations.extend(reader.relations(jtype, table, member, annotations))
    return JpaScan(entities, mappings, relations, counted)
