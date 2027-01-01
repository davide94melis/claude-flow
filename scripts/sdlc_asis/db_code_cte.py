"""The CTEs of a statement that name no table (plan 04a, Task 9; used by ``db_code``).

``cte_names(masked)`` gives the names a statement defines with ``WITH name AS (SELECT ..)`` and that are no table:

* a CTE that only reads other things is no table (the frozen ``sql_uses`` reads its name as one);
* a CTE whose own body reads its own name is a table that the CTE shadows (``WITH ORDINI AS (SELECT * FROM ORDINI ..)``
  reads the table), unless the CTE is recursive: the statement is ``WITH RECURSIVE``, or the body has a top-level
  ``UNION [ALL]`` (the form of Oracle, SQL Server and DB2, which has no ``RECURSIVE`` keyword).

One pass over the parentheses with a stack finds the bodies, so the cost does not grow with the depth of the nesting; the
statements of a body are read (``sql_verbs``) only for a name that occurs in it.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from collections import defaultdict

from .backend_sql import sql_verbs

__all__ = ["cte_names"]

_CTE = re.compile(  # `name [(columns)] AS [[NOT] MATERIALIZED] (SELECT` or `.. (WITH`: only a CTE is written so
    r"(?<![\w$#.])(?P<n>[A-Za-z_][\w$#]*)(?![\w$#])\s*(?:\([^()]*\)\s*)?(?i:AS)\s*(?:(?i:NOT\s+)?(?i:MATERIALIZED)\s*)?"
    r"(?P<open>\()\s*(?i:SELECT|WITH)(?![\w$#])"
)
_TOKEN = re.compile(r"[()]|(?<![\w$#.])UNION(?![\w$#])", re.IGNORECASE)
_WORD = re.compile(r"(?<![\w$#])[A-Za-z_][\w$#]*")
_RECURSIVE = re.compile(r"(?<![\w$#])WITH\s+RECURSIVE(?![\w$#])", re.IGNORECASE)

_Span = tuple[int, int, bool]  # start and end of a body, and whether it has a UNION of its own level


def _bodies(masked: str, opens: dict[int, str]) -> dict[str, list[_Span]]:
    """The bodies of the CTE definitions, by name; ``opens`` maps the offset of the ``(`` of a body to its name. A body
    whose parentheses do not balance goes to the end of the text."""
    bodies: dict[str, list[_Span]] = defaultdict(list)
    stack: list[list] = []  # [name of the CTE or None, start, whether a UNION is at the level of this parenthesis]
    for token in _TOKEN.finditer(masked):
        kind = token.group()
        if kind == "(":
            stack.append([opens.get(token.start()), token.end(), False])
        elif kind == ")":
            if stack:
                name, start, union = stack.pop()
                if name is not None:
                    bodies[name].append((start, token.start(), union))
        elif stack:
            stack[-1][2] = True
    for name, start, union in stack:
        if name is not None:
            bodies[name].append((start, len(masked), union))
    return bodies


def _occurrences(masked: str, names: set[str]) -> dict[str, list[int]]:
    """The offsets (ascending) of the words of ``masked`` that are one of ``names``."""
    found: dict[str, list[int]] = defaultdict(list)
    for word in _WORD.finditer(masked):
        upper = word.group().upper()
        if upper in names:
            found[upper].append(word.start())
    return found


def _shadows(masked: str, name: str, span: _Span, offsets: list[int]) -> bool:
    """Whether the body ``span`` of the CTE ``name`` reads the table of that name (and is not recursive)."""
    start, end, union = span
    if union:
        return False
    at = bisect_left(offsets, start)
    return at < len(offsets) and offsets[at] < end and name in sql_verbs(masked[start:end])


def cte_names(masked: str) -> frozenset[str]:
    """The names that the statement ``masked`` (``mask_sql`` of it) defines as CTEs and that name no table."""
    opens = {found.start("open"): found.group("n").upper() for found in _CTE.finditer(masked)}
    if not opens:
        return frozenset()
    bodies = _bodies(masked, opens)
    if _RECURSIVE.search(masked) is not None:
        return frozenset(bodies)
    offsets = _occurrences(masked, set(bodies))
    return frozenset(
        name for name, spans in bodies.items() if not any(_shadows(masked, name, span, offsets[name]) for span in spans)
    )
