"""Phase 2, the index of the parent keys of a schema (plan 04a, Task 12; DP04a-6, R04a-76, R04a-118).

``KeyIndex`` holds the tables of a schema and answers, for a child column, which parent keys its name may point at, without
looking at every pair of the product columns x keys: the keys are indexed by (family, name), by (family, token) and by
(family, token prefix), where ``family`` is the ``type_family`` of the key column.

* **Bound.** A name, or a token (exact or prefix), that more than ``MAX_SHARED_KEYS`` parent keys of one family share would give
  a pair for each of them (``ID`` in every table: n squared pairs). Such a bucket is not dropped blindly: the keys whose TABLE
  satisfies the parent-name rule (a token of the table name has a common prefix of at least ``PARENT_NAME_PREFIX`` characters
  with a token of the child column) are kept, so ``CUSTOMER_GUID`` still reaches ``CUSTOMER.GUID`` when 70 tables have a
  ``GUID``. What is kept is itself bounded by ``MAX_SHARED_KEYS`` (more than that says nothing either). Every lookup of an
  over-full bucket is counted in ``KeyIndex.capped``, and the caller reports it. A strong signal (``orm-declared``,
  ``join-in-code``, ``comment-mention``) never goes through the index.
* **Cost.** The rescue is computed once per (bucket, four-character head of a token) and reads the smaller of the bucket and of
  the keys whose table has that head, so the time stays linear in the columns up to constants.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from functools import lru_cache

from .db_model import Column, SchemaModel, Table

__all__ = [
    "GENERIC_TOKENS", "MAX_SHARED_KEYS", "PARENT_NAME_PREFIX", "KeyIndex", "common_prefix", "name_tokens", "type_family",
]

GENERIC_TOKENS = frozenset({"COD", "CODE", "NUM", "NBR", "KEY", "REF", "SEQ", "IDX", "FLG", "FLAG"})
MAX_SHARED_KEYS = 64
MIN_TOKEN, PARENT_NAME_PREFIX = 3, 4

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
_SEPARATORS = re.compile(r"[_$#]+")
_DIGITS = re.compile(r"[0-9]+")

_Slot = tuple[str, str]  # which index, and the name or token looked up in it
_KeyRef = tuple[str, str]  # table, column


@lru_cache(maxsize=1 << 16)
def name_tokens(name: str) -> tuple[str, ...]:
    """The tokens of a name: split on ``_``, ``$`` and ``#``; the all-digit ones, the ones under 3 characters and the
    ``GENERIC_TOKENS`` are dropped; each token once, in order (``ORD_STORICO_2009`` gives ``ORD`` and ``STORICO``)."""
    tokens: list[str] = []
    for token in _SEPARATORS.split(name.upper()):
        if len(token) >= MIN_TOKEN and not _DIGITS.fullmatch(token) and token not in GENERIC_TOKENS and token not in tokens:
            tokens.append(token)
    return tuple(tokens)


@lru_cache(maxsize=1 << 14)
def type_family(type_text: str) -> str | None:
    """``numeric``, ``character`` or ``raw`` by the first word of a normalized type, else ``None`` (a date has no family)."""
    found = _BASE_TYPE.match(type_text.upper())
    return _FAMILY.get(found.group()) if found else None


def common_prefix(left: str, right: str) -> int:
    size = 0
    for one, other in zip(left, right):
        if one != other:
            break
        size += 1
    return size


class KeyIndex:
    """The tables of a schema and the index of its parent keys (module docstring); ``capped`` counts the lookups cut."""

    def __init__(self, schema: SchemaModel) -> None:
        self.tables: dict[str, Table] = {n: t for n, t in sorted(schema.tables.items()) if t.kind == "table"}
        self.cols = {name: {column.name: column for column in table.columns} for name, table in self.tables.items()}
        self.keys = {name: self._keys_of(table, self.cols[name]) for name, table in self.tables.items()}
        self.capped = 0
        self.by_name: dict[_Slot, list[_KeyRef]] = defaultdict(list)
        self.exact: dict[_Slot, list[_KeyRef]] = defaultdict(list)
        self.by_prefix: dict[_Slot, dict[_KeyRef, None]] = defaultdict(dict)
        self.by_table_head: dict[_Slot, dict[_KeyRef, None]] = defaultdict(dict)  # (family, head of a token of the table)
        for table, names in self.keys.items():
            heads = {token[:PARENT_NAME_PREFIX] for token in name_tokens(table) if len(token) >= PARENT_NAME_PREFIX}
            for name in names:
                family = type_family(self.cols[table][name].type)
                self.by_name[family, name].append((table, name))
                for head in heads:
                    self.by_table_head[family, head][table, name] = None
                for token in self.key_tokens(table, name):
                    self.exact[family, token].append((table, name))
                    for size in range(MIN_TOKEN, len(token) + 1):
                        self.by_prefix[family, token[:size]][table, name] = None
        self._heads: dict[str, set[tuple[str, ...]]] = {}
        self._rescued: dict[tuple[str, str, str, str], tuple[_KeyRef, ...]] = {}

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

    def by_names(self, family: str, name: str, tokens: Iterable[str]) -> Iterable[_KeyRef]:
        """The keys of ``family`` that a child column named ``name`` (with ``tokens``) may point at: the same name, or a token
        that is the prefix of a token of the key, or has a token of the key as its prefix."""
        tokens = tuple(tokens)
        lookups: list[tuple[_Slot, Iterable[_KeyRef] | None]] = [(("name", name), self.by_name.get((family, name)))]
        for token in tokens:
            lookups.append((("prefix", token), self.by_prefix.get((family, token))))
            lookups += [(("exact", token[:size]), self.exact.get((family, token[:size]))) for size in range(MIN_TOKEN, len(token))]
        seen: set[_Slot] = set()
        for slot, bucket in lookups:
            if bucket is not None and slot not in seen:
                seen.add(slot)
                yield from self._shared(family, slot, bucket, tokens)

    def _shared(self, family: str, slot: _Slot, bucket: Iterable[_KeyRef], tokens: tuple[str, ...]) -> Iterable[_KeyRef]:
        if len(bucket) <= MAX_SHARED_KEYS:  # type: ignore[arg-type]
            return bucket
        self.capped += 1
        found: dict[_KeyRef, None] = {}
        for head in sorted({token[:PARENT_NAME_PREFIX] for token in tokens if len(token) >= PARENT_NAME_PREFIX}):
            found.update(dict.fromkeys(self._rescue(family, slot, head, bucket)))
        return found if len(found) <= MAX_SHARED_KEYS else ()

    def _rescue(self, family: str, slot: _Slot, head: str, bucket: Iterable[_KeyRef]) -> tuple[_KeyRef, ...]:
        """The keys of ``bucket`` whose table has a token that starts with ``head`` (cached: the smaller side is read)."""
        ident = (family, slot[0], slot[1], head)
        if ident not in self._rescued:
            near = self.by_table_head.get((family, head), {})
            members = bucket if isinstance(bucket, dict) else dict.fromkeys(bucket)
            small, large = (near, members) if len(near) <= len(members) else (members, near)  # type: ignore[arg-type]
            self._rescued[ident] = tuple(sorted(key for key in small if key in large))
        return self._rescued[ident]
