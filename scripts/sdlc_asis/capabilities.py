"""The capability map of phase 6: units, weights, rules and the rows of ``capability-map.csv`` (plan 04d).

This module is the deterministic skeleton of the phase. It reads the five graph layers that earlier phases wrote
(never the ``capabilities`` layer, or the grouping would depend on itself), reduces the nodes to *units*
(DP04d-1), weighs the pairs of units with integer weights (DP04d-2) and adds a weight for each foreign key that
phase 2 accepted (DP04d-16, DP04d-17), groups them with :mod:`sdlc_asis.communities` into three levels, and
assigns the ledger rules (DP04d-6). The result is a list of :class:`MapRow`, serialised by :func:`map_bytes` as
``as-is/capability-map.csv`` (DP04d-7). Rendering the graph layer and the other outputs from that file is the job
of ``render_capabilities``, which imports this module and never the other way round.

Nothing here writes a file or runs the gate: :func:`build_map` only reads.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .communities import (
    Weights,
    assign_ids,
    cap_key,
    communities_of,
    louvain_passes,
    parse_cap_id,
    three_levels,
)
from .db_relations import RelationsError, accepted_relations
from .graph import LAYER_ORDER, NODE_KINDS, Edge, Node, _edge_rank, _fill, file_node_id, read_layer
from .ledger import Row, project_last_rev, read_jsonl
from .scan import ScanEnvironmentError, ScanRefused
from .spans import split_repo_source

MAP_PATH = "as-is/capability-map.csv"
MAP_COLUMNS = ("capability", "level", "member", "member_kind")
CONTAINS_CONFIDENCE = "0.6"
CONFIDENCE_WEIGHT = {"1.0": 10, "0.9": 9, "0.6": 6, "0.5": 5, "0.2": 2}
OWN_UNIT_KINDS = frozenset({"table", "job", "interface", "endpoint"})
READ_LAYERS = tuple(layer for layer in LAYER_ORDER if layer != "capabilities")
REQUIRED_LAYERS = {"scan": "scan", "backend": "backend-extract"}
FK_WEIGHT = 9
NOT_READ = ("as-is/int/file-interfaces.csv",)
EXTRACTOR = "louvain"
EXTRACTOR_VERSION = "1.0"
PROMPT_NAME = "capabilities-names"
PROMPT_VERSION = "1.0"

_CLAIMS_PATH = "as-is/claims.jsonl"
_EVIDENCE_PATH = "as-is/evidence.ndjson"
_LAYERS_DIR = "graph/layers"


@dataclass(frozen=True)
class MapRow:
    capability: str
    level: int
    member: str
    member_kind: str


@dataclass(frozen=True)
class GraphUnion:
    """What ``graph.merge_layers`` would write with the ``READ_LAYERS`` only.

    The fusion uses the private helpers of ``graph.py`` (``_fill``, ``_edge_rank``), so it stays equal to
    ``merge_layers`` if that rule changes.
    """

    nodes: dict[str, Node]
    edges: tuple[Edge, ...]
    layers: tuple[str, ...]
    missing: tuple[str, ...]


# -- the union of the layers ----------------------------------------------------


def read_union(asis_dir: Path) -> GraphUnion:
    """The union of the ``READ_LAYERS`` with the rule of ``graph.merge_layers`` (most specific layer per field).

    Raises:
        ScanEnvironmentError: the ``scan`` or the ``backend`` layer is missing.
        ScanRefused: a layer is incomplete or malformed.
    """
    base = Path(asis_dir) / _LAYERS_DIR
    per_layer: list[tuple[list[Node], list[Edge]]] = []
    present: list[str] = []
    missing: list[str] = []
    for layer in READ_LAYERS:
        absent = not (base / f"{layer}.nodes.csv").is_file() and not (base / f"{layer}.edges.csv").is_file()
        if absent:
            if layer in REQUIRED_LAYERS:
                raise ScanEnvironmentError(
                    f"the {layer} layer of the graph is missing: run `{REQUIRED_LAYERS[layer]}` first"
                )
            missing.append(layer)
            continue
        try:
            per_layer.append(read_layer(asis_dir, layer))
        except (ValueError, UnicodeDecodeError, OSError) as exc:
            raise ScanRefused(str(exc)) from exc
        present.append(layer)
    nodes: dict[str, Node] = {}
    for layer_nodes, _edges in reversed(per_layer):
        for node in layer_nodes:
            current = nodes.get(node.id)
            nodes[node.id] = node if current is None else _fill(current, node)
    best: dict[tuple[str, str, str], Edge] = {}
    for _nodes, layer_edges in per_layer:
        for edge in layer_edges:
            key = (edge.src, edge.dst, edge.rel)
            current = best.get(key)
            if current is None or _edge_rank(edge) < _edge_rank(current):
                best[key] = edge
    return GraphUnion(
        dict(sorted(nodes.items())), tuple(best[key] for key in sorted(best)), tuple(present), tuple(missing)
    )


# -- units and weights -----------------------------------------------------------


def unit_map(union: GraphUnion) -> dict[str, str]:
    """Node id -> unit id (DP04d-1)."""
    nodes = union.nodes
    table_of: dict[str, str] = {}
    for edge in union.edges:
        if (edge.rel == "CONTAINS" and edge.src.startswith("TBL:") and edge.dst.startswith("COL:")
                and edge.src in nodes and edge.dst in nodes):
            table_of.setdefault(edge.dst, edge.src)
    units: dict[str, str] = {}
    for node_id, node in nodes.items():
        unit = node_id
        if node.kind == "column":
            fallback = "TBL:" + node_id[len("COL:"):].split(".", 1)[0] if node_id.startswith("COL:") else ""
            unit = table_of.get(node_id) or (fallback if fallback in nodes else node_id)
        elif node.kind not in OWN_UNIT_KINDS and node.repo and node.path:
            file_id = file_node_id(node.repo, node.path)
            if file_id in nodes:
                unit = file_id
        units[node_id] = unit
    return units


def unit_weights(union: GraphUnion, units: Mapping[str, str]) -> Weights:
    """Weight of each pair of units: the sum of ``confidence * 10`` over the edges between them (DP04d-2)."""
    weights: Weights = {}
    for edge in union.edges:
        a, b = units.get(edge.src), units.get(edge.dst)
        if a is None or b is None or a == b:
            continue
        pair = (a, b) if a < b else (b, a)
        weights[pair] = weights.get(pair, 0) + CONFIDENCE_WEIGHT[edge.confidence]
    return dict(sorted(weights.items()))


def accepted_relation_entries(claims: Mapping[str, dict], facts: Mapping[str, dict]) -> list[dict]:
    """The accepted foreign keys of phase 2: the entries that ``relations.accepted.yaml`` renders (DP04d-16).

    ``claims`` are the last revisions; the ledger is the source, the file is not read.

    Raises:
        ScanRefused: a relation claim is malformed or repeats a relation already accepted by another claim (the
            message of :class:`RelationsError`, which names the claim).
    """
    try:
        return accepted_relations(claims.values(), facts)
    except RelationsError as exc:
        raise ScanRefused(str(exc)) from exc


def relation_weights(entries: list[dict], units: set[str]) -> tuple[Weights, int, int]:
    """``(weights, used, skipped)``: ``FK_WEIGHT`` for the pair of ``TBL:`` units of each relation (DP04d-17).

    The keys are ordered pairs ``(a, b)`` with ``a < b``, like those of :func:`unit_weights`, and entries on the same
    pair add up. An entry is *used* when both tables are units and they differ, *skipped* otherwise (a table that is
    not in the graph, or a relation of a table to itself): ``used + skipped == len(entries)``. The ``confidence`` of
    the entry is not read.
    """
    weights: Weights = {}
    used = skipped = 0
    for entry in entries:
        a, b = f"TBL:{entry['table']}", f"TBL:{entry['parentTable']}"
        if a == b or a not in units or b not in units:
            skipped += 1
            continue
        pair = (a, b) if a < b else (b, a)
        weights[pair] = weights.get(pair, 0) + FK_WEIGHT
        used += 1
    return dict(sorted(weights.items())), used, skipped


# -- ledger: facts and rules -------------------------------------------------------


def _strict_rows(path: Path, rel: str) -> list[Row]:
    """The rows of a JSON-lines file (none when it is missing); a malformed line refuses (DP04d-15)."""
    if not path.is_file():
        return []
    try:
        rows, errors = read_jsonl(path)
    except (OSError, ValueError) as exc:
        raise ScanRefused(f"{rel} cannot be read: {exc}") from exc
    if errors:
        line, why = errors[0]
        more = f" ({len(errors)} malformed lines in all)" if len(errors) > 1 else ""
        raise ScanRefused(f"{rel}, line {line}: {why}{more}: a broken ledger is not built upon")
    return rows


def read_jsonl_strict(path: Path, rel: str) -> list[dict]:
    """The objects of the JSON-lines file ``path`` (``rel`` is the name shown in messages); empty when it is missing.

    Raises:
        ScanRefused: the file cannot be read, or a line is not a JSON object (the first one is named, with the count).
    """
    return [row.data for row in _strict_rows(Path(path), rel)]


def claims_last_rev_strict(root: Path) -> dict[str, dict]:
    """The last revision of each claim, after checking that ``claims.jsonl`` has no malformed line."""
    return project_last_rev(_strict_rows(Path(root) / _CLAIMS_PATH, _CLAIMS_PATH))


def read_facts(root: Path) -> dict[str, dict]:
    """``evidence.ndjson`` by ``fact_id`` (empty when the file is missing)."""
    rows = read_jsonl_strict(Path(root) / _EVIDENCE_PATH, _EVIDENCE_PATH)
    return {row["fact_id"]: row for row in rows if isinstance(row.get("fact_id"), str)}


def rule_claims(claims: Mapping[str, dict]) -> list[dict]:
    """Last revisions of ``design-recovery`` claims with a string ``behavior.given``, not refuted (DP04d-6)."""
    return sorted(
        (
            c for c in claims.values()
            if c.get("kind") == "design-recovery" and c.get("status") != "refuted"
            and isinstance(c.get("behavior"), dict) and isinstance(c["behavior"].get("given"), str)
        ),
        key=lambda c: c["id"],
    )


def assign_rules(
    rules: list[dict], facts: Mapping[str, dict], l3_of_unit: Mapping[str, str]
) -> tuple[dict[str, str], list[str]]:
    """``(rule id -> L3, unassigned rule ids)``: the L3 holding most of the rule's facts, the lowest capability number on a tie."""
    assigned: dict[str, str] = {}
    unassigned: list[str] = []
    for rule in rules:
        counts: dict[str, int] = {}
        for fact_id in rule.get("evidence") or []:
            fact = facts.get(fact_id)
            split = split_repo_source(fact.get("source_file")) if fact else None
            if split is None:
                continue
            l3 = l3_of_unit.get(file_node_id(*split))
            if l3 is not None:
                counts[l3] = counts.get(l3, 0) + 1
        if counts:
            assigned[rule["id"]] = min(counts, key=lambda c: (-counts[c], cap_key(c)))
        else:
            unassigned.append(rule["id"])
    return assigned, sorted(unassigned)


# -- rows ------------------------------------------------------------------------


def descendant_units(rows: Iterable[MapRow]) -> dict[str, frozenset[str]]:
    """Capability id -> the units under it, through every level (rules are not units)."""
    children: dict[str, list[str]] = {}
    units: dict[str, set[str]] = {}
    for row in rows:
        if row.member_kind == "capability":
            children.setdefault(row.capability, []).append(row.member)
        elif row.member_kind != "rule":
            units.setdefault(row.capability, set()).add(row.member)
    result: dict[str, frozenset[str]] = {}

    def collect(cap: str) -> frozenset[str]:
        if cap not in result:
            found = set(units.get(cap, ()))
            for child in children.get(cap, ()):
                found |= collect(child)
            result[cap] = frozenset(found)
        return result[cap]

    for cap in sorted({*children, *units}):
        collect(cap)
    return result


def used_ids(rows: Iterable[MapRow] | None, claim_revisions: Iterable[dict]) -> set[str]:
    """Ids present in the map or cited by ``scope.capabilities`` of any revision of any claim (DP04d-5)."""
    used: set[str] = set()
    for row in rows or ():
        used.add(row.capability)
        if row.member_kind == "capability":
            used.add(row.member)
    for revision in claim_revisions:
        scope = revision.get("scope")
        caps = scope.get("capabilities") if isinstance(scope, dict) else None
        if isinstance(caps, list):
            used.update(c for c in caps if isinstance(c, str))
    return {u for u in used if parse_cap_id(u)}


def compute_rows(
    union: GraphUnion,
    claims: Mapping[str, dict],
    claim_revisions: Iterable[dict],
    facts: Mapping[str, dict],
    previous: list[MapRow] | None,
) -> list[MapRow]:
    """The rows of ``capability-map.csv`` (no I/O).

    Raises:
        ScanRefused: a relation claim is malformed or repeats an accepted relation (DP04d-16).
    """
    units = unit_map(union)
    weights = unit_weights(union, units)
    fk_weights, _used, _skipped = relation_weights(accepted_relation_entries(claims, facts), set(units.values()))
    for pair, weight in fk_weights.items():
        weights[pair] = weights.get(pair, 0) + weight
    passes = louvain_passes(dict(sorted(weights.items())))
    if not passes:
        return []
    partitions = three_levels(passes)  # (L1, L2, L3)
    used = used_ids(previous, claim_revisions)
    before = descendant_units(previous or [])
    ids: dict[int, dict[str, frozenset[str]]] = {}
    for level, partition in zip((1, 2, 3), partitions):
        comms = sorted(communities_of(partition).values(), key=min)
        prior = {cap: u for cap, u in before.items() if (p := parse_cap_id(cap)) and p[0] == level}
        ids[level] = assign_ids(level, comms, prior, used)
    owner: dict[int, dict[str, str]] = {
        level: {u: cap for cap, members in found.items() for u in members} for level, found in ids.items()
    }
    rows: list[MapRow] = []
    for level in (1, 2):
        for cap, members in ids[level].items():
            kids = {owner[level + 1][u] for u in members}
            rows.extend(MapRow(cap, level, kid, "capability") for kid in kids)
    for cap, members in ids[3].items():
        rows.extend(MapRow(cap, 3, u, union.nodes[u].kind) for u in members)
    rules = rule_claims(claims)
    assigned, _unassigned = assign_rules(rules, facts, owner[3])
    rows.extend(MapRow(cap, 3, f"RULE:{rule}", "rule") for rule, cap in assigned.items())

    def order(row: MapRow) -> tuple:
        parsed = parse_cap_id(row.capability)
        return (row.level, parsed[1] if parsed else 0, row.capability, row.member)

    return sorted(rows, key=order)


def map_bytes(rows: Iterable[MapRow]) -> bytes:
    """The rows as ``capability-map.csv``: UTF-8, LF, header, final newline."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(MAP_COLUMNS)
    writer.writerows((r.capability, r.level, r.member, r.member_kind) for r in rows)
    return buffer.getvalue().encode("utf-8")


def read_map(root: Path) -> list[MapRow] | None:
    """The map of ``root`` (``None`` when the file is missing).

    Raises:
        ScanRefused: the header is wrong, or a row has the wrong shape, a non-``CAP-`` id or an incoherent level.
    """
    path = Path(root) / MAP_PATH
    if not path.is_file():
        return None

    def refuse(line: int, why: str) -> ScanRefused:
        return ScanRefused(f"{MAP_PATH}, line {line}: {why}")

    try:
        table = list(csv.reader(io.StringIO(path.read_bytes().decode("utf-8"), newline="")))
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise ScanRefused(f"{MAP_PATH} cannot be read: {exc}") from exc
    if not table or tuple(table[0]) != MAP_COLUMNS:
        raise refuse(1, f"the header must be {','.join(MAP_COLUMNS)}")
    rows: list[MapRow] = []
    for number, fields in enumerate(table[1:], start=2):
        if len(fields) != len(MAP_COLUMNS):
            raise refuse(number, f"expected {len(MAP_COLUMNS)} fields, found {len(fields)}")
        capability, level_text, member, kind = fields
        parsed = parse_cap_id(capability)
        if parsed is None:
            raise refuse(number, f"{capability!r} is not a CAP- id")
        if level_text != str(parsed[0]):
            raise refuse(number, f"level {level_text!r} does not match {capability}")
        if kind not in NODE_KINDS:
            raise refuse(number, f"unknown member_kind {kind!r}")
        if kind == "capability":
            child = parse_cap_id(member)
            if child is None or child[0] != parsed[0] + 1:
                raise refuse(number, f"member {member!r} is not a capability one level below {capability}")
        elif parsed[0] < 3:
            raise refuse(number, f"a level-{parsed[0]} capability has capability members only, found {kind!r}")
        if kind == "rule" and not member.startswith("RULE:"):
            raise refuse(number, f"member {member!r} of kind rule does not start with RULE:")
        if kind != "rule" and member.startswith("RULE:"):
            raise refuse(number, f"member {member!r} starts with RULE: but its member_kind is {kind!r}")
        rows.append(MapRow(capability, parsed[0], member, kind))
    return rows


def build_map(root: Path) -> tuple[list[MapRow], GraphUnion]:
    """Read the graph, the ledger and the previous map of ``root`` and compute the rows (no write, no gate).

    Raises:
        ScanRefused: a layer, the previous map or a line of the ledger is malformed, or a relation claim is
            malformed or repeats an accepted relation (DP04d-16).
    """
    root = Path(root)
    union = read_union(root / "as-is")
    claim_rows = _strict_rows(root / _CLAIMS_PATH, _CLAIMS_PATH)
    claims = project_last_rev(claim_rows)
    revisions = [row.data for row in claim_rows]
    rows = compute_rows(union, claims, revisions, read_facts(root), read_map(root))
    return rows, union
