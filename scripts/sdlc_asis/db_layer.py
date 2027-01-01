"""The ``db`` layer of the graph and its frontier (plan 04a, Task 11; DP04a-2, DP04a-16, R04a-69, R04a-70).

``build_layer`` turns the schema and the PL/SQL routines into nodes and edges, and only the four pairs of DP04a-2:

* ``TBL:<NAME>`` (kind ``table``, a view too) with the file and the line of its ``CREATE`` (none for a table that only the
  catalog knows), ``COL:<TABLE>.<COLUMN>`` with the line of the column and ``CONTAINS`` ``TBL:`` -> ``COL:`` at ``1.0``;
* ``M:<PKG>.<ROUTINE>`` (kind ``method``, ``loc`` = ``end_line - line + 1``), ``READS`` / ``WRITES`` routine -> ``TBL:``
  and ``CALLS`` routine -> routine, all at ``0.9``;
* ``READS`` view -> base table at ``0.9``.

A table that a routine or a view touches and no DDL or export declares gets a stub node (``id``, ``kind``, ``name``), as
the backend layer does, so that no edge dangles; the stub is not in ``schema.json`` and has no CRUD row. The routine
accesses come from the CRUD rows of ``db_code`` (a CTE that a statement defines and only reads is not one); the line of an
edge is the smallest line of a statement of that routine with that kind of access on that table. The methods of the Java
code are the backend's: this layer writes no node and no edge for them.

The evidence of ``CONTAINS`` is ``@<repo>/<path>#L<line>`` for a column the DDL declares and
``as-is/db/catalog/columns.csv#L<n>`` for one only the catalog knows (also for every column of a table that only the
catalog knows); the node of such a column has the file of its table (none for a catalog-only table) and no line.

``frontier_rows`` lists what the layer knew it could not read: an asset that is not granted, a file or a unit read in
part, dynamic SQL, a call to a package that was not read.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from .db_code import CrudRow
from .db_ddl import DdlFile
from .db_landscape import LANDSCAPE_PATH, DatabaseAsset
from .db_model import SchemaModel, Table
from .db_outputs import column_anchor
from .db_plsql import PlsqlResult, Routine, RoutineAccess
from .db_sql import Problem
from .graph import Edge, Node, evidence_ref, file_node_id

__all__ = ["build_layer", "frontier_rows"]

CONFIDENT, ACCESS = "1.0", "0.9"
_WRITES = frozenset("CUD")


def _column_parts(table: Table, ddl_columns: frozenset[str] | None) -> tuple[list[Node], list[Edge]]:
    """The ``COL:`` nodes of ``table`` and its ``CONTAINS`` edges; ``ddl_columns`` are the columns the DDL declares for it
    (``None``: the DDL does not know the table)."""
    nodes: list[Node] = []
    edges: list[Edge] = []
    for column in table.columns:
        in_ddl = ddl_columns is not None and column.name in ddl_columns
        ident = f"COL:{table.name}.{column.name}"
        nodes.append(Node(
            ident, "column", f"{table.name}.{column.name}", table.repo or "", table.path or "",
            column.line if in_ddl else None,
        ))
        edges.append(Edge(f"TBL:{table.name}", ident, "CONTAINS", CONFIDENT, column_anchor(table, column, in_ddl)))
    return nodes, edges


def _routine_edges(
    routines: dict[str, Routine], plsql: PlsqlResult, crud: Iterable[CrudRow]
) -> tuple[list[Edge], set[str]]:
    """READS / WRITES / CALLS of the routines, and the names of the tables they touch."""
    accesses: dict[tuple[str, str], list[RoutineAccess]] = defaultdict(list)
    for access in plsql.accesses:
        accesses[access.routine_id, access.table].append(access)
    edges: list[Edge] = []
    touched: set[str] = set()
    for row in crud:
        routine = routines.get(row.unit)
        if routine is None:
            continue
        touched.add(row.table)
        places = [a for a in accesses[row.unit, row.table] if a.line in row.lines]
        for rel, wanted in (("READS", frozenset("R")), ("WRITES", _WRITES)):
            lines = [a.line for a in places if a.verbs & wanted]
            if lines:
                edges.append(Edge(
                    row.unit, f"TBL:{row.table}", rel, ACCESS, evidence_ref(routine.repo, routine.path, min(lines))
                ))
    first_call: dict[tuple[str, str], int] = {}
    for call in plsql.calls:
        if call.src in routines and call.dst in routines:
            key = (call.src, call.dst)
            first_call[key] = min(call.line, first_call.get(key, call.line))
    edges += [
        Edge(src, dst, "CALLS", ACCESS, evidence_ref(routines[src].repo, routines[src].path, line))
        for (src, dst), line in first_call.items()
    ]
    return edges, touched


def build_layer(
    schema: SchemaModel, ddl_schema: SchemaModel, plsql: PlsqlResult, crud: Sequence[CrudRow]
) -> tuple[list[Node], list[Edge]]:
    """The nodes and the edges of the ``db`` layer. ``ddl_schema`` is the schema of the DDL before the catalog was
    merged (it tells a catalog-only column from a DDL one); ``crud`` the rows of ``db_code.crud_rows``, unfiltered."""
    nodes: list[Node] = []
    edges: list[Edge] = []
    for table in schema.tables.values():
        nodes.append(Node(f"TBL:{table.name}", "table", table.name, table.repo or "", table.path or "", table.line))
        known = ddl_schema.tables.get(table.name)
        column_nodes, column_edges = _column_parts(
            table, frozenset(c.name for c in known.columns) if known is not None else None
        )
        nodes += column_nodes
        edges += column_edges
    routines = {routine.id: routine for routine in plsql.routines}
    nodes += [
        Node(r.id, "method", r.id[2:], r.repo, r.path, r.line, r.end_line - r.line + 1) for r in routines.values()
    ]
    routine_edges, touched = _routine_edges(routines, plsql, crud)
    edges += routine_edges
    for view, bases in schema.views.items():
        owner = schema.tables.get(view)
        if owner is None or not owner.repo or not owner.path:
            continue
        evidence = evidence_ref(owner.repo, owner.path, owner.line or 1)
        for base in bases:
            touched.add(base)
            edges.append(Edge(f"TBL:{view}", f"TBL:{base}", "READS", ACCESS, evidence))
    nodes += [Node(f"TBL:{name}", "table", name) for name in sorted(touched) if name not in schema.tables]
    return nodes, edges


def _problem_row(file: DdlFile, problem: Problem) -> tuple[str, str, str]:
    return file_node_id(file.repo, file.path), "partial-parse", evidence_ref(file.repo, file.path, max(problem.line, 1))


def frontier_rows(
    assets: Iterable[DatabaseAsset],
    ddl_problems: Iterable[tuple[DdlFile, Problem]],
    plsql: PlsqlResult,
    unread: Iterable[tuple[str, str]],
) -> list[tuple[str, str, str]]:
    """``(node, reason, evidence)`` rows, ordered and without repeats. ``unread`` are the ``(repo, path)`` of the SQL files
    that are not text (a row at line 1)."""
    rows = [
        (asset.id, "asset-not-granted", f"{LANDSCAPE_PATH}#L{max(asset.line, 1)}")
        for asset in assets if asset.access != "granted"
    ]
    rows += [_problem_row(file, problem) for file, problem in (*ddl_problems, *plsql.problems)]
    rows += [(file_node_id(repo, path), "partial-parse", evidence_ref(repo, path, 1)) for repo, path in unread]
    routines = {routine.id: routine for routine in plsql.routines}
    placed = [("dynamic-sql", ident, line) for ident, line in plsql.dynamic]
    placed += [("unresolved-call", ident, line) for ident, _called, line in plsql.unresolved]
    for reason, ident, line in placed:
        routine = routines.get(ident)
        if routine is not None:
            rows.append((ident, reason, evidence_ref(routine.repo, routine.path, line)))
    return sorted(set(rows))
