"""Plan 04a, Task 11 - the parts of the extraction that need no repo: ``db_landscape``, ``db_outputs``, ``db_layer``, the
contracts document and the cost of the whole assembly on a large schema.
"""
from __future__ import annotations

import ast
import csv
import io
import time
from pathlib import Path

import pytest

from sdlc_asis import db_extract as db_extract_module
from sdlc_asis import db_outputs
from sdlc_asis.db_code import CrudRow, crud_rows
from sdlc_asis.db_ddl import DdlFile, parse_ddl
from sdlc_asis.db_landscape import database_lines
from sdlc_asis.db_layer import build_layer, frontier_rows
from sdlc_asis.db_orm_model import ColumnMapping
from sdlc_asis.db_outputs import (
    CRUD_PATH, FRONTIER_PATH, MAPPING_PATH, REPORT_PATH, SCHEMA_PATH, column_anchor, crud_text, frontier_text,
    json_text, mapping_table, mapping_text, schema_document,
)
from sdlc_asis.db_plsql import parse_plsql

PACKAGE_ROOT = Path(__file__).resolve().parents[2] / "sdlc_asis"
NEW_MODULES = ("db_extract", "db_outputs", "db_layer", "db_landscape", "db_sources")


def table_of_csv(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


# ---------------------------------------------------------------------------
# db_landscape
# ---------------------------------------------------------------------------

LANDSCAPE = """perimeter:
  repos:
    - id: "OF_ORA"
      access: "granted"
  databases:
    - id: "OF_ORA"
      access: "pending"
    - access: pending
      id: PLAIN_ONE
    - {id: FLOW_ONE, access: pending}
  batch:
    - id: "ORA_JOB"
    - id: PLAIN_ONE
"""


def test_the_line_of_a_database_is_found_whether_its_id_is_quoted_repeated_elsewhere_or_not_the_first_key() -> None:
    assert database_lines(LANDSCAPE) == {"OF_ORA": 6, "PLAIN_ONE": 9, "FLOW_ONE": 10}


@pytest.mark.parametrize("text", ["", "perimeter: {}\n", "perimeter:\n  databases: []\n", "a: [1\n", "- 1\n", "perimeter:\n  databases:\n    - id: [x]\n"])
def test_a_landscape_without_a_database_section_or_that_is_no_yaml_has_no_line(text) -> None:
    assert database_lines(text) == {}


# ---------------------------------------------------------------------------
# db_outputs
# ---------------------------------------------------------------------------


def mapping(column="RAG_SOC", field="companyName", line=10, path="A.java", source="resultset", table="CLIENTI", repo="r"):
    return ColumnMapping(table, column, "p.Customer", field, "different", source, repo, path, line)


def test_a_mapping_key_is_one_row_with_its_distinct_pointers_in_line_order() -> None:
    rows, skipped = mapping_table([
        mapping(line=10), mapping(line=9), mapping(line=10), mapping(line=9, path="B.java"), mapping(line=2, repo="s"),
    ])
    assert skipped == 0 and len(rows) == 1
    assert rows[0][:6] == ["CLIENTI", "RAG_SOC", "p.Customer", "companyName", "different", "resultset"]
    assert rows[0][6] == "@r/A.java#L9;@r/A.java#L10;@r/B.java#L9;@s/A.java#L2"  # #L9 before #L10: a number, not a text


def test_the_mapping_is_ordered_by_its_key_and_leaves_out_a_name_outside_the_grammar_of_a_claim() -> None:
    rows, skipped = mapping_table([
        mapping(table="ZETA"), mapping(table="ALFA", source="jpa"), mapping(table="ALFA"),
        mapping(column="has space"), mapping(table="lower"), mapping(column="Mixed"), mapping(column=""),
    ])
    assert skipped == 4
    assert [(r[0], r[5]) for r in rows] == [("ALFA", "jpa"), ("ALFA", "resultset"), ("ZETA", "resultset")]
    assert mapping_table([]) == ([], 0)
    text = mapping_text(rows)
    assert text.splitlines()[0] == "table,column,code_type,code_field,match,source,evidence" and text.endswith("\n")
    assert "\r" not in text


def crud(unit, table, verbs, lines, path="x.sql"):
    return CrudRow(unit, table, frozenset(verbs), "r", path, tuple(lines))


def test_the_crud_cells_are_a_letter_or_nothing_and_the_rows_follow_table_then_unit() -> None:
    text = crud_text([
        crud("M:b", "T2", "R", [3]), crud("M:b", "T1", "CU", [148, 76]), crud("M:a", "T1", "D", [9, 10]),
    ])
    rows = table_of_csv(text)
    assert rows[0] == ["unit", "table", "C", "R", "U", "D", "repo", "path", "evidence"]
    assert [(r[0], r[1]) for r in rows[1:]] == [("M:a", "T1"), ("M:b", "T1"), ("M:b", "T2")]
    assert rows[1][2:6] == ["", "", "", "D"] and rows[2][2:6] == ["C", "", "U", ""] and rows[3][2:6] == ["", "R", "", ""]
    assert rows[2][8] == "@r/x.sql#L76;@r/x.sql#L148" and rows[1][8] == "@r/x.sql#L9;@r/x.sql#L10"


def test_the_frontier_is_ordered_and_a_row_given_twice_is_written_once() -> None:
    rows = [("M:b", "dynamic-sql", "a#L2"), ("A", "asset-not-granted", "l#L1"), ("M:b", "dynamic-sql", "a#L2")]
    assert frontier_text(rows) == "node,reason,evidence\nA,asset-not-granted,l#L1\nM:b,dynamic-sql,a#L2\n"
    assert frontier_text([]) == "node,reason,evidence\n"


def ddl_of(text: str, path: str = "a.sql", role: str = "code"):
    return parse_ddl([DdlFile("r", path, text, role)])


def test_schema_document_orders_every_list_by_schema_and_name_and_names_every_key() -> None:
    result = ddl_of(
        "CREATE TABLE OFOWNER.ZETA (A NUMBER);\nCREATE TABLE OFAPP.BETA (A NUMBER);\nCREATE TABLE OFAPP.ALFA (A NUMBER);\n"
        "CREATE SEQUENCE SEQ_B;\nCREATE SEQUENCE SEQ_A;\nCREATE SYNONYM SYN_B FOR ALFA;\nCREATE DATABASE LINK LNK_A CONNECT TO u IDENTIFIED BY p USING 'x';\n"
    )
    document = schema_document(result.schema, [], dialect="oracle", databases=["D1"], single_database="D1")
    assert [(t["schema"], t["name"]) for t in document["tables"]] == [("OFAPP", "ALFA"), ("OFAPP", "BETA"), ("OFOWNER", "ZETA")]
    assert {t["database"] for t in document["tables"]} == {"D1"}
    assert [s["name"] for s in document["sequences"]] == ["SEQ_A", "SEQ_B"]
    assert document["synonyms"] == [{"name": "SYN_B", "schema": "", "target": "ALFA"}]
    assert document["links"] == [{"name": "LNK_A", "schema": ""}]
    text = json_text(document)
    assert text.endswith("}\n") and "\r" not in text and "IDENTIFIED" not in text and '"p"' not in text


def test_the_anchor_of_a_column_is_the_ddl_line_unless_only_the_catalog_knows_the_column() -> None:
    table = ddl_of("CREATE TABLE T (\n  A NUMBER,\n  B NUMBER\n);\n").schema.tables["T"]
    a, b = table.columns
    assert column_anchor(table, b, True) == "@r/a.sql#L3"
    assert column_anchor(table, b, False) == "as-is/db/catalog/columns.csv#L3"  # the column's line is then a catalog line
    assert column_anchor(table, a, True) == "@r/a.sql#L2"


# ---------------------------------------------------------------------------
# db_layer
# ---------------------------------------------------------------------------


def test_a_cte_a_statement_defines_makes_no_table_node_and_no_edge() -> None:
    package = (
        "CREATE OR REPLACE PACKAGE BODY P AS\n  PROCEDURE R IS\n  BEGIN\n"
        "    INSERT INTO T SELECT * FROM (WITH V AS (SELECT ID FROM T) SELECT ID FROM V);\n  END R;\nEND P;\n/\n"
    )
    result = ddl_of("CREATE TABLE T (ID NUMBER);\n" + package)
    plsql = parse_plsql(result.statements)
    nodes, edges = build_layer(result.schema, result.schema, plsql, crud_rows([], plsql))
    assert "TBL:V" not in {n.id for n in nodes}
    assert {(e.dst, e.rel) for e in edges if e.src == "M:P.R"} == {("TBL:T", "WRITES"), ("TBL:T", "READS")}


def test_the_line_of_an_edge_is_the_line_of_a_statement_that_really_reads_the_table_not_the_one_of_a_cte_of_that_name() -> None:
    package = (
        "CREATE OR REPLACE PACKAGE BODY P AS\n  PROCEDURE R IS\n    V NUMBER;\n  BEGIN\n"
        "    WITH T AS (SELECT ID FROM S) SELECT ID INTO V FROM T;\n"
        "    SELECT ID INTO V FROM T;\n  END R;\nEND P;\n/\n"
    )
    result = ddl_of("CREATE TABLE T (ID NUMBER);\nCREATE TABLE S (ID NUMBER);\n" + package)
    plsql = parse_plsql(result.statements)
    _nodes, edges = build_layer(result.schema, result.schema, plsql, crud_rows([], plsql))
    found = {(e.dst, e.rel): e.evidence for e in edges if e.src == "M:P.R"}
    assert found == {("TBL:T", "READS"): "@r/a.sql#L8", ("TBL:S", "READS"): "@r/a.sql#L7"}


def layer_of(ddl: str, *statements: str):
    """The layer of ``ddl`` and of a package ``P`` with one routine ``R`` whose body is ``statements``."""
    body = "".join(f"    {statement}\n" for statement in statements)
    package = f"CREATE OR REPLACE PACKAGE BODY P AS\n  PROCEDURE R IS\n    V NUMBER;\n  BEGIN\n{body}  END R;\nEND P;\n/\n"
    result = ddl_of(ddl + package)
    plsql = parse_plsql(result.statements)
    nodes, edges = build_layer(result.schema, result.schema, plsql, crud_rows([], plsql))
    return {n.id for n in nodes}, {(e.src, e.dst, e.rel): e.evidence for e in edges if e.rel in ("READS", "WRITES")}


def test_a_synonym_is_no_table_a_routine_or_a_view_that_reads_it_reads_its_target() -> None:
    ids, edges = layer_of(
        "CREATE TABLE CLIENTI (ID NUMBER);\nCREATE SYNONYM CLI FOR CLIENTI;\nCREATE VIEW V_CLI AS SELECT ID FROM CLI;\n",
        "SELECT ID INTO V FROM CLI;", "SELECT ID INTO V FROM CLIENTI;",
    )
    assert "TBL:CLI" not in ids
    # the two statements of the routine give one edge, at the smaller line; the view reads the target at its CREATE
    assert edges == {
        ("M:P.R", "TBL:CLIENTI", "READS"): "@r/a.sql#L8", ("TBL:V_CLI", "TBL:CLIENTI", "READS"): "@r/a.sql#L3",
    }


def test_a_synonym_of_an_undeclared_table_gives_the_stub_of_the_target_and_one_through_a_link_gives_nothing() -> None:
    ids, edges = layer_of(
        "CREATE TABLE T (ID NUMBER);\nCREATE SYNONYM EXT FOR OTHER_T;\nCREATE SYNONYM RMT FOR REMOTE_T@LNK;\n"
        "CREATE SYNONYM A_SYN FOR B_SYN;\nCREATE SYNONYM B_SYN FOR A_SYN;\n",
        "SELECT ID INTO V FROM EXT;", "SELECT ID INTO V FROM RMT;", "SELECT ID INTO V FROM A_SYN;",
    )
    assert "TBL:OTHER_T" in ids
    assert not ids & {"TBL:EXT", "TBL:RMT", "TBL:REMOTE_T", "TBL:REMOTE_T@LNK", "TBL:A_SYN", "TBL:B_SYN"}
    assert [dst for _src, dst, _rel in edges] == ["TBL:OTHER_T"]  # a chain of synonyms that loops has no table either


def test_a_sequence_read_like_a_table_makes_no_stub_and_no_edge() -> None:
    ids, edges = layer_of("CREATE TABLE T (ID NUMBER);\nCREATE SEQUENCE SEQ_A;\n", "SELECT 1 INTO V FROM SEQ_A;")
    assert "TBL:SEQ_A" not in ids and edges == {}


@pytest.mark.parametrize("name", ["SYSDATE", "SYSTIMESTAMP", "CURRENT_DATE", "CURRENT_TIMESTAMP", "LOCALTIMESTAMP", "USER", "DUAL"])
def test_a_pseudo_name_of_sql_is_no_table(name) -> None:
    ids, edges = layer_of(
        "CREATE TABLE T (ID NUMBER);\n", f"SELECT 1 INTO V FROM {name};", f"SELECT EXTRACT(YEAR FROM {name}) INTO V FROM T;"
    )
    assert f"TBL:{name}" not in ids
    assert {dst for _src, dst, _rel in edges} == {"TBL:T"}


def test_a_table_declared_with_the_name_of_a_pseudo_name_keeps_its_node_and_its_edge() -> None:
    ids, edges = layer_of("CREATE TABLE USER (ID NUMBER);\n", "SELECT ID INTO V FROM USER;")
    assert "TBL:USER" in ids and ("M:P.R", "TBL:USER", "READS") in edges


@pytest.mark.parametrize("statement", ["SELECT TRIM(X FROM NOME) INTO V FROM T;", "SELECT EXTRACT(TIMEZONE_HOUR FROM NOME) INTO V FROM T;"])
def test_a_name_after_from_inside_trim_or_extract_is_a_known_false_positive_the_graph_keeps_as_a_stub(statement) -> None:
    """The residual class of ``db_layer`` (see its docstring): ``sql_uses`` reads the ``FROM <name>`` of ``TRIM(x FROM col)``
    and of ``EXTRACT(TIMEZONE_* FROM col)`` as a table; the name is among the ``undeclared`` ones of the report."""
    ids, edges = layer_of("CREATE TABLE T (NOME VARCHAR2(9));\n", statement)
    assert "TBL:NOME" in ids and ("M:P.R", "TBL:NOME", "READS") in edges


def test_a_cte_with_a_column_list_makes_no_table_node_and_no_edge() -> None:
    ids, edges = layer_of("CREATE TABLE T (ID NUMBER);\n", "WITH V (ID) AS (SELECT ID FROM T) SELECT ID INTO V FROM V;")
    assert "TBL:V" not in ids and {dst for _src, dst, _rel in edges} == {"TBL:T"}


def test_a_cte_whose_body_is_itself_parenthesised_is_a_known_false_positive_of_cte_names() -> None:
    """``db_code_cte.cte_names`` opens a body at ``(SELECT``: ``AS ((SELECT ..))`` is not seen, so the name is read as a table
    (a stub, among the ``undeclared`` ones of the report)."""
    ids, _edges = layer_of("CREATE TABLE T (ID NUMBER);\n", "WITH V AS ((SELECT ID FROM T)) SELECT ID INTO V FROM V;")
    assert "TBL:V" in ids


def test_many_statements_on_one_table_of_one_routine_cost_a_time_that_grows_with_their_number() -> None:
    def prepared(statements: int):
        body = "".join(f"    UPDATE T SET A = {n} WHERE ID = 1;\n" for n in range(statements))
        text = f"CREATE TABLE T (ID NUMBER, A NUMBER);\nCREATE OR REPLACE PACKAGE BODY P AS\n  PROCEDURE R IS\n  BEGIN\n{body}  END R;\nEND P;\n/\n"
        result = ddl_of(text)
        plsql = parse_plsql(result.statements)
        return result.schema, plsql, crud_rows([], plsql)

    small, large = prepared(2000), prepared(8000)  # parsed outside the clock

    def layer(prepared_input) -> None:
        schema, plsql, crud = prepared_input
        build_layer(schema, schema, plsql, crud)

    small_time, large_time = best_of_two(layer, small), best_of_two(layer, large)
    assert large_time < 8 * max(small_time, 0.01), (small_time, large_time)


def test_a_problem_without_a_line_is_a_row_at_line_one() -> None:
    from sdlc_asis.db_sql import Problem

    file = DdlFile("r", "a.sql", "", "code")
    rows = frontier_rows([], [(file, Problem(0, "unterminated PL/SQL unit"))], parse_plsql([]), [])
    assert rows == [("F:@r/a.sql", "partial-parse", "@r/a.sql#L1")]


def test_a_problem_of_the_ddl_and_an_unread_sql_file_are_partial_parse_rows_at_their_line_or_at_line_one() -> None:
    result = ddl_of("CREATE TABLE T (ID NUMBER);\nCREATE OR REPLACE PACKAGE BODY P AS\n  PROCEDURE R IS\n  BEGIN\n    NULL;\n")
    plsql = parse_plsql(result.statements)
    rows = frontier_rows([], result.problems, plsql, [("r", "old.sql")])
    assert ("F:@r/a.sql", "partial-parse", "@r/a.sql#L2") in rows
    assert ("F:@r/old.sql", "partial-parse", "@r/old.sql#L1") in rows


# ---------------------------------------------------------------------------
# structure, contracts, cost
# ---------------------------------------------------------------------------


def test_db_outputs_is_a_leaf_that_imports_no_module_that_writes_or_renders() -> None:
    tree = ast.parse((PACKAGE_ROOT / "db_outputs.py").read_text("utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level}
    assert imported and imported <= {"db_model", "graph", "db_code", "db_orm_model", "db_plsql"}
    assert not imported & {"db_extract", "db_render", "db_prepare"}


def test_the_constants_are_the_paths_of_the_plan_and_db_extract_re_exports_them() -> None:
    assert (SCHEMA_PATH, CRUD_PATH, MAPPING_PATH, REPORT_PATH) == (
        "as-is/db/schema.json", "as-is/db/crud-matrix.csv", "as-is/db/column-mapping.csv", "as-is/db/extraction-report.json",
    )
    assert FRONTIER_PATH == "as-is/graph/layers/db.frontier.csv"
    assert (db_outputs.DB_DIR, db_outputs.CATALOG_DIR, db_outputs.WORK_DIR, db_outputs.PROBES_SQL_PATH) == (
        "as-is/db", "as-is/db/catalog", "as-is/.work/db", "as-is/.work/db/probes.sql",
    )
    for name in db_outputs.__all__:
        if name.endswith("_PATH") or name.endswith("_DIR"):
            assert getattr(db_extract_module, name) == getattr(db_outputs, name), name
    assert db_extract_module.EXTRACTOR_VERSION == "1.0"


@pytest.mark.parametrize("name", NEW_MODULES)
def test_the_new_modules_stay_under_400_lines(name) -> None:
    assert len((PACKAGE_ROOT / f"{name}.py").read_text("utf-8").splitlines()) < 400


def synthetic(tables: int):
    """``tables`` tables of five columns and a package whose routines each write one table and read another."""
    ddl = "".join(
        f"CREATE TABLE T{n} (ID NUMBER NOT NULL, A VARCHAR2(10), B VARCHAR2(10), C DATE, D NUMBER, CONSTRAINT PK{n} PRIMARY KEY (ID));\n"
        for n in range(tables)
    )
    routines = "".join(
        f"  PROCEDURE R{n} IS\n  BEGIN\n    UPDATE T{n} SET A = 'x' WHERE ID = 1;\n    SELECT D INTO v FROM T{(n + 1) % tables} WHERE ID = 1;\n    R{(n + 1) % (tables // 5)};\n  END R{n};\n"
        for n in range(tables // 5)
    )
    package = f"CREATE OR REPLACE PACKAGE BODY PK AS\n{routines}END PK;\n/\n"
    return parse_ddl([DdlFile("r", "big.sql", ddl + package, "code")])


def assemble(result) -> None:
    plsql = parse_plsql(result.statements)
    crud = crud_rows([], plsql)
    build_layer(result.schema, result.schema, plsql, crud)
    json_text(schema_document(result.schema, plsql.routines, dialect="oracle", databases=["D"], single_database="D"))
    crud_text(row for row in crud if row.table in result.schema.tables)
    frontier_text(frontier_rows([], result.problems, plsql, []))
    mapping_table([mapping(column=f"C{n % 50}", field=f"f{n}", line=n, table=f"T{n}") for n in range(len(result.schema.tables))])


def best_of_two(function, argument) -> float:
    best = float("inf")
    for _ in range(2):
        started = time.perf_counter()
        function(argument)
        best = min(best, time.perf_counter() - started)
    return best


def test_four_times_the_schema_costs_less_than_eight_times_the_time() -> None:
    small, large = synthetic(400), synthetic(1600)  # parsed outside the clock: parse_ddl has its own ratio test
    small_time = best_of_two(assemble, small)
    large_time = best_of_two(assemble, large)
    assert large_time < 8 * max(small_time, 0.01), (small_time, large_time)
