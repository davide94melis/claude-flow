"""The layered dependency graph (plan decision DP15).

Every phase writes ITS OWN layer, and only that one: ``as-is/graph/layers/<layer>.nodes.csv`` and
``<layer>.edges.csv`` (single writer per layer). ``as-is/graph/nodes.csv`` and ``edges.csv`` are the
RENDER of the union of the layers, rebuilt whole by :func:`merge_layers`; nobody edits them.

Node ids: ``F:@<repo>/<path>`` a file, ``T:<fqn>`` a type, ``M:<fqn>#<name>/<arity>`` a method,
``M:<PACKAGE>.<ROUTINE>`` a database routine in a package, ``M:<ROUTINE>`` one outside a package (R48; upper
case, no arity in both), ``TBL:<NAME>``,
``EP:<METHOD> <path>``, ``JOB:<scheduler>:<name>``.

The ``evidence`` of an edge is a POINTER, ``<source_file>#L<n>`` (see :func:`evidence_ref`), not a
fact of ``evidence.ndjson``: one fact per edge would add hundreds of thousands of rows on a product
of millions of lines, so the facts stay proportional to the claims.

``confidence`` is a closed set of strings, ``1.0 0.9 0.6 0.5 0.2``. From 0.6 up it is strong
evidence; 0.5 is reserved for reflection and textual mentions.

Files are CSV with a header row, UTF-8, LF line ends on every platform, rows ordered so that the same
graph gives the same bytes. An empty ``line`` or ``loc`` is ``None``.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, replace
from pathlib import Path

from .spans import repo_source

NODE_COLUMNS = ("id", "kind", "name", "repo", "path", "line", "loc")
EDGE_COLUMNS = ("src", "dst", "rel", "confidence", "evidence")
NODE_KINDS = (
    "file", "type", "method", "endpoint", "job", "table", "column", "screen", "interface", "rule", "capability",
)
EDGE_RELS = (
    "CONTAINS", "CALLS", "READS", "WRITES", "EXPOSES", "CONSUMES", "NAVIGATES", "IMPLEMENTS", "SCHEDULES",
    "IMPORTS",  # added by phase 1 (the spec's nine have no import edge)
)
CONFIDENCES = ("1.0", "0.9", "0.6", "0.5", "0.2")
# Least specific first: a later layer knows more about a node than an earlier one.
LAYER_ORDER = ("scan", "db", "backend", "frontend", "integrations", "capabilities")

_LAYERS_DIR = "graph/layers"
_NODES_RENDER = "graph/nodes.csv"
_EDGES_RENDER = "graph/edges.csv"


@dataclass(frozen=True)
class Node:
    """A graph node; ``line`` and ``loc`` are ``None`` when the node has no such figure."""

    id: str
    kind: str
    name: str
    repo: str = ""
    path: str = ""
    line: int | None = None
    loc: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in NODE_KINDS:
            raise ValueError(f"node {self.id!r}: kind {self.kind!r} is not one of {', '.join(NODE_KINDS)}")


@dataclass(frozen=True)
class Edge:
    """A directed, typed edge with its confidence (a string of ``CONFIDENCES``) and an evidence pointer."""

    src: str
    dst: str
    rel: str
    confidence: str
    evidence: str

    def __post_init__(self) -> None:
        if self.rel not in EDGE_RELS:
            raise ValueError(
                f"edge {self.src!r} -> {self.dst!r}: rel {self.rel!r} is not one of {', '.join(EDGE_RELS)}"
            )
        if self.confidence not in CONFIDENCES:
            raise ValueError(
                f"edge {self.src!r} -> {self.dst!r}: confidence {self.confidence!r} "
                f"is not one of {', '.join(CONFIDENCES)} (strings)"
            )


def file_node_id(repo: str, path: str) -> str:
    """Id of the ``file`` node of ``path`` (POSIX) in ``repo``: ``F:@<repo>/<path>``."""
    return "F:" + repo_source(repo, path)


def evidence_ref(repo: str, path: str, line: int) -> str:
    """Evidence pointer to a line of a file of a code repo: ``@<repo>/<path>#L<line>``."""
    return f"{repo_source(repo, path)}#L{line}"


# -- layer files --------------------------------------------------------------


def _layer_files(asis_dir: Path, layer: str) -> tuple[Path, Path]:
    if layer not in LAYER_ORDER:
        raise ValueError(f"unknown graph layer {layer!r}: expected one of {', '.join(LAYER_ORDER)}")
    base = Path(asis_dir) / _LAYERS_DIR
    return base / f"{layer}.nodes.csv", base / f"{layer}.edges.csv"


def _csv_bytes(columns: tuple[str, ...], rows: list[tuple]) -> bytes:
    """Header and ``rows`` as UTF-8 CSV with LF line ends (bytes, so that no platform adds a CR)."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _int_or_empty(value: int | None) -> int | str:
    return "" if value is None else value


def _node_row(node: Node) -> tuple:
    return (node.id, node.kind, node.name, node.repo, node.path, _int_or_empty(node.line), _int_or_empty(node.loc))


def _edge_row(edge: Edge) -> tuple:
    return (edge.src, edge.dst, edge.rel, edge.confidence, edge.evidence)


def _node_order(node: Node) -> tuple:
    """A total order: by id, then by every other field (``None`` before a number)."""
    return (node.id, node.kind, node.name, node.repo, node.path, -1 if node.line is None else node.line,
            -1 if node.loc is None else node.loc)


def _edge_order(edge: Edge) -> tuple:
    return (edge.src, edge.dst, edge.rel, edge.evidence, edge.confidence)


def _sorted_nodes(nodes) -> list[Node]:
    return sorted(set(nodes), key=_node_order)


def _sorted_edges(edges) -> list[Edge]:
    return sorted(set(edges), key=_edge_order)


def write_layer(asis_dir: Path, layer: str, nodes, edges) -> None:
    """Write the layer ``layer`` of the graph under ``<asis_dir>/graph/layers/``.

    Nodes are ordered by id, edges by ``(src, dst, rel, evidence)``; a row given twice is written
    once, so the same graph gives the same bytes whatever the order of the input.

    Raises:
        ValueError: ``layer`` is not one of ``LAYER_ORDER``.
    """
    node_file, edge_file = _layer_files(asis_dir, layer)
    node_file.parent.mkdir(parents=True, exist_ok=True)
    # Nodes first: a crash between the two files leaves a layer that read_layer reports as incomplete.
    node_file.write_bytes(_csv_bytes(NODE_COLUMNS, [_node_row(node) for node in _sorted_nodes(nodes)]))
    edge_file.write_bytes(_csv_bytes(EDGE_COLUMNS, [_edge_row(edge) for edge in _sorted_edges(edges)]))


def _read_rows(path: Path, columns: tuple[str, ...]) -> list[tuple[int, list[str]]]:
    """The data rows of a layer file as ``(row number in the file, fields)``."""
    reader = csv.reader(io.StringIO(path.read_bytes().decode("utf-8"), newline=""))
    rows = list(reader)
    if not rows or tuple(rows[0]) != columns:
        raise ValueError(f"{path}: the header must be {','.join(columns)}")
    numbered = list(enumerate(rows[1:], start=2))
    for number, fields in numbered:
        if len(fields) != len(columns):
            raise ValueError(f"{path}: row {number} has {len(fields)} fields, expected {len(columns)}")
    return numbered


def _optional_int(path: Path, number: int, column: str, value: str) -> int | None:
    if value == "":
        return None
    try:
        return int(value)
    except ValueError:
        raise ValueError(f"{path}: row {number}: {column} {value!r} is not an integer") from None


def read_layer(asis_dir: Path, layer: str) -> tuple[list[Node], list[Edge]]:
    """Read the layer ``layer``; a layer no phase has written yet is ``([], [])``.

    Raises:
        ValueError: ``layer`` is not one of ``LAYER_ORDER``; only one of the two files exists (a
            failed write); a file has a wrong header, a row with a wrong number of fields, a
            non-integer ``line`` or ``loc``, or a value outside the closed sets of ``Node`` and ``Edge``.
    """
    node_file, edge_file = _layer_files(asis_dir, layer)
    present = (node_file.is_file(), edge_file.is_file())
    if present == (False, False):
        return [], []
    if present != (True, True):
        missing = edge_file if present[0] else node_file
        raise ValueError(f"layer {layer!r} is incomplete: {missing} is missing")
    nodes = []
    for number, (id_, kind, name, repo, path, line, loc) in _read_rows(node_file, NODE_COLUMNS):
        try:
            nodes.append(Node(
                id_, kind, name, repo, path,
                _optional_int(node_file, number, "line", line), _optional_int(node_file, number, "loc", loc),
            ))
        except ValueError as exc:
            raise ValueError(f"{node_file}: row {number}: {exc}") from None
    edges = []
    for number, (src, dst, rel, confidence, evidence) in _read_rows(edge_file, EDGE_COLUMNS):
        try:
            edges.append(Edge(src, dst, rel, confidence, evidence))
        except ValueError as exc:
            raise ValueError(f"{edge_file}: row {number}: {exc}") from None
    return nodes, edges


# -- render -------------------------------------------------------------------


def _empty(value: object) -> bool:
    return value is None or value == ""


def _fill(winner: Node, other: Node) -> Node:
    """``winner``, with every empty field taken from ``other`` (a ``loc`` of 0 is a value, not an empty one)."""
    changes = {
        field: getattr(other, field)
        for field in ("kind", "name", "repo", "path", "line", "loc")
        if _empty(getattr(winner, field)) and not _empty(getattr(other, field))
    }
    return replace(winner, **changes) if changes else winner


def _edge_rank(edge: Edge) -> tuple:
    return (-float(edge.confidence), edge.evidence)


def merge_layers(asis_dir: Path) -> tuple[int, int]:
    """Rebuild ``graph/nodes.csv`` and ``graph/edges.csv`` from the layers; return ``(nodes, edges)`` written.

    A node id in several layers is one row, each field taken from the most specific layer (the
    last of ``LAYER_ORDER``) that has a value for it. Edges with the same ``(src, dst, rel)`` are one
    row: the highest confidence, then the lexicographically smallest evidence. Rows come out ordered
    by id and by ``(src, dst, rel)``. A layer no phase has written is just empty.

    Raises:
        ValueError: a layer file is damaged (see :func:`read_layer`).
    """
    per_layer = [read_layer(asis_dir, layer) for layer in LAYER_ORDER]
    merged_nodes: dict[str, Node] = {}
    for nodes, _edges in reversed(per_layer):  # most specific layer first
        for node in nodes:
            current = merged_nodes.get(node.id)
            merged_nodes[node.id] = node if current is None else _fill(current, node)
    best_edges: dict[tuple[str, str, str], Edge] = {}
    for _nodes, edges in per_layer:
        for edge in edges:
            key = (edge.src, edge.dst, edge.rel)
            current = best_edges.get(key)
            if current is None or _edge_rank(edge) < _edge_rank(current):
                best_edges[key] = edge
    node_rows = [_node_row(merged_nodes[node_id]) for node_id in sorted(merged_nodes)]
    edge_rows = [_edge_row(best_edges[key]) for key in sorted(best_edges)]
    root = Path(asis_dir)
    (root / _NODES_RENDER).parent.mkdir(parents=True, exist_ok=True)
    (root / _NODES_RENDER).write_bytes(_csv_bytes(NODE_COLUMNS, node_rows))
    (root / _EDGES_RENDER).write_bytes(_csv_bytes(EDGE_COLUMNS, edge_rows))
    return len(node_rows), len(edge_rows)


def dangling_targets(nodes, edges) -> list[str]:
    """The ids that an edge starts from or points to and that have no node, each once, sorted."""
    known = {node.id for node in nodes}
    return sorted({end for edge in edges for end in (edge.src, edge.dst) if end not in known})
