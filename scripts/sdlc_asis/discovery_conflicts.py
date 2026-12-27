"""The candidate pairs of a conflict group (plan 03: DP03-6, R03-35, R03-45).

``conflict_group`` is decided by a person, on a list that the code makes: two ``declared`` claims (or an item
that is not a claim yet) are a *candidate* pair when they talk about the same thing and say it with different
voices. This module holds the decidable part of that rule and imports nothing of the phase (it lives apart from
``discovery_propose`` for size, R03-44, which re-exports it):

* the scopes intersect on one of the eight scope keys of a claim, comparing values without case; ``shared``
  lists the common values, spelled as in the first record;
* the attribution differs, compared as ``(kind, name | slug | reason)``: the date and the session do not count,
  so the same person on two days never conflicts with themselves;
* the two records are not already in the same ``conflict_group``;
* a ``gap`` and a ``refuted`` claim are never candidates.

A record is a claim (``id``) or an item (``key``) with at least ``scope`` and ``declared_by``.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# The keys of the scope of a claim (claim.schema.json), in the order ``shared`` lists them.
SCOPE_KEYS: tuple[str, ...] = (
    "repos", "modules", "tables", "endpoints", "screens", "capabilities", "interfaces", "jobs",
)
_ATTRIBUTION_FIELD = {"person": "name", "document": "slug", "none": "reason"}
_EXCLUDED_STATUS = ("gap", "refuted")


@dataclass(frozen=True)
class Candidate:
    """A pair of records that may contradict each other: their names (a claim id or an item key) and what they share.

    ``shared`` holds ``"<scope key>:<value>"`` strings, spelled as in the record ``a``.
    """

    a: str
    b: str
    shared: tuple[str, ...]


def _attribution(record: Mapping[str, Any]) -> tuple[str, Any] | None:
    declared = record.get("declared_by")
    kind = declared.get("kind") if isinstance(declared, Mapping) else None
    field = _ATTRIBUTION_FIELD.get(kind) if isinstance(kind, str) else None
    return (kind, declared.get(field)) if field is not None else None


def _eligible(record: Mapping[str, Any]) -> bool:
    return (
        record.get("status") not in _EXCLUDED_STATUS
        and record.get("kind", "declared") == "declared"
        and _attribution(record) is not None
    )


def _name(record: Mapping[str, Any]) -> str:
    return record["id"] if isinstance(record.get("id"), str) else str(record.get("key"))


def _values(record: Mapping[str, Any], key: str) -> list[str]:
    scope = record.get("scope")
    values = scope.get(key) if isinstance(scope, Mapping) else None
    return [value for value in values if isinstance(value, str)] if isinstance(values, list) else []


def _shared(first: Mapping[str, Any], second: Mapping[str, Any]) -> tuple[str, ...]:
    shared: list[str] = []
    for key in SCOPE_KEYS:
        theirs = {value.casefold() for value in _values(second, key)}
        shared.extend(f"{key}:{value}" for value in dict.fromkeys(_values(first, key)) if value.casefold() in theirs)
    return tuple(shared)


def _same_group(first: Mapping[str, Any], second: Mapping[str, Any]) -> bool:
    group = first.get("conflict_group")
    return group is not None and group == second.get("conflict_group")


def conflict_candidates(records: Sequence[dict]) -> list[Candidate]:
    """The candidate pairs among ``records``, in the order of the records (``a`` comes before ``b``).

    The rule is the one of the module docstring. A record without a usable ``declared_by`` is not eligible.
    """
    pool = [record for record in records if _eligible(record)]
    found: list[Candidate] = []
    for index, first in enumerate(pool):
        for second in pool[index + 1:]:
            if _same_group(first, second) or _attribution(first) == _attribution(second):
                continue
            shared = _shared(first, second)
            if shared:
                found.append(Candidate(_name(first), _name(second), shared))
    return found
