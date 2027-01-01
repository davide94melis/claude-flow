"""Plan 04a, Task 11 - phase 2, extraction: ``schema.json``, the ``db`` layer, the frontier, the report, the CRUD matrix and
the column mapping (``db_extract``).

ONE project (the churn repo plus the files of ``db_data``) is extracted ONCE per module; the tests read the result. The
tests that change the landscape or the catalog work on a copy and extract it again.
"""
from __future__ import annotations

import csv
import json
import os
import shutil
from pathlib import Path

import pytest
from catalog_data import export_files, write_export
from db_data import (
    BEAN_PATH, DAO_PATH, DDL_PATH, EMAIL, GRANTED_DB, LEGACY_PATH, PACKAGE_PATH, PENDING_DB, REPO,
)

from sdlc_asis.backend import backend_extract
from sdlc_asis.db_catalog import CatalogError
from sdlc_asis.db_extract import DbExtractRun, db_extract
from sdlc_asis.graph import dangling_targets, read_layer
from sdlc_asis.rules import check_project_report
from sdlc_asis.scan import ScanRefused
from sdlc_asis.writer import refresh_manifest

LANDSCAPE = "as-is/discovery/landscape.yaml"
DB = "as-is/db"
CATALOG_DIR = "as-is/db/catalog"
LAYERS = "as-is/graph/layers"
SOURCE = f"@{REPO}"


def rows_of(root: Path, rel: str) -> list[dict[str, str]]:
    with (root / rel).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def schema_of(root: Path) -> dict:
    return json.loads((root / DB / "schema.json").read_text("utf-8"))


def report_of(root: Path) -> dict:
    return json.loads((root / DB / "extraction-report.json").read_text("utf-8"))


def table_of(root: Path, name: str) -> dict:
    return next(table for table in schema_of(root)["tables"] if table["name"] == name)


def nodes_of(root: Path) -> dict[str, dict[str, str]]:
    return {row["id"]: row for row in rows_of(root, f"{LAYERS}/db.nodes.csv")}


def snapshot(root: Path) -> dict[Path, bytes]:
    return {p: p.read_bytes() for p in (root / "as-is").rglob("*") if p.is_file() and ".checkouts" not in p.parts}


@pytest.fixture(scope="module")
def extracted(built_db_project: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, DbExtractRun]:
    root = tmp_path_factory.mktemp("extracted") / "project"
    shutil.copytree(built_db_project, root)
    return root, db_extract(root)


# ---------------------------------------------------------------------------
# what is written
# ---------------------------------------------------------------------------


def test_the_extraction_writes_the_files_of_the_phase_and_the_three_files_of_the_layer(extracted) -> None:
    root, run = extracted
    assert isinstance(run, DbExtractRun)
    assert run.written[:7] == [
        f"{DB}/column-mapping.csv", f"{DB}/crud-matrix.csv", f"{DB}/extraction-report.json", f"{DB}/relations.candidates.jsonl",
        f"{DB}/relations.probes.csv", f"{DB}/schema.json", f"{LAYERS}/db.nodes.csv",
    ]
    assert run.written[7:11] == [
        f"{LAYERS}/db.edges.csv", f"{LAYERS}/db.frontier.csv", "as-is/graph/nodes.csv", "as-is/graph/edges.csv",
    ]
    assert all((root / rel).is_file() for rel in run.written)
    assert not (root / DB / "catalog").exists()  # no catalog was given
    versions = json.loads((root / "as-is/manifest.json").read_text("utf-8"))["extractor_versions"]
    assert {key: versions.get(key) for key in ("ddl", "catalog", "orm")} == {"ddl": "1.0", "catalog": "1.0", "orm": "1.0"}
    # the only warnings: the two tables only the graph knows and the CRUD row left out for one of them (R04a-117)
    assert run.warnings == [
        "2 tables are known only to the graph (no DDL or export declares them): ESTERNO_LOG, ESTERNO_STORICO",
        "1 CRUD row left out of crud-matrix.csv: its table is not in the schema",
    ]


def test_validate_is_ok_after_the_extraction(extracted) -> None:
    root, _run = extracted
    assert check_project_report(root, None, None).violations == []


def test_a_second_extraction_gives_the_same_bytes(make_db_project) -> None:
    root = make_db_project
    first_run = db_extract(root)
    first = snapshot(root)
    second_run = db_extract(root)
    assert snapshot(root) == first
    assert first_run.written == [*second_run.written, "as-is/manifest.json"]  # only the first run touched the manifest


def test_nothing_of_the_seed_reaches_a_file_of_the_phase(extracted) -> None:
    root, _run = extracted
    for folder in (root / DB, root / "as-is/graph"):
        for path in folder.rglob("*"):
            if path.is_file():
                assert EMAIL.encode() not in path.read_bytes(), path
    assert b"INSERT INTO" not in (root / DB / "schema.json").read_bytes()
    # SqlStatement.text is never persisted: nothing of the SQL of the DAO, nor its other literals, is in a written file
    for folder in (root / DB, root / "as-is/graph"):
        for path in folder.rglob("*"):
            if path.is_file():
                text = path.read_text("utf-8")
                for fragment in ("WHERE ID_ORDINE", "ON c.ID_CLIENTE", "SET TOTALE", "reloaded"):
                    assert fragment not in text, (path, fragment)


# ---------------------------------------------------------------------------
# the layer
# ---------------------------------------------------------------------------


def test_a_table_node_has_its_file_the_line_of_its_create_and_its_name(extracted) -> None:
    root, _run = extracted
    nodes = nodes_of(root)
    clienti = nodes["TBL:CLIENTI"]
    assert (clienti["kind"], clienti["name"], clienti["repo"], clienti["path"], clienti["line"], clienti["loc"]) == (
        "table", "CLIENTI", REPO, DDL_PATH, "2", "",
    )
    assert (nodes["TBL:ORDINI"]["line"], nodes["TBL:STATI"]["line"], nodes["TBL:V_ORDINI_STORICO"]["line"]) == ("9", "17", "25")
    view = nodes["TBL:V_ORDINI_STORICO"]
    assert (view["kind"], view["path"], view["loc"]) == ("table", DDL_PATH, "")


def test_a_column_node_has_its_line_and_the_name_table_dot_column(extracted) -> None:
    root, _run = extracted
    column = nodes_of(root)["COL:CLIENTI.RAGIONE_SOCIALE"]
    assert (column["kind"], column["name"], column["repo"], column["path"], column["line"], column["loc"]) == (
        "column", "CLIENTI.RAGIONE_SOCIALE", REPO, DDL_PATH, "4", "",
    )
    contains = {(e["src"], e["dst"]): e for e in rows_of(root, f"{LAYERS}/db.edges.csv") if e["rel"] == "CONTAINS"}
    edge = contains["TBL:CLIENTI", "COL:CLIENTI.RAGIONE_SOCIALE"]
    assert (edge["confidence"], edge["evidence"]) == ("1.0", f"{SOURCE}/{DDL_PATH}#L4")


def test_a_routine_node_has_its_package_dot_name_and_its_physical_lines(extracted) -> None:
    root, _run = extracted
    nodes = nodes_of(root)
    routine = nodes["M:PKG_BILLING.CHIUDI_ORDINE"]
    assert (routine["kind"], routine["name"], routine["repo"], routine["path"]) == (
        "method", "PKG_BILLING.CHIUDI_ORDINE", REPO, PACKAGE_PATH,
    )
    assert (routine["line"], routine["loc"]) == ("9", "5")  # end_line - line + 1
    assert (nodes["M:PKG_BILLING.ESEGUI_DINAMICO"]["line"], nodes["M:PKG_BILLING.ESEGUI_DINAMICO"]["loc"]) == ("15", "4")
    assert (nodes["M:PKG_BILLING.LEGGI_STATO"]["line"], nodes["M:PKG_BILLING.LEGGI_STATO"]["loc"]) == ("20", "8")
    assert {key for key in nodes if key.startswith("M:")} == {
        "M:PKG_BILLING.CHIUDI_ORDINE", "M:PKG_BILLING.ESEGUI_DINAMICO", "M:PKG_BILLING.LEGGI_STATO",
    }


def test_a_table_touched_by_a_routine_or_a_view_and_not_declared_is_a_stub_and_no_edge_dangles(extracted) -> None:
    root, _run = extracted
    nodes = nodes_of(root)
    for name in ("ESTERNO_LOG", "ESTERNO_STORICO"):
        stub = nodes[f"TBL:{name}"]
        assert (stub["kind"], stub["name"], stub["repo"], stub["path"], stub["line"], stub["loc"]) == (
            "table", name, "", "", "", "",
        )
    layer_nodes, layer_edges = read_layer(root / "as-is", "db")
    assert dangling_targets(layer_nodes, layer_edges) == []
    edges = {(e.src, e.dst, e.rel): e for e in layer_edges}
    assert ("M:PKG_BILLING.CHIUDI_ORDINE", "TBL:ESTERNO_LOG", "WRITES") in edges
    view_edge = edges["TBL:V_ORDINI_STORICO", "TBL:ESTERNO_STORICO", "READS"]
    assert view_edge.confidence == "0.9" and view_edge.evidence == f"{SOURCE}/{DDL_PATH}#L25"


def test_the_report_names_the_tables_only_the_graph_knows_and_counts_the_crud_rows_left_out(extracted) -> None:
    root, run = extracted
    undeclared = report_of(root)["undeclared"]
    # CHIUDI_ORDINE writes ESTERNO_LOG (a CRUD row and a stub edge), the view V_ORDINI_STORICO reads ESTERNO_STORICO (an edge)
    assert undeclared == {"tables": ["ESTERNO_LOG", "ESTERNO_STORICO"], "crud_rows_dropped": 1}
    assert not {"ESTERNO_LOG", "ESTERNO_STORICO"} & {row["table"] for row in rows_of(root, f"{DB}/crud-matrix.csv")}
    assert {t["name"] for t in schema_of(root)["tables"]}.isdisjoint(undeclared["tables"])
    edges = {(e["src"], e["dst"], e["rel"]) for e in rows_of(root, f"{LAYERS}/db.edges.csv")}
    assert ("M:PKG_BILLING.CHIUDI_ORDINE", "TBL:ESTERNO_LOG", "WRITES") in edges  # the stub edge stays
    assert len(run.warnings) == 2


def test_a_grant_on_an_object_that_is_no_table_makes_no_table_and_no_node(extracted) -> None:
    root, _run = extracted
    names = {table["name"] for table in schema_of(root)["tables"]}
    assert names == {"CLIENTI", "ORDINI", "STATI", "V_ORDINI_STORICO"}
    assert not [key for key in nodes_of(root) if key.startswith(("TBL:PKG_", "TBL:SEQ_"))]
    assert table_of(root, "CLIENTI")["grants"] == [{"grantee": "APPUSER", "privileges": ["SELECT", "INSERT"]}]


def test_the_edges_are_only_the_four_pairs_of_the_plan(extracted) -> None:
    root, _run = extracted
    pairs = {(e["rel"], e["src"].split(":")[0], e["dst"].split(":")[0]) for e in rows_of(root, f"{LAYERS}/db.edges.csv")}
    assert pairs == {
        ("CONTAINS", "TBL", "COL"), ("READS", "M", "TBL"), ("WRITES", "M", "TBL"), ("CALLS", "M", "M"),
        ("READS", "TBL", "TBL"),
    }
    by_key = {(e["src"], e["dst"], e["rel"]): e for e in rows_of(root, f"{LAYERS}/db.edges.csv")}
    assert by_key["M:PKG_BILLING.CHIUDI_ORDINE", "TBL:ORDINI", "WRITES"]["evidence"] == f"{SOURCE}/{PACKAGE_PATH}#L11"
    assert by_key["M:PKG_BILLING.LEGGI_STATO", "TBL:CLIENTI", "READS"]["confidence"] == "0.9"
    assert by_key["M:PKG_BILLING.LEGGI_STATO", "M:PKG_BILLING.CHIUDI_ORDINE", "CALLS"]["evidence"] == f"{SOURCE}/{PACKAGE_PATH}#L24"
    assert not any(e["src"].startswith("M:it.") for e in by_key.values())  # the Java methods belong to the backend layer


def test_a_layer_is_ordered_and_without_repeated_rows(extracted) -> None:
    root, _run = extracted
    for name, key in (("nodes", ("id",)), ("edges", ("src", "dst", "rel"))):
        rows = rows_of(root, f"{LAYERS}/db.{name}.csv")
        keys = [tuple(row[k] for k in key) for row in rows]
        assert keys == sorted(keys) and len(keys) == len(set(keys))


# ---------------------------------------------------------------------------
# schema.json
# ---------------------------------------------------------------------------


def test_schema_json_has_the_documented_keys_in_the_documented_order(extracted) -> None:
    root, _run = extracted
    schema = schema_of(root)
    assert list(schema) == [
        "schema_version", "dialect", "databases", "tables", "routines", "sequences", "synonyms", "links",
    ]
    assert (schema["schema_version"], schema["dialect"], schema["databases"]) == (1, "oracle", [PENDING_DB, GRANTED_DB])
    table = table_of(root, "CLIENTI")
    assert list(table) == [
        "name", "schema", "kind", "database", "source", "repo", "path", "line", "comment", "columns", "primary_key",
        "unique", "foreign_keys", "indexes", "checks", "grants", "seed_rows",
    ]
    assert (table["kind"], table["database"], table["source"], table["repo"], table["path"], table["line"]) == (
        "table", "", "ddl", REPO, DDL_PATH, 2,  # two databases in the landscape and no catalog: no single database
    )
    assert table["comment"] == "Customer master" and table["seed_rows"] == 1
    assert list(table["columns"][2]) == ["name", "type", "nullable", "default", "line", "comment"]
    assert table["columns"][2] == {
        "name": "STATO", "type": "VARCHAR2(2)", "nullable": False, "default": "'AT'", "line": 5, "comment": None,
    }
    assert table["primary_key"] == {"name": "PK_CLIENTI", "columns": ["ID_CLIENTE"]}
    orders = table_of(root, "ORDINI")
    assert orders["foreign_keys"] == [{
        "name": "FK_ORDINI_CLIENTI", "columns": ["ID_CLIENTE"], "parent_table": "CLIENTI",
        "parent_columns": ["ID_CLIENTE"], "status": "ENABLED",
    }]
    assert orders["unique"] == [] and orders["indexes"] == [] and orders["checks"] == []


def test_the_lists_of_schema_json_are_ordered_by_schema_and_name(extracted) -> None:
    root, _run = extracted
    schema = schema_of(root)
    for key in ("tables", "routines", "sequences", "synonyms", "links"):
        keys = [(item["schema"], item["name"]) for item in schema[key]]
        assert keys == sorted(keys), key
    assert [r["name"] for r in schema["routines"]] == [
        "PKG_BILLING.CHIUDI_ORDINE", "PKG_BILLING.ESEGUI_DINAMICO", "PKG_BILLING.LEGGI_STATO",
    ]
    assert [s["name"] for s in schema["sequences"]] == ["SEQ_ORDINI"]
    assert schema["synonyms"] == [] and schema["links"] == []


def test_a_single_database_in_the_landscape_names_every_table(make_db_project) -> None:
    root = make_db_project
    text = (root / LANDSCAPE).read_text("utf-8")
    cut = text.index(f"    - id: {GRANTED_DB}")
    (root / LANDSCAPE).write_bytes(text[:cut].replace("engine: oracle", "engine: postgres").encode("utf-8"))
    refresh_manifest(root)
    db_extract(root)
    assert schema_of(root)["dialect"] == "postgres" and report_of(root)["dialect"] == "postgres"  # one database: its engine
    assert schema_of(root)["databases"] == [PENDING_DB]
    assert {table["database"] for table in schema_of(root)["tables"]} == {PENDING_DB}


def test_a_landscape_without_databases_gives_an_empty_list_the_default_dialect_and_no_asset_row(make_db_project) -> None:
    root = make_db_project
    text = (root / LANDSCAPE).read_text("utf-8")
    (root / LANDSCAPE).write_bytes(text[: text.index("  databases:")].encode("utf-8"))
    refresh_manifest(root)
    db_extract(root)
    schema = schema_of(root)
    assert (schema["databases"], schema["dialect"], {t["database"] for t in schema["tables"]}) == ([], "oracle", {""})
    assert not [row for row in frontier(root) if row[1] == "asset-not-granted"]


# ---------------------------------------------------------------------------
# the CRUD matrix and the column mapping
# ---------------------------------------------------------------------------


def test_the_crud_matrix_has_a_letter_or_a_blank_and_rows_ordered_by_table_and_unit(extracted) -> None:
    root, _run = extracted
    with (root / DB / "crud-matrix.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["unit", "table", "C", "R", "U", "D", "repo", "path", "evidence"]
    body = rows[1:]
    keys = [(row[1], row[0]) for row in body]
    assert keys == sorted(keys) and len(keys) == len(set(keys))
    for row in body:
        assert all(cell in ("", letter) for cell, letter in zip(row[2:6], "CRUD"))
    by = {(row[0], row[1]): row for row in body}
    close = by["M:PKG_BILLING.CHIUDI_ORDINE", "ORDINI"]
    assert close[2:6] == ["", "", "U", ""] and close[6:] == [REPO, PACKAGE_PATH, f"{SOURCE}/{PACKAGE_PATH}#L11"]
    read = by["M:PKG_BILLING.LEGGI_STATO", "CLIENTI"]
    assert read[2:6] == ["", "R", "", ""]


def test_a_name_that_is_not_a_table_of_the_schema_has_no_crud_row(extracted) -> None:
    root, _run = extracted
    tables = {row["table"] for row in rows_of(root, f"{DB}/crud-matrix.csv")}
    assert tables <= {"CLIENTI", "ORDINI", "STATI", "V_ORDINI_STORICO"}
    assert "ESTERNO_LOG" not in tables


def test_the_column_mapping_has_a_row_for_each_key_and_the_pointers_of_all_its_places(extracted) -> None:
    root, _run = extracted
    with (root / DB / "column-mapping.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["table", "column", "code_type", "code_field", "match", "source", "evidence"]
    keys = [(r[0], r[1], r[2], r[3], r[5]) for r in rows[1:]]
    assert keys == sorted(keys) and len(keys) == len(set(keys))
    by = {(r[0], r[1], r[5]): r for r in rows[1:]}
    row = by["CLIENTI", "RAGIONE_SOCIALE", "resultset"]
    assert row[2:5] == ["it.demo.dao.Client", "name", "different"]
    pointers = row[6].split(";")
    assert pointers == [f"{SOURCE}/{DAO_PATH}#L11", f"{SOURCE}/{DAO_PATH}#L18"]
    assert [int(p.rsplit("#L", 1)[1]) for p in pointers] == sorted(int(p.rsplit("#L", 1)[1]) for p in pointers)
    assert by["CLIENTI", "RAGIONE_SOCIALE", "jpa"][6] == f"{SOURCE}/{BEAN_PATH}#L11"


# ---------------------------------------------------------------------------
# the frontier
# ---------------------------------------------------------------------------


def frontier(root: Path) -> list[tuple[str, str, str]]:
    return [(r["node"], r["reason"], r["evidence"]) for r in rows_of(root, f"{LAYERS}/db.frontier.csv")]


def test_the_frontier_names_what_the_layer_could_not_read(extracted) -> None:
    root, _run = extracted
    header = (root / LAYERS / "db.frontier.csv").read_text("utf-8").splitlines()[0]
    assert header == "node,reason,evidence"
    rows = frontier(root)
    assert rows == sorted(set(rows))
    landscape = (root / LANDSCAPE).read_text("utf-8").splitlines()
    line = next(n for n, text in enumerate(landscape, start=1) if text.strip() == f"- id: {PENDING_DB}")
    assert (PENDING_DB, "asset-not-granted", f"{LANDSCAPE}#L{line}") in rows
    assert ("M:PKG_BILLING.ESEGUI_DINAMICO", "dynamic-sql", f"{SOURCE}/{PACKAGE_PATH}#L17") in rows
    assert (f"F:{SOURCE}/{LEGACY_PATH}", "partial-parse", f"{SOURCE}/{LEGACY_PATH}#L1") in rows
    assert ("M:PKG_BILLING.LEGGI_STATO", "unresolved-call", f"{SOURCE}/{PACKAGE_PATH}#L25") in rows
    assert GRANTED_DB not in {node for node, _r, _e in rows}


def test_the_frontier_finds_the_line_of_an_id_that_the_discovery_quotes(make_db_project) -> None:
    root = make_db_project
    text = (root / LANDSCAPE).read_text("utf-8")
    (root / LANDSCAPE).write_bytes(text.replace(f"- id: {PENDING_DB}", f'- id: "{PENDING_DB}"').encode("utf-8"))
    refresh_manifest(root)
    db_extract(root)
    line = next(n for n, t in enumerate((root / LANDSCAPE).read_text("utf-8").splitlines(), start=1) if PENDING_DB in t)
    assert (PENDING_DB, "asset-not-granted", f"{LANDSCAPE}#L{line}") in frontier(root)


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------


def test_the_report_has_the_documented_keys_and_counters(extracted) -> None:
    root, _run = extracted
    report = report_of(root)
    assert list(report) == [
        "engine", "engine_version", "dialect", "files", "skipped", "tables", "views", "columns", "routines",
        "declared_fks", "candidates", "candidates_skipped", "candidates_capped", "edges", "collisions", "duplicates", "only_in_ddl",
        "only_in_catalog", "catalog", "probes", "mapping", "orm", "statements_ignored", "undeclared",
    ]
    assert (report["engine"], report["engine_version"], report["dialect"]) == ("db", "1.0", "oracle")
    # sql files read as text: the DDL and the package; the package alone has routines; one seed file; Java: the churn
    # repo (A, B), the bean and the DAO of ba-back-end and two files of the repo app; no hbm or mapper, one JPA entity
    assert report["files"] == {"ddl": 2, "plsql": 1, "seed": 1, "java": 6, "orm": 1}
    assert report["skipped"] == [{"path": f"{SOURCE}/{LEGACY_PATH}", "reason": "non-utf8"}]
    assert (report["tables"], report["views"], report["columns"], report["routines"], report["declared_fks"]) == (3, 1, 8, 3, 1)
    # CLIENTI.STATO against STATI.COD_STATO; the foreign key the DDL declares and the join that repeats it are no candidate
    assert (report["candidates"], report["candidates_skipped"], report["candidates_capped"]) == (1, 0, 0)
    assert report["probes"] == {"not_allowed": 0, "pending": 0, "done": 0, "refused": []}  # two databases: no table names one
    assert report["catalog"] == {"database": "", "imported": False}
    assert (report["collisions"], report["duplicates"], report["only_in_ddl"], report["only_in_catalog"]) == ([], [], [], [])
    assert report["orm"] == {"jpa_entities": 1, "hbm_classes": 0, "unsupported": []}
    assert report["edges"] == len(rows_of(root, f"{LAYERS}/db.edges.csv"))


def test_the_report_counts_the_mapping_and_the_groups_of_literals_that_name_no_table(extracted) -> None:
    root, _run = extracted
    report = report_of(root)
    rows = rows_of(root, f"{DB}/column-mapping.csv")
    assert report["mapping"] == {
        "rows": len(rows), "different": sum(1 for r in rows if r["match"] == "different"), "ambiguous": 1,
        "unresolved": 1, "skipped": 0,  # ID_CLIENTE is in two tables the DAO reads, ALIAS_TOT in none
    }
    # the four getter literals and the log text of the DAO, and the annotation value of the bean: no table, no routine
    assert report["statements_ignored"] == 6


def test_a_catalog_for_a_database_that_is_not_granted_is_refused_by_name_and_writes_nothing(make_db_project, tmp_path) -> None:
    root = make_db_project
    export = write_export(tmp_path / "export", export_files())
    before = snapshot(root)
    with pytest.raises((CatalogError, ScanRefused)) as refused:
        db_extract(root, catalog=export, database=PENDING_DB)
    assert type(refused.value) is not ValueError and PENDING_DB in str(refused.value)
    assert snapshot(root) == before and not (root / DB).exists()


def test_a_missing_checkout_refuses_the_extraction_and_writes_nothing(make_db_project) -> None:
    from sdlc_asis.scan import ScanEnvironmentError

    root = make_db_project
    shutil.rmtree(root / "as-is/.checkouts/ba-back-end/.git", onerror=lambda func, path, _exc: (os.chmod(path, 0o700), func(path)))
    with pytest.raises(ScanEnvironmentError, match="ba-back-end"):
        db_extract(root)
    assert not (root / DB).exists() and not (root / LAYERS / "db.nodes.csv").exists()


@pytest.mark.parametrize("database", [None, "NO_SUCH_DB"])
def test_a_catalog_needs_a_database_of_the_landscape(make_db_project, tmp_path, database) -> None:
    root = make_db_project
    export = write_export(tmp_path / "export", export_files())
    with pytest.raises(ScanRefused):
        db_extract(root, catalog=export, database=database)
    assert not (root / DB).exists()


def test_a_database_without_a_catalog_is_refused(make_db_project) -> None:
    with pytest.raises(ScanRefused):
        db_extract(make_db_project, database=GRANTED_DB)


# ---------------------------------------------------------------------------
# the merge with the backend layer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("db_first", [True, False])
def test_the_merged_graph_takes_the_path_of_the_ddl_for_a_table_and_keeps_the_kinds_of_the_backend(make_db_project, db_first) -> None:
    root = make_db_project
    first, second = (db_extract, backend_extract) if db_first else (backend_extract, db_extract)
    first(root)
    second(root)
    merged = {row["id"]: row for row in rows_of(root, "as-is/graph/nodes.csv")}
    table = merged["TBL:CLIENTI"]
    assert (table["kind"], table["repo"], table["path"], table["line"]) == ("table", REPO, DDL_PATH, "2")
    routine = merged["M:PKG_BILLING.CHIUDI_ORDINE"]  # the Java DAO calls it: the backend writes a stub of it
    assert (routine["kind"], routine["name"], routine["path"], routine["line"], routine["loc"]) == (
        "method", "PKG_BILLING.CHIUDI_ORDINE", PACKAGE_PATH, "9", "5",
    )
    assert merged["COL:CLIENTI.STATO"]["kind"] == "column"
    assert check_project_report(root, None, None).violations == []


# ---------------------------------------------------------------------------
# the catalog
# ---------------------------------------------------------------------------


def catalog_export(folder: Path) -> Path:
    files = export_files()
    files["columns.csv"] = [*files["columns.csv"], ("OFAPP", "NUOVA", "ID", "1", "NUMBER", "22", "10", "0", "N", "")]
    return write_export(folder, files)


def test_a_valid_catalog_is_kept_normalized_and_read_again_by_the_next_extraction(make_db_project, tmp_path) -> None:
    root = make_db_project
    first = db_extract(root, catalog=catalog_export(tmp_path / "export"), database=GRANTED_DB)
    folder = root / DB / "catalog"
    assert sorted(p.name for p in folder.iterdir()) == [
        "column_comments.csv", "columns.csv", "constraint_columns.csv", "constraints.csv", "index_columns.csv",
        "indexes.csv", "table_comments.csv",
    ]
    assert f"{DB}/catalog/columns.csv" in first.written
    assert (folder / "columns.csv").read_text("utf-8").splitlines()[0] == (
        "owner,table_name,column_name,column_id,data_type,data_length,data_precision,data_scale,nullable,data_default"
    )
    assert report_of(root)["catalog"] == {"database": GRANTED_DB, "imported": True}
    assert table_of(root, "NUOVA")["source"] == "catalog" and table_of(root, "NUOVA")["database"] == GRANTED_DB
    assert table_of(root, "CLIENTI")["source"] == "ddl+catalog" and table_of(root, "STATI")["database"] == ""
    assert report_of(root)["only_in_catalog"] == ["NUOVA"] and "STATI" in report_of(root)["only_in_ddl"]
    kept = snapshot(root)
    again = db_extract(root)  # no --catalog: the stored files are read again, the database comes from the report
    assert not any("catalog" in warning for warning in again.warnings) and snapshot(root) == kept  # only the undeclared ones
    assert report_of(root)["catalog"] == {"database": GRANTED_DB, "imported": True}


def test_a_column_only_the_catalog_knows_is_anchored_in_the_catalog_and_one_the_ddl_knows_in_the_ddl(make_db_project, tmp_path) -> None:
    root = make_db_project
    db_extract(root, catalog=catalog_export(tmp_path / "export"), database=GRANTED_DB)
    contains = {e["dst"]: e["evidence"] for e in rows_of(root, f"{LAYERS}/db.edges.csv") if e["rel"] == "CONTAINS"}
    normalized = rows_of(root, f"{DB}/catalog/columns.csv")
    line = 1 + 1 + next(i for i, r in enumerate(normalized) if (r["table_name"], r["column_name"]) == ("CLIENTI", "FIDO"))
    assert contains["COL:CLIENTI.FIDO"] == f"{DB}/catalog/columns.csv#L{line}"
    assert contains["COL:CLIENTI.RAGIONE_SOCIALE"] == f"{SOURCE}/{DDL_PATH}#L4"
    assert contains["COL:NUOVA.ID"].startswith(f"{DB}/catalog/columns.csv#L")
    nodes = nodes_of(root)
    assert (nodes["TBL:NUOVA"]["repo"], nodes["TBL:NUOVA"]["path"], nodes["TBL:NUOVA"]["line"]) == ("", "", "")
    assert (nodes["COL:NUOVA.ID"]["repo"], nodes["COL:NUOVA.ID"]["path"], nodes["COL:NUOVA.ID"]["line"]) == ("", "", "")
    fido = nodes["COL:CLIENTI.FIDO"]
    assert (fido["repo"], fido["path"], fido["line"]) == (REPO, DDL_PATH, "")  # the table's file, and no line in it
    # schema.json: a line is a line of the DDL; the catalog column has none (its anchor is in the graph and the evidence)
    columns = {c["name"]: c for c in table_of(root, "CLIENTI")["columns"]}
    assert columns["FIDO"]["line"] is None and columns["RAGIONE_SOCIALE"]["line"] == 4
    assert all(c["line"] is None for c in table_of(root, "NUOVA")["columns"])


def test_a_stored_catalog_of_a_database_that_is_no_longer_granted_is_ignored_with_a_warning(make_db_project, tmp_path) -> None:
    root = make_db_project
    db_extract(root, catalog=catalog_export(tmp_path / "export"), database=GRANTED_DB)
    text = (root / LANDSCAPE).read_text("utf-8")
    (root / LANDSCAPE).write_bytes(text.replace("access: granted\n      owner: team-dba", "access: pending\n      blocker: back\n      owner: team-dba").encode("utf-8"))
    refresh_manifest(root)
    run = db_extract(root)
    assert any(GRANTED_DB in warning and "catalog" in warning for warning in run.warnings)
    assert report_of(root)["catalog"] == {"database": "", "imported": False}
    assert {t["source"] for t in schema_of(root)["tables"]} == {"ddl"}
    assert "NUOVA" not in {t["name"] for t in schema_of(root)["tables"]}
    # the files stay on disk: every later run says so while the folder is there and no catalog is in effect
    again = db_extract(root)
    assert any(CATALOG_DIR in warning and "does not use" in warning for warning in again.warnings)
    assert not any(CATALOG_DIR in warning for warning in run.warnings if "does not use" in warning)


def test_an_unreadable_previous_report_is_a_warning_and_no_catalog(make_db_project) -> None:
    root = make_db_project
    (root / DB).mkdir(parents=True)
    (root / DB / "extraction-report.json").write_bytes(b"{not json")
    run = db_extract(root)
    assert any("extraction-report.json" in warning for warning in run.warnings)
    assert report_of(root)["catalog"] == {"database": "", "imported": False}


def test_the_ddl_line_of_a_candidate_column_of_a_merged_table_is_given_and_a_column_of_the_export_alone_has_none(make_db_project, tmp_path) -> None:
    """End to end: without ``ddl_schema`` in ``relation_files`` a ``ddl+catalog`` table has no DDL pointer at all (R04a-118 5)."""
    root = make_db_project
    files = export_files()
    files["columns.csv"] = [
        *files["columns.csv"],
        ("OFAPP", "CLIENTI", "STATO", "4", "VARCHAR2", "2", "", "", "N", "'AT'"),  # a column the DDL declares
        ("OFAPP", "CLIENTI", "COD_STATO", "5", "VARCHAR2", "2", "", "", "Y", ""),  # a column of the export alone
    ]
    db_extract(root, catalog=write_export(tmp_path / "export", files), database=GRANTED_DB)
    assert table_of(root, "CLIENTI")["source"] == "ddl+catalog"
    lines = (root / DB / "relations.candidates.jsonl").read_text("utf-8").splitlines()
    items = {item["id"]: item for item in map(json.loads, lines)}
    from_ddl, from_export = items["CLIENTI.STATO=STATI.COD_STATO"], items["CLIENTI.COD_STATO=STATI.COD_STATO"]
    assert from_ddl["evidence"] == [f"{SOURCE}/{DDL_PATH}#L5"]  # the line of STATO in the DDL, not a line of columns.csv
    assert from_export["evidence"] == [] and from_ddl["database"] == from_export["database"] == GRANTED_DB
