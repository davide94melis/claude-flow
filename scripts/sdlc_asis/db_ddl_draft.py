"""A table or a view while the DDL files are replayed, and the frozen :class:`Table` it ends as (plan 04a: DP04a-3).

``db_ddl`` keeps one mutable :class:`Draft` per name and applies the actions of the files to it (:func:`apply_op` for
an ``ALTER TABLE``); at the end :func:`freeze` turns each draft into the immutable ``db_model.Table``. A primary key
column is not nullable; a foreign key whose ``REFERENCES t`` named no column points at the primary key of ``t``.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from .db_ddl_table import AlterOp, Constraints
from .db_model import Check, Column, Constraint, ForeignKey, Grant, Index, Table


@dataclass
class Draft:
    name: str
    schema: str
    kind: str
    columns: list[Column]
    primary_key: Constraint | None
    unique: list[Constraint]
    foreign_keys: list[ForeignKey]
    checks: list[Check]
    repo: str
    path: str
    line: int
    indexes: list[Index] = field(default_factory=list)
    grants: dict[str, list[str]] = field(default_factory=dict)
    comment: str | None = None


def _without(items: list[Any], columns: set[str]) -> list[Any]:
    return [item for item in items if not columns & set(item.columns)]


def _renamed(columns: tuple[str, ...], old: str, new: str) -> tuple[str, ...]:
    return tuple(new if column == old else column for column in columns)


def _rename(draft: Draft, old: str, new: str) -> None:
    draft.columns[:] = [replace(c, name=new) if c.name == old else c for c in draft.columns]
    if draft.primary_key:
        draft.primary_key = replace(draft.primary_key, columns=_renamed(draft.primary_key.columns, old, new))
    draft.unique[:] = [replace(c, columns=_renamed(c.columns, old, new)) for c in draft.unique]
    draft.foreign_keys[:] = [replace(c, columns=_renamed(c.columns, old, new)) for c in draft.foreign_keys]


def apply_op(draft: Draft, op: AlterOp) -> None:
    """One ``ALTER TABLE`` action on a draft. Dropping a column drops the key and the foreign keys that hold it."""
    if op.kind == "add":
        added = {column.name for column in op.columns}
        draft.columns[:] = [c for c in draft.columns if c.name not in added] + list(op.columns)
        cons: Constraints = op.constraints
        draft.primary_key = cons.primary_key or draft.primary_key
        draft.unique.extend(cons.unique)
        draft.foreign_keys.extend(cons.foreign_keys)
        draft.checks.extend(cons.checks)
    elif op.kind == "drop_column":
        gone = set(op.names)
        draft.columns[:] = [c for c in draft.columns if c.name not in gone]
        if draft.primary_key and gone & set(draft.primary_key.columns):
            draft.primary_key = None
        draft.unique[:] = _without(draft.unique, gone)
        draft.foreign_keys[:] = _without(draft.foreign_keys, gone)
    elif op.kind == "drop_constraint":
        name = op.names[0] if op.names else None
        if draft.primary_key and draft.primary_key.name == name:
            draft.primary_key = None
        draft.unique[:] = [c for c in draft.unique if c.name != name]
        draft.foreign_keys[:] = [c for c in draft.foreign_keys if c.name != name]
        draft.checks[:] = [c for c in draft.checks if c.name != name]
    elif op.kind == "drop_primary_key":
        draft.primary_key = None
    elif op.kind == "rename_column":
        _rename(draft, op.names[0], op.names[1])


def _resolved(fk: ForeignKey, drafts: Mapping[str, Draft]) -> ForeignKey:
    parent = drafts.get(fk.parent_table)
    if fk.parent_columns or parent is None or parent.primary_key is None:
        return fk
    return replace(fk, parent_columns=parent.primary_key.columns)


def freeze(draft: Draft, drafts: Mapping[str, Draft], seed_rows: int) -> Table:
    """The immutable table of ``draft``; ``drafts`` are all the tables, to resolve the foreign keys."""
    key = set(draft.primary_key.columns) if draft.primary_key else set()
    columns = tuple(replace(c, nullable=False) if c.name in key and c.nullable else c for c in draft.columns)
    return Table(
        name=draft.name, schema=draft.schema, kind=draft.kind, columns=columns, primary_key=draft.primary_key,
        unique=tuple(draft.unique), foreign_keys=tuple(_resolved(fk, drafts) for fk in draft.foreign_keys),
        indexes=tuple(draft.indexes), checks=tuple(draft.checks),
        grants=tuple(Grant(who, tuple(held)) for who, held in sorted(draft.grants.items())), comment=draft.comment,
        repo=draft.repo, path=draft.path, line=draft.line, source="ddl", database=None, seed_rows=seed_rows,
    )
