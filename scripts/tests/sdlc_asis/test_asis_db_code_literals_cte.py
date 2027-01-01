"""Fix round 2 of the SQL of the code (plan 04a, Task 9, ruling R04a-115): typed literals cut by a call, recursive CTEs
without ``RECURSIVE``, and the cost of ``_cte_names`` on nested CTEs.

Kept apart from ``test_asis_db_code.py`` (file size); the helpers are the same ones, written again here.
"""
from __future__ import annotations

import time

import pytest

from sdlc_asis.backend import SqlStatement, sql_statements_of
from sdlc_asis.backend_sql import sql_uses
from sdlc_asis.db_code import crud_rows, sql_joins
from sdlc_asis.db_code_cte import cte_names
from sdlc_asis.db_mask import mask_sql
from sdlc_asis.db_plsql import PlsqlResult, Routine, RoutineAccess
from sdlc_asis.java import parse_java

EMPTY_PLSQL = PlsqlResult([], [], [], [], [], [], [])

ORG_RECURSIVE = (
    "WITH ORG (ID,PID) AS (SELECT ID,PID FROM REPARTI WHERE PID IS NULL "
    "UNION ALL SELECT r.ID,r.PID FROM REPARTI r JOIN ORG o ON r.PID = o.ID) SELECT * FROM ORG"
)


def java_method(*lines: str) -> str:
    body = "\n".join(f"        {line}" for line in lines)
    return f"package p;\npublic class S {{\n    void m(String n) {{\n{body}\n    }}\n}}\n"


def synthetic(src: str) -> list[SqlStatement]:
    return sql_statements_of([parse_java("p/S.java", src)], "r")


def _statement(unit: str, line: int, text: str) -> SqlStatement:
    return SqlStatement(unit, "r", "p/A.java", line, text)


def _tables(text: str) -> list[str]:
    return [row.table for row in crud_rows([_statement("M:p.A#m/0", 3, text)], EMPTY_PLSQL)]


# ---------------------------------------------------------------------------
# a typed literal (DATE'..', E'..', X'..') that a call cuts is a literal of the customer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "opener", ["DATE'", "date'", "TIME'", "TIMESTAMP'", "Timestamp'", "INTERVAL'", "E'", "e'", "X'", "x'", "B'", "b'", "U&'", "u&'"]
)
def test_a_typed_literal_cut_by_a_call_leaves_no_value_of_the_customer(opener: str) -> None:
    src = java_method(f'run("SELECT ID FROM CLIENTI WHERE D = {opener}" + esc(n) + "Mario\' AND RAG_SOC = \'Mario Rossi\'");')
    statements = synthetic(src)
    assert len(statements) == 2
    assert not any("Mario" in s.text or "Rossi" in s.text for s in statements)
    assert any(sql_uses(s.text)[0] == ["CLIENTI"] for s in statements)  # the part before the quote is still read


def test_the_reviewers_date_literal_with_the_quote_closed_by_the_next_group() -> None:
    src = java_method("run(\"SELECT ID FROM CLIENTI WHERE D > DATE'\" + esc(n) + \"' AND RAG_SOC = 'Mario Rossi'\");")
    assert not any("Mario Rossi" in s.text for s in synthetic(src))


def test_a_typed_literal_left_open_blanks_the_next_group_of_the_method() -> None:
    src = java_method(
        "run(\"SELECT ID FROM CLIENTI WHERE D = DATE'\" + esc(n));",
        'run("SELECT ID FROM ORDINI WHERE RAG_SOC = \'Mario Rossi\'");',
    )
    texts = {s.line: s.text for s in synthetic(src)}
    assert sql_uses(texts[4]) == (["CLIENTI"], [], [])
    assert texts[5].strip() == ""


@pytest.mark.parametrize("prose", ["dell'ordine", "perche' fallisce", "lastdate' x", "my_time' x", "a_b' x", "taxe' x", "ex' x"])
def test_an_apostrophe_after_a_word_that_is_not_a_literal_prefix_opens_no_literal(prose: str) -> None:
    src = java_method(f'log("{prose}");', 'run("SELECT ID FROM ORDINI");')
    assert [s.text for s in synthetic(src) if s.line == 5] == ["SELECT ID FROM ORDINI"]


def test_a_typed_literal_that_is_closed_in_the_same_group_leaves_the_next_group_as_it_is() -> None:
    src = java_method("run(\"SELECT ID FROM CLIENTI WHERE D > DATE'2024-01-01' AND F = E'x'\");", 'run("SELECT ID FROM ORDINI");')
    assert [s.text for s in synthetic(src) if s.line == 5] == ["SELECT ID FROM ORDINI"]


# ---------------------------------------------------------------------------
# a CTE with a top-level UNION that reads its own name is recursive, with or without RECURSIVE
# ---------------------------------------------------------------------------


def test_a_recursive_cte_without_the_keyword_is_no_table_and_makes_no_join() -> None:
    assert _tables(ORG_RECURSIVE) == ["REPARTI"]
    assert sql_joins(ORG_RECURSIVE) == []


@pytest.mark.parametrize(
    "text",
    [
        "WITH ORG AS (SELECT ID FROM REPARTI WHERE PID IS NULL UNION ALL SELECT r.ID FROM REPARTI r JOIN ORG o ON r.PID = o.ID) SELECT * FROM ORG",
        "WITH ORG AS (SELECT ID FROM REPARTI WHERE PID IS NULL UNION SELECT r.ID FROM REPARTI r, ORG o WHERE r.PID = o.ID) SELECT * FROM ORG",
        "WITH ORG AS (SELECT ID FROM REPARTI WHERE PID IS NULL union all SELECT r.ID FROM REPARTI r JOIN ORG o ON r.PID = o.ID) SELECT * FROM ORG",
    ],
)
def test_a_cte_with_a_top_level_union_that_reads_its_own_name_is_recursive(text: str) -> None:
    assert _tables(text) == ["REPARTI"]
    assert sql_joins(text) == []


def test_the_recursive_cte_of_a_plsql_statement_is_no_table_either() -> None:
    routine = Routine("M:PKG_T.P", "PKG_T", "P", "procedure", "r", "db/pkg_t.sql", 1, 9)
    plsql = PlsqlResult(
        [routine],
        [RoutineAccess("M:PKG_T.P", "ORG", frozenset("R"), 5), RoutineAccess("M:PKG_T.P", "REPARTI", frozenset("R"), 5)],
        [],
        [("r", "db/pkg_t.sql", 5, ORG_RECURSIVE)],
        [],
        [],
        [],
    )
    assert [row.table for row in crud_rows([], plsql)] == ["REPARTI"]


def test_a_cte_named_like_a_table_that_reads_it_without_a_union_keeps_the_read() -> None:
    text = "WITH ORDINI AS (SELECT * FROM ORDINI WHERE STATO = 1) SELECT * FROM ORDINI"
    assert _tables(text) == ["ORDINI"]


def test_a_union_inside_a_subquery_of_the_body_is_not_a_top_level_union() -> None:
    text = "WITH ORDINI AS (SELECT * FROM (SELECT ID FROM ORDINI UNION SELECT ID FROM ORDINI_STORICO) t) SELECT * FROM ORDINI"
    assert _tables(text) == ["ORDINI", "ORDINI_STORICO"]


def test_a_cte_with_a_union_that_does_not_read_its_own_name_is_still_no_table() -> None:
    text = "WITH V AS (SELECT ID FROM ORDINI UNION SELECT ID FROM ORDINI_STORICO) SELECT * FROM V"
    assert _tables(text) == ["ORDINI", "ORDINI_STORICO"]


# ---------------------------------------------------------------------------
# the cost of the CTE names on the depth of the nesting
# ---------------------------------------------------------------------------


def _nested(depth: int, own_name: bool = False) -> str:
    """``depth`` CTE definitions inside one another; with ``own_name`` each body is a recursive union that reads its own CTE."""
    text = "SELECT ID FROM REPARTI" if own_name else "SELECT ID FROM CLIENTI"
    for level in range(depth, 0, -1):
        tail = f" UNION ALL SELECT ID FROM C{level}" if own_name else ""
        text = f"WITH C{level} AS ({text}{tail}) SELECT ID FROM C{level}"
    return text


@pytest.mark.parametrize("own_name", [False, True])
def test_four_times_the_nesting_of_the_ctes_takes_about_four_times_the_time(own_name: bool) -> None:
    def best(depth: int) -> float:  # ``sql_verbs`` (frozen) is not linear on this input, so the CTE names are timed alone
        masked, times = mask_sql(_nested(depth, own_name)), []
        for _ in range(5):
            started = time.perf_counter()
            names = cte_names(masked)
            times.append(time.perf_counter() - started)
        assert names == {f"C{level}" for level in range(1, depth + 1)}
        return min(times)

    small, large = best(100), best(400)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.4f}s, {large:.4f}s)"
