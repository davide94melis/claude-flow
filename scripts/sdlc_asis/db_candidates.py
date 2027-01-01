"""Phase 2, the candidate foreign keys: generated over the whole schema, pruned, scored and ordered (plan 04a, Task 12;
DP04a-6, R04a-76, R04a-77).

``candidates`` is a pure function of the schema, the comment blocks of the DDL, the joins of the code, the relations the ORM
declares and the probe results: the same input gives the same list, whatever the order of the joins.

* **Parent keys** are the columns of a primary key or of a unique constraint or index of ONE column, of numeric, character
  or ``RAW`` family (``type_family``; ``UUID`` and ``UNIQUEIDENTIFIER`` count as ``RAW``), in a table (never in a view). A
  **child** is a column of another table of the same family (a view is never one); a pair inside one table needs a strong
  signal (``orm-declared``, ``join-in-code`` or ``comment-mention``) and is never a column with itself.
* A pair is a **candidate** only with at least one of ``orm-declared``, ``join-in-code``, ``comment-mention``,
  ``name-match`` or ``name-similar`` (the others, and the probe signals, never create one), and not when the DDL already
  declares it as a foreign key. An ORM relation is a candidate whatever the family of its columns, composite ones included
  (its id lists the columns with ``+``); its columns must be in the schema.
* ``WEIGHTS`` are the weights of the table «Segnali» of the plan, in its order; the score is their sum over the signals of the
  candidate, ``signals`` follow ``SIGNALS``. A candidate with a score of 0 or less is kept (``relations.candidates.jsonl`` has
  them all) and never goes to the model. A probe result changes the score and never creates a candidate.
* Cost: the pairs of the names come from indexes (by name and by token prefix) and not from the product columns x keys; a name
  or a token that more than ``MAX_SHARED_KEYS`` parent keys of one family share says nothing and generates no pair (a strong
  signal is never capped). Time is linear in the columns, up to that constant.
* ``evidence``: the pointers of the joins and of the ORM relations, one list sorted by (repo, path, line as a number), then the
  DDL line of the child column when the DDL declares it (``ddl_schema``, the schema of the DDL before a catalog merge, tells a
  column of the export from a column of the DDL; without it only a table with source ``ddl`` has one). Nothing is read from a file.
* ``database`` is the one of the child table, else ``default_database``; two named databases that differ give no pair.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from .db_model import Column, SchemaModel, Table
from .db_relations import relation_id
from .graph import evidence_ref

if TYPE_CHECKING:
    from .db_code import JoinEvidence
    from .db_orm_model import OrmRelation
    from .db_probes import ProbeResult

__all__ = [
    "GENERIC_TOKENS", "MAX_SHARED_KEYS", "SIGNALS", "WEIGHTS", "Candidate", "candidates", "candidates_text", "in_claim_grammar",
    "name_tokens", "type_family",
]

GENERIC_TOKENS = frozenset({"COD", "CODE", "NUM", "NBR", "KEY", "REF", "SEQ", "IDX", "FLG", "FLAG"})
WEIGHTS: dict[str, int] = {
    "orm-declared": 40, "join-in-code": 30, "probe-clean": 30, "comment-mention": 20, "name-match": 20, "name-similar": 10,
    "parent-name": 10, "child-indexed": 10, "type-exact": 5, "pk-to-pk": -30, "probe-orphans": -50,
}
SIGNALS = tuple(WEIGHTS)
MAX_SHARED_KEYS = 64
_MIN_TOKEN, _PARENT_NAME_PREFIX = 3, 4

_NUMERIC = (
    "NUMBER NUMERIC DECIMAL DEC INT INTEGER SMALLINT BIGINT TINYINT MEDIUMINT FLOAT REAL DOUBLE SERIAL BIGSERIAL SMALLSERIAL "
    "BINARY_INTEGER PLS_INTEGER"
)
_CHARACTER = "VARCHAR VARCHAR2 NVARCHAR NVARCHAR2 CHAR NCHAR CHARACTER BPCHAR"
_RAW = "RAW BINARY VARBINARY UUID UNIQUEIDENTIFIER"
_FAMILY = {
    **dict.fromkeys(_NUMERIC.split(), "numeric"), **dict.fromkeys(_CHARACTER.split(), "character"), **dict.fromkeys(_RAW.split(), "raw"),
}
_BASE_TYPE = re.compile(r"[A-Z][A-Z0-9_$#]*")
_SIZE_UNIT = re.compile(r"\s+(?:BYTE|CHAR)\s*\)")
_SEPARATORS = re.compile(r"[_$#]+")
_DIGITS = re.compile(r"[0-9]+")
_WORD = re.compile(r"[A-Za-z0-9_$#]+")
_CLAIM_NAME = re.compile(r"[A-Z0-9_$#]+")  # the grammar of a table or column name in a claim (claim.schema.json)


@dataclass(frozen=True)
class Candidate:
    """A pair (child columns, parent key) that may be a foreign key; ``id`` is ``<TABLE>.<C1>[+<C2>]=<PARENT>.<K1>[+<K2>]``."""

    id: str
    table: str
    columns: tuple[str, ...]
    parent_table: str
    parent_columns: tuple[str, ...]
    database: str
    score: int
    signals: tuple[str, ...]
    evidence: tuple[str, ...]


# -- names and types -------------------------------------------------------------------------------------------------------


@lru_cache(maxsize=1 << 16)
def name_tokens(name: str) -> tuple[str, ...]:
    """The tokens of a name: split on ``_``, ``$`` and ``#``; the all-digit ones, the ones under 3 characters and the
    ``GENERIC_TOKENS`` are dropped; each token once, in order (``ORD_STORICO_2009`` gives ``ORD`` and ``STORICO``)."""
    tokens: list[str] = []
    for token in _SEPARATORS.split(name.upper()):
        if len(token) >= _MIN_TOKEN and not _DIGITS.fullmatch(token) and token not in GENERIC_TOKENS and token not in tokens:
            tokens.append(token)
    return tuple(tokens)


@lru_cache(maxsize=1 << 14)
def type_family(type_text: str) -> str | None:
    """``numeric``, ``character`` or ``raw`` by the first word of a normalized type, else ``None`` (a date has no family)."""
    found = _BASE_TYPE.match(type_text.upper())
    return _FAMILY.get(found.group()) if found else None


def _exact_type(type_text: str) -> str:
    """The type with its arguments and without a ``BYTE`` or ``CHAR`` unit: ``VARCHAR2(80 CHAR)`` is ``VARCHAR2(80)``."""
    return _SIZE_UNIT.sub(")", type_text.upper())


def _common_prefix(left: str, right: str) -> int:
    size = 0
    for one, other in zip(left, right):
        if one != other:
            break
        size += 1
    return size


def in_claim_grammar(item: Candidate) -> bool:
    """Whether every name of ``item`` can be written in a claim (``[A-Z0-9_$#]+``)."""
    names = (item.table, item.parent_table, *item.columns, *item.parent_columns)
    return all(_CLAIM_NAME.fullmatch(name) for name in names)


# -- the schema, indexed ---------------------------------------------------------------------------------------------------

_Key = tuple[str, tuple[str, ...], str, tuple[str, ...]]  # table, columns, parent table, parent columns


class _Model:
    """The tables of a schema and the index of its parent keys: by (family, name) and by (family, token prefix)."""

    def __init__(self, schema: SchemaModel) -> None:
        self.tables: dict[str, Table] = {n: t for n, t in sorted(schema.tables.items()) if t.kind == "table"}
        self.cols = {name: {column.name: column for column in table.columns} for name, table in self.tables.items()}
        self.keys = {name: self._keys_of(table, self.cols[name]) for name, table in self.tables.items()}
        self.by_name: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        self.exact: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        self.by_prefix: dict[tuple[str, str], dict[tuple[str, str], None]] = defaultdict(dict)
        for table, names in self.keys.items():
            for name in names:
                family = type_family(self.cols[table][name].type)
                self.by_name[family, name].append((table, name))
                for token in self.key_tokens(table, name):
                    self.exact[family, token].append((table, name))
                    for size in range(_MIN_TOKEN, len(token) + 1):
                        self.by_prefix[family, token[:size]][table, name] = None
        self._heads: dict[str, set[tuple[str, ...]]] = {}

    @staticmethod
    def _keys_of(table: Table, columns: Mapping[str, Column]) -> list[str]:
        found: list[str] = []
        if table.primary_key is not None and len(table.primary_key.columns) == 1:
            found.append(table.primary_key.columns[0])
        found += [item.columns[0] for item in table.unique if len(item.columns) == 1]
        found += [index.columns[0] for index in table.indexes if index.unique and len(index.columns) == 1]
        good = [name for name in found if name in columns and type_family(columns[name].type) is not None]
        return list(dict.fromkeys(good))

    @staticmethod
    def key_tokens(table: str, column: str) -> tuple[str, ...]:
        """The tokens of a key: its own, else the ones of its table when it has none (``ID`` in ``CLIENTI``)."""
        return name_tokens(column) or name_tokens(table)

    def is_key(self, table: str, column: str) -> bool:
        return column in self.keys.get(table, ())

    def heads(self, table: str) -> set[tuple[str, ...]]:
        """The leading column lists of the indexes of ``table`` that are not its single-column primary key."""
        if table not in self._heads:
            found = self.tables[table]
            key = found.primary_key.columns if found.primary_key is not None and len(found.primary_key.columns) == 1 else None
            self._heads[table] = {
                tuple(index.columns[:size]) for index in found.indexes if tuple(index.columns) != key
                for size in range(1, len(index.columns) + 1)
            }
        return self._heads[table]

    def by_names(self, family: str, name: str, tokens: Iterable[str]) -> Iterable[tuple[str, str]]:
        """The keys of ``family`` that a child column named ``name`` (with ``tokens``) may point at: the same name, or a token
        that is the prefix of a token of the key, or has a token of the key as its prefix."""
        yield from self._shared(self.by_name.get((family, name)))
        for token in tokens:
            yield from self._shared(self.by_prefix.get((family, token)))
            for size in range(_MIN_TOKEN, len(token)):
                yield from self._shared(self.exact.get((family, token[:size])))

    @staticmethod
    def _shared(bucket: Iterable[tuple[str, str]] | None) -> Iterable[tuple[str, str]]:
        return bucket if bucket is not None and len(bucket) <= MAX_SHARED_KEYS else ()  # type: ignore[arg-type]


@dataclass(slots=True)
class _Evidence:
    orm: bool = False
    join: bool = False
    comment: bool = False
    places: set[tuple[str, str, int]] | None = None  # the lines of the joins and of the ORM mappings

    def place(self, repo: str, path: str, line: int) -> None:
        if self.places is None:
            self.places = set()
        self.places.add((repo, path, line))


def _pair(pairs: dict[_Key, _Evidence], table: str, columns: tuple[str, ...], parent: str, keys: tuple[str, ...]) -> _Evidence:
    return pairs.setdefault((table, columns, parent, keys), _Evidence())


# -- where the pairs come from ---------------------------------------------------------------------------------------------


def _from_names(model: _Model, pairs: dict[_Key, _Evidence]) -> None:
    for table, found in model.tables.items():
        for column in found.columns:
            family = type_family(column.type)
            if family is None:
                continue
            for parent, key in model.by_names(family, column.name, name_tokens(column.name)):
                _pair(pairs, table, (column.name,), parent, (key,))  # a pair inside one table is judged by _signals


def _from_comments(model: _Model, blocks: Mapping[str, tuple[str, int]], pairs: dict[_Key, _Evidence]) -> None:
    for table, found in model.tables.items():
        texts = [blocks[table][0]] if table in blocks else []
        texts += [found.comment] if found.comment else []
        texts += [column.comment for column in found.columns if column.comment]
        for text in texts:
            words = {word.upper() for word in _WORD.findall(text)}
            children = [name for name in model.cols[table] if name in words]
            for parent in (word for word in words if word in model.tables):
                for key in (key for key in model.keys[parent] if key in words):
                    for child in children:
                        _pair(pairs, table, (child,), parent, (key,)).comment = True


def _from_joins(model: _Model, joins: Iterable[JoinEvidence], pairs: dict[_Key, _Evidence]) -> None:
    for join in joins:
        for table, column, parent, key in (
            (join.table_a, join.col_a, join.table_b, join.col_b), (join.table_b, join.col_b, join.table_a, join.col_a),
        ):
            if column in model.cols.get(table, ()) and model.is_key(parent, key):
                found = _pair(pairs, table, (column,), parent, (key,))
                found.join = True
                found.place(join.repo, join.path, join.line)


def _from_orm(model: _Model, relations: Iterable[OrmRelation], pairs: dict[_Key, _Evidence]) -> None:
    for relation in relations:
        columns, keys = tuple(relation.columns), tuple(relation.parent_columns)
        child, parent = model.cols.get(relation.table), model.cols.get(relation.parent_table)
        if child is None or parent is None or not columns or len(columns) != len(keys):
            continue
        if all(name in child for name in columns) and all(name in parent for name in keys):
            found = _pair(pairs, relation.table, columns, relation.parent_table, keys)
            found.orm = True
            found.place(relation.repo, relation.path, relation.line)


# -- the signals -----------------------------------------------------------------------------------------------------------


def _declared(model: _Model) -> set[_Key]:
    """The foreign keys the DDL declares; one that names no parent column points at the primary key of its parent."""
    declared: set[_Key] = set()
    for table, found in model.tables.items():
        for foreign in found.foreign_keys:
            parent = model.tables.get(foreign.parent_table)
            keys = tuple(foreign.parent_columns)
            if not keys and parent is not None and parent.primary_key is not None:
                keys = tuple(parent.primary_key.columns)
            declared.add((table, tuple(foreign.columns), foreign.parent_table, keys))
    return declared


def _similar(left: Iterable[str], right: Iterable[str]) -> bool:
    right = tuple(right)
    return any(one.startswith(other) or other.startswith(one) for one in left for other in right)


def _signals(model: _Model, key: _Key, found: _Evidence) -> set[str] | None:
    """The signals of a pair that is a candidate, else ``None`` (the rules of the module docstring)."""
    table, columns, parent, keys = key
    strong = found.orm or found.join or found.comment
    if table == parent and (not strong or columns == keys):
        return None
    child, mother = model.cols[table], model.cols[parent]
    if not found.orm and any(
        type_family(child[c].type) is None or type_family(child[c].type) != type_family(mother[k].type) for c, k in zip(columns, keys)
    ):
        return None
    match = columns == keys
    similar = not match and any(_similar(name_tokens(c), model.key_tokens(parent, k)) for c, k in zip(columns, keys))
    if not (strong or match or similar):
        return None
    names = {
        name for name, on in (
            ("orm-declared", found.orm), ("join-in-code", found.join), ("comment-mention", found.comment),
            ("name-match", match), ("name-similar", similar),
            ("parent-name", any(
                _common_prefix(a, b) >= _PARENT_NAME_PREFIX for c in columns for a in name_tokens(c) for b in name_tokens(parent)
            )),
            ("child-indexed", columns in model.heads(table)),
            ("type-exact", all(_exact_type(child[c].type) == _exact_type(mother[k].type) for c, k in zip(columns, keys))),
        ) if on
    }
    pk, parent_pk = model.tables[table].primary_key, model.tables[parent].primary_key
    if pk is not None and parent_pk is not None and columns == tuple(pk.columns) and keys == tuple(parent_pk.columns):
        names.add("pk-to-pk")
    return names


def _ddl_pointer(table: Table, column: str, ddl_schema: SchemaModel | None) -> str | None:
    """``@<repo>/<path>#L<line>`` of ``column`` in the DDL of ``table``, when the DDL declares it."""
    source: Table | None = table
    if table.source != "ddl":
        source = ddl_schema.tables.get(table.name) if ddl_schema is not None and table.source == "ddl+catalog" else None
    found = next((item for item in source.columns if item.name == column), None) if source is not None else None
    if found is None or source is None or not source.repo or not source.path:
        return None
    return evidence_ref(source.repo, source.path, found.line or source.line or 1)


def _build(
    model: _Model, key: _Key, found: _Evidence, probes: Mapping[str, ProbeResult], default_database: str,
    ddl_schema: SchemaModel | None,
) -> Candidate | None:
    table, columns, parent, keys = key
    child, mother = model.tables[table], model.tables[parent]
    database, other = child.database or default_database, mother.database or default_database
    names = _signals(model, key, found)
    if names is None or (database and other and database != other):
        return None
    ident = relation_id({"table": table, "columns": columns, "parent_table": parent, "parent_columns": keys})
    result = probes.get(ident)
    if result is not None and result.orphan_rows > 0:
        names.add("probe-orphans")
    elif result is not None and result.child_nonnull > 0 and result.parent_rows == result.parent_distinct:
        names.add("probe-clean")
    signals = tuple(name for name in SIGNALS if name in names)
    pointers = [evidence_ref(*place) for place in sorted(found.places or ())]
    pointers += [anchor] if (anchor := _ddl_pointer(child, columns[0], ddl_schema)) else []
    return Candidate(
        ident, table, columns, parent, keys, database, sum(WEIGHTS[name] for name in signals), signals, tuple(dict.fromkeys(pointers)),
    )


def candidates(
    schema: SchemaModel,
    comment_blocks: Mapping[str, tuple[str, int]],
    joins: Iterable[JoinEvidence],
    orm: Iterable[OrmRelation],
    probes: Mapping[str, ProbeResult],
    *,
    default_database: str = "",
    ddl_schema: SchemaModel | None = None,
) -> list[Candidate]:
    """The candidate foreign keys of ``schema``, ordered by (descending score, id); see the module docstring.

    ``comment_blocks`` is ``DdlResult.comment_blocks`` (table to the text of the ``--`` lines right above its ``CREATE`` and
    the line of the first). ``probes`` maps a candidate id to its :class:`~sdlc_asis.db_probes.ProbeResult`; the keywords are
    optional: ``default_database`` is the database of a table that names none, ``ddl_schema`` the schema of the DDL alone.
    """
    model = _Model(schema)
    pairs: dict[_Key, _Evidence] = {}
    _from_names(model, pairs)
    _from_comments(model, comment_blocks, pairs)
    _from_joins(model, joins, pairs)
    _from_orm(model, orm, pairs)
    declared = _declared(model)
    built = (_build(model, key, found, probes, default_database, ddl_schema) for key, found in pairs.items() if key not in declared)
    return sorted((item for item in built if item is not None), key=lambda item: (-item.score, item.id))


def candidates_text(items: Iterable[Candidate]) -> str:
    """``relations.candidates.jsonl``: one JSON object per candidate, keys in the order of the plan, LF, no file for none."""
    return "".join(
        json.dumps(
            {
                "id": item.id, "table": item.table, "columns": list(item.columns), "parent_table": item.parent_table,
                "parent_columns": list(item.parent_columns), "database": item.database, "score": item.score,
                "signals": list(item.signals), "evidence": list(item.evidence),
            },
            ensure_ascii=False,
        ) + "\n"
        for item in items
    )
