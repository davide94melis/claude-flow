"""Task 4 (plan 04d) - the render of phase 6: layer, yaml, service map, traceability.

Pure and in memory (the file level is exercised on the demo by the build tests of Task 5).
"""
from __future__ import annotations

import json

import pytest
import yaml

from sdlc_asis import render_capabilities as rc
from sdlc_asis.capabilities import GraphUnion, MapRow
from sdlc_asis.graph import Node
from sdlc_asis.render_capabilities import (
    FRONTIER_HEADER,
    NameInfo,
    capabilities_document,
    display_names,
    layer_rows,
    name_claims,
    provisional_labels,
    service_map_text,
    symbol_index,
    traceability_rows,
    yaml_text,
)


def _claim(cid, caps, statement="Emettere le fatture: genera le fatture dagli ordini.", status="inferred",
           kind="design-recovery", rev=1, **extra):
    claim = {"id": cid, "rev": rev, "statement": statement, "kind": kind, "status": status,
             "evidence": ["f#00000001"], "scope": {"capabilities": caps}}
    claim.update(extra)
    return claim


def _chain():
    """L1-01 -> L2-01 -> L3-01 (single children), plus L1-02 -> L2-02 -> {L3-02, L3-03}."""
    return [
        MapRow("CAP-L1-01", 1, "CAP-L2-01", "capability"),
        MapRow("CAP-L1-02", 1, "CAP-L2-02", "capability"),
        MapRow("CAP-L2-01", 2, "CAP-L3-01", "capability"),
        MapRow("CAP-L2-02", 2, "CAP-L3-02", "capability"),
        MapRow("CAP-L2-02", 2, "CAP-L3-03", "capability"),
        MapRow("CAP-L3-01", 3, "F:@r/A.java", "file"),
        MapRow("CAP-L3-02", 3, "F:@r/B.java", "file"),
        MapRow("CAP-L3-02", 3, "TBL:T", "table"),
        MapRow("CAP-L3-03", 3, "F:@r/C.java", "file"),
        MapRow("CAP-L3-03", 3, "RULE:AS-BE-001", "rule"),
    ]


def test_name_claim_is_the_live_cap_claim_of_one_capability():
    claims = {
        "AS-CAP-001": _claim("AS-CAP-001", ["CAP-L3-01"]),
        "AS-CAP-002": _claim("AS-CAP-002", ["CAP-L3-02"], status="refuted"),
        "AS-CAP-003": _claim("AS-CAP-003", ["CAP-L3-03", "CAP-L3-02"]),  # two capabilities: not a name
        "AS-CAP-004": _claim("AS-CAP-004", ["CAP-L3-01"], statement="Fatturare: altro."),  # higher id wins
        "AS-X-001": _claim("AS-X-001", ["CAP-L3-03"]),  # not a name id
        "AS-CAP-005": _claim("AS-CAP-005", ["CAP-L3-03"], kind="declared"),
    }
    found = name_claims(claims)
    assert sorted(found) == ["CAP-L3-01"]
    assert found["CAP-L3-01"]["id"] == "AS-CAP-004"
    names = display_names(_chain(), {"CAP-L3-03": _claim("AS-CAP-001", ["CAP-L3-03"])})
    assert names["CAP-L3-03"] == NameInfo(
        "Emettere le fatture", "genera le fatture dagli ordini.", "AS-CAP-001", "inferred", "CAP-L3-03"
    )
    assert "CAP-L3-02" not in names


def test_single_child_capability_borrows_the_name_of_its_child():
    own = {"CAP-L3-01": _claim("AS-CAP-001", ["CAP-L3-01"])}
    names = display_names(_chain(), own)
    for cap in ("CAP-L1-01", "CAP-L2-01", "CAP-L3-01"):
        assert names[cap].name == "Emettere le fatture"
        assert names[cap].name_from == "CAP-L3-01"
    # two children: no name of its own, nothing borrowed
    assert "CAP-L2-02" not in names and "CAP-L1-02" not in names


def test_provisional_label_is_the_main_module():
    rows = [MapRow("CAP-L3-01", 3, f"F:@r/{i}.java", "file") for i in range(4)]
    rows += [MapRow("CAP-L3-01", 3, "F:@r/z.sh", "file"), MapRow("CAP-L3-01", 3, "TBL:T", "table")]
    modules = {f"F:@r/{i}.java": "it.demo.of.ordini" for i in range(4)} | {"F:@r/z.sh": "batch"}
    assert provisional_labels(rows, modules) == {"CAP-L3-01": "it.demo.of.ordini +1"}
    tie = [MapRow("CAP-L3-02", 3, "F:@r/a", "file"), MapRow("CAP-L3-02", 3, "F:@r/b", "file")]
    assert provisional_labels(tie, {"F:@r/a": "zeta", "F:@r/b": "alfa"}) == {"CAP-L3-02": "alfa +1"}
    # no module at all: the smallest unit
    assert provisional_labels(tie, {}) == {"CAP-L3-02": "F:@r/a"}
    # parents count the units of their descendants
    labels = provisional_labels(_chain(), {"F:@r/A.java": "m1", "F:@r/B.java": "m2", "F:@r/C.java": "m2"})
    assert labels["CAP-L1-02"] == "m2" and labels["CAP-L1-01"] == "m1"


def test_layer_rows_contains_edges_point_at_their_map_row():
    rows = _chain()
    display = {cap: f"name {cap}" for cap in ("CAP-L1-01", "CAP-L1-02", "CAP-L2-01", "CAP-L2-02",
                                                "CAP-L3-01", "CAP-L3-02", "CAP-L3-03")}
    nodes, edges = layer_rows(rows, display, {"AS-BE-001": ("r", "C.java", 12)})
    assert len(edges) == len(rows)
    for i, (row, edge) in enumerate(zip(rows, edges)):
        assert (edge.src, edge.dst, edge.rel, edge.confidence) == (row.capability, row.member, "CONTAINS", "0.6")
        assert edge.evidence == f"as-is/capability-map.csv#L{i + 2}"
    by_id = {n.id: n for n in nodes}
    assert by_id["CAP-L3-01"] == Node("CAP-L3-01", "capability", "name CAP-L3-01")
    assert by_id["RULE:AS-BE-001"] == Node("RULE:AS-BE-001", "rule", "AS-BE-001", "r", "C.java", 12)
    assert len(nodes) == 7 + 1  # seven capabilities and one rule; units belong to other layers


def test_yaml_document_has_the_keys_in_order_and_is_stable():
    rows = _chain()
    own = {"CAP-L3-01": _claim("AS-CAP-001", ["CAP-L3-01"])}
    names = display_names(rows, own)
    labels = provisional_labels(rows, {})
    union = GraphUnion({}, (), ("scan", "backend"), ("db", "frontend", "integrations"))
    doc = capabilities_document(rows, names, labels, union, ["TBL:Z"], ["AS-BE-002"])
    assert list(doc) == ["schema_version", "layers", "missing_layers", "not_read", "relations_used",
                         "relations_skipped", "capabilities", "unassigned_units", "unassigned_rules",
                         "stale_rules"]
    assert doc["schema_version"] == 1 and doc["layers"] == ["scan", "backend"]
    assert doc["not_read"] == list(rc.NOT_READ) == ["as-is/int/file-interfaces.csv"]
    assert doc["relations_used"] == 0 and doc["relations_skipped"] == 0  # the defaults
    entries = doc["capabilities"]
    assert [e["id"] for e in entries] == ["CAP-L1-01", "CAP-L1-02", "CAP-L2-01", "CAP-L2-02",
                                          "CAP-L3-01", "CAP-L3-02", "CAP-L3-03"]
    assert list(entries[0]) == ["id", "level", "parent", "children", "name", "description", "claim",
                                "claim_status", "name_from", "label", "units", "rules"]
    top, l3 = entries[0], entries[4]
    assert top["parent"] is None and top["children"] == ["CAP-L2-01"] and top["name_from"] == "CAP-L3-01"
    assert l3["parent"] == "CAP-L2-01" and l3["units"] == 1 and l3["claim"] == "AS-CAP-001"
    assert l3["name_from"] == "CAP-L3-01" and l3["claim_status"] == "inferred"  # its own claim: itself
    unnamed = entries[6]
    assert unnamed["name"] is None and unnamed["claim"] is None and unnamed["name_from"] is None
    assert unnamed["rules"] == 1 and unnamed["units"] == 1
    # counts of the parents are those of their descendants
    by_id = {e["id"]: e for e in entries}
    assert (by_id["CAP-L1-02"]["units"], by_id["CAP-L1-02"]["rules"]) == (3, 1)
    assert (by_id["CAP-L2-02"]["units"], by_id["CAP-L2-02"]["rules"]) == (3, 1)
    assert (by_id["CAP-L1-01"]["units"], by_id["CAP-L1-01"]["rules"]) == (1, 0)
    assert doc["unassigned_units"] == ["TBL:Z"] and doc["unassigned_rules"] == ["AS-BE-002"]
    assert doc["stale_rules"] == []
    text = yaml_text(doc)
    assert text == yaml_text(doc) and text.endswith("\n") and "\r" not in text and "!!" not in text
    assert yaml.safe_load(text) == doc


def test_yaml_counts_the_relations_used_and_skipped():
    rows = _chain()
    union = GraphUnion({}, (), ("scan", "backend"), ())
    doc = capabilities_document(rows, {}, provisional_labels(rows, {}), union, [], [],
                                relations_used=2, relations_skipped=1)
    assert doc["relations_used"] == 2 and doc["relations_skipped"] == 1
    keys = list(doc)
    assert keys[keys.index("not_read") + 1:keys.index("capabilities")] == ["relations_used", "relations_skipped"]
    loaded = yaml.safe_load(yaml_text(doc))
    assert loaded["relations_used"] == 2 and loaded["relations_skipped"] == 1 and loaded == doc


def test_service_map_escapes_quotes_and_counts_edges():
    rows = _chain()
    display = {cap: cap for cap in ("CAP-L1-01", "CAP-L1-02", "CAP-L2-01", "CAP-L2-02",
                                    "CAP-L3-01", "CAP-L3-02", "CAP-L3-03")}
    display["CAP-L3-01"] = 'Gestire "ordini"'
    text = service_map_text(rows, display, {("CAP-L3-03", "CAP-L3-01"): 2, ("CAP-L3-01", "CAP-L3-02"): 5,
                                            ("CAP-L3-02", "CAP-L3-02"): 9})
    lines = text.split("\n")
    assert lines[0] == "flowchart LR" and text.endswith("\n") and "\r" not in text
    assert '  subgraph CAP_L1_01 ["CAP-L1-01 · CAP-L1-01"]' in lines
    assert '      CAP_L3_01["CAP-L3-01 · Gestire #quot;ordini#quot;"]' in lines
    assert '    subgraph CAP_L2_02 ["CAP-L2-02 · CAP-L2-02"]' in lines
    assert '      CAP_L3_03["CAP-L3-03 · CAP-L3-03"]' in lines
    edges = [line for line in lines if "-->" in line]
    assert edges == ["  CAP_L3_01 -->|5| CAP_L3_02", "  CAP_L3_03 -->|2| CAP_L3_01"]
    assert lines.count("    end") == 2 and lines.count("  end") == 2


_SYMBOLS = [
    {"id": "T:p.C", "kind": "type", "repo": "r", "path": "C.java", "line_start": 1, "line_end": 100},
    {"id": "M:p.C#big/0", "kind": "method", "repo": "r", "path": "C.java", "line_start": 5, "line_end": 60},
    {"id": "M:p.C#small/0", "kind": "method", "repo": "r", "path": "C.java", "line_start": 10, "line_end": 20},
    {"id": "M:p.D#x/0", "kind": "method", "repo": "r", "path": "D.java", "line_start": 1, "line_end": 99},
]
_FACTS = {
    "f#00000001": {"fact_id": "f#00000001", "source_file": "@r/C.java", "locator": "L12-L14"},
    "f#00000002": {"fact_id": "f#00000002", "source_file": "@r/C.java", "locator": "L70"},
    "f#00000003": {"fact_id": "f#00000003", "source_file": "@r/C.java", "locator": "L110"},
    "f#00000004": {"fact_id": "f#00000004", "source_file": "as-is/discovery/x.md", "locator": "L2"},
}


def test_traceability_points_rules_at_the_narrowest_method():
    rows = _chain()
    claims = {"AS-BE-001": _claim("AS-BE-001", [], evidence=["f#00000001", "f#00000002", "f#00000003", "f#00000004"],
                                  behavior={"given": "g"})}
    claims["AS-BE-001"]["scope"] = {}
    out = traceability_rows(rows, {"AS-BE-001": "CAP-L3-03"}, claims, _FACTS, symbol_index(_SYMBOLS))
    assert out == [
        ("AS-BE-001", "CAP-L3-03", "F:@r/C.java", "@r/C.java#L110"),  # outside every symbol: the file unit
        ("AS-BE-001", "CAP-L3-03", "M:p.C#small/0", "@r/C.java#L12"),
        ("AS-BE-001", "CAP-L3-03", "T:p.C", "@r/C.java#L70"),  # no method holds it: the type
    ]


def test_traceability_lists_declared_claims_on_a_capability():
    rows = _chain()
    claims = {
        "AS-ARCH-001": {"id": "AS-ARCH-001", "kind": "declared", "status": "declared", "evidence": ["f#00000004"],
                        "scope": {"capabilities": ["CAP-L3-02"]}},
        "AS-ARCH-002": {"id": "AS-ARCH-002", "kind": "declared", "status": "refuted", "evidence": ["f#00000004"],
                        "refuted_by": ["f#00000001"], "scope": {"capabilities": ["CAP-L3-03", "CAP-L9-99"]}},
        "AS-ARCH-003": {"id": "AS-ARCH-003", "kind": "declared", "status": "declared", "evidence": ["f#00000004"],
                        "scope": {"modules": ["x"]}},
        "AS-CAP-001": _claim("AS-CAP-001", ["CAP-L3-02"]),
    }
    out = traceability_rows(rows, {}, claims, _FACTS, symbol_index(_SYMBOLS))
    assert out == [
        ("AS-ARCH-001", "CAP-L3-02", "", ""),
        ("AS-ARCH-002", "CAP-L3-03", "M:p.C#small/0", "@r/C.java#L12"),
    ]


def test_frontier_is_header_only():
    assert FRONTIER_HEADER == "node,reason,evidence\n"
    assert rc.FRONTIER_PATH == "as-is/graph/layers/capabilities.frontier.csv"


def test_rule_anchor_is_in_the_l3_that_holds_the_rule():
    rows = [
        MapRow("CAP-L3-01", 3, "F:@r/A.java", "file"),
        MapRow("CAP-L3-02", 3, "F:@r/B.java", "file"),
        MapRow("CAP-L3-02", 3, "RULE:R1", "rule"),
    ]
    claims = {"R1": {"id": "R1", "evidence": ["f#a", "f#b", "f#c"]}}
    facts = {
        "f#a": {"source_file": "@r/A.java", "locator": "L1"},
        "f#b": {"source_file": "@r/B.java", "locator": "L2"},
        "f#c": {"source_file": "@r/B.java", "locator": "L3"},
    }
    assert rc._rule_anchors(rows, claims, facts) == {"R1": ("r", "B.java", 2)}


def _write_claims(root, claims):
    path = root / "as-is" / "claims.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("".join(json.dumps(c) + chr(10) for c in claims), encoding="utf-8")


def test_stale_rules_are_left_out_of_the_render_and_listed():
    rows = [
        MapRow("CAP-L3-01", 3, "F:@r/A.java", "file"),
        MapRow("CAP-L3-01", 3, "RULE:R1", "rule"),
        MapRow("CAP-L3-01", 3, "RULE:R2", "rule"),
    ]
    nodes, edges = layer_rows(rows, {"CAP-L3-01": "x"}, {}, ["R1"])
    assert sorted(n.id for n in nodes) == ["CAP-L3-01", "RULE:R2"]
    assert [(e.dst, e.evidence) for e in edges] == [
        ("F:@r/A.java", "as-is/capability-map.csv#L2"), ("RULE:R2", "as-is/capability-map.csv#L4"),
    ]
    doc = capabilities_document(
        [r for r in rows if r.member != "RULE:R1"], {}, {"CAP-L3-01": "l"},
        GraphUnion({}, (), ("scan",), ()), [], [], ["R1"],
    )
    assert doc["stale_rules"] == ["R1"] and doc["capabilities"][0]["rules"] == 1
    assert list(doc)[-2:] == ["unassigned_rules", "stale_rules"]


def test_render_outputs_drops_refuted_rules(tmp_path):
    def rule(cid, status):
        return {"id": cid, "rev": 1, "statement": "s", "kind": "design-recovery", "status": status,
                "evidence": ["f#00000001"], "behavior": {"given": "g"}}

    _write_claims(tmp_path, [rule("AS-BE-001", "inferred"), rule("AS-BE-002", "refuted"), rule("AS-BE-003", "inferred")])
    rows = [
        MapRow("CAP-L3-01", 3, "F:@r/A.java", "file"),
        MapRow("CAP-L3-01", 3, "RULE:AS-BE-001", "rule"),
        MapRow("CAP-L3-01", 3, "RULE:AS-BE-002", "rule"),
    ]
    union = GraphUnion({"F:@r/A.java": Node("F:@r/A.java", "file", "A.java", "r", "A.java")}, (), ("scan", "backend"), ())
    out = rc.render_outputs(tmp_path, rows, union)
    assert sorted(n.id for n in out.nodes) == ["CAP-L3-01", "RULE:AS-BE-001"]
    assert len(out.edges) == 2
    doc = yaml.safe_load(out.yaml)
    assert doc["stale_rules"] == ["AS-BE-002"] and doc["unassigned_rules"] == ["AS-BE-003"]
    assert doc["capabilities"][0]["rules"] == 1


# -- final wave


@pytest.mark.parametrize("bad", ["\t", "\u2028", "\u0085", "\x0b", "\x0c", "\r\n"])
def test_a_name_with_a_control_character_or_line_separator_stays_on_one_line_in_the_service_map(bad):
    text = service_map_text(_chain(), {"CAP-L3-01": f"Emit{bad}invoices"}, {})
    for ch in ("\t", "\u2028", "\u0085", "\x0b", "\x0c", "\r"):
        assert ch not in text
    label = next(line for line in text.splitlines() if "CAP-L3-01 \u00b7 Emit" in line)
    assert label.rstrip().endswith('invoices"]')


def test_yaml_children_are_in_numeric_order():
    rows = [MapRow("CAP-L2-01", 2, "CAP-L3-100", "capability"), MapRow("CAP-L2-01", 2, "CAP-L3-99", "capability"),
            MapRow("CAP-L3-99", 3, "F:@r/A.java", "file"), MapRow("CAP-L3-100", 3, "F:@r/B.java", "file")]
    union = GraphUnion({}, (), ("scan", "backend"), ())
    document = capabilities_document(rows, {}, {}, union, [], [])
    entry = next(e for e in document["capabilities"] if e["id"] == "CAP-L2-01")
    assert entry["children"] == ["CAP-L3-99", "CAP-L3-100"]
    assert [e["id"] for e in document["capabilities"]] == ["CAP-L2-01", "CAP-L3-99", "CAP-L3-100"]


def test_symbol_index_keeps_methods_and_types_by_file_and_the_narrowest_wins():
    index = symbol_index(_SYMBOLS)
    assert set(index) >= {("r", "C.java"), ("r", "D.java")}
    assert rc._node_of("r", "C.java", 12, index) == "M:p.C#small/0"
    assert rc._node_of("r", "C.java", 30, index) == "M:p.C#big/0"
    assert rc._node_of("r", "Nowhere.java", 1, index) == "F:@r/Nowhere.java"


def _project_with_map(tmp_path):
    from sdlc_asis.capabilities import build_map
    from sdlc_asis.graph import Edge, write_layer

    asis = tmp_path / "as-is"
    nodes = [Node("F:@r/A.java", "file", "A.java", "r", "A.java"), Node("F:@r/B.java", "file", "B.java", "r", "B.java")]
    edges = [Edge("F:@r/A.java", "F:@r/B.java", "IMPORTS", "1.0", "@r/A.java#L1")]
    write_layer(asis, "scan", nodes, edges)
    write_layer(asis, "backend", [], [])
    rows, union = build_map(tmp_path)
    return rows, union


@pytest.mark.parametrize("rel, line", [
    ("as-is/be/symbols.jsonl", '{"id": "x"}\nbroken\n'),
    ("as-is/inventory.jsonl", "broken\n"),
    ("as-is/claims.jsonl", '{"id": "AS-1", "rev": 1}\n[1]\n'),
    ("as-is/evidence.ndjson", "{oops\n"),
])
def test_render_outputs_refuses_a_malformed_line_in_any_file_it_reads(tmp_path, rel, line):
    from sdlc_asis.scan import ScanRefused

    rows, union = _project_with_map(tmp_path)
    (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / rel).write_text(line, encoding="utf-8")
    with pytest.raises(ScanRefused) as exc:
        rc.render_outputs(tmp_path, rows, union)
    assert rel in str(exc.value) and "line" in str(exc.value)


def test_render_outputs_refuses_a_map_that_the_graph_no_longer_holds(tmp_path):
    from sdlc_asis.scan import ScanRefused

    rows, union = _project_with_map(tmp_path)
    stale = rows + [MapRow("CAP-L3-01", 3, "F:@r/Gone.java", "file")]
    with pytest.raises(ScanRefused, match=r"graph changed after capabilities-build.*1 member\(s\).*F:@r/Gone.java"):
        rc.render_outputs(tmp_path, stale, union)


def test_render_capabilities_turns_a_missing_layer_into_a_refusal(tmp_path):
    from sdlc_asis.capabilities import map_bytes
    from sdlc_asis.scan import ScanRefused

    rows, _union = _project_with_map(tmp_path)
    (tmp_path / "as-is/capability-map.csv").write_bytes(map_bytes(rows))
    (tmp_path / "as-is/graph/layers/scan.nodes.csv").unlink()
    (tmp_path / "as-is/graph/layers/scan.edges.csv").unlink()
    with pytest.raises(ScanRefused, match="scan"):
        rc.render_capabilities(tmp_path)


# -- 04d follow-up: the accepted foreign keys (DP04d-16..19)


def _relation_ledger(root, *relations):
    """Write the claims and the facts of ``(claim id, table, columns, parent table, parent columns)`` relations."""
    claims = [
        {"id": cid, "rev": 1, "kind": "design-recovery", "status": "inferred", "evidence": ["f-rel"],
         "relation": {"table": table, "columns": columns, "parent_table": parent, "parent_columns": parent_columns}}
        for cid, table, columns, parent, parent_columns in relations
    ]
    fact = {"fact_id": "f-rel", "source_file": "@r/db/schema.sql", "locator": "L3", "extractor": "ddl+llm",
            "confidence": 1.0}
    (root / "as-is/claims.jsonl").write_text("".join(json.dumps(c) + "\n" for c in claims), encoding="utf-8")
    (root / "as-is/evidence.ndjson").write_text(json.dumps(fact) + "\n", encoding="utf-8")


def test_render_outputs_refuses_a_malformed_relation_claim(tmp_path):
    from sdlc_asis.scan import ScanRefused

    rows, union = _project_with_map(tmp_path)
    _relation_ledger(tmp_path, ("AS-DB-007", "ORDERS", ["CUSTOMER_ID", "SHOP_ID"], "CUSTOMER", ["ID"]))
    with pytest.raises(ScanRefused, match="AS-DB-007"):
        rc.render_outputs(tmp_path, rows, union)


def test_render_outputs_counts_the_relations_of_the_ledger_of_today(tmp_path):
    from sdlc_asis.capabilities import build_map
    from sdlc_asis.graph import Edge, write_layer

    asis = tmp_path / "as-is"
    files = [Node("F:@r/A.java", "file", "A.java", "r", "A.java"), Node("F:@r/B.java", "file", "B.java", "r", "B.java")]
    tables = [Node("TBL:CUSTOMER", "table", "CUSTOMER", "r", "db.sql", 1, 4),
              Node("TBL:ORDERS", "table", "ORDERS", "r", "db.sql", 5, 9)]
    write_layer(asis, "scan", files, [Edge("F:@r/A.java", "F:@r/B.java", "IMPORTS", "1.0", "@r/A.java#L1")])
    write_layer(asis, "backend", [], [])
    write_layer(asis, "db", tables, [Edge("F:@r/A.java", "TBL:CUSTOMER", "READS", "0.9", "@r/A.java#L3"),
                                     Edge("F:@r/B.java", "TBL:ORDERS", "READS", "0.9", "@r/B.java#L3")])
    rows, union = build_map(tmp_path)  # no relation in the ledger yet
    first = yaml.safe_load(rc.render_outputs(tmp_path, rows, union).yaml)
    assert (first["relations_used"], first["relations_skipped"]) == (0, 0)
    assert first["not_read"] == ["as-is/int/file-interfaces.csv"]
    # phase 2 accepts three more foreign keys after the build: the map is the one of the build, the counts are today's;
    # two of them tie the same pair of tables, so that the counts differ and swapping the two arguments shows
    _relation_ledger(tmp_path, ("AS-DB-001", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"]),
                     ("AS-DB-002", "ORDERS", ["GHOST_ID"], "GHOST", ["ID"]),
                     ("AS-DB-003", "ORDERS", ["BILLING_ID"], "CUSTOMER", ["BILLING"]))
    later = yaml.safe_load(rc.render_outputs(tmp_path, rows, union).yaml)
    assert (later["relations_used"], later["relations_skipped"]) == (2, 1)
    assert later["capabilities"] == first["capabilities"] and later["unassigned_units"] == first["unassigned_units"]


def test_render_outputs_keeps_a_capability_of_only_tables_with_a_provisional_label(tmp_path):
    from sdlc_asis.capabilities import build_map
    from sdlc_asis.graph import Edge, write_layer

    asis = tmp_path / "as-is"
    files = [Node("F:@r/A.java", "file", "A.java", "r", "A.java"), Node("F:@r/B.java", "file", "B.java", "r", "B.java")]
    tables = [Node("TBL:CUSTOMER", "table", "CUSTOMER", "r", "db.sql", 1, 4),
              Node("TBL:ORDERS", "table", "ORDERS", "r", "db.sql", 5, 9)]
    write_layer(asis, "scan", files, [Edge("F:@r/A.java", "F:@r/B.java", "IMPORTS", "1.0", "@r/A.java#L1")])
    write_layer(asis, "backend", [], [])
    write_layer(asis, "db", tables, [])  # no edge of code touches the tables: only the relation ties them
    _relation_ledger(tmp_path, ("AS-DB-001", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"]))
    rows, union = build_map(tmp_path)
    (table_cap,) = {row.capability for row in rows if row.member == "TBL:CUSTOMER"}
    assert {row.member for row in rows if row.capability == table_cap} == {"TBL:CUSTOMER", "TBL:ORDERS"}
    outputs = rc.render_outputs(tmp_path, rows, union)
    document = yaml.safe_load(outputs.yaml)
    assert document["unassigned_units"] == []  # the two tables belong to a capability
    (entry,) = [e for e in document["capabilities"] if e["id"] == table_cap]
    assert (entry["level"], entry["units"], entry["name"], entry["claim"]) == (3, 2, None, None)
    assert entry["label"] == "TBL:CUSTOMER"  # no module below it: the smallest unit, in alphabetical order
    (node,) = [n for n in outputs.nodes if n.id == table_cap]
    assert node.name == "TBL:CUSTOMER"  # the provisional label is what the layer shows
