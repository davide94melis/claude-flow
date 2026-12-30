"""`capabilities-build` sul demo reale «dopo la fase 3» (Task 5 del piano 04d).

La fixture di modulo `built6` e' la copia di `post_phase3_project` dopo il comando: dopo la costruzione e' di sola
lettura. Ogni test che scrive, tocca un file o asserisce l'assenza di un file lavora su `copy_project(built6, ...)`.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from ctx_helpers import DATASET
from phase6_helpers import MAP, built_copy, capability_of, copy_project, map_rows, run_cli
from sdlc_asis.capabilities import READ_LAYERS
from sdlc_asis.db_relations import RELATIONS_PATH, render_relations
from sdlc_asis.graph import dangling_targets, read_layer
from sdlc_asis.render_capabilities import render_capabilities
from sdlc_asis.scan import ScanRefused
from sdlc_asis.spans import span_sha256
from sdlc_asis.writer import CLAIM_KEY_ORDER, FACT_KEY_ORDER, append_lines, dumps_line, make_fact
from test_ctx_phase_outputs import CONTRACTS, missing_exits, undeclared_files

WRITTEN = (
    "as-is/capability-map.csv",
    "as-is/graph/layers/capabilities.nodes.csv",
    "as-is/graph/layers/capabilities.edges.csv",
    "as-is/graph/layers/capabilities.frontier.csv",
    "as-is/graph/nodes.csv",
    "as-is/graph/edges.csv",
    "as-is/capabilities.yaml",
    "as-is/service-map.mmd",
    "as-is/traceability.csv",
)
_NOT_COMPARED = ("as-is/decisions.md", "as-is/egress-log.jsonl", "as-is/cost-log.jsonl", "as-is/manifest.json")


@pytest.fixture(scope="module")
def built6(post_phase3_project, tmp_path_factory):
    return built_copy(post_phase3_project, tmp_path_factory.mktemp("built6"))


@pytest.fixture(scope="module")
def build_output(post_phase3_project, tmp_path_factory):
    """Una copia a parte, per guardare l'uscita del comando (stdout e stderr) senza toccare `built6`."""
    root = copy_project(post_phase3_project, tmp_path_factory.mktemp("build_output"))
    return root, run_cli("capabilities-build", root)


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _unit(root: Path, suffix: str) -> str:
    members = {r["member"] for r in map_rows(root) if r["level"] == "3"}
    found = [m for m in members if m.endswith(suffix)]
    assert len(found) == 1, (suffix, found)
    return found[0]


def test_build_succeeds_and_lists_what_it_wrote(build_output):
    _root, done = build_output
    assert done.returncode == 0, done.stderr.decode("utf-8")
    lines = done.stdout.decode("utf-8").splitlines()
    assert lines[: len(WRITTEN)] == [f"wrote {path}" for path in WRITTEN]
    assert len(lines) == len(WRITTEN) + 1
    assert lines[-1].startswith("capabilities: ") and " level 1, " in lines[-1]
    assert "rules 100 (0 unassigned)" in lines[-1]


def test_build_warns_about_the_missing_optional_layers(build_output):
    _root, done = build_output
    err = done.stderr.decode("utf-8")
    for layer in ("db", "frontend", "integrations"):
        assert (
            f"warning: the {layer} layer of the graph is missing: its nodes and edges are not part of the capabilities"
            in err
        )


def test_graph_union_has_no_dangling_target(built6):
    nodes, edges = [], []
    for layer in (*READ_LAYERS, "capabilities"):
        layer_nodes, layer_edges = read_layer(built6 / "as-is", layer)
        nodes += layer_nodes
        edges += layer_edges
    assert nodes and edges
    assert dangling_targets(nodes, edges) == []


def test_every_contains_edge_points_at_its_map_row(built6):
    rows = map_rows(built6)
    _nodes, edges = read_layer(built6 / "as-is", "capabilities")
    by_line = {}
    for edge in edges:
        assert edge.rel == "CONTAINS" and edge.evidence.startswith(f"{MAP}#L")
        by_line[int(edge.evidence.rsplit("#L", 1)[1])] = (edge.src, edge.dst)
    assert len(by_line) == len(edges)
    for number, row in enumerate(rows, start=2):
        assert by_line[number] == (row["capability"], row["member"])
    assert set(by_line) == set(range(2, len(rows) + 2))


def test_levels_nest(built6):
    rows = map_rows(built6)
    children: dict[str, set[str]] = {}
    parent: dict[str, str] = {}
    units: dict[str, set[str]] = {}
    for row in rows:
        if row["member_kind"] == "capability":
            children.setdefault(row["capability"], set()).add(row["member"])
            parent[row["member"]] = row["capability"]
        elif row["member_kind"] != "rule":
            units.setdefault(row["capability"], set()).add(row["member"])
    caps = {r["capability"] for r in rows}
    l1 = {c for c in caps if c.startswith("CAP-L1-")}
    l2 = {c for c in caps if c.startswith("CAP-L2-")}
    l3 = {c for c in caps if c.startswith("CAP-L3-")}
    assert l1 and l2 and l3
    assert all(parent[c].startswith("CAP-L2-") for c in l3)
    assert all(parent[c].startswith("CAP-L1-") for c in l2)

    def under(cap: str) -> set[str]:
        if cap in units:
            return units[cap]
        return set().union(*(under(kid) for kid in children[cap]))

    for cap in l1 | l2:
        assert under(cap)
        assert under(cap) == set().union(*(under(kid) for kid in children[cap]))


def test_every_rule_is_a_member_or_unassigned(built6):
    members = {r["member"] for r in map_rows(built6) if r["member_kind"] == "rule"}
    document = yaml.safe_load(_text(built6 / "as-is/capabilities.yaml"))
    assert len(members) + len(document["unassigned_rules"]) == 100


def test_demo_groups_code_with_its_tables(built6):
    def l3(suffix):
        return capability_of(built6, _unit(built6, suffix), 3)

    assert l3("OrderValidator.java") == capability_of(built6, "TBL:ORDINI", 3)
    assert l3("InvoiceService.java") == capability_of(built6, "TBL:FATTURE", 3)
    assert l3("CustomerDao.java") == capability_of(built6, "TBL:CLIENTI", 3)
    assert l3("EsportaFattureJob.java") == l3("ExportService.java")
    caps = {r["capability"] for r in map_rows(built6)}
    assert len({c for c in caps if c.startswith("CAP-L1-")}) >= 2


def test_frontier_is_header_only(built6):
    assert _text(built6 / "as-is/graph/layers/capabilities.frontier.csv") == "node,reason,evidence\n"


def test_project_still_validates(built6):
    done = run_cli("validate", built6)
    assert done.returncode == 0, done.stdout.decode("utf-8") + done.stderr.decode("utf-8")
    assert "OK" in done.stdout.decode("utf-8")


def test_second_build_is_byte_identical(built6, tmp_path):
    root = copy_project(built6, tmp_path / "again")
    done = run_cli("capabilities-build", root)
    assert done.returncode == 0, done.stderr.decode("utf-8")
    for path in CONTRACTS["capabilities"]["exit"]:
        if path not in _NOT_COMPARED:
            assert (root / path).read_bytes() == (built6 / path).read_bytes(), path
    first = json.loads((built6 / "as-is/manifest.json").read_bytes())
    second = json.loads((root / "as-is/manifest.json").read_bytes())
    assert first == second


def test_build_records_the_engine_and_the_card_hash(built6):
    manifest = json.loads((built6 / "as-is/manifest.json").read_bytes().decode("utf-8"))
    assert manifest["extractor_versions"]["louvain"] == "1.0"
    assert manifest["card_hashes"]["as-is/capabilities.yaml"]
    assert "capabilities-names" not in manifest.get("prompt_versions", {})


def test_render_without_the_map_is_refused_naming_it(built6, tmp_path):
    root = copy_project(built6, tmp_path / "nomap")
    (root / MAP).unlink()
    with pytest.raises(ScanRefused) as caught:
        render_capabilities(root)
    assert "as-is/capability-map.csv" in str(caught.value)
    assert "capabilities-build" in str(caught.value)


def test_build_without_backend_layer_exits_2_and_writes_nothing(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path / "nobe")
    layers = root / "as-is/graph/layers"
    (layers / "backend.nodes.csv").unlink()
    (layers / "backend.edges.csv").unlink()

    def snapshot():
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "as-is").rglob("*") if p.is_file()}

    before = snapshot()
    done = run_cli("capabilities-build", root)
    assert done.returncode == 2, done.stderr.decode("utf-8")
    assert "backend" in done.stderr.decode("utf-8")
    assert snapshot() == before


def test_every_file_of_the_build_is_in_a_contract(built6):
    assert undeclared_files(built6, CONTRACTS) == []


def test_every_exit_of_capabilities_exists_after_the_build(built6):
    assert missing_exits(built6, CONTRACTS["capabilities"]) == []


# -- final wave


def _snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "as-is").rglob("*") if p.is_file()}


@pytest.mark.parametrize("rel", [
    "as-is/claims.jsonl", "as-is/evidence.ndjson", "as-is/be/symbols.jsonl", "as-is/inventory.jsonl",
])
def test_build_refuses_a_malformed_ledger_line_and_writes_nothing(post_phase3_project, tmp_path, rel):
    root = copy_project(post_phase3_project, tmp_path / "broken")
    path = root / rel
    lines = path.read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")
    lines.insert(1, "{this is not json")
    path.write_bytes("\n".join(lines).encode("utf-8"))
    before = _snapshot(root)
    done = run_cli("capabilities-build", root)
    err = done.stderr.decode("utf-8")
    assert done.returncode == 1, err
    assert "Traceback" not in err and "error: " in err
    assert _snapshot(root) == before  # nothing written
    assert not (root / MAP).exists()
    if rel in ("as-is/claims.jsonl", "as-is/inventory.jsonl"):
        assert rel in err  # the gate may name the file first; either way the build refused
    else:
        assert f"{rel}, line 2" in err


def test_render_refuses_a_map_with_a_member_that_left_the_graph(built6, tmp_path):
    root = copy_project(built6, tmp_path / "stale")
    with (root / MAP).open("a", encoding="utf-8", newline="") as handle:
        handle.write("CAP-L3-01,3,F:@of-legacy/be/Gone.java,file\n")
    with pytest.raises(ScanRefused) as caught:
        render_capabilities(root)
    text = str(caught.value)
    assert "the graph changed after capabilities-build: run capabilities-build again" in text
    assert "1 member(s) of as-is/capability-map.csv are no longer in the graph, e.g. F:@of-legacy/be/Gone.java" in text


def test_build_refreshes_the_manifest_once_with_the_extractor_version(post_phase3_project, tmp_path, monkeypatch):
    from sdlc_asis import render_capabilities as rc

    root = copy_project(post_phase3_project, tmp_path / "once")
    real = rc.refresh_manifest
    calls: list[dict] = []

    def counting(project_root, **kwargs):
        calls.append(kwargs)
        return real(project_root, **kwargs)

    monkeypatch.setattr(rc, "refresh_manifest", counting)
    rc.capabilities_build(root, checkouts_dir=root.parent)
    assert len(calls) == 1
    assert calls[0]["extractor_versions"] == {"louvain": "1.0"}
    manifest = json.loads((root / "as-is/manifest.json").read_bytes().decode("utf-8"))
    assert manifest["extractor_versions"]["louvain"] == "1.0" and manifest["card_hashes"]["as-is/capabilities.yaml"]


def test_the_rules_of_the_map_are_the_rules_bridge_writes(built6, tmp_path):
    from sdlc_asis import bridge
    from sdlc_asis.capabilities import claims_last_rev_strict, rule_claims

    root = copy_project(built6, tmp_path / "rules")
    bridge.render_rules(root)
    written = {
        json.loads(line)["id"]
        for line in (root / "as-is/be/rules.jsonl").read_text("utf-8").splitlines() if line.strip()
    }
    assert written and {c["id"] for c in rule_claims(claims_last_rev_strict(root))} == written


# -- 04d follow-up: an accepted foreign key on the demo (DP04d-16..19)

_DDL_SOURCE = "@of-legacy/db/ddl/01_tabelle.sql"
_DDL_FILE = DATASET / "code" / "db" / "ddl" / "01_tabelle.sql"  # the repo at the pin: the span is the one of the blob
_FK_STATEMENT = "ORDINI.COD_CLI references CLIENTI.ID_CLIENTE; the schema does not declare this foreign key."


def _add_demo_relation(root: Path, *, parent_columns: list[str], render: bool) -> None:
    """Append to the ledger of `root` the claim AS-DBORDINI-001 (ORDINI.COD_CLI to CLIENTI) and its fact, line 82 of
    the DDL (the column COD_CLI of ORDINI). With `render`, also write as-is/db/relations.accepted.yaml, so that
    `validate` does not report RELATIONS_STALE."""
    fact = make_fact(
        _DDL_SOURCE, "L82", span_sha256(_DDL_FILE, "L82"),
        extractor="ddl+llm", extractor_version="1", method="static-read", confidence=1.0,
    )
    claim = {
        "id": "AS-DBORDINI-001", "rev": 1, "statement": _FK_STATEMENT, "kind": "design-recovery",
        "status": "inferred", "evidence": [fact["fact_id"]], "scope": {"tables": ["ORDINI", "CLIENTI"]},
        "relation": {
            "table": "ORDINI", "columns": ["COD_CLI"], "parent_table": "CLIENTI", "parent_columns": parent_columns,
        },
    }
    append_lines(root / "as-is/claims.jsonl", [dumps_line(claim, CLAIM_KEY_ORDER)])
    append_lines(root / "as-is/evidence.ndjson", [dumps_line(fact, FACT_KEY_ORDER)])
    if render:
        accepted = root / RELATIONS_PATH
        accepted.parent.mkdir(parents=True)
        accepted.write_bytes(render_relations([claim], {fact["fact_id"]: fact}).encode("utf-8"))


# ORDINI and CLIENTI are already tied by code on the demo: this proves the read from the ledger and the counts; the
# effect on the groups is proved by test_asis_capabilities.py (for instance
# test_isolated_table_joins_a_capability_through_a_relation)
def test_accepted_foreign_key_is_used_on_the_demo(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path / "fk")
    _add_demo_relation(root, parent_columns=["ID_CLIENTE"], render=True)
    done = run_cli("capabilities-build", root)
    assert done.returncode == 0, done.stderr.decode("utf-8")
    document = yaml.safe_load(_text(root / "as-is/capabilities.yaml"))
    assert (document["relations_used"], document["relations_skipped"]) == (1, 0)
    built = _snapshot(root)
    again = run_cli("capabilities-build", root)  # the path that reads the ledger is deterministic, byte for byte
    assert again.returncode == 0, again.stderr.decode("utf-8")
    assert _snapshot(root) == built
    checked = run_cli("validate", root)
    assert checked.returncode == 0, checked.stdout.decode("utf-8") + checked.stderr.decode("utf-8")
    assert "OK" in checked.stdout.decode("utf-8")


def test_build_refuses_a_malformed_relation_claim_and_writes_nothing(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path / "badfk")
    _add_demo_relation(root, parent_columns=["ID_CLIENTE", "ID_ALTRO"], render=False)  # two parent columns, one column
    before = _snapshot(root)
    done = run_cli("capabilities-build", root)
    err = done.stderr.decode("utf-8")
    assert done.returncode == 1, err
    assert "Traceback" not in err and "AS-DBORDINI-001" in err
    assert not (root / MAP).exists()
    assert _snapshot(root) == before  # nothing written
