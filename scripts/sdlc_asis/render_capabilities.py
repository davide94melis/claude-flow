"""The render of phase 6: graph layer, ``capabilities.yaml``, ``service-map.mmd`` and ``traceability.csv`` (plan 04d).

Everything is rendered from ``capability-map.csv`` (the structure, deterministic) and from the ledger (the names the
model gave, and the claims that mention a capability). One write path serves both the build and the render that
runs after ``apply`` (DP04d-8): :func:`render_capabilities`. :func:`render_outputs` computes every byte in memory
first; :func:`write_outputs` then writes, merges the layers and refreshes the manifest.

This module imports ``capabilities``; ``capabilities`` never imports this one.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .capabilities import (
    EXTRACTOR,
    EXTRACTOR_VERSION,
    MAP_PATH,
    NOT_READ,
    PROMPT_NAME,
    PROMPT_VERSION,
    GraphUnion,
    MapRow,
    accepted_relation_entries,
    claims_last_rev_strict,
    descendant_units,
    read_facts,
    read_jsonl_strict,
    read_map,
    build_map,
    map_bytes,
    read_union,
    relation_weights,
    rule_claims,
    unit_map,
)
from .communities import cap_key, parse_cap_id
from .graph import Edge, Node, file_node_id, merge_layers, write_layer
from .scan import ScanEnvironmentError, ScanRefused, _gate, _settings
from .spans import parse_locator, split_repo_source
from .writer import card_hash, refresh_manifest

CAPABILITIES_YAML = "as-is/capabilities.yaml"
TRACEABILITY_PATH = "as-is/traceability.csv"
TRACE_COLUMNS = ("claim", "capability", "node", "evidence")
SERVICE_MAP_PATH = "as-is/service-map.mmd"
FRONTIER_PATH = "as-is/graph/layers/capabilities.frontier.csv"
FRONTIER_HEADER = "node,reason,evidence\n"
NAME_SEPARATOR = ": "
NAME_CLAIM_RE = re.compile(r"AS-CAP-[0-9]{3}")

_LAYER_PREFIX = "as-is/graph/layers/capabilities"
_GRAPH_NODES = "as-is/graph/nodes.csv"
_GRAPH_EDGES = "as-is/graph/edges.csv"
_SYMBOLS_PATH = "as-is/be/symbols.jsonl"
_INVENTORY_PATH = "as-is/inventory.jsonl"
_RULE_PREFIX = "RULE:"


@dataclass(frozen=True)
class NameInfo:
    """The name of a capability: ``name_from`` is the capability whose claim holds it (itself, or a descendant)."""

    name: str
    description: str
    claim: str
    status: str
    name_from: str


@dataclass(frozen=True)
class RenderOutputs:
    """Every output of the render, in memory. ``graph/nodes.csv`` and ``edges.csv`` are written by ``merge_layers``."""

    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    yaml: bytes
    service_map: bytes
    traceability: bytes
    name_claims: tuple[dict, ...]


# -- names -------------------------------------------------------------------------


def name_claims(claims: Mapping[str, dict]) -> dict[str, dict]:
    """Capability -> its name claim: last revision, ``AS-CAP-NNN``, ``design-recovery``, not refuted, one ``CAP-``.

    With more than one such claim for a capability the highest id wins.
    """
    found: dict[str, dict] = {}
    for claim in claims.values():
        cid = claim.get("id")
        if not isinstance(cid, str) or not NAME_CLAIM_RE.fullmatch(cid):
            continue
        if claim.get("kind") != "design-recovery" or claim.get("status") == "refuted":
            continue
        scope = claim.get("scope")
        caps = scope.get("capabilities") if isinstance(scope, dict) else None
        if not isinstance(caps, list) or len(caps) != 1 or not isinstance(caps[0], str) or not parse_cap_id(caps[0]):
            continue
        current = found.get(caps[0])
        if current is None or cid > current["id"]:
            found[caps[0]] = claim
    return dict(sorted(found.items()))


def _children(rows: Iterable[MapRow]) -> dict[str, list[str]]:
    children: dict[str, list[str]] = {}
    for row in rows:
        if row.member_kind == "capability" and row.member not in children.setdefault(row.capability, []):
            children[row.capability].append(row.member)
    return children


def _all_caps(rows: Iterable[MapRow]) -> list[str]:
    caps: set[str] = set()
    for row in rows:
        caps.add(row.capability)
        if row.member_kind == "capability":
            caps.add(row.member)

    return sorted(caps, key=cap_key)


def _split_statement(statement: str) -> tuple[str, str]:
    name, sep, description = statement.partition(NAME_SEPARATOR)
    return (name, description) if sep else (statement, "")


def display_names(rows: Sequence[MapRow], own: Mapping[str, dict]) -> dict[str, NameInfo]:
    """Capability -> :class:`NameInfo`: its own claim, or the one of its only child (recursively).

    A capability with two or more children and no claim of its own has no entry.
    """
    children = _children(rows)
    result: dict[str, NameInfo] = {}

    def resolve(cap: str) -> NameInfo | None:
        if cap in result:
            return result[cap]
        claim = own.get(cap)
        info: NameInfo | None = None
        if claim is not None:
            name, description = _split_statement(claim.get("statement", ""))
            info = NameInfo(name, description, claim["id"], str(claim.get("status", "")), cap)
        elif len(children.get(cap, ())) == 1:
            info = resolve(children[cap][0])
        if info is not None:
            result[cap] = info
        return info

    for cap in _all_caps(rows):
        resolve(cap)
    return dict(sorted(result.items()))


def provisional_labels(rows: Sequence[MapRow], module_of_unit: Mapping[str, str]) -> dict[str, str]:
    """Capability -> a label made of facts: the module with most units below it, ``" +N"`` for the other modules.

    On a tie the smallest module name wins. Without any module the label is the smallest unit.
    """
    below = descendant_units(rows)
    labels: dict[str, str] = {}
    for cap in _all_caps(rows):
        units = below.get(cap, frozenset())
        counts: dict[str, int] = {}
        for unit in units:
            module = module_of_unit.get(unit)
            if module:
                counts[module] = counts.get(module, 0) + 1
        if counts:
            main = min(counts, key=lambda m: (-counts[m], m))
            labels[cap] = main + (f" +{len(counts) - 1}" if len(counts) > 1 else "")
        else:
            labels[cap] = min(units) if units else cap
    return labels


# -- graph layer -------------------------------------------------------------------


def layer_rows(
    rows: Sequence[MapRow],
    display: Mapping[str, str],
    rule_anchor: Mapping[str, tuple[str, str, int]],
    stale_rules: Iterable[str] = (),
) -> tuple[list[Node], list[Edge]]:
    """The nodes (``capability``, ``rule``) and one ``CONTAINS`` edge ``0.6`` per map row, evidence = its CSV line.

    A ``RULE:`` row whose claim id is in ``stale_rules`` yields no node and no edge; the other rows keep their
    line number, because the map file does not change.
    """
    stale = set(stale_rules)
    nodes: dict[str, Node] = {}
    for cap in _all_caps(rows):
        nodes[cap] = Node(cap, "capability", display.get(cap, cap))
    edges: list[Edge] = []
    for index, row in enumerate(rows):
        if row.member_kind == "rule" and row.member.startswith(_RULE_PREFIX):
            claim_id = row.member[len(_RULE_PREFIX):]
            if claim_id in stale:
                continue
            anchor = rule_anchor.get(claim_id)
            nodes[row.member] = (
                Node(row.member, "rule", claim_id, anchor[0], anchor[1], anchor[2]) if anchor
                else Node(row.member, "rule", claim_id)
            )
        edges.append(Edge(row.capability, row.member, "CONTAINS", "0.6", f"{MAP_PATH}#L{index + 2}"))
    return list(nodes.values()), edges


# -- yaml --------------------------------------------------------------------------


def capabilities_document(
    rows: Sequence[MapRow],
    names: Mapping[str, NameInfo],
    labels: Mapping[str, str],
    union: GraphUnion,
    unassigned_units: Iterable[str],
    unassigned_rules: Iterable[str],
    stale_rules: Iterable[str] = (),
    *,
    relations_used: int = 0,
    relations_skipped: int = 0,
) -> dict:
    """The content of ``capabilities.yaml``; ``None`` where a value is missing.

    ``units`` is the number of unit members among the descendants of the capability (its own for L3), ``rules`` the
    number of ``RULE:`` rows among them: the caller passes ``rows`` without the stale rules, which are listed in
    ``stale_rules``. ``name_from`` is the capability whose claim gives the name (itself when the claim is its own).
    ``relations_used`` and ``relations_skipped`` count the accepted foreign keys that weighed, or did not, in the
    grouping (DP04d-17): they describe the ledger of the render, not necessarily the one of the build (DP04d-19).
    """
    children = _children(rows)
    parent: dict[str, str] = {kid: cap for cap, kids in children.items() for kid in kids}
    units = descendant_units(rows)
    own_rules: dict[str, int] = {}
    for row in rows:
        if row.member_kind == "rule":
            own_rules[row.capability] = own_rules.get(row.capability, 0) + 1

    def rule_count(cap: str) -> int:
        return own_rules.get(cap, 0) + sum(rule_count(kid) for kid in children.get(cap, ()))

    entries = []
    for cap in _all_caps(rows):
        info = names.get(cap)
        parsed = parse_cap_id(cap)
        entries.append({
            "id": cap,
            "level": parsed[0] if parsed else None,
            "parent": parent.get(cap),
            "children": sorted(children.get(cap, []), key=cap_key),
            "name": info.name if info else None,
            "description": (info.description or None) if info else None,
            "claim": info.claim if info else None,
            "claim_status": info.status if info else None,
            "name_from": info.name_from if info else None,
            "label": labels.get(cap),
            "units": len(units.get(cap, ())),
            "rules": rule_count(cap),
        })
    return {
        "schema_version": 1,
        "layers": list(union.layers),
        "missing_layers": list(union.missing),
        "not_read": list(NOT_READ),
        "relations_used": relations_used,
        "relations_skipped": relations_skipped,
        "capabilities": entries,
        "unassigned_units": sorted(unassigned_units),
        "unassigned_rules": sorted(unassigned_rules),
        "stale_rules": sorted(stale_rules),
    }


def yaml_text(document: dict) -> str:
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True, default_flow_style=False, width=4096)


# -- service map -------------------------------------------------------------------


def _mermaid_id(cap: str) -> str:
    return cap.replace("-", "_")


def _mermaid_label(cap: str, display: Mapping[str, str]) -> str:
    """The label of a node on one line: every control character and line separator becomes a space."""
    text = "".join(
        " " if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in f"{cap} · {display.get(cap, cap)}"
    )
    return text.replace('"', "#quot;")


def service_map_text(rows: Sequence[MapRow], display: Mapping[str, str], l3_edges: Mapping[tuple[str, str], int]) -> str:
    """A Mermaid flowchart: nested subgraphs for L1 and L2, a node per L3, an edge per pair of L3 with its count."""
    children = _children(rows)
    kids = {kid for group in children.values() for kid in group}
    lines = ["flowchart LR"]

    def emit(cap: str, depth: int) -> None:
        pad = "  " * depth
        if children.get(cap):
            lines.append(f'{pad}subgraph {_mermaid_id(cap)} ["{_mermaid_label(cap, display)}"]')
            for kid in sorted(children[cap], key=cap_key):
                emit(kid, depth + 1)
            lines.append(f"{pad}end")
        else:
            lines.append(f'{pad}{_mermaid_id(cap)}["{_mermaid_label(cap, display)}"]')

    for root in (cap for cap in _all_caps(rows) if cap not in kids):
        emit(root, 1)
    for (src, dst), count in sorted(l3_edges.items()):
        if src != dst and count > 0:
            lines.append(f"  {_mermaid_id(src)} -->|{count}| {_mermaid_id(dst)}")
    return "\n".join(lines) + "\n"


# -- traceability ------------------------------------------------------------------


def _code_anchor(fact: Mapping | None) -> tuple[str, str, int] | None:
    split = split_repo_source(fact.get("source_file")) if fact else None
    if split is None:
        return None
    try:
        line = parse_locator(fact.get("locator"))[0]
    except ValueError:
        return None
    return split[0], split[1], line


SymbolIndex = dict[tuple[str, str], dict[str, list[tuple[int, int, str]]]]


def symbol_index(symbols: Iterable[Mapping]) -> SymbolIndex:
    """``(repo, path) -> {"method": [...], "type": [...]}`` of ``(line_start, line_end, id)``, built once per render."""
    index: SymbolIndex = {}
    for sym in symbols:
        kind = sym.get("kind")
        start, end = sym.get("line_start"), sym.get("line_end")
        repo, path = sym.get("repo"), sym.get("path")
        if kind not in ("method", "type") or not isinstance(repo, str) or not isinstance(path, str):
            continue
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        index.setdefault((repo, path), {}).setdefault(kind, []).append((start, end, str(sym.get("id"))))
    return index


def _node_of(repo: str, path: str, line: int, index: SymbolIndex) -> str:
    """The narrowest method holding ``line``, else the narrowest type, else the file unit."""
    kinds = index.get((repo, path), {})
    for kind in ("method", "type"):
        holding = [(end - start, sid) for start, end, sid in kinds.get(kind, ()) if start <= line <= end]
        if holding:
            return min(holding)[1]
    return file_node_id(repo, path)


def traceability_rows(
    rows: Sequence[MapRow],
    rule_l3: Mapping[str, str],
    claims: Mapping[str, dict],
    facts: Mapping[str, dict],
    symbols: SymbolIndex,
) -> list[tuple[str, str, str, str]]:
    """``(claim, capability, node, evidence)``: rules to the code they stand on, claims to the capabilities they name.

    ``symbols`` is the :func:`symbol_index` of ``be/symbols.jsonl``.
    """
    out: set[tuple[str, str, str, str]] = set()

    def code_rows(claim_id: str, cap: str, fact_ids: Iterable[str]) -> int:
        found = 0
        for fact_id in fact_ids:
            anchor = _code_anchor(facts.get(fact_id))
            if anchor is None:
                continue
            repo, path, line = anchor
            out.add((claim_id, cap, _node_of(repo, path, line, symbols), f"@{repo}/{path}#L{line}"))
            found += 1
        return found

    for rule_id, cap in rule_l3.items():
        claim = claims.get(rule_id)
        if claim is not None:
            code_rows(rule_id, cap, claim.get("evidence") or [])
    caps = set(_all_caps(rows))
    for claim_id, claim in claims.items():
        if claim_id.startswith("AS-CAP-"):
            continue
        scope = claim.get("scope")
        named = scope.get("capabilities") if isinstance(scope, dict) else None
        if not isinstance(named, list):
            continue
        fact_ids = [*(claim.get("evidence") or []), *(claim.get("refuted_by") or [])]
        for cap in sorted({c for c in named if isinstance(c, str) and c in caps}):
            if not code_rows(claim_id, cap, fact_ids):
                out.add((claim_id, cap, "", ""))
    return sorted(out)


def _trace_bytes(rows: Iterable[tuple[str, str, str, str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(TRACE_COLUMNS)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


# -- the render --------------------------------------------------------------------


def _read_dicts(root: Path, rel: str) -> list[dict]:
    """The objects of a JSON-lines file of the ledger; a malformed line refuses (DP04d-15)."""
    return read_jsonl_strict(root / rel, rel)


def _modules(root: Path) -> dict[str, str]:
    modules: dict[str, str] = {}
    for item in _read_dicts(root, _INVENTORY_PATH):
        repo, path, module = item.get("repo"), item.get("path"), item.get("module")
        if isinstance(repo, str) and isinstance(path, str) and isinstance(module, str) and module:
            modules[file_node_id(repo, path)] = module
    return modules


def _rule_anchors(
    rows: Sequence[MapRow], claims: Mapping[str, dict], facts: Mapping[str, dict]
) -> dict[str, tuple[str, str, int]]:
    """DP04d-6: the first fact of the rule, in order of ``evidence``, that sits on a unit of the L3 holding the rule."""
    l3_units: dict[str, set[str]] = {}
    for row in rows:
        if row.level == 3 and row.member_kind not in ("capability", "rule"):
            l3_units.setdefault(row.capability, set()).add(row.member)
    anchors: dict[str, tuple[str, str, int]] = {}
    for row in rows:
        if row.member_kind != "rule":
            continue
        claim_id = row.member[len(_RULE_PREFIX):]
        for fact_id in (claims.get(claim_id) or {}).get("evidence") or []:
            anchor = _code_anchor(facts.get(fact_id))
            if anchor is not None and file_node_id(anchor[0], anchor[1]) in l3_units.get(row.capability, ()):
                anchors[claim_id] = anchor
                break
    return anchors


def render_outputs(root: Path, rows: list[MapRow], union: GraphUnion) -> RenderOutputs:
    """Every output of the render, computed in memory (no write)."""
    root = Path(root)
    gone = sorted(
        {row.member for row in rows if row.member_kind not in ("capability", "rule")} - set(union.nodes)
    )
    if gone:
        raise ScanRefused(
            f"the graph changed after capabilities-build: run capabilities-build again ({len(gone)} member(s) of "
            f"{MAP_PATH} are no longer in the graph, e.g. {gone[0]})"
        )
    claims = claims_last_rev_strict(root)
    facts = read_facts(root)
    # a bad relation claim is refused before the other reads (DP04d-16); the counts describe today's ledger (DP04d-19)
    entries = accepted_relation_entries(claims, facts)
    symbols = symbol_index(_read_dicts(root, _SYMBOLS_PATH))
    own = name_claims(claims)
    names = display_names(rows, own)
    labels = provisional_labels(rows, _modules(root))
    display = {cap: names[cap].name if cap in names else labels[cap] for cap in labels}
    live = {c["id"] for c in rule_claims(claims)}
    all_rule_l3 = {
        row.member[len(_RULE_PREFIX):]: row.capability
        for row in rows if row.member_kind == "rule" and row.member.startswith(_RULE_PREFIX)
    }
    stale_rules = sorted(rule for rule in all_rule_l3 if rule not in live)
    rule_l3 = {rule: cap for rule, cap in all_rule_l3.items() if rule in live}
    live_rows = [
        row for row in rows
        if not (row.member_kind == "rule" and row.member[len(_RULE_PREFIX):] in stale_rules)
    ]
    anchors = _rule_anchors(live_rows, claims, facts)
    nodes, edges = layer_rows(rows, display, anchors, stale_rules)

    l3_of_unit = {
        row.member: row.capability for row in rows if row.level == 3 and row.member_kind not in ("capability", "rule")
    }
    units = unit_map(union)
    counts: dict[tuple[str, str], int] = {}
    for edge in union.edges:
        a, b = l3_of_unit.get(units.get(edge.src, "")), l3_of_unit.get(units.get(edge.dst, ""))
        if a is not None and b is not None and a != b:
            counts[(a, b)] = counts.get((a, b), 0) + 1
    unassigned_units = sorted({u for u in units.values() if u not in l3_of_unit})
    unassigned_rules = sorted(rule for rule in live if rule not in all_rule_l3)

    _weights, relations_used, relations_skipped = relation_weights(entries, set(units.values()))
    document = capabilities_document(
        live_rows, names, labels, union, unassigned_units, unassigned_rules, stale_rules,
        relations_used=relations_used, relations_skipped=relations_skipped,
    )
    return RenderOutputs(
        tuple(nodes),
        tuple(edges),
        yaml_text(document).encode("utf-8"),
        service_map_text(rows, display, counts).encode("utf-8"),
        _trace_bytes(traceability_rows(rows, rule_l3, claims, facts, symbols)),
        tuple(sorted(own.values(), key=lambda claim: claim["id"])),
    )


def write_outputs(
    root: Path, outputs: RenderOutputs, extractor_versions: Mapping[str, str] | None = None
) -> list[str]:
    """Write the layer, the frontier and the three files; merge the layers; refresh the manifest (once).

    ``extractor_versions`` goes to that one refresh of the manifest.

    Returns the written paths (relative to ``root``): the layer (``nodes``, ``edges``), the frontier,
    ``graph/nodes.csv``, ``graph/edges.csv``, ``capabilities.yaml``, ``service-map.mmd``, ``traceability.csv``.

    Raises:
        ScanRefused: the layers cannot be merged or the manifest cannot be refreshed.
    """
    root = Path(root)
    write_layer(root / "as-is", "capabilities", outputs.nodes, outputs.edges)
    for rel, data in (
        (FRONTIER_PATH, FRONTIER_HEADER.encode("utf-8")),
        (CAPABILITIES_YAML, outputs.yaml),
        (SERVICE_MAP_PATH, outputs.service_map),
        (TRACEABILITY_PATH, outputs.traceability),
    ):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    try:
        merge_layers(root / "as-is")
    except (ValueError, UnicodeDecodeError, OSError) as exc:
        raise ScanRefused(str(exc)) from exc
    prompts = {PROMPT_NAME: PROMPT_VERSION} if outputs.name_claims else None
    try:
        refresh_manifest(
            root,
            extractor_versions=extractor_versions,
            prompt_versions=prompts,
            card_hashes={CAPABILITIES_YAML: card_hash(list(outputs.name_claims), PROMPT_VERSION)},
        )
    except ValueError as exc:
        raise ScanRefused(f"the manifest cannot be refreshed: {exc}") from exc
    return [
        f"{_LAYER_PREFIX}.nodes.csv", f"{_LAYER_PREFIX}.edges.csv", FRONTIER_PATH, _GRAPH_NODES, _GRAPH_EDGES,
        CAPABILITIES_YAML, SERVICE_MAP_PATH, TRACEABILITY_PATH,
    ]


def render_capabilities(root: Path | str) -> list[str]:
    """Render phase 6 from ``capability-map.csv`` and the ledger: the one write path of the build and of ``apply``."""
    root = Path(root)
    try:
        rows = read_map(root)
        if rows is None:
            raise ScanRefused(f"{MAP_PATH} not found: run `capabilities-build` first")
        union = read_union(root / "as-is")
        return write_outputs(root, render_outputs(root, rows, union))
    except ScanEnvironmentError as exc:
        raise ScanRefused(str(exc)) from exc
    except OSError as exc:
        raise ScanRefused(f"the render cannot read or write a file: {exc}") from exc


@dataclass
class BuildRun:
    """What ``capabilities_build`` did: the paths written, the warnings, and the one-line summary."""

    written: list[str]
    warnings: list[str] = field(default_factory=list)
    summary: str = ""


def _summary(outputs: RenderOutputs, union: GraphUnion) -> str:
    document = yaml.safe_load(outputs.yaml)
    caps = document["capabilities"]
    per_level = [sum(1 for cap in caps if cap["level"] == level) for level in (1, 2, 3)]
    assigned_rules = sum(cap["rules"] for cap in caps if cap["level"] == 3)
    unassigned_rules = len(document["unassigned_rules"])
    units = len(set(unit_map(union).values()))
    return (
        f"capabilities: {per_level[0]} level 1, {per_level[1]} level 2, {per_level[2]} level 3; "
        f"units {units} ({len(document['unassigned_units'])} unassigned); "
        f"rules {assigned_rules + unassigned_rules} ({unassigned_rules} unassigned)"
    )


def capabilities_build(
    project_root: Path | str, *, sdlc_local: Path | None = None, checkouts_dir: Path | None = None
) -> BuildRun:
    """Run the deterministic half of phase 6: group the graph into capabilities and write the map and the render.

    Gate and settings as for ``scan``. Everything is computed in memory first: nothing is written if the gate, a
    setting, a layer, the previous map, the ledger or the render fails.

    From the write of ``capability-map.csv`` on, a failure (a file that cannot be written, layers that cannot be
    merged, a manifest that cannot be refreshed) leaves the new map and the outputs written so far, in this order:
    the ``capabilities`` layer, the frontier, ``capabilities.yaml``, ``service-map.mmd``, ``traceability.csv``, the
    merged graph and last the manifest, which is refreshed once, with the extractor version. Nothing is rolled back;
    running ``capabilities-build`` again rewrites everything and gives the same bytes.

    Raises:
        ScanRefused: the project fails the gate, a setting is invalid, a layer, the previous map or a line of the
            ledger is malformed, a relation claim is malformed or repeats a relation already accepted by another
            claim, or the manifest cannot be refreshed.
        ScanEnvironmentError: the ``scan`` or the ``backend`` layer is missing.
    """
    root = Path(project_root)
    warnings = _gate(root, sdlc_local, checkouts_dir)
    _settings(root, sdlc_local, checkouts_dir)
    rows, union = build_map(root)
    outputs = render_outputs(root, rows, union)
    warnings += [
        f"the {layer} layer of the graph is missing: its nodes and edges are not part of the capabilities"
        for layer in union.missing
    ]
    (root / MAP_PATH).parent.mkdir(parents=True, exist_ok=True)
    (root / MAP_PATH).write_bytes(map_bytes(rows))
    written = [MAP_PATH, *write_outputs(root, outputs, {EXTRACTOR: EXTRACTOR_VERSION})]
    return BuildRun(written, warnings, _summary(outputs, union))
