"""Task 3 (plan 04d) - the capability map: units, weights, rules, rows of capability-map.csv.

Pure and in memory, or on small files written under ``tmp_path``.
"""
from __future__ import annotations

import csv
import json

import pytest

from sdlc_asis import capabilities as cap
from sdlc_asis.capabilities import (
    MAP_COLUMNS,
    GraphUnion,
    MapRow,
    assign_rules,
    compute_rows,
    descendant_units,
    map_bytes,
    read_map,
    read_union,
    rule_claims,
    unit_map,
    unit_weights,
    used_ids,
)
from sdlc_asis.graph import Edge, Node, merge_layers, write_layer
from sdlc_asis.scan import ScanEnvironmentError, ScanRefused


def _f(repo, path):
    return Node(f"F:@{repo}/{path}", "file", path, repo, path)


def _union(nodes, edges=()):
    return GraphUnion({n.id: n for n in nodes}, tuple(edges), ("scan", "backend"), ())


def _edge(a, b, rel="CALLS", conf="0.9"):
    return Edge(a, b, rel, conf, "@r/x#L1")


def test_unit_of_folds_types_methods_and_pages_into_their_file():
    nodes = [
        _f("r", "A.java"),
        Node("T:p.A", "type", "A", "r", "A.java"),
        Node("M:p.A#run/0", "method", "run", "r", "A.java"),
        Node("SC:p.page", "screen", "page", "r", "A.java"),
        Node("TBL:X", "table", "X", "r", "db.sql"),
        Node("COL:X.C", "column", "C", "r", "db.sql"),
        Node("JOB:cron:j", "job", "j", "r", "crontab"),
        Node("M:PKG.R", "method", "R"),
        Node("M:p.B#go/0", "method", "go", "r", "B.java"),  # F:@r/B.java does not exist
        Node("COL:Y.C", "column", "C", "r", "db.sql"),  # no TBL:Y
        _f("r", "db.sql"),
    ]
    u = unit_map(_union(nodes))
    for n in ("T:p.A", "M:p.A#run/0", "SC:p.page"):
        assert u[n] == "F:@r/A.java"
    assert u["TBL:X"] == "TBL:X"
    assert u["COL:X.C"] == "TBL:X"
    assert u["JOB:cron:j"] == "JOB:cron:j"
    assert u["M:PKG.R"] == "M:PKG.R"
    assert u["M:p.B#go/0"] == "M:p.B#go/0"
    assert u["COL:Y.C"] == "COL:Y.C"
    assert u["F:@r/db.sql"] == "F:@r/db.sql"


def test_unit_of_column_follows_the_contains_edge():
    nodes = [Node("TBL:X", "table", "X"), Node("COL:Z", "column", "Z")]
    u = unit_map(_union(nodes, [_edge("TBL:X", "COL:Z", "CONTAINS", "1.0")]))
    assert u["COL:Z"] == "TBL:X"


def _write_basic(asis):
    write_layer(asis, "scan", [_f("r", "A.java"), _f("r", "B.java"), Node("T:p.A", "type", "", "r", "A.java")],
                [Edge("F:@r/A.java", "F:@r/B.java", "IMPORTS", "1.0", "@r/A.java#L2"),
                 Edge("F:@r/A.java", "F:@r/B.java", "IMPORTS", "0.9", "@r/A.java#L1")])
    write_layer(asis, "backend",
                [Node("T:p.A", "type", "A", "", "", 3, None), _f("r", "A.java")],
                [Edge("F:@r/A.java", "F:@r/B.java", "IMPORTS", "1.0", "@r/A.java#L1"),
                 Edge("T:p.A", "F:@r/B.java", "CALLS", "0.9", "@r/A.java#L9")])


def test_union_equals_what_merge_layers_writes(tmp_path):
    asis = tmp_path / "as-is"
    _write_basic(asis)
    write_layer(asis, "db", [Node("TBL:X", "table", "X", "r", "db.sql", 1, 4)], [])
    union = read_union(asis)
    merge_layers(asis)
    with (asis / "graph/nodes.csv").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))[1:]
    got = [(n.id, n.kind, n.name, n.repo, n.path, "" if n.line is None else str(n.line),
            "" if n.loc is None else str(n.loc)) for _, n in sorted(union.nodes.items())]
    assert got == [tuple(r) for r in rows]
    with (asis / "graph/edges.csv").open(newline="", encoding="utf-8") as fh:
        erows = list(csv.reader(fh))[1:]
    assert [(e.src, e.dst, e.rel, e.confidence, e.evidence) for e in union.edges] == [tuple(r) for r in erows]
    assert union.layers == ("scan", "db", "backend")
    assert union.missing == ("frontend", "integrations")


def test_weights_sum_confidences_times_ten_and_skip_inner_edges():
    nodes = [_f("r", "A.java"), _f("r", "B.java"), Node("M:a#x/0", "method", "x", "r", "A.java"),
             Node("M:a#y/0", "method", "y", "r", "A.java"), Node("M:b#x/0", "method", "x", "r", "B.java"),
             Node("M:b#y/0", "method", "y", "r", "B.java"), Node("TBL:T", "table", "T")]
    edges = [_edge("M:a#x/0", "M:b#x/0"), _edge("M:a#y/0", "M:b#y/0"),
             _edge("F:@r/A.java", "F:@r/B.java", "IMPORTS", "1.0"),
             _edge("F:@r/A.java", "TBL:T", "READS", "0.5"),  # a different pair
             _edge("M:a#x/0", "M:a#y/0"),  # inner
             _edge("M:a#x/0", "M:gone#z/0")]  # missing node
    union = _union(nodes, edges)
    w = unit_weights(union, unit_map(union))
    assert w[("F:@r/A.java", "F:@r/B.java")] == 28
    assert w[("F:@r/A.java", "TBL:T")] == 5
    assert len(w) == 2


def test_contains_f_to_t_does_not_count():
    nodes = [_f("r", "A.java"), Node("T:p.A", "type", "A", "r", "A.java")]
    union = _union(nodes, [_edge("F:@r/A.java", "T:p.A", "CONTAINS", "1.0")])
    assert unit_weights(union, unit_map(union)) == {}


def test_the_capabilities_layer_is_never_read(tmp_path):
    asis = tmp_path / "as-is"
    _write_basic(asis)
    before = read_union(asis)
    write_layer(asis, "capabilities", [Node("CAP-L3-01", "capability", "x")],
                [Edge("CAP-L3-01", "F:@r/A.java", "CONTAINS", "0.6", "as-is/capability-map.csv#L2")])
    assert read_union(asis) == before


def test_missing_backend_layer_is_an_environment_error(tmp_path):
    asis = tmp_path / "as-is"
    write_layer(asis, "scan", [_f("r", "A.java")], [])
    with pytest.raises(ScanEnvironmentError, match="backend-extract"):
        read_union(asis)
    with pytest.raises(ScanEnvironmentError, match="scan"):
        read_union(tmp_path / "empty")


def test_missing_optional_layers_are_reported(tmp_path):
    asis = tmp_path / "as-is"
    _write_basic(asis)
    union = read_union(asis)
    assert union.missing == ("db", "frontend", "integrations")


def test_incomplete_layer_is_refused_naming_the_file(tmp_path):
    asis = tmp_path / "as-is"
    _write_basic(asis)
    write_layer(asis, "db", [], [])
    (asis / "graph/layers/db.edges.csv").unlink()
    with pytest.raises(ScanRefused, match=r"db\.edges\.csv"):
        read_union(asis)


def test_rules_are_live_design_recovery_claims_with_given():
    claims = {
        "AS-2": {"id": "AS-2", "kind": "design-recovery", "status": "inferred", "behavior": {"given": "g"}},
        "AS-1": {"id": "AS-1", "kind": "design-recovery", "status": "confirmed", "behavior": {"given": "g"}},
        "AS-3": {"id": "AS-3", "kind": "design-recovery", "status": "refuted", "behavior": {"given": "g"}},
        "AS-CAP-001": {"id": "AS-CAP-001", "kind": "design-recovery", "status": "inferred"},
        "AS-4": {"id": "AS-4", "kind": "declared", "status": "declared", "behavior": {"given": "g"}},
        "AS-5": {"id": "AS-5", "kind": "design-recovery", "status": "inferred", "behavior": {}},
        "AS-6": {"id": "AS-6", "kind": "design-recovery", "status": "inferred", "behavior": {"given": 3}},
    }
    assert [c["id"] for c in rule_claims(claims)] == ["AS-1", "AS-2"]


def _fact(fid, repo, path, loc="L3"):
    return {"fact_id": fid, "source_file": f"@{repo}/{path}", "locator": loc}


def test_rule_goes_to_the_capability_of_most_of_its_facts():
    facts = {"f1": _fact("f1", "r", "A"), "f2": _fact("f2", "r", "A"), "f3": _fact("f3", "r", "B"),
             "f4": _fact("f4", "r", "Z")}
    l3 = {"F:@r/A": "CAP-L3-01", "F:@r/B": "CAP-L3-02"}

    def rule(i, *ev):
        return {"id": i, "evidence": list(ev)}

    got, rest = assign_rules(
        [rule("R1", "f1", "f2", "f3"), rule("R2", "f1", "f3"), rule("R3", "f4"), rule("R4", "nope")], facts, l3)
    assert got == {"R1": "CAP-L3-01", "R2": "CAP-L3-01"}
    assert rest == ["R3", "R4"]
    got, _ = assign_rules([rule("R5", "f3", "f1")], facts, l3)
    assert got == {"R5": "CAP-L3-01"}


def _two_cluster_union():
    """Two tight clusters (A1-A2, B1-B2) joined weakly, plus an isolated table."""
    nodes = [_f("r", n) for n in ("A1", "A2", "B1", "B2")] + [Node("TBL:LONE", "table", "LONE")]
    edges = [_edge("F:@r/A1", "F:@r/A2", "IMPORTS", "1.0"), _edge("F:@r/B1", "F:@r/B2", "IMPORTS", "1.0"),
             _edge("F:@r/A2", "F:@r/B1", "IMPORTS", "0.2")]
    return _union(nodes, edges)


def _rows():
    facts = {"f1": _fact("f1", "r", "A1"), "f2": _fact("f2", "r", "B1")}
    claims = {"AS-1": {"id": "AS-1", "kind": "design-recovery", "status": "inferred",
                       "behavior": {"given": "g"}, "evidence": ["f1"]},
              "AS-2": {"id": "AS-2", "kind": "design-recovery", "status": "inferred",
                       "behavior": {"given": "g"}, "evidence": ["f2"]}}
    return compute_rows(_two_cluster_union(), claims, list(claims.values()), facts, None)


def test_rows_hold_children_units_and_rules_in_order():
    rows = _rows()
    kinds = {(r.capability, r.member): r.member_kind for r in rows}
    l3 = sorted({r.capability for r in rows if r.level == 3})
    assert len(l3) == 2
    for r in rows:
        if r.level < 3:
            assert r.member_kind == "capability"
    assert kinds[(l3[0], "F:@r/A1")] == "file"
    assert kinds[(l3[0], "RULE:AS-1")] == "rule"
    assert kinds[(l3[1], "RULE:AS-2")] == "rule"
    assert [(r.level, r.capability, r.member) for r in rows] == sorted(
        (r.level, r.capability, r.member) for r in rows)
    assert {r.level for r in rows} == {1, 2, 3}
    assert sorted(r.member for r in rows if r.level == 2) == l3


def test_isolated_units_are_not_members():
    assert all(r.member != "TBL:LONE" for r in _rows())


def test_map_round_trip(tmp_path):
    rows = _rows()
    data = map_bytes(rows)
    assert data.endswith(b"\n") and b"\r" not in data
    assert data.decode().splitlines()[0] == ",".join(MAP_COLUMNS)
    (tmp_path / "as-is").mkdir()
    (tmp_path / "as-is/capability-map.csv").write_bytes(data)
    assert read_map(tmp_path) == rows
    assert read_map(tmp_path / "nothing") is None


@pytest.mark.parametrize("text, needle", [
    ("a,b,c,d\n", "header"),
    ("capability,level,member,member_kind\nX-1,3,F:@r/A,file\n", "line 2"),
    ("capability,level,member,member_kind\nCAP-L3-01,2,F:@r/A,file\n", "line 2"),
    ("capability,level,member,member_kind\nCAP-L3-01,3,F:@r/A\n", "line 2"),
])
def test_malformed_previous_map_is_refused_naming_the_file(tmp_path, text, needle):
    (tmp_path / "as-is").mkdir()
    (tmp_path / "as-is/capability-map.csv").write_bytes(text.encode())
    with pytest.raises(ScanRefused) as exc:
        read_map(tmp_path)
    assert "as-is/capability-map.csv" in str(exc.value) and needle in str(exc.value)


def test_compute_rows_is_deterministic_and_keeps_ids_with_a_previous_map():
    first = _rows()
    assert _rows() == first
    union = _two_cluster_union()
    nodes = dict(union.nodes)
    nodes["F:@r/B3"] = _f("r", "B3")
    bigger = GraphUnion(nodes, union.edges + (_edge("F:@r/B2", "F:@r/B3", "IMPORTS", "1.0"),), union.layers, ())
    second = compute_rows(bigger, {}, [], {}, first)
    old_l3 = {r.capability for r in first if r.level == 3}
    new_l3 = {r.capability for r in second if r.level == 3}
    assert new_l3 == old_l3
    assert any(r.member == "F:@r/B3" for r in second)


def test_an_id_cited_by_a_claim_is_not_reused():
    revs = [{"id": "AS-9", "rev": 2, "scope": {"capabilities": ["CAP-L3-01"]}}]
    rows = compute_rows(_two_cluster_union(), {}, revs, {}, None)
    l3 = sorted({r.capability for r in rows if r.level == 3})
    assert l3[0] == "CAP-L3-02" and "CAP-L3-01" not in l3
    assert "CAP-L3-01" in used_ids([], revs)


def test_descendant_units_skips_rules():
    rows = [MapRow("CAP-L1-01", 1, "CAP-L2-01", "capability"), MapRow("CAP-L2-01", 2, "CAP-L3-01", "capability"),
            MapRow("CAP-L3-01", 3, "F:@r/A", "file"), MapRow("CAP-L3-01", 3, "RULE:X", "rule")]
    assert descendant_units(rows) == {
        "CAP-L1-01": frozenset({"F:@r/A"}), "CAP-L2-01": frozenset({"F:@r/A"}),
        "CAP-L3-01": frozenset({"F:@r/A"}),
    }


def test_build_map_reads_files(tmp_path):
    asis = tmp_path / "as-is"
    _write_basic(asis)
    (asis / "claims.jsonl").write_text(json.dumps(
        {"id": "AS-1", "rev": 1, "kind": "design-recovery", "status": "inferred", "behavior": {"given": "g"},
         "evidence": ["f1"]}) + "\n", encoding="utf-8")
    (asis / "evidence.ndjson").write_text(json.dumps(
        {"fact_id": "f1", "source_file": "@r/A.java", "locator": "L2"}) + "\n", encoding="utf-8")
    rows, union = cap.build_map(tmp_path)
    assert any(r.member == "RULE:AS-1" for r in rows)
    assert union.missing == ("db", "frontend", "integrations")


# -- final wave: a broken ledger is not built upon (DP04d-15), the map is read strictly, ids sort as numbers


def _project(tmp_path):
    _write_basic(tmp_path / "as-is")
    return tmp_path


def _claim_line():
    return json.dumps({"id": "AS-1", "rev": 1, "kind": "design-recovery", "status": "inferred",
                       "behavior": {"given": "g"}, "evidence": ["f1"]}) + "\n"


def _fact_line():
    return json.dumps({"fact_id": "f1", "source_file": "@r/A.java", "locator": "L2"}) + "\n"


@pytest.mark.parametrize("rel, good", [
    ("as-is/claims.jsonl", _claim_line), ("as-is/evidence.ndjson", _fact_line),
])
def test_build_map_refuses_a_malformed_line_of_the_ledger_naming_file_and_line(tmp_path, rel, good):
    root = _project(tmp_path)
    (root / rel).write_text(good() + "{not json\n" + good(), encoding="utf-8")
    with pytest.raises(ScanRefused) as exc:
        cap.build_map(root)
    assert rel in str(exc.value) and "line 2" in str(exc.value)


def test_a_second_malformed_line_is_counted(tmp_path):
    root = _project(tmp_path)
    (root / "as-is/evidence.ndjson").write_text(_fact_line() + "x\n[1]\n", encoding="utf-8")
    with pytest.raises(ScanRefused, match=r"line 2.*2 malformed lines"):
        cap.read_facts(root)


def test_read_jsonl_strict_reads_objects_and_an_absent_file_is_empty(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_text('{"a": 1}\n\n{"b": 2}\n', encoding="utf-8")
    assert cap.read_jsonl_strict(path, "x.jsonl") == [{"a": 1}, {"b": 2}]
    assert cap.read_jsonl_strict(tmp_path / "none.jsonl", "none.jsonl") == []
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ScanRefused, match="x.jsonl cannot be read"):
        cap.read_jsonl_strict(path, "x.jsonl")


def _map_text(*lines):
    return "\n".join(("capability,level,member,member_kind", *lines)) + "\n"


@pytest.mark.parametrize("line, needle", [
    ("CAP-L3-01,3,F:@r/A,widget", "unknown member_kind"),
    ("CAP-L1-01,1,CAP-L3-01,capability", "one level below"),
    ("CAP-L1-01,1,F:@r/A,file", "capability members only"),
    ("CAP-L2-01,2,RULE:AS-1,rule", "capability members only"),
    ("CAP-L3-01,3,AS-1,rule", "does not start with RULE:"),
    ("CAP-L3-01,3,RULE:AS-1,file", "starts with RULE:"),
])
def test_read_map_refuses_an_incoherent_row(tmp_path, line, needle):
    (tmp_path / "as-is").mkdir()
    (tmp_path / "as-is/capability-map.csv").write_bytes(_map_text(line).encode())
    with pytest.raises(ScanRefused, match="line 2") as exc:
        read_map(tmp_path)
    assert needle in str(exc.value)


def test_read_map_accepts_a_rule_and_a_unit_at_level_3(tmp_path):
    (tmp_path / "as-is").mkdir()
    text = _map_text("CAP-L3-01,3,F:@r/A,file", "CAP-L3-01,3,RULE:AS-1,rule")
    (tmp_path / "as-is/capability-map.csv").write_bytes(text.encode())
    assert [r.member_kind for r in read_map(tmp_path)] == ["file", "rule"]


def test_read_map_turns_an_os_error_into_a_refusal(tmp_path, monkeypatch):
    (tmp_path / "as-is").mkdir()
    (tmp_path / "as-is/capability-map.csv").write_bytes(_map_text().encode())

    def boom(self):
        raise PermissionError("denied")

    monkeypatch.setattr("pathlib.Path.read_bytes", boom)
    with pytest.raises(ScanRefused, match="capability-map.csv cannot be read"):
        read_map(tmp_path)


def test_a_tie_between_rule_capabilities_goes_to_the_lower_number_not_the_lower_string():
    facts = {"f1": _fact("f1", "r", "A"), "f2": _fact("f2", "r", "B")}
    l3 = {"F:@r/A": "CAP-L3-100", "F:@r/B": "CAP-L3-99"}  # "CAP-L3-100" < "CAP-L3-99" as strings
    got, _ = assign_rules([{"id": "R", "evidence": ["f1", "f2"]}], facts, l3)
    assert got == {"R": "CAP-L3-99"}


# -- 04d follow-up: the accepted foreign keys weigh in the grouping (DP04d-16..18)


def _relation_fact(fid, repo="r", path="db/schema.sql", loc="L3", extractor="ddl+llm", confidence=1.0):
    """A fact that a relation claim can cite: ``accepted_relations`` also wants an extractor and a confidence."""
    return {**_fact(fid, repo, path, loc), "extractor": extractor, "confidence": confidence}


def _relation_claim(cid, table, columns, parent_table, parent_columns, status="inferred", **relation):
    return {"id": cid, "rev": 1, "kind": "design-recovery", "status": status,
            "relation": {"table": table, "columns": list(columns), "parent_table": parent_table,
                         "parent_columns": list(parent_columns), **relation},
            "evidence": ["f-rel"]}


_REL_FACTS = {"f-rel": _relation_fact("f-rel")}
A1, A2, B1, B2 = "F:@r/A1", "F:@r/A2", "F:@r/B1", "F:@r/B2"
CUSTOMER, ORDERS, LONE = "TBL:CUSTOMER", "TBL:ORDERS", "TBL:LONE"


def _union_with_tables(*more_edges):
    """The two clusters, the isolated TBL:LONE, and two tables hanging from one cluster each by a single weak edge."""
    union = _two_cluster_union()
    nodes = dict(union.nodes)
    for name in ("CUSTOMER", "ORDERS"):
        nodes[f"TBL:{name}"] = Node(f"TBL:{name}", "table", name)
    edges = union.edges + (_edge(A2, CUSTOMER, "READS", "0.2"), _edge(B1, ORDERS, "READS", "0.2"), *more_edges)
    return GraphUnion(nodes, edges, union.layers, ())


def _by_id(claims):
    return {c["id"]: c for c in claims}


def _relations_of(claims, union):
    entries = cap.accepted_relation_entries(_by_id(claims), _REL_FACTS)
    return cap.relation_weights(entries, set(unit_map(union).values()))


def _rows_with(claims, union):
    return compute_rows(union, _by_id(claims), claims, _REL_FACTS, None)


def _l3_groups(rows):
    """The unit members of each L3, as a set of frozensets (the ids do not matter)."""
    groups = {}
    for row in rows:
        if row.level == 3 and row.member_kind not in ("capability", "rule"):
            groups.setdefault(row.capability, set()).add(row.member)
    return {frozenset(members) for members in groups.values()}


def test_accepted_relation_ties_two_table_units():
    union = _union_with_tables()
    pair = (CUSTOMER, ORDERS)
    # the child table sorts after its parent; the pair is the ordered one all the same
    claims = [_relation_claim("AS-DB-001", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"])]
    assert cap.FK_WEIGHT == 9
    assert _relations_of(claims, union) == ({pair: 9}, 1, 0)
    assert pair not in unit_weights(union, unit_map(union))
    # each table hangs from its own cluster ...
    assert _l3_groups(compute_rows(union, {}, [], {}, None)) == {
        frozenset({A1, A2, CUSTOMER}), frozenset({B1, B2, ORDERS})}
    # ... the relation pulls the two together, and only the two
    assert _l3_groups(_rows_with(claims, union)) == {
        frozenset({A1, A2}), frozenset({B1, B2}), frozenset({CUSTOMER, ORDERS})}


def test_relation_weight_adds_to_the_code_weight_of_the_same_pair(monkeypatch):
    union = _union_with_tables(_edge(CUSTOMER, ORDERS, "READS", "0.5"))
    claims = [_relation_claim("AS-DB-001", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"])]
    seen = []
    real = cap.louvain_passes
    monkeypatch.setattr(cap, "louvain_passes", lambda weights: seen.append(dict(weights)) or real(weights))
    _rows_with(claims, union)
    assert seen[0][(CUSTOMER, ORDERS)] == 5 + 9
    assert seen[0][(A1, A2)] == 10  # the other pairs keep their weight


def test_isolated_table_joins_a_capability_through_a_relation():
    # TBL:CUSTOMER is held by the first cluster with 22, TBL:LONE has no edge at all
    union = _union_with_tables(_edge(A1, CUSTOMER, "READS", "1.0"), _edge(A2, CUSTOMER, "READS", "1.0"))
    units = set(unit_map(union).values())
    rows = compute_rows(union, {}, [], {}, None)
    assert {r.member for r in rows} >= {CUSTOMER} and LONE not in {r.member for r in rows}
    assert units - {r.member for r in rows if r.level == 3 and r.member_kind not in ("capability", "rule")} == {LONE}
    claims = [_relation_claim("AS-DB-001", "LONE", ["CUSTOMER_ID"], "CUSTOMER", ["ID"])]
    rows = _rows_with(claims, union)
    assert _l3_groups(rows) == {frozenset({A1, A2, CUSTOMER, LONE}), frozenset({B1, B2, ORDERS})}
    assert not units - {r.member for r in rows if r.level == 3 and r.member_kind not in ("capability", "rule")}


def test_relation_to_a_table_outside_the_graph_is_skipped_and_counted():
    union = _union_with_tables()
    for claim in (_relation_claim("AS-DB-001", "ORDERS", ["GHOST_ID"], "GHOST", ["ID"]),
                  _relation_claim("AS-DB-002", "GHOST", ["CUSTOMER_ID"], "CUSTOMER", ["ID"])):
        assert _relations_of([claim], union) == ({}, 0, 1)
    both = [_relation_claim("AS-DB-001", "ORDERS", ["GHOST_ID"], "GHOST", ["ID"]),
            _relation_claim("AS-DB-003", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"])]
    assert _relations_of(both, union) == ({(CUSTOMER, ORDERS): 9}, 1, 1)  # used + skipped = the entries


def test_self_referencing_relation_is_skipped_and_counted():
    union = _union_with_tables()
    claims = [
        _relation_claim("AS-DB-001", "CUSTOMER", ["PARENT_ID"], "CUSTOMER", ["ID"]),
        # two schemas collapse into the same TBL: unit (contracts, section 2)
        _relation_claim("AS-DB-002", "CUSTOMER", ["OLD_ID"], "CUSTOMER", ["ID"], schema="S1", parent_schema="S2"),
    ]
    assert _relations_of(claims, union) == ({}, 0, 2)
    assert _l3_groups(_rows_with(claims, union)) == _l3_groups(compute_rows(union, {}, [], {}, None))


def test_repeated_relation_pairs_add_up():
    union = _union_with_tables()
    claims = [
        _relation_claim("AS-DB-001", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"]),
        # the other way round, on other columns, and confirmed: the same pair of units
        _relation_claim("AS-DB-002", "CUSTOMER", ["LAST_ORDER"], "ORDERS", ["ID"], status="confirmed"),
    ]
    assert _relations_of(claims, union) == ({(CUSTOMER, ORDERS): 18}, 2, 0)


def test_the_confidence_of_a_relation_does_not_change_its_weight():
    union = _union_with_tables()
    facts = {"f-rel": _relation_fact("f-rel", confidence=0.4)}
    claims = [_relation_claim("AS-DB-001", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"])]
    entries = cap.accepted_relation_entries(_by_id(claims), facts)
    assert [entry["confidence"] for entry in entries] == [0.4]  # the entry carries it: the weight does not read it
    weights, used, skipped = cap.relation_weights(entries, set(unit_map(union).values()))
    assert (weights, used, skipped) == ({(CUSTOMER, ORDERS): 9}, 1, 0)
    assert all(isinstance(weight, int) for weight in weights.values())


def _revised_relation(first_status, last_status):
    """The two revisions of one relation claim: the claims of phase 2 are revised when a person decides on them."""
    first = _relation_claim("AS-DB-001", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"], status=first_status)
    return first, {**first, "rev": 2, "status": last_status}


def test_a_refuted_last_revision_cancels_the_relation_that_the_first_one_accepted():
    union = _union_with_tables()
    first, last = _revised_relation("inferred", "refuted")
    rows = compute_rows(union, {last["id"]: last}, [first, last], _REL_FACTS, None)  # last revisions, then all of them
    assert rows == compute_rows(union, {}, [], {}, None)
    assert _l3_groups(rows) == {frozenset({A1, A2, CUSTOMER}), frozenset({B1, B2, ORDERS})}


def test_a_confirmed_last_revision_is_the_one_relation_that_counts_once():
    union = _union_with_tables()
    first, last = _revised_relation("inferred", "confirmed")
    rows = compute_rows(union, {last["id"]: last}, [first, last], _REL_FACTS, None)  # no refusal for the same id
    assert rows == _rows_with([first], union)
    assert _l3_groups(rows) == {frozenset({A1, A2}), frozenset({B1, B2}), frozenset({CUSTOMER, ORDERS})}


def test_refuted_relation_is_ignored():
    union = _union_with_tables()
    claims = [_relation_claim("AS-DB-001", "ORDERS", ["CUSTOMER_ID"], "CUSTOMER", ["ID"], status="refuted")]
    assert cap.accepted_relation_entries(_by_id(claims), _REL_FACTS) == []
    assert _relations_of(claims, union) == ({}, 0, 0)
    assert _rows_with(claims, union) == compute_rows(union, {}, [], {}, None)


def test_malformed_relation_claim_is_refused_naming_it(tmp_path):
    from sdlc_asis.db_relations import RelationsError, accepted_relations

    root = _project(tmp_path)
    bad = _relation_claim("AS-DB-007", "ORDERS", ["CUSTOMER_ID", "SHOP_ID"], "CUSTOMER", ["ID"])
    (root / "as-is/claims.jsonl").write_text(json.dumps(bad) + "\n", encoding="utf-8")
    (root / "as-is/evidence.ndjson").write_text(json.dumps(_REL_FACTS["f-rel"]) + "\n", encoding="utf-8")
    with pytest.raises(RelationsError) as raised:
        accepted_relations([bad], _REL_FACTS)
    with pytest.raises(ScanRefused, match="AS-DB-007") as exc:
        cap.build_map(root)
    assert str(exc.value) == str(raised.value)  # the message of the function, unchanged


def test_no_relation_claims_leaves_the_rows_unchanged():
    union = _two_cluster_union()
    expected = [
        MapRow("CAP-L1-01", 1, "CAP-L2-01", "capability"),
        MapRow("CAP-L1-02", 1, "CAP-L2-02", "capability"),
        MapRow("CAP-L2-01", 2, "CAP-L3-01", "capability"),
        MapRow("CAP-L2-02", 2, "CAP-L3-02", "capability"),
        MapRow("CAP-L3-01", 3, A1, "file"),
        MapRow("CAP-L3-01", 3, A2, "file"),
        MapRow("CAP-L3-02", 3, B1, "file"),
        MapRow("CAP-L3-02", 3, B2, "file"),
    ]
    assert compute_rows(union, {}, [], {}, None) == expected
    # claims that are not relations (the rules of _rows) change nothing, and need no extractor or confidence
    assert [r for r in _rows() if r.member_kind != "rule"] == expected
    assert cap.relation_weights([], set(unit_map(union).values())) == ({}, 0, 0)
