"""The schema declared by the DDL files of the repositories (plan 04a: DP04a-3, DP04a-4, DP04a-5).

:func:`parse_ddl` replays the DDL files in order of ``(repo, path)``: ``CREATE`` (a repeated one wins, and is listed in
``duplicates``), ``ALTER`` and ``DROP`` apply in that order. ``COMMENT``, indexes, ``GRANT`` and the seed counts apply
after every ``CREATE`` of every file has been replayed, so a script that sorts before the tables does not lose its
grants; a ``GRANT`` or a ``COMMENT`` whose target is no known table or view (a sequence, a package) never creates a table
and is counted in ``ignored``. Names are normalized as ``TBL:`` ids are: no schema prefix, upper case; the same name
declared with two different schema or spelling pairs (``OFAPP.CLIENTI`` and ``OFOWNER.CLIENTI``, ``"Clienti"`` and
``CLIENTI``) is one table (the last wins) and one entry of ``collisions``.

* A file whose role is ``data`` contributes only the number of its ``INSERT INTO <t>`` statements (``seed_counts``,
  one per statement, never per row or value, and a value is never read); its ``CREATE``, ``ALTER`` and ``DROP``
  statements and its problems are counted in ``ignored`` and nowhere else, so the report shows that a folder named
  ``data`` held DDL.
* ``DdlResult.statements`` holds only the PL/SQL units (the input of the routine reader) of the other files; a unit whose
  body is PostgreSQL or SQL Server is a problem and is not in the list. ``problems`` are those of the non-data files.
* ``comment_blocks[T]`` is the text of the run of ``--`` lines that ends right above the ``CREATE TABLE T`` and its first
  line; the module returns it for the ``comment-mention`` signal and nothing writes it to a file.
* ``ignored`` counts what the module did not use, by keyword: a statement of an unknown kind, an ``INSERT`` in a DDL file,
  an ``ALTER TABLE`` action it does not apply (``ALTER TABLE MODIFY``), an object it could not read.
* Free text (``COMMENT ON``, ``DEFAULT``, ``CHECK``, the text of an index expression) is redacted; the user and the
  password of a database link are never read; ``repr`` of the result holds no file text and no statement text.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any

from .db_ddl_draft import Draft, apply_op, freeze
from .db_ddl_objects import (
    CommentDef,
    GrantDef,
    IndexDef,
    parse_comment,
    parse_grant,
    parse_index,
    parse_link,
    parse_sequence,
    parse_synonym,
    parse_view,
)
from .db_ddl_table import parse_alter_table, parse_create_table
from .db_model import Index, SchemaModel
from .db_sql import (
    UNIT_KEYWORDS,
    Problem,
    QName,
    Statement,
    Token,
    body_not_read,
    header_length,
    is_word,
    normalize_name,
    read_qname,
    skip_if_exists,
    split_statements,
    tokenize,
    tokens,
)

__all__ = ["DdlFile", "DdlResult", "normalize_name", "parse_ddl"]

_PLAIN_COLUMN = re.compile(r"[A-Z_][A-Z0-9_$#]*")
_INSERT_PREFIX = 160


@dataclass(frozen=True)
class DdlFile:
    """A file of the repositories read for its DDL; ``text`` is LF-normalized and is not part of ``repr``."""

    repo: str
    path: str
    text: str = field(repr=False)
    role: str


@dataclass(frozen=True)
class DdlResult:
    schema: SchemaModel
    comment_blocks: dict[str, tuple[str, int]] = field(repr=False)
    statements: list[tuple[DdlFile, Statement]]
    problems: list[tuple[DdlFile, Problem]]
    ignored: dict[str, int]
    seed_counts: dict[str, int] = field(default_factory=dict)


class _Replay:
    """The state of one ``parse_ddl`` run."""

    def __init__(self) -> None:
        self.drafts: dict[str, Draft] = {}
        self.spellings: dict[str, set[tuple[str, str]]] = {}
        self.views: dict[str, tuple[str, ...]] = {}
        self.sequences: dict[str, None] = {}
        self.synonyms: dict[str, str] = {}
        self.links: dict[str, None] = {}
        self.duplicates: list[dict[str, Any]] = []
        self.blocks: dict[str, tuple[str, int]] = {}
        self.units: list[tuple[DdlFile, Statement]] = []
        self.problems: list[tuple[DdlFile, Problem]] = []
        self.ignored: Counter[str] = Counter()
        self.seeds: Counter[str] = Counter()
        self.deferred: list[tuple[str, Any]] = []
        self._lines: list[str] | None = None

    # -- files ---------------------------------------------------------------------------------------------

    def read(self, file: DdlFile) -> None:
        statements, problems = split_statements(file.text)
        self._lines = None
        if file.role == "data":
            self._data(statements, problems)
            return
        self.problems.extend((file, problem) for problem in problems)
        skipped = body_not_read(problems)
        for stmt in statements:
            if stmt.keyword in UNIT_KEYWORDS:
                if stmt.start_line not in skipped:
                    self.units.append((file, stmt))
                continue
            handler = _HANDLERS.get(stmt.keyword)
            if handler is None or not handler(self, file, stmt, tokens(stmt)):
                self.ignored[stmt.keyword] += 1

    def _data(self, statements: Sequence[Statement], problems: Sequence[Problem]) -> None:
        for stmt in statements:
            if stmt.keyword == "INSERT":
                table = _insert_target(stmt)
                if table is None:
                    self.ignored["INSERT"] += 1
                else:
                    self.seeds[table] += 1
            elif stmt.keyword.split(" ")[0] in ("CREATE", "ALTER", "DROP"):
                self.ignored[stmt.keyword] += 1
        for problem in problems:
            self.ignored[f"PROBLEM: {problem.reason}"] += 1

    # -- immediate statements (replay order) ---------------------------------------------------------------

    def _register(self, draft: Draft, qname: QName, file: DdlFile, stmt: Statement) -> None:
        pair = (qname.schema_spelling, qname.name_spelling)
        known = self.spellings.setdefault(qname.name, set())
        if qname.name in self.drafts and pair in known:
            self.duplicates.append({"name": qname.name, "repo": file.repo, "path": file.path, "line": stmt.start_line})
        known.add(pair)
        self.drafts[qname.name] = draft
        self.views.pop(qname.name, None)
        self.blocks.pop(qname.name, None)

    def create_table(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        qname, i = read_qname(toks, skip_if_exists(toks, header_length(toks)))
        if qname is None:
            return False
        body = parse_create_table(stmt, toks, i)
        cons = body.constraints
        draft = Draft(
            qname.name, qname.schema, "table", list(body.columns), cons.primary_key, list(cons.unique),
            list(cons.foreign_keys), list(cons.checks), file.repo, file.path, stmt.start_line,
        )
        self._register(draft, qname, file, stmt)
        block = self._comment_block(file, stmt.start_line)
        if block is not None:
            self.blocks[qname.name] = block
        return True

    def create_view(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        view = parse_view(stmt, toks)
        if view is None:
            return False
        draft = Draft(view.name.name, view.name.schema, "view", [], None, [], [], [], file.repo, file.path, stmt.start_line)
        self._register(draft, view.name, file, stmt)
        self.views[view.name.name] = view.bases
        return True

    def create_sequence(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        qname = parse_sequence(toks)
        if qname is not None:
            self.sequences[qname.name] = None
        return qname is not None

    def create_synonym(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        found = parse_synonym(toks)
        if found is not None:
            self.synonyms[found[0]] = found[1]
        return found is not None

    def create_link(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        name = parse_link(toks)
        if name is not None:
            self.links[name] = None
        return name is not None

    def alter_table(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        qname, i = read_qname(toks, skip_if_exists(toks, header_length(toks)))
        draft = self.drafts.get(qname.name) if qname else None
        if draft is None or draft.kind != "table":
            return False
        for op in parse_alter_table(stmt, toks, i):
            if op.kind == "unsupported":
                self.ignored[f"ALTER TABLE {op.names[0]}"] += 1
            else:
                apply_op(draft, op)
        return True

    def drop(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        qname, _ = read_qname(toks, skip_if_exists(toks, header_length(toks)))
        if qname is None:
            return False
        keyword = stmt.keyword
        if keyword in ("DROP TABLE", "DROP VIEW", "DROP MATERIALIZED VIEW"):
            found = self.drafts.pop(qname.name, None)
            self.spellings.pop(qname.name, None)
            self.views.pop(qname.name, None)
            self.blocks.pop(qname.name, None)
            return found is not None
        containers = {"DROP SEQUENCE": self.sequences, "DROP SYNONYM": self.synonyms, "DROP DATABASE LINK": self.links}
        target = containers.get(keyword)
        key = ".".join(qname.parts) if keyword == "DROP DATABASE LINK" else qname.name
        return target is not None and target.pop(key, False) is not False

    # -- deferred statements -------------------------------------------------------------------------------

    def defer_index(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        found = parse_index(stmt, toks)
        if found is not None:
            self.deferred.append((stmt.keyword, found))
        return found is not None

    def defer_drop_index(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        qname, _ = read_qname(toks, skip_if_exists(toks, header_length(toks)))
        if qname is not None:
            self.deferred.append((stmt.keyword, qname.name))
        return qname is not None

    def defer_comment(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        found = parse_comment(stmt, toks)
        if found is not None:
            self.deferred.append((stmt.keyword, found))
        return found is not None

    def defer_grant(self, file: DdlFile, stmt: Statement, toks: list[Token]) -> bool:
        found = parse_grant(toks)
        if found is not None:
            self.deferred.append((stmt.keyword, found))
        return found is not None

    def apply_deferred(self) -> None:
        for keyword, item in self.deferred:
            if keyword == "CREATE INDEX":
                done = self._add_index(item)
            elif keyword == "DROP INDEX":
                done = self._drop_index(item)
            elif keyword == "COMMENT":
                done = self._comment(item)
            else:
                done = self._grant(item)
            if not done:
                self.ignored[keyword] += 1

    def _add_index(self, item: IndexDef) -> bool:
        draft = self.drafts.get(item.table)
        if draft is None or draft.kind != "table":
            return False
        known = {column.name for column in draft.columns}
        if known and any(c not in known and _PLAIN_COLUMN.fullmatch(c) for c in item.columns):
            return False  # an index on a column that was dropped, or never declared
        draft.indexes.append(Index(item.name, item.columns, item.unique, item.line))
        return True

    def _drop_index(self, name: str) -> bool:
        for draft in self.drafts.values():
            kept = [index for index in draft.indexes if index.name != name]
            if len(kept) != len(draft.indexes):
                draft.indexes[:] = kept
                return True
        return False

    def _comment(self, item: CommentDef) -> bool:
        draft = self.drafts.get(item.table)
        if draft is None:
            return False
        if item.column is None:
            draft.comment = item.text
            return True
        for position, column in enumerate(draft.columns):
            if column.name == item.column:
                draft.columns[position] = replace(column, comment=item.text)
                return True
        return False

    def _grant(self, item: GrantDef) -> bool:
        draft = self.drafts.get(item.table)
        if draft is None:
            return False
        for grantee in item.grantees:
            held = draft.grants.setdefault(grantee, [])
            held.extend(p for p in item.privileges if p not in held)
        return True

    def _comment_block(self, file: DdlFile, start_line: int) -> tuple[str, int] | None:
        if self._lines is None:
            self._lines = file.text.split("\n")
        last = start_line - 1
        first = last
        while first >= 1 and self._lines[first - 1].lstrip().startswith("--"):
            first -= 1
        first += 1
        return None if first > last else ("\n".join(self._lines[first - 1 : last]), first)

    # -- result --------------------------------------------------------------------------------------------

    def freeze(self) -> SchemaModel:
        tables = {name: freeze(self.drafts[name], self.drafts, self.seeds.get(name, 0)) for name in sorted(self.drafts)}
        collisions = [
            {"name": name, "schemas": sorted(schema for schema, _ in pairs)}
            for name, pairs in sorted(self.spellings.items())
            if len(pairs) > 1
        ]
        return SchemaModel(
            tables=tables,
            views=dict(sorted(self.views.items())),
            sequences=tuple(sorted(self.sequences)),
            synonyms=tuple(sorted(self.synonyms.items())),
            links=tuple(sorted(self.links)),
            collisions=collisions,
            duplicates=self.duplicates,
        )

_NAME = r'(?:"[^"\n]+"|\[[^\]\n]+\]|[A-Za-z_][\w$#]*)'
_INSERT_HEAD = re.compile(rf"INSERT\s+(?:ALL\s+)?INTO\s+(?P<name>{_NAME}(?:\s*\.\s*{_NAME})*)(?![\w$#.])", re.IGNORECASE)


@lru_cache(maxsize=4096)
def _normalized(raw: str) -> str:
    return normalize_name(raw)[1]


def _insert_target(stmt: Statement) -> str | None:
    """The table of ``INSERT [ALL] INTO t``: only the head of the statement is read, never a value."""
    head = stmt.text[:_INSERT_PREFIX]
    found = _INSERT_HEAD.match(head)
    if found is not None:
        return _normalized(found.group("name"))
    toks = tokenize(head, stmt.start_line)  # a hint or a comment between the words
    i = 1 + (1 if is_word(toks[1] if len(toks) > 1 else None, "ALL") else 0)
    if not is_word(toks[i] if i < len(toks) else None, "INTO"):
        return None
    qname, _ = read_qname(toks, i + 1)
    return None if qname is None else qname.name


_HANDLERS = {
    "CREATE TABLE": _Replay.create_table,
    "CREATE VIEW": _Replay.create_view,
    "CREATE MATERIALIZED VIEW": _Replay.create_view,
    "CREATE SEQUENCE": _Replay.create_sequence,
    "CREATE SYNONYM": _Replay.create_synonym,
    "CREATE DATABASE LINK": _Replay.create_link,
    "ALTER TABLE": _Replay.alter_table,
    "DROP TABLE": _Replay.drop,
    "DROP VIEW": _Replay.drop,
    "DROP MATERIALIZED VIEW": _Replay.drop,
    "DROP SEQUENCE": _Replay.drop,
    "DROP SYNONYM": _Replay.drop,
    "DROP DATABASE LINK": _Replay.drop,
    "CREATE INDEX": _Replay.defer_index,
    "DROP INDEX": _Replay.defer_drop_index,
    "COMMENT": _Replay.defer_comment,
    "GRANT": _Replay.defer_grant,
}


def parse_ddl(files: Sequence[DdlFile]) -> DdlResult:
    """Replay ``files`` in order of ``(repo, path)`` and return the schema they declare (module docstring)."""
    replay = _Replay()
    for file in sorted(files, key=lambda item: (item.repo, item.path)):
        replay.read(file)
    replay.apply_deferred()
    return DdlResult(
        schema=replay.freeze(),
        comment_blocks=dict(sorted(replay.blocks.items())),
        statements=replay.units,
        problems=replay.problems,
        ignored=dict(sorted(replay.ignored.items())),
        seed_counts=dict(sorted(replay.seeds.items())),
    )
