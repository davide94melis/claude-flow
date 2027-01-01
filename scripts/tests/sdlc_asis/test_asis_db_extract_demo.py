"""Plan 04a, Task 11 - phase 2, extraction on the demo codebase (``db_extract``).

The demo code is committed to a git repo (``db_demo_repo_template``) and extracted ONCE per module; the values pinned here are
the ones the Task 6 to Task 10 tests pin for the same code, seen through the files the extraction writes. The golden of phase 2
is Task 18: nothing under ``examples/`` is written.
"""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest

from sdlc_asis.backend import backend_extract
from sdlc_asis.db_extract import DbExtractRun, db_extract
from sdlc_asis.graph import dangling_targets, read_layer
from sdlc_asis.rules import check_project_report

REPO = "ba-back-end"  # the id the fixtures give the repo that holds the demo code
DB = "as-is/db"
LAYERS = "as-is/graph/layers"
PACKAGE = "db/plsql/pkg_fatturazione.sql"
DDL = "db/ddl/01_tabelle.sql"
INVOICE_SERVICE = "be/src/main/java/it/demo/of/fatturazione/InvoiceService.java"
TABLES = {
    "ARTICOLI", "AUDIT_EVENTI", "CLIENTI", "FATTURE", "ORDINI", "ORD_STORICO_2009", "RIGHE_FATTURA", "RIGHE_ORDINE",
    "STATI_ORDINE",
}


def rows_of(root: Path, rel: str) -> list[dict[str, str]]:
    with (root / rel).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture(scope="module")
def demo(built_db_demo_project: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, DbExtractRun]:
    root = tmp_path_factory.mktemp("demo-extracted") / "project"
    shutil.copytree(built_db_demo_project, root)
    return root, db_extract(root)


def test_the_demo_ddl_and_package_give_nine_tables_and_no_table_for_a_package_or_a_sequence(demo) -> None:
    root, _run = demo
    schema = json.loads((root / DB / "schema.json").read_text("utf-8"))
    assert {t["name"] for t in schema["tables"]} == TABLES and len(schema["tables"]) == 9
    assert len(schema["sequences"]) == 7 and len(schema["routines"]) == 5
    nodes = {row["id"]: row for row in rows_of(root, f"{LAYERS}/db.nodes.csv")}
    assert "TBL:PKG_FATTURAZIONE" not in nodes and not [key for key in nodes if key.startswith("TBL:SEQ_")]
    assert {key for key in nodes if key.startswith("TBL:")} == {f"TBL:{name}" for name in TABLES}
    clienti = nodes["TBL:CLIENTI"]
    assert (clienti["repo"], clienti["path"], clienti["line"], clienti["loc"]) == (REPO, DDL, "26", "")
    column = nodes["COL:CLIENTI.PARTITA_IVA"]
    assert (column["name"], column["path"], column["line"]) == ("CLIENTI.PARTITA_IVA", DDL, "30")
    assert [row["evidence"] for row in rows_of(root, f"{LAYERS}/db.edges.csv") if row["dst"] == "COL:CLIENTI.PARTITA_IVA"] == [
        f"@{REPO}/{DDL}#L30"
    ]
    routine = nodes["M:PKG_FATTURAZIONE.CALCOLA_SCONTO"]
    assert (routine["kind"], routine["path"], routine["line"], routine["loc"]) == ("method", PACKAGE, "106", "34")


def test_the_demo_layer_has_the_edges_of_the_package_and_nothing_of_the_java_code(demo) -> None:
    root, _run = demo
    edges = rows_of(root, f"{LAYERS}/db.edges.csv")
    routine_edges = {(e["src"], e["dst"], e["rel"]): e["evidence"] for e in edges if e["src"].startswith("M:")}
    assert routine_edges == {
        ("M:PKG_FATTURAZIONE.SCRIVI_AUDIT", "TBL:AUDIT_EVENTI", "WRITES"): f"@{REPO}/{PACKAGE}#L50",
        ("M:PKG_FATTURAZIONE.E_IN_PROMO", "TBL:ARTICOLI", "READS"): f"@{REPO}/{PACKAGE}#L66",
        ("M:PKG_FATTURAZIONE.PAGA_ANTICIPATO", "TBL:CLIENTI", "READS"): f"@{REPO}/{PACKAGE}#L80",
        ("M:PKG_FATTURAZIONE.ORDINI_EVASI_ULTIMO_ANNO", "TBL:ORDINI", "READS"): f"@{REPO}/{PACKAGE}#L94",
        ("M:PKG_FATTURAZIONE.CALCOLA_SCONTO", "M:PKG_FATTURAZIONE.E_IN_PROMO", "CALLS"): f"@{REPO}/{PACKAGE}#L118",
        ("M:PKG_FATTURAZIONE.CALCOLA_SCONTO", "M:PKG_FATTURAZIONE.PAGA_ANTICIPATO", "CALLS"): f"@{REPO}/{PACKAGE}#L123",
        ("M:PKG_FATTURAZIONE.CALCOLA_SCONTO", "M:PKG_FATTURAZIONE.ORDINI_EVASI_ULTIMO_ANNO", "CALLS"): f"@{REPO}/{PACKAGE}#L127",
        ("M:PKG_FATTURAZIONE.CALCOLA_SCONTO", "M:PKG_FATTURAZIONE.SCRIVI_AUDIT", "CALLS"): f"@{REPO}/{PACKAGE}#L129",
    }
    assert {e["rel"] for e in edges} == {"CONTAINS", "READS", "WRITES", "CALLS"}
    assert sum(1 for e in edges if e["rel"] == "CONTAINS") == 82  # one per column
    assert not any(e["src"].startswith("M:it.") for e in edges)


def test_the_demo_crud_matrix_has_thirty_rows_ordered_by_table_and_unit(demo) -> None:
    root, _run = demo
    rows = rows_of(root, f"{DB}/crud-matrix.csv")
    assert len(rows) == 30
    keys = [(row["table"], row["unit"]) for row in rows]
    assert keys == sorted(keys)
    assert {row["table"] for row in rows} == TABLES - {"STATI_ORDINE", "ORD_STORICO_2009"}
    by = {(row["unit"].rsplit(".", 1)[-1] if "#" in row["unit"] else row["unit"], row["table"]): row for row in rows}
    emit = by["InvoiceService#emettiFattura/3", "FATTURE"]
    assert (emit["C"], emit["R"], emit["U"], emit["D"]) == ("C", "", "U", "")
    assert (emit["repo"], emit["path"]) == (REPO, INVOICE_SERVICE)
    assert emit["evidence"] == f"@{REPO}/{INVOICE_SERVICE}#L76;@{REPO}/{INVOICE_SERVICE}#L148"  # line order, not text order
    audit = by["M:PKG_FATTURAZIONE.SCRIVI_AUDIT", "AUDIT_EVENTI"]
    assert (audit["C"], audit["path"], audit["evidence"]) == ("C", PACKAGE, f"@{REPO}/{PACKAGE}#L50")


def test_the_demo_report_pins_what_the_tasks_before_pin(demo) -> None:
    root, run = demo
    report = json.loads((root / DB / "extraction-report.json").read_text("utf-8"))
    assert report["files"] == {"ddl": 2, "plsql": 1, "seed": 2, "java": 33, "orm": 0}  # pom.xml is no mapping
    assert report["skipped"] == [] and report["dialect"] == "oracle"
    assert (report["tables"], report["views"], report["columns"], report["routines"], report["declared_fks"]) == (9, 0, 82, 5, 0)
    assert report["statements_ignored"] == 283  # 309 groups of literals, 26 with a table or a routine
    assert report["edges"] == len(rows_of(root, f"{LAYERS}/db.edges.csv")) == 82 + 8
    assert report["mapping"]["ambiguous"] == 12 and report["mapping"]["unresolved"] == 0
    assert report["mapping"]["different"] == 4 and report["mapping"]["skipped"] == 0
    assert report["orm"] == {"jpa_entities": 0, "hbm_classes": 0, "unsupported": []}
    assert report["collisions"] == [] and report["duplicates"] == []
    assert report["undeclared"] == {"tables": [], "crud_rows_dropped": 0}  # every name the code touches is declared
    assert run.warnings == []
    seeds = {t["name"]: t["seed_rows"] for t in json.loads((root / DB / "schema.json").read_text("utf-8"))["tables"]}
    assert seeds["CLIENTI"] == 26 and seeds["STATI_ORDINE"] == 5 and sum(seeds.values()) == 31


def test_the_demo_mapping_has_the_terminology_gaps_of_the_traps(demo) -> None:
    root, _run = demo
    rows = rows_of(root, f"{DB}/column-mapping.csv")
    different = {(r["table"], r["column"], r["code_type"].rsplit(".", 1)[-1], r["code_field"]) for r in rows if r["match"] == "different"}
    assert different == {
        ("CLIENTI", "RAG_SOC", "Customer", "companyName"), ("CLIENTI", "FIDO", "Customer", "creditLimit"),
        ("FATTURE", "DT_EMIS", "Invoice", "issueDate"), ("CLIENTI", "RAG_SOC", "Order", "companyName"),
    }
    same = [r for r in rows if (r["table"], r["column"]) == ("CLIENTI", "PARTITA_IVA")]
    assert [(r["code_field"], r["match"], r["source"]) for r in same] == [("partitaIva", "same", "resultset")]
    assert all(r["source"] == "resultset" and r["evidence"].startswith(f"@{REPO}/be/") for r in rows)


def test_the_demo_frontier_names_the_database_that_is_not_granted_at_its_quoted_row(demo) -> None:
    root, _run = demo
    landscape = (root / "as-is/discovery/landscape.yaml").read_text("utf-8").splitlines()
    line = next(n for n, text in enumerate(landscape, start=1) if text.strip() == '- id: "OF_ORA"')
    assert rows_of(root, f"{LAYERS}/db.frontier.csv") == [
        {"node": "OF_ORA", "reason": "asset-not-granted", "evidence": f"as-is/discovery/landscape.yaml#L{line}"}
    ]


def test_the_demo_seed_values_reach_no_file_of_the_phase(demo) -> None:
    root, _run = demo
    for folder in (root / DB, root / "as-is/graph"):
        for path in folder.rglob("*"):
            if path.is_file():
                data = path.read_bytes().lower()
                assert b"example.com" not in data and b"example.org" not in data and b"ferramenta rossi" not in data, path


def test_the_merged_graph_of_the_demo_completes_the_backend_stubs_and_leaves_no_edge_dangling(demo) -> None:
    root, _run = demo
    backend_extract(root)
    nodes = {row["id"]: row for row in rows_of(root, "as-is/graph/nodes.csv")}
    for name in ("ARTICOLI", "CLIENTI", "FATTURE", "ORDINI", "RIGHE_FATTURA", "RIGHE_ORDINE"):  # the six the backend stubs
        assert (nodes[f"TBL:{name}"]["kind"], nodes[f"TBL:{name}"]["path"]) == ("table", DDL)
    routine = nodes["M:PKG_FATTURAZIONE.CALCOLA_SCONTO"]
    assert (routine["kind"], routine["path"], routine["loc"]) == ("method", PACKAGE, "34")
    union_nodes, union_edges = [], []
    for layer in ("scan", "db", "backend"):
        layer_nodes, layer_edges = read_layer(root / "as-is", layer)
        union_nodes += layer_nodes
        union_edges += layer_edges
    assert dangling_targets(union_nodes, union_edges) == []
    assert check_project_report(root, None, None).violations == []
