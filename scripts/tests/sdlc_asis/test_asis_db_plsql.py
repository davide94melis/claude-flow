"""Plan 04a, Task 7 - ``db_plsql`` (routines, accesses with the verb, calls); the tests of ``sql_verbs`` are in
``test_asis_sql_verbs.py``.

The demo package is read through ``spans.normalize_text`` and ``db_ddl.parse_ddl``, as the production code reads it. Synthetic
units use invented names; the tables are real names (``ORDINI``, ``CLIENTI``), never the stop-words that ``sql_uses``
discards (``A``, ``AN``, ``IT``, ``THE``).
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from sdlc_asis.db_ddl import DdlFile, parse_ddl
from sdlc_asis.db_plsql import (
    PROBLEM_ANONYMOUS,
    PROBLEM_TRIGGER,
    PROBLEM_TYPE_BODY,
    PlsqlResult,
    Routine,
    RoutineAccess,
    RoutineCall,
    _fragments,
    parse_plsql,
)
from sdlc_asis.db_sql import Problem
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"
DB = DEMO / "code" / "db"
PKG = "M:PKG_FATTURAZIONE."


def demo_file(rel: str, role: str = "code") -> DdlFile:
    return DdlFile("of-legacy", f"db/{rel}", normalize_text((DB / rel).read_bytes()), role)


def run(*texts: str) -> PlsqlResult:
    files = [DdlFile("r", f"f{i:02d}.sql", text, "code") for i, text in enumerate(texts)]
    return parse_plsql(parse_ddl(files).statements)


def body(*routines: str, name: str = "PKG_T", tail: str = "") -> str:
    """A package body (its first line is line 1) made of ``routines``."""
    return f"CREATE OR REPLACE PACKAGE BODY {name} AS\n" + "\n".join(routines) + f"\n{tail}END {name};\n/\n"


def line_of(text: str, marker: str, nth: int = 1) -> int:
    """The line (from 1) of the ``nth`` occurrence of ``marker``."""
    at = -1
    for _ in range(nth):
        at = text.index(marker, at + 1)
    return text.count("\n", 0, at) + 1


def ids(result: PlsqlResult) -> list[str]:
    return [routine.id for routine in result.routines]


def verbs_of(result: PlsqlResult) -> list[tuple[str, str, str, int]]:
    return [(a.routine_id, a.table, "".join(sorted(a.verbs)), a.line) for a in result.accesses]


# ---------------------------------------------------------------------------
# the demo package
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def demo() -> PlsqlResult:
    return parse_plsql(parse_ddl([demo_file("plsql/pkg_fatturazione.sql")]).statements)


def test_the_demo_package_has_five_routines_with_their_lines(demo: PlsqlResult) -> None:
    got = [(r.id, r.package, r.name, r.kind, r.line, r.end_line) for r in demo.routines]
    assert got == [
        (PKG + "SCRIVI_AUDIT", "PKG_FATTURAZIONE", "SCRIVI_AUDIT", "procedure", 42, 58),
        (PKG + "E_IN_PROMO", "PKG_FATTURAZIONE", "E_IN_PROMO", "function", 63, 72),
        (PKG + "PAGA_ANTICIPATO", "PKG_FATTURAZIONE", "PAGA_ANTICIPATO", "function", 77, 86),
        (PKG + "ORDINI_EVASI_ULTIMO_ANNO", "PKG_FATTURAZIONE", "ORDINI_EVASI_ULTIMO_ANNO", "function", 91, 101),
        (PKG + "CALCOLA_SCONTO", "PKG_FATTURAZIONE", "CALCOLA_SCONTO", "function", 106, 139),
    ]
    assert {(r.repo, r.path) for r in demo.routines} == {("of-legacy", "db/plsql/pkg_fatturazione.sql")}


def test_the_loc_of_a_routine_is_end_line_minus_line_plus_one(demo: PlsqlResult) -> None:
    assert {r.name: r.end_line - r.line + 1 for r in demo.routines} == {
        "SCRIVI_AUDIT": 17, "E_IN_PROMO": 10, "PAGA_ANTICIPATO": 10, "ORDINI_EVASI_ULTIMO_ANNO": 11, "CALCOLA_SCONTO": 34,
    }


def test_the_demo_accesses_are_on_the_line_of_the_verb(demo: PlsqlResult) -> None:
    # BEGIN is on 49, 65, 79, 93 and the FROM on 68, 82, 96: the access is where the INSERT / SELECT is
    assert demo.accesses == [
        RoutineAccess(PKG + "SCRIVI_AUDIT", "AUDIT_EVENTI", frozenset("C"), 50),
        RoutineAccess(PKG + "E_IN_PROMO", "ARTICOLI", frozenset("R"), 66),
        RoutineAccess(PKG + "PAGA_ANTICIPATO", "CLIENTI", frozenset("R"), 80),
        RoutineAccess(PKG + "ORDINI_EVASI_ULTIMO_ANNO", "ORDINI", frozenset("R"), 94),
    ]


def test_audit_eventi_is_accessed_once_and_its_mentions_in_comments_give_nothing(demo: PlsqlResult) -> None:
    # lines 9 and 39 name AUDIT_EVENTI in comments; the commented manual test (146-157) holds DECLARE/BEGIN/END
    assert [a for a in demo.accesses if a.table == "AUDIT_EVENTI"] == [
        RoutineAccess(PKG + "SCRIVI_AUDIT", "AUDIT_EVENTI", frozenset("C"), 50)
    ]


def test_the_demo_calls_of_calcola_sconto_are_the_five_lines_of_the_body(demo: PlsqlResult) -> None:
    src = PKG + "CALCOLA_SCONTO"
    assert demo.calls == [
        RoutineCall(src, PKG + "E_IN_PROMO", 118),
        RoutineCall(src, PKG + "PAGA_ANTICIPATO", 123),
        RoutineCall(src, PKG + "ORDINI_EVASI_ULTIMO_ANNO", 127),
        RoutineCall(src, PKG + "SCRIVI_AUDIT", 129),
        RoutineCall(src, PKG + "SCRIVI_AUDIT", 137),
    ]


def test_the_header_of_calcola_sconto_is_not_a_recursive_call(demo: PlsqlResult) -> None:
    # `FUNCTION CALCOLA_SCONTO (` is on line 106; ROUND(, SUBSTR(, TRUNC( are never calls
    assert all(call.dst != call.src for call in demo.calls)
    assert not any(call.line == 106 for call in demo.calls)
    assert {call.dst.rsplit(".", 1)[1] for call in demo.calls} <= {r.name for r in demo.routines}


def test_the_demo_has_no_dynamic_sql_no_unresolved_call_and_no_problem(demo: PlsqlResult) -> None:
    assert demo.dynamic == [] and demo.unresolved == [] and demo.problems == []


def test_the_demo_statements_are_the_four_dml_of_the_routines_with_masked_text(demo: PlsqlResult) -> None:
    assert [(repo, path, line) for repo, path, line, _ in demo.statements] == [
        ("of-legacy", "db/plsql/pkg_fatturazione.sql", line) for line in (50, 66, 80, 94)
    ]
    texts = [text for *_, text in demo.statements]
    assert texts[0].startswith("INSERT INTO AUDIT_EVENTI (ID_EVENTO,") and texts[0].endswith("SUBSTR(p_dettaglio, 1, 400))")
    assert texts[1] == "SELECT COUNT(*) INTO l_n FROM ARTICOLI WHERE ID_ARTICOLO = p_id_articolo AND FLG_PROMO ="
    assert all("'" not in text and "\n" not in text and "  " not in text for text in texts)  # literals blank, blanks collapsed


def test_the_other_demo_files_add_nothing_to_the_package() -> None:
    files = [
        demo_file("ddl/01_tabelle.sql"), demo_file("plsql/pkg_fatturazione.sql"),
        demo_file("seed/01_stati_ordine.sql", "data"), demo_file("seed/02_clienti.sql", "data"),
    ]
    alone = parse_plsql(parse_ddl([files[1]]).statements)
    assert parse_plsql(parse_ddl(files).statements) == alone


def test_a_package_specification_gives_no_routine() -> None:
    spec = "CREATE OR REPLACE PACKAGE PKG_T AS\n  FUNCTION F (p NUMBER) RETURN NUMBER;\n  PROCEDURE P;\nEND PKG_T;\n/\n"
    result = run(spec)
    assert result.routines == [] and result.problems == [] and result.statements == []


# ---------------------------------------------------------------------------
# stand-alone routines, units that are not read
# ---------------------------------------------------------------------------


def test_a_stand_alone_procedure_has_the_id_m_name() -> None:
    src = "CREATE OR REPLACE PROCEDURE P (p_n IN NUMBER) IS\nBEGIN\n  UPDATE ORDINI SET STATO = 'X' WHERE ID_ORDINE = p_n;\nEND P;\n/\n"
    result = run(src)
    assert result.routines == [Routine("M:P", "", "P", "procedure", "r", "f00.sql", 1, 4)]
    assert verbs_of(result) == [("M:P", "ORDINI", "U", 3)]


def test_a_stand_alone_function_with_a_schema_prefix_and_lower_case() -> None:
    src = "create or replace function ofowner.calc(p number) return number is\nbegin\n  return p;\nend;\n/\n"
    result = run(src)
    assert [(r.id, r.kind, r.line, r.end_line) for r in result.routines] == [("M:CALC", "function", 1, 4)]


def test_a_package_routine_calls_a_stand_alone_one_by_its_bare_name_and_a_package_routine_wins() -> None:
    standalone = "CREATE PROCEDURE LOG_IT IS\nBEGIN\n  NULL;\nEND LOG_IT;\n/\n"
    pkg = body(
        "PROCEDURE A IS\nBEGIN\n  LOG_IT();\n  B();\nEND A;",
        "PROCEDURE B IS\nBEGIN\n  NULL;\nEND B;",
        "PROCEDURE LOG_IT IS\nBEGIN\n  NULL;\nEND LOG_IT;",
    )
    result = run(standalone, pkg)
    assert [(c.src, c.dst) for c in result.calls] == [("M:PKG_T.A", "M:PKG_T.LOG_IT"), ("M:PKG_T.A", "M:PKG_T.B")]
    other = run(standalone, body("PROCEDURE A IS\nBEGIN\n  LOG_IT();\nEND A;"))
    assert [(c.src, c.dst) for c in other.calls] == [("M:PKG_T.A", "M:LOG_IT")]


def test_a_trigger_is_a_problem_not_a_silence() -> None:
    src = "CREATE OR REPLACE TRIGGER TRG_X\nBEFORE INSERT ON ORDINI FOR EACH ROW\nBEGIN\n  :NEW.ID := 1;\nEND;\n/\n"
    result = run(src)
    assert result.routines == [] and result.accesses == []
    assert [(file.path, problem) for file, problem in result.problems] == [("f00.sql", Problem(1, PROBLEM_TRIGGER))]
    assert PROBLEM_TRIGGER == "PL/SQL unit not read: trigger"


def test_a_type_body_is_a_problem() -> None:
    src = "CREATE OR REPLACE TYPE BODY T_X AS\n  MEMBER FUNCTION F RETURN NUMBER IS\n  BEGIN\n    RETURN 1;\n  END;\nEND;\n/\n"
    result = run(src)
    assert [problem for _, problem in result.problems] == [Problem(1, PROBLEM_TYPE_BODY)]
    assert result.routines == [] and PROBLEM_TYPE_BODY == "PL/SQL unit not read: type body"


def test_an_anonymous_block_is_a_problem_in_both_forms() -> None:
    declare = "DECLARE\n  l NUMBER;\nBEGIN\n  UPDATE ORDINI SET STATO = 'X';\nEND;\n/\n"
    begin = "-- migration\nBEGIN\n  DELETE FROM ORDINI;\nEND;\n/\n"
    result = run(declare + begin)
    assert [problem for _, problem in result.problems] == [Problem(1, PROBLEM_ANONYMOUS), Problem(8, PROBLEM_ANONYMOUS)]
    assert PROBLEM_ANONYMOUS == "PL/SQL unit not read: anonymous block"
    assert result.routines == [] and result.accesses == []  # not attributed to any routine


def test_a_package_initialization_block_is_a_problem_and_the_routines_before_it_are_kept() -> None:
    src = (
        "CREATE OR REPLACE PACKAGE BODY PKG_T AS\n  PROCEDURE A IS\n  BEGIN\n    NULL;\n  END A;\n"
        "BEGIN\n  SELECT COUNT(*) INTO g_n FROM CLIENTI;\nEND PKG_T;\n/\n"
    )
    result = run(src)
    assert ids(result) == ["M:PKG_T.A"]
    assert [problem for _, problem in result.problems] == [Problem(6, "PL/SQL unit not read: package initialization")]


def test_sql_at_package_level_is_a_problem_once_per_statement_and_belongs_to_no_routine() -> None:
    src = body(
        "  CURSOR c_x IS SELECT ID FROM ORDINI WHERE ID IN (SELECT ID FROM CLIENTI) FOR UPDATE;\n  CURSOR c_y IS SELECT 1 FROM FATTURE;\n"
        "  g_n NUMBER;\nPROCEDURE A IS\nBEGIN\n  UPDATE ORDINI SET X = 1;\nEND A;"
    )
    result = run(src)
    assert [problem for _, problem in result.problems] == [
        Problem(line_of(src, "CURSOR c_x"), "PL/SQL unit not read: package-level SQL"),
        Problem(line_of(src, "CURSOR c_y"), "PL/SQL unit not read: package-level SQL"),
    ]
    assert [(rid, table) for rid, table, _, _ in verbs_of(result)] == [("M:PKG_T.A", "ORDINI")]


def test_a_routine_without_its_end_is_kept_with_a_problem() -> None:
    src = "CREATE OR REPLACE PACKAGE BODY PKG_T AS\n  PROCEDURE A IS\n  BEGIN\n    NULL;\n"
    result = run(src)
    assert ids(result) == ["M:PKG_T.A"] and result.routines[0].line == 2
    assert ("PL/SQL routine end not found") in [problem.reason for _, problem in result.problems]


# ---------------------------------------------------------------------------
# routine boundaries
# ---------------------------------------------------------------------------


def test_a_case_expression_closed_by_a_plain_end_keeps_the_routine_boundaries() -> None:
    first = (
        "  FUNCTION A (p NUMBER) RETURN NUMBER IS\n    l NUMBER;\n  BEGIN\n"
        "    SELECT CASE WHEN p > 0 THEN 1 ELSE 2 END INTO l FROM CLIENTI;\n"
        "    l := CASE WHEN l = 1 THEN 10 ELSE 20 END;\n    RETURN l;\n  END;\n"  # END without the name: the depth decides
    )
    second = "  FUNCTION B RETURN NUMBER IS\n  BEGIN\n    RETURN A(1);\n  END B;\n"
    src = body(first, second)
    result = run(src)
    assert [(r.name, r.line, r.end_line) for r in result.routines] == [
        ("A", 2, line_of(src, "  END;")), ("B", line_of(src, "FUNCTION B"), line_of(src, "END B;")),
    ]
    assert verbs_of(result) == [("M:PKG_T.A", "CLIENTI", "R", line_of(src, "SELECT CASE"))]
    assert [(c.src, c.dst) for c in result.calls] == [("M:PKG_T.B", "M:PKG_T.A")]


def test_a_case_statement_closed_by_end_case_and_loops_and_ifs_do_not_unbalance() -> None:
    src = body(
        "PROCEDURE A (p NUMBER) IS\nBEGIN\n  CASE p\n    WHEN 1 THEN NULL;\n    ELSE NULL;\n  END CASE;\n"
        "  FOR i IN 1 .. 3 LOOP\n    IF i > 1 THEN NULL; END IF;\n  END LOOP;\n  BEGIN\n    NULL;\n  END;\nEND;",
        "PROCEDURE B IS\nBEGIN\n  DELETE FROM FATTURE;\nEND B;",
    )
    result = run(src)
    assert [(r.name, r.end_line) for r in result.routines] == [("A", line_of(src, "END;\nPROCEDURE B")), ("B", line_of(src, "END B;"))]
    assert verbs_of(result) == [("M:PKG_T.B", "FATTURE", "D", line_of(src, "DELETE FROM"))]


def test_a_nested_subprogram_belongs_to_the_routine_that_holds_it() -> None:
    src = body(
        "PROCEDURE OUTER_P IS\n  PROCEDURE INNER_P IS\n  BEGIN\n    UPDATE ORDINI SET STATO = 'X';\n  END INNER_P;\n"
        "BEGIN\n  INNER_P();\n  DELETE FROM FATTURE;\nEND OUTER_P;",
        "PROCEDURE NEXT_P IS\nBEGIN\n  NULL;\nEND NEXT_P;",
    )
    result = run(src)
    assert ids(result) == ["M:PKG_T.OUTER_P", "M:PKG_T.NEXT_P"]  # INNER_P is no node
    assert result.routines[0].end_line == line_of(src, "END OUTER_P;")
    assert [(rid, table, verb) for rid, table, verb, _ in verbs_of(result)] == [
        ("M:PKG_T.OUTER_P", "ORDINI", "U"), ("M:PKG_T.OUTER_P", "FATTURE", "D"),
    ]
    assert result.calls == []  # INNER_P is a local name, not a routine of the package


def test_the_end_name_anchor_ends_a_routine_even_when_the_depth_is_wrong() -> None:
    # an extra BEGIN (a typo, a conditional-compilation branch) leaves the depth at 2 where the routine ends
    src = body(
        "PROCEDURE A IS\nBEGIN\n  BEGIN\n  NULL;\nEND A;",
        "PROCEDURE B IS\nBEGIN\n  DELETE FROM FATTURE;\nEND B;",
    )
    result = run(src)
    assert [(r.name, r.end_line) for r in result.routines] == [("A", line_of(src, "END A;")), ("B", line_of(src, "END B;"))]
    assert verbs_of(result) == [("M:PKG_T.B", "FATTURE", "D", line_of(src, "DELETE FROM"))]


def test_a_variable_or_parameter_named_like_a_routine_is_not_a_call() -> None:
    src = body(
        "FUNCTION T (p NUMBER) RETURN NUMBER IS\nBEGIN\n  RETURN p;\nEND T;",
        "PROCEDURE A (t IN T_TAB) IS\n  l_t T_TAB;\nBEGIN\n  x := t(1);\nEND A;",
        "PROCEDURE B IS\n  t T_TAB;\nBEGIN\n  x := t(1);\nEND B;",
        "PROCEDURE C IS\nBEGIN\n  x := T(1);\nEND C;",
    )
    assert [(c.src, c.dst) for c in run(src).calls] == [("M:PKG_T.C", "M:PKG_T.T")]


def test_forward_declarations_and_package_level_items_are_not_routines() -> None:
    src = body(
        "  g_tab T_TAB;\n  CURSOR c_x IS SELECT CASE WHEN 1 = 1 THEN 1 END AS X FROM DUAL;\n  PROCEDURE LATER;\n"
        "  FUNCTION EARLIER (p NUMBER) RETURN NUMBER;\n",
        "PROCEDURE LATER IS\nBEGIN\n  NULL;\nEND LATER;",
        "FUNCTION EARLIER (p NUMBER) RETURN NUMBER IS\nBEGIN\n  RETURN p;\nEND EARLIER;",
    )
    result = run(src)
    assert [(r.name, r.line) for r in result.routines] == [("LATER", line_of(src, "PROCEDURE LATER IS")), ("EARLIER", line_of(src, "FUNCTION EARLIER (p NUMBER) RETURN NUMBER IS"))]


def test_a_call_specification_ends_at_its_semicolon() -> None:
    src = body("PROCEDURE J (p NUMBER) AS LANGUAGE JAVA NAME 'a.B.c(int)';", "PROCEDURE K IS\nBEGIN\n  NULL;\nEND K;")
    result = run(src)
    assert [(r.name, r.line, r.end_line) for r in result.routines] == [("J", 2, 2), ("K", 3, 6)]


def test_an_overload_has_one_id_with_the_line_of_the_first_and_both_bodies_are_read() -> None:
    src = body(
        "PROCEDURE P (p NUMBER) IS\nBEGIN\n  UPDATE ORDINI SET STATO = 'X';\nEND;",
        "PROCEDURE P (p VARCHAR2) IS\nBEGIN\n  DELETE FROM CLIENTI;\nEND P;",
    )
    result = run(src)
    assert [(r.id, r.line, r.end_line) for r in result.routines] == [("M:PKG_T.P", 2, 5)]
    assert [(table, verb) for _, table, verb, _ in verbs_of(result)] == [("ORDINI", "U"), ("CLIENTI", "D")]


def test_directives_do_not_swallow_the_code_between_them() -> None:
    # one `$$` per routine: read as the two ends of a `$$` literal they would hide the END of A and the head of B
    src = body(
        "PROCEDURE A IS\nBEGIN\n  LOG($$PLSQL_UNIT);\n  UPDATE ORDINI SET STATO = 'X';\nEND A;",
        "PROCEDURE B IS\nBEGIN\n  LOG($$PLSQL_LINE);\n  DELETE FROM FATTURE;\nEND B;",
        "PROCEDURE C IS\nBEGIN\n  NULL;\nEND C;",
    )
    result = run(src)
    assert [(r.name, r.end_line) for r in result.routines] == [
        ("A", line_of(src, "END A;")), ("B", line_of(src, "END B;")), ("C", line_of(src, "END C;"))
    ]
    assert [(rid, table) for rid, table, _, _ in verbs_of(result)] == [("M:PKG_T.A", "ORDINI"), ("M:PKG_T.B", "FATTURE")]


# ---------------------------------------------------------------------------
# accesses: lines and verbs
# ---------------------------------------------------------------------------


def test_the_line_is_the_one_of_the_verb_when_begin_and_select_are_on_different_lines() -> None:
    src = body("PROCEDURE A IS\n  l NUMBER;\nBEGIN\n\n  SELECT COUNT(*)\n    INTO l\n    FROM ORDINI;\nEND A;")
    result = run(src)
    assert verbs_of(result) == [("M:PKG_T.A", "ORDINI", "R", line_of(src, "SELECT COUNT"))]
    assert line_of(src, "BEGIN\n\n") < line_of(src, "SELECT COUNT") < line_of(src, "FROM ORDINI")
    assert [line for _, _, line, _ in result.statements] == [line_of(src, "SELECT COUNT")]


def test_if_then_update_is_on_the_line_of_the_update() -> None:
    src = body("PROCEDURE A (x NUMBER) IS\nBEGIN\n  IF x > 0 THEN UPDATE ORDINI SET STATO = 'X';\n  ELSE\n    DELETE FROM ORDINI;\n  END IF;\nEND A;")
    result = run(src)
    assert verbs_of(result) == [
        ("M:PKG_T.A", "ORDINI", "U", line_of(src, "UPDATE ORDINI")), ("M:PKG_T.A", "ORDINI", "D", line_of(src, "DELETE FROM")),
    ]
    assert [text for *_, text in result.statements] == ["UPDATE ORDINI SET STATO =", "DELETE FROM ORDINI"]


def test_every_verb_is_found_in_a_routine() -> None:
    src = body(
        "PROCEDURE A IS\nBEGIN\n"
        "  INSERT INTO ORDINI (ID) SELECT ID FROM CLIENTI;\n"
        "  UPDATE ORDINI SET X = (SELECT MAX(X) FROM ORDINI);\n"
        "  MERGE INTO ORDINI O USING CLIENTI C ON (O.ID = C.ID)\n"
        "    WHEN MATCHED THEN UPDATE SET O.X = C.X\n    WHEN NOT MATCHED THEN INSERT (ID) VALUES (C.ID);\n"
        "END A;"
    )
    result = run(src)
    assert verbs_of(result) == [
        ("M:PKG_T.A", "CLIENTI", "R", line_of(src, "INSERT INTO ORDINI")),
        ("M:PKG_T.A", "ORDINI", "C", line_of(src, "INSERT INTO ORDINI")),
        ("M:PKG_T.A", "ORDINI", "RU", line_of(src, "UPDATE ORDINI")),
        ("M:PKG_T.A", "CLIENTI", "R", line_of(src, "MERGE INTO")),
        ("M:PKG_T.A", "ORDINI", "CU", line_of(src, "MERGE INTO")),
    ]
    assert len(result.statements) == 3  # the UPDATE and INSERT clauses of the MERGE are not statements of their own


def test_for_update_and_a_collection_delete_are_not_statements() -> None:
    src = body(
        "PROCEDURE A IS\n  CURSOR c IS SELECT ID FROM ORDINI WHERE STATO = 'N' FOR UPDATE OF STATO;\n  l_tab T_TAB;\nBEGIN\n"
        "  l_tab.DELETE(1);\n  l_tab.DELETE;\nEND A;"
    )
    result = run(src)
    assert verbs_of(result) == [("M:PKG_T.A", "ORDINI", "R", line_of(src, "SELECT ID"))]
    assert len(result.statements) == 1


def test_a_cursor_loop_gives_the_select_and_the_statement_in_its_body_separately() -> None:
    src = body(
        "PROCEDURE A IS\nBEGIN\n  FOR r IN (SELECT ID FROM ARTICOLI) LOOP UPDATE ORDINI SET X = r.ID;\n  END LOOP;\nEND A;"
    )
    result = run(src)
    line = line_of(src, "FOR r IN")
    assert verbs_of(result) == [("M:PKG_T.A", "ARTICOLI", "R", line), ("M:PKG_T.A", "ORDINI", "U", line)]
    assert len(result.statements) == 2


def test_the_same_table_in_two_statements_gives_two_accesses() -> None:
    src = body("PROCEDURE A IS\nBEGIN\n  UPDATE ORDINI SET X = 1;\n  UPDATE ORDINI SET X = 2;\nEND A;")
    result = run(src)
    assert [(a.table, a.line) for a in result.accesses] == [
        ("ORDINI", line_of(src, "SET X = 1")), ("ORDINI", line_of(src, "SET X = 2"))
    ]


def test_dml_in_a_comment_or_a_literal_is_nothing() -> None:
    src = body(
        "PROCEDURE A IS\n  l VARCHAR2(100) := 'DELETE FROM CLIENTI';\nBEGIN\n  -- UPDATE ORDINI SET X = 1;\n"
        "  /* INSERT INTO FATTURE (A) VALUES (1); OTHER.PKG(1); */\n  l := 'SELECT 1 FROM ORDINI; EXECUTE IMMEDIATE';\nEND A;"
    )
    result = run(src)
    assert result.accesses == [] and result.statements == [] and result.dynamic == [] and result.calls == []
    assert result.unresolved == []


# ---------------------------------------------------------------------------
# dynamic SQL
# ---------------------------------------------------------------------------


def test_execute_immediate_is_dynamic_sql_with_its_line() -> None:
    src = body("PROCEDURE A IS\nBEGIN\n  EXECUTE IMMEDIATE 'TRUNCATE TABLE ORDINI';\nEND A;")
    result = run(src)
    assert result.dynamic == [("M:PKG_T.A", line_of(src, "EXECUTE IMMEDIATE"))] and result.accesses == []


def test_dbms_sql_and_open_for_a_variable_are_dynamic_but_open_for_select_is_not() -> None:
    src = body(
        "PROCEDURE A (l_sql VARCHAR2) IS\n  rc SYS_REFCURSOR;\n  c NUMBER;\nBEGIN\n  c := DBMS_SQL.OPEN_CURSOR;\n"
        "  OPEN rc FOR l_sql;\n  OPEN rc FOR 'SELECT 1 FROM DUAL';\n  OPEN rc FOR SELECT ID FROM ORDINI;\nEND A;"
    )
    result = run(src)
    assert result.dynamic == [("M:PKG_T.A", line_of(src, "DBMS_SQL")), ("M:PKG_T.A", line_of(src, "OPEN rc FOR l_sql")),
                              ("M:PKG_T.A", line_of(src, "OPEN rc FOR 'SELECT"))]
    assert verbs_of(result) == [("M:PKG_T.A", "ORDINI", "R", line_of(src, "OPEN rc FOR SELECT"))]
    assert result.unresolved == []  # DBMS_SQL has a system prefix


# ---------------------------------------------------------------------------
# calls
# ---------------------------------------------------------------------------


def test_a_call_to_another_package_that_is_not_read_is_unresolved() -> None:
    src = body("PROCEDURE A IS\nBEGIN\n  ALTRO_PKG.X(1, 2);\nEND A;")
    result = run(src)
    assert result.unresolved == [("M:PKG_T.A", "M:ALTRO_PKG.X", line_of(src, "ALTRO_PKG.X"))] and result.calls == []


def test_system_packages_and_the_collection_methods_are_nothing() -> None:
    src = body(
        "PROCEDURE A (p_obj T_OBJ) IS\n  l_tab T_TAB := T_TAB();\n  l_rec R_REC;\nBEGIN\n  DBMS_OUTPUT.PUT_LINE('x');\n  UTL_FILE.FCLOSE(f);\n"
        "  SYS.DBMS_LOCK.SLEEP(1);\n  HTP.P('x');\n  HTF.ESCAPE_SC(x);\n  APEX_UTIL.SET_SESSION_STATE('a', 'b');\n  OWA_UTIL.MIME_HEADER('x');\n"
        "  l_tab.EXTEND(1);\n  l_tab.DELETE(1);\n  l_tab.TRIM(1);\n  IF l_tab.EXISTS(1) THEN NULL; END IF;\n  x := l_tab.COUNT();\n"
        "  l_tab.FIRST();\n  l_tab.LAST();\n  l_tab.NEXT(1);\n  l_tab.PRIOR(1);\n  l_tab.LIMIT();\n  p_obj.RUN(1);\n  l_rec.F(1);\n"
        "  PKG_X.TRIM(1);\n  SYS.ANYTHING(1);\n  SYS.STANDARD.TO_CHAR(1);\nEND A;"
    )
    result = run(src)
    assert result.unresolved == [] and result.calls == [] and result.dynamic == []


def test_a_variable_declared_in_the_package_is_not_a_package_either() -> None:
    src = body("PROCEDURE A IS\nBEGIN\n  g_obj.RUN(1);\n  OTHER.RUN(1);\nEND A;", tail="", name="PKG_T")
    src = src.replace("AS\nPROCEDURE", "AS\n  g_obj T_OBJ;\nPROCEDURE", 1)
    result = run(src)
    assert result.unresolved == [("M:PKG_T.A", "M:OTHER.RUN", line_of(src, "OTHER.RUN"))]


def test_a_recursive_routine_has_the_call_of_its_body_and_none_from_its_header() -> None:
    src = body(
        "FUNCTION FACT (p NUMBER) RETURN NUMBER IS\nBEGIN\n  IF p <= 1 THEN RETURN 1; END IF;\n  RETURN p * FACT(p - 1);\nEND FACT;",
        "FUNCTION PLAIN (p NUMBER) RETURN NUMBER IS\nBEGIN\n  RETURN p;\nEND PLAIN;",
    )
    result = run(src)
    assert result.calls == [RoutineCall("M:PKG_T.FACT", "M:PKG_T.FACT", line_of(src, "FACT(p - 1)"))]


def test_a_call_in_the_default_value_of_a_parameter_is_not_searched_in_the_header() -> None:
    src = body(
        "FUNCTION B (p NUMBER) RETURN NUMBER IS\nBEGIN\n  RETURN p;\nEND B;",
        "PROCEDURE A (p IN NUMBER DEFAULT B(1)) IS\nBEGIN\n  NULL;\nEND A;",
    )
    assert run(src).calls == []  # the search starts after the IS/AS of the header (R04a-42)


def test_a_call_written_twice_is_two_calls() -> None:
    src = body(
        "PROCEDURE T IS\nBEGIN\n  NULL;\nEND T;",
        "PROCEDURE A IS\nBEGIN\n  T();\n  IF 1 = 1 THEN\n    T();\n  END IF;\n  T(); T();\nEND A;",
    )
    result = run(src)
    first = line_of(src, "  T();")
    assert [c.line for c in result.calls] == [first, first + 2, first + 4, first + 4]
    assert {(c.src, c.dst) for c in result.calls} == {("M:PKG_T.A", "M:PKG_T.T")}


def test_a_call_that_spans_lines_is_on_the_line_of_its_name() -> None:
    src = body("PROCEDURE T (a NUMBER, b NUMBER) IS\nBEGIN\n  NULL;\nEND T;", "PROCEDURE A IS\nBEGIN\n  T(1,\n    2);\nEND A;")
    assert [c.line for c in run(src).calls] == [line_of(src, "T(1,")]


def test_a_bare_name_is_a_call_only_when_it_is_a_routine_of_the_package() -> None:
    src = body("PROCEDURE A IS\nBEGIN\n  X := ROUND(1) + SUBSTR('a', 1) + TRUNC(2) + NVL(3, 4) + UNKNOWN_F(1);\nEND A;")
    result = run(src)
    assert result.calls == [] and result.unresolved == []


def test_a_table_followed_by_a_column_list_is_no_call() -> None:
    src = body(
        "PROCEDURE ORDINI IS\nBEGIN\n  NULL;\nEND ORDINI;",
        "PROCEDURE A IS\nBEGIN\n  INSERT INTO ORDINI (ID) VALUES (1);\n  INSERT INTO OFOWNER.AUDIT_EVENTI (ID) VALUES (1);\n"
        "  UPDATE OFOWNER.ORDINI SET X = 1;\nEND A;",
    )
    result = run(src)
    assert result.calls == [] and result.unresolved == []
    assert [(table, verb) for _, table, verb, _ in verbs_of(result)] == [("ORDINI", "C"), ("AUDIT_EVENTI", "C"), ("ORDINI", "U")]


def test_a_qualified_call_resolves_to_the_package_it_names_whichever_unit_defines_it() -> None:
    first = body("PROCEDURE A IS\nBEGIN\n  PKG_U.B(1);\n  OFOWNER.PKG_U.B(2);\n  PKG_T.C(3);\n  PKG_U.MISSING(4);\nEND A;\n"
                 "PROCEDURE C IS\nBEGIN\n  NULL;\nEND C;")
    second = body("PROCEDURE B IS\nBEGIN\n  NULL;\nEND B;", name="PKG_U")
    result = run(first, second)
    assert [(c.dst, c.line) for c in result.calls] == [
        ("M:PKG_U.B", line_of(first, "  PKG_U.B(1)")), ("M:PKG_U.B", line_of(first, "OFOWNER.PKG_U.B(2)")),
        ("M:PKG_T.C", line_of(first, "PKG_T.C(3)")),
    ]
    assert result.unresolved == [("M:PKG_T.A", "M:PKG_U.MISSING", line_of(first, "PKG_U.MISSING(4)"))]


# ---------------------------------------------------------------------------
# fix round 1 (R04a-106): statements inside loops, (+), loop variables, malformed header, calls without parentheses
# ---------------------------------------------------------------------------

_INNER = "    SELECT COUNT(*) INTO l FROM RIGHE_ORDINE WHERE ID_ARTICOLO = r.ID;\n"


def test_a_select_in_the_body_of_a_cursor_loop_is_a_statement_of_its_own_on_its_own_line() -> None:
    src = body(
        "PROCEDURE A IS\n  l NUMBER;\nBEGIN\n  FOR r IN (SELECT ID FROM ARTICOLI WHERE X = 1) LOOP\n" + _INNER + "  END LOOP;\nEND A;"
    )
    result = run(src)
    header, inner = line_of(src, "FOR r IN"), line_of(src, "SELECT COUNT")
    assert inner == header + 1
    assert verbs_of(result) == [("M:PKG_T.A", "ARTICOLI", "R", header), ("M:PKG_T.A", "RIGHE_ORDINE", "R", inner)]
    assert [line for _, _, line, _ in result.statements] == [header, inner]
    assert "RIGHE_ORDINE" not in result.statements[0][3]
    assert result.statements[1][3].startswith("SELECT COUNT(*) INTO l FROM RIGHE_ORDINE")


@pytest.mark.parametrize(
    ("opener", "closer"),
    [("LOOP", "END LOOP;"), ("LOOP IF r.ID > 0 THEN", "END IF; END LOOP;"), ("LOOP BEGIN", "END; END LOOP;")],
)
def test_a_select_after_loop_then_or_begin_opens_a_new_statement(opener: str, closer: str) -> None:
    src = body(
        f"PROCEDURE A IS\n  l NUMBER;\nBEGIN\n  FOR r IN (SELECT ID FROM ARTICOLI) {opener}\n" + _INNER + f"  {closer}\nEND A;"
    )
    result = run(src)
    header, inner = line_of(src, "FOR r IN"), line_of(src, "SELECT COUNT")
    assert verbs_of(result) == [("M:PKG_T.A", "ARTICOLI", "R", header), ("M:PKG_T.A", "RIGHE_ORDINE", "R", inner)]


@pytest.mark.parametrize("opener", ["LOOP", "THEN", "ELSE", "ELSIF", "BEGIN"])
def test_fragments_split_at_a_select_that_follows_each_opener(opener: str) -> None:
    words = f"X FOR R IN ( SELECT ID FROM T ) {opener} SELECT X FROM U ;".split()
    got = list(_fragments(words, 1, len(words)))
    assert [(words[first], words[stop - 1]) for first, stop in got] == [("SELECT", opener), ("SELECT", "U")]
    assert got[0][1] == got[1][0]  # the second begins where the first stops


def test_a_select_inside_an_insert_an_update_or_a_merge_stays_in_its_statement() -> None:
    src = body(
        "PROCEDURE A IS\nBEGIN\n  INSERT INTO ORDINI (ID)\n    SELECT ID FROM CLIENTI;\n"
        "  UPDATE FATTURE SET X = (\n    SELECT MAX(X) FROM RIGHE_FATTURA);\n"
        "  MERGE INTO ARTICOLI A USING (\n    SELECT ID FROM ORDINI) O ON (A.ID = O.ID)\n    WHEN MATCHED THEN UPDATE SET A.X = 1;\nEND A;"
    )
    result = run(src)
    starts = [line_of(src, "INSERT INTO"), line_of(src, "UPDATE FATTURE"), line_of(src, "MERGE INTO")]
    assert [line for _, _, line, _ in result.statements] == starts
    assert {line for *_, line in verbs_of(result)} == set(starts)
    assert result.problems == []


def test_a_with_statement_starts_at_the_with_and_not_at_its_inner_select() -> None:
    src = body(
        "PROCEDURE A IS\n  l NUMBER;\nBEGIN\n  WITH V AS (SELECT ID FROM ORDINI)\n  SELECT COUNT(*) INTO l FROM V, CLIENTI;\n"
        "  FOR r IN (WITH W AS (SELECT ID FROM FATTURE)\n  SELECT ID FROM W) LOOP\n    WITH Z AS (SELECT 1 FROM RIGHE_FATTURA)\n"
        "    SELECT COUNT(*) INTO l FROM Z;\n  END LOOP;\n"
        "  SELECT ID INTO l FROM ARTICOLI WITH READ ONLY;\nEND A;"
    )
    result = run(src)
    assert [line for _, _, line, _ in result.statements] == [
        line_of(src, "WITH V"), line_of(src, "FOR r IN"), line_of(src, "WITH Z"), line_of(src, "SELECT ID INTO l FROM ARTICOLI"),
    ]
    assert result.statements[0][3].startswith("WITH V AS (SELECT ID FROM ORDINI) SELECT COUNT(*)")
    # the CTE names (V, W, Z) are read as tables by the frozen `sql_uses`, as in the Java strings: a known limit
    assert {"ORDINI", "CLIENTI", "FATTURE", "RIGHE_FATTURA", "ARTICOLI"} <= {a.table for a in result.accesses}


def test_a_with_that_has_a_column_list_starts_at_the_with_too() -> None:
    src = body("PROCEDURE A IS\n  l NUMBER;\nBEGIN\n  WITH Y (A) AS (SELECT ID FROM ARTICOLI)\n  SELECT A INTO l FROM Y;\nEND A;")
    result = run(src)
    assert [line for _, _, line, _ in result.statements] == [line_of(src, "WITH Y")]
    assert result.statements[0][3].startswith("WITH Y (A) AS (SELECT ID FROM ARTICOLI) SELECT A INTO l")


def test_an_outer_join_operator_is_not_a_call() -> None:
    src = body(
        "FUNCTION CC RETURN NUMBER IS\nBEGIN\n  RETURN 1;\nEND CC;",
        "PROCEDURE A IS\n  l NUMBER;\nBEGIN\n"
        "  SELECT COUNT(*) INTO l FROM ORDINI o, CLIENTI c WHERE o.COD = c.ID (+) AND o.X = c.Y(+) AND o.Z = CC (+) AND o.W = CC(+);\n"
        "END A;",
    )
    result = run(src)
    assert result.unresolved == [] and result.calls == []
    assert [(a.table, a.line) for a in result.accesses] == [("ORDINI", line_of(src, "SELECT COUNT")), ("CLIENTI", line_of(src, "SELECT COUNT"))]


def test_a_loop_variable_is_not_a_package() -> None:
    src = body(
        "PROCEDURE A IS\n  l NUMBER;\nBEGIN\n  FOR r IN (SELECT ID FROM ARTICOLI) LOOP\n    l := r.ITEMS(1);\n    FOR s IN REVERSE 1 .. 3 LOOP\n"
        "      l := s.OTHER(1);\n    END LOOP;\n  END LOOP;\n  FORALL i IN 1 .. 3 DELETE FROM ORDINI WHERE ID = i.F(1);\n"
        "  l := NOT_A_LOOP.F(1);\nEND A;"
    )
    result = run(src)
    assert result.unresolved == [("M:PKG_T.A", "M:NOT_A_LOOP.F", line_of(src, "NOT_A_LOOP.F"))]  # only the real package


def test_the_declarations_and_parameters_of_nested_subprograms_are_not_packages() -> None:
    src = body(
        "PROCEDURE OUTER_P IS\n  PROCEDURE INNER_P (p_obj IN T_OBJ) IS\n    l_rec R_REC;\n"
        "    PROCEDURE DEEP_P (p_deep T_OBJ) IS\n      l_deep R_REC;\n    BEGIN\n      p_deep.RUN(1);\n      l_deep.F(1);\n    END DEEP_P;\n"
        "  BEGIN\n    p_obj.RUN(1);\n    l_rec.F(1);\n  END INNER_P;\nBEGIN\n  INNER_P(NULL);\n  OTHER.RUN(1);\nEND OUTER_P;"
    )
    result = run(src)
    assert result.unresolved == [("M:PKG_T.OUTER_P", "M:OTHER.RUN", line_of(src, "OTHER.RUN"))]
    assert result.calls == []  # INNER_P is local; nothing is a call to a routine of the package


def test_a_nested_subprogram_shadows_the_package_routine_of_the_same_name() -> None:
    src = body(
        "PROCEDURE HELPER IS\nBEGIN\n  NULL;\nEND HELPER;",
        "PROCEDURE A IS\n  PROCEDURE HELPER IS\n  BEGIN\n    NULL;\n  END HELPER;\nBEGIN\n  HELPER();\n  HELPER;\nEND A;",
        "PROCEDURE B IS\nBEGIN\n  HELPER;\nEND B;",
    )
    assert [(c.src, c.dst) for c in run(src).calls] == [("M:PKG_T.B", "M:PKG_T.HELPER")]


def test_a_malformed_routine_header_in_a_package_body_is_a_problem_and_stops_the_scan() -> None:
    src = body(
        "PROCEDURE A IS\nBEGIN\n  NULL;\nEND A;",
        "PROCEDURE B (p NUMBER IS\nBEGIN\n  NULL;\nEND B;",
        "PROCEDURE C IS\nBEGIN\n  DELETE FROM FATTURE;\nEND C;",
    )
    result = run(src)
    assert ids(result) == ["M:PKG_T.A"]
    assert [problem for _, problem in result.problems] == [Problem(line_of(src, "PROCEDURE B"), "PL/SQL unit not read: routine header")]


def test_a_call_without_parentheses_is_a_call_in_every_statement_position() -> None:
    src = body(
        "PROCEDURE INIT IS\nBEGIN\n  NULL;\nEND INIT;",
        "PROCEDURE A IS\nBEGIN\n"
        "  INIT; -- c1\n  PKG_T.INIT; -- c2\n  OTHERPKG.DOIT; -- c3\n  IF 1 = 1 THEN INIT; -- c4\n  ELSIF 2 = 2 THEN INIT; -- c5\n"
        "  ELSE INIT; -- c6\n  END IF;\n  FOR i IN 1 .. 2 LOOP INIT; -- c7\n  END LOOP;\n  BEGIN INIT; -- c8\n  END;\n"
        "  OFOWNER.PKG_T.INIT; -- c9\nEXCEPTION\n  WHEN OTHERS THEN INIT; -- c10\n  RAISE;\nEND A;",
    )
    result = run(src)
    at = {n: line_of(src, f"-- c{n}") for n in range(1, 11)}
    assert [(c.src, c.dst, c.line) for c in result.calls] == [
        ("M:PKG_T.A", "M:PKG_T.INIT", at[n]) for n in (1, 2, 4, 5, 6, 7, 8, 9, 10)
    ]
    assert result.unresolved == [("M:PKG_T.A", "M:OTHERPKG.DOIT", at[3])]


def test_keywords_in_statement_position_are_never_calls() -> None:
    keywords = ["RAISE", "RETURN", "COMMIT", "ROLLBACK", "EXIT", "CONTINUE"]
    src = body(
        *[f"PROCEDURE {k} IS\nBEGIN\n  NULL;\nEND {k};" for k in keywords],
        "PROCEDURE A IS\nBEGIN\n  NULL;\n  COMMIT;\n  ROLLBACK;\n  LOOP\n    CONTINUE;\n    EXIT;\n  END LOOP;\n"
        "  IF 1 = 1 THEN RAISE; END IF;\n  RETURN;\nEXCEPTION\n  WHEN OTHERS THEN RAISE;\nEND A;",
    )
    result = run(src)
    assert result.calls == [] and result.unresolved == []


def test_the_label_after_end_loop_is_not_a_call() -> None:
    src = body(
        "PROCEDURE OUTER_LOOP IS\nBEGIN\n  NULL;\nEND OUTER_LOOP;",
        "PROCEDURE A IS\nBEGIN\n  <<outer_loop>>\n  FOR i IN 1 .. 2 LOOP\n    NULL;\n  END LOOP outer_loop;\nEND A;",
    )
    assert run(src).calls == []


def test_a_bare_name_that_is_not_a_routine_or_a_declared_name_is_nothing_and_an_expression_stays_a_limit() -> None:
    src = body(
        "FUNCTION GET_N RETURN NUMBER IS\nBEGIN\n  RETURN 1;\nEND GET_N;",
        "PROCEDURE A (p_obj IN T_OBJ) IS\n  l_x NUMBER;\n  l_tab T_TAB;\nBEGIN\n  UNKNOWN_P;\n  p_obj.RUN;\n  l_tab.DELETE;\n  SYS.LOG_IT;\n"
        "  l_x := GET_N;\n  RETURN GET_N;\nEND A;",
    )
    result = run(src)
    # a function without arguments inside an expression is a documented limit: `x := GET_N;` and `RETURN GET_N;` are no call
    assert result.calls == [] and result.unresolved == []


def test_a_write_statement_that_gives_no_written_table_is_a_problem_not_a_silence() -> None:
    src = body(
        "PROCEDURE A IS\nBEGIN\n  DELETE ORDINI WHERE X = 1;\n"
        "  INSERT ALL INTO ORDINI (ID) VALUES (1) INTO CLIENTI (ID) VALUES (2) SELECT 1 FROM DUAL;\n"
        "  DELETE ORDINI WHERE ID IN (SELECT ID FROM CLIENTI);\n  UPDATE ORDINI SET X = 1;\n"
        "  SELECT SYSDATE INTO l FROM DUAL;\nEND A;"  # a read that gives no table is not a write statement
    )
    result = run(src)
    phrase = "PL/SQL write statement not read"
    assert [(problem.line, problem.reason) for _, problem in result.problems] == [
        (line_of(src, "DELETE ORDINI WHERE X"), phrase), (line_of(src, "INSERT ALL"), phrase), (line_of(src, "DELETE ORDINI WHERE ID"), phrase),
    ]
    assert len(result.statements) == 5  # the statements are kept; only the access is missing
    assert [(rid, table, verb) for rid, table, verb, _ in verbs_of(result)] == [
        ("M:PKG_T.A", "CLIENTI", "R"), ("M:PKG_T.A", "ORDINI", "U"),
    ]


def test_numbers_and_quoted_identifiers_stay_in_the_statement_text() -> None:
    # deliberate for now: only comments and string literals are blank; Task 9 decides what is persisted
    src = body('PROCEDURE A IS\nBEGIN\n  UPDATE ORDINI SET X = 99887766 WHERE "Quoted Name" = 4567891234;\nEND A;')
    result = run(src)
    assert [text for *_, text in result.statements] == ['UPDATE ORDINI SET X = 99887766 WHERE "Quoted Name" = 4567891234']


def test_four_times_the_routines_take_about_four_times_the_time() -> None:
    def routines(count: int) -> str:
        return body(*[
            f"PROCEDURE P{i} IS\nBEGIN\n  FOR r IN (SELECT ID FROM ARTICOLI) LOOP\n    SELECT COUNT(*) INTO l FROM RIGHE_ORDINE;\n  END LOOP;\n"
            f"  UPDATE ORDINI SET X = {i};\n  P{max(i - 1, 0)};\n  P{max(i - 2, 0)}(1);\n  WITH V AS (SELECT 1 FROM CLIENTI) SELECT 1 INTO l FROM V;\n"
            f"  l := c.ID (+);\nEND P{i};"
            for i in range(count)
        ])

    def best(count: int) -> float:
        src = routines(count)
        times = []
        for _ in range(3):
            started = time.perf_counter()
            result = run(src)
            times.append(time.perf_counter() - started)
        assert len(result.routines) == count
        return min(times)

    small, large = best(1000), best(4000)
    assert large / small < 9, f"x4 gave x{large / small:.1f} ({small:.2f}s, {large:.2f}s)"  # quadratic would be x16


# ---------------------------------------------------------------------------
# order, scale
# ---------------------------------------------------------------------------


def test_the_result_follows_the_input_order_and_carries_the_file() -> None:
    a = body("PROCEDURE Z IS\nBEGIN\n  UPDATE ORDINI SET X = 1;\nEND Z;", name="PKG_Z")
    b = body("PROCEDURE A IS\nBEGIN\n  DELETE FROM CLIENTI;\nEND A;", name="PKG_A")
    result = run(a, b)
    assert [(r.id, r.path) for r in result.routines] == [("M:PKG_Z.Z", "f00.sql"), ("M:PKG_A.A", "f01.sql")]
    assert [(s[1], s[2]) for s in result.statements] == [
        ("f00.sql", line_of(a, "UPDATE ORDINI")), ("f01.sql", line_of(b, "DELETE FROM"))
    ]
    assert run(a, b) == result


def test_thousands_of_routines_are_read_in_linear_time() -> None:
    routines = [f"PROCEDURE P{i} IS\nBEGIN\n  UPDATE ORDINI SET X = {i};\n  P{max(i - 1, 0)}();\nEND P{i};" for i in range(4000)]
    src = body(*routines)
    started = time.perf_counter()
    result = run(src)
    elapsed = time.perf_counter() - started
    assert len(result.routines) == 4000 and len(result.accesses) == 4000 and len(result.calls) == 4000
    assert elapsed < 10, f"{elapsed:.1f}s"
