"""Plan 04a, Task 9 - SQL of the application code: ``backend.sql_statements_of``, ``db_code`` (CRUD rows, joins).

The demo is read the way production reads it (``spans.normalize_text``, ``parse_java``, ``parse_ddl``, ``parse_plsql``);
the statements of the demo are checked against the phase-3 golden edges. The synthetic cases use real table names
(``ORDINI``, ``CLIENTI``), never the stop-words that ``sql_uses`` discards (``A``, ``AN``, ``IT``, ``THE``).
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

import pytest

from sdlc_asis.backend import SqlStatement, sql_statements_of
from sdlc_asis.backend_sql import sql_uses, sql_verbs
from sdlc_asis.db_code import CrudRow, JoinEvidence, code_joins, crud_rows, sql_joins
from sdlc_asis.db_ddl import DdlFile, parse_ddl
from sdlc_asis.db_plsql import PlsqlResult, Routine, RoutineAccess, parse_plsql
from sdlc_asis.java import parse_java
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"
CODE = DEMO / "code"
GOLDEN_EDGES = DEMO / "expected" / "golden" / "phase3" / "graph" / "layers" / "backend.edges.csv"
REPO = "of-legacy"
ORDER_DAO = "be/src/main/java/it/demo/of/ordini/OrderDao.java"
PACKAGE_SQL = "db/plsql/pkg_fatturazione.sql"
JOIN = ("CLIENTI", "ID_CLIENTE", "ORDINI", "COD_CLI")  # as written in SELECT_TESTATA: ``c.ID_CLIENTE = o.COD_CLI``
EMPTY_PLSQL = PlsqlResult([], [], [], [], [], [], [])


@pytest.fixture(scope="module")
def demo_statements() -> list[SqlStatement]:
    files = [
        parse_java(path.relative_to(CODE).as_posix(), normalize_text(path.read_bytes()))
        for path in sorted(CODE.rglob("*.java"))
    ]
    return sql_statements_of(files, REPO)


@pytest.fixture(scope="module")
def demo_plsql() -> PlsqlResult:
    text = normalize_text((CODE / PACKAGE_SQL).read_bytes())
    return parse_plsql(parse_ddl([DdlFile(REPO, PACKAGE_SQL, text, "code")]).statements)


def short(unit: str) -> str:
    """``M:it.demo.of.ordini.OrderDao#search/5`` as ``OrderDao#search/5``; a routine id stays as it is."""
    return unit.rsplit(".", 1)[-1] if "#" in unit else unit


# ---------------------------------------------------------------------------
# sql_statements_of
# ---------------------------------------------------------------------------


def test_the_demo_gives_every_group_of_literals_and_only_some_have_a_table_or_a_routine(demo_statements) -> None:
    assert len(demo_statements) == 309
    with_uses = [s for s in demo_statements if any(sql_uses(s.text))]
    assert len(with_uses) == 26  # the golden holds 27 edges: two of these statements read two tables, one is dropped as a duplicate
    assert {s.repo for s in demo_statements} == {REPO}
    assert all(s.path.startswith("be/src/main/java/") and s.path.endswith(".java") for s in demo_statements)
    assert all(s.src.startswith(("M:", "T:")) and s.line >= 1 for s in demo_statements)


def test_the_statements_are_sorted_by_path_line_source_and_text(demo_statements) -> None:
    keys = [(s.path, s.line, s.src, s.text) for s in demo_statements]
    assert keys == sorted(keys)


def test_the_statements_are_the_ones_phase_3_turns_into_edges(demo_statements) -> None:
    """The golden READS / WRITES / stored-routine CALLS edges are what these statements say, edge by edge: the same
    source, the same table or routine, the line of the strongest (the smallest) of the statements that give the edge."""
    mine: dict[tuple[str, str, str], tuple[str, int]] = {}
    for statement in demo_statements:
        reads, writes, routines = sql_uses(statement.text)
        found = [("READS", f"TBL:{t}") for t in reads] + [("WRITES", f"TBL:{t}") for t in writes]
        found += [("CALLS", f"M:{r}") for r in routines]
        for rel, dst in found:
            key = (statement.src, dst, rel)
            where = (statement.path, statement.line)
            if key not in mine or where < mine[key]:
                mine[key] = where
    golden: dict[tuple[str, str, str], tuple[str, int]] = {}
    with GOLDEN_EDGES.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            stored_routine = row["rel"] == "CALLS" and row["dst"].startswith("M:") and "#" not in row["dst"]
            if row["rel"] in ("READS", "WRITES") or stored_routine:
                path, line = row["evidence"].removeprefix(f"@{REPO}/").rsplit("#L", 1)
                golden[(row["src"], row["dst"], row["rel"])] = (path, int(line))
    assert len(golden) == 27
    assert mine == golden


def test_the_tables_with_a_read_are_the_reads_of_sql_uses_and_the_others_its_writes(demo_statements) -> None:
    for statement in demo_statements:
        reads, writes, _ = sql_uses(statement.text)
        verbs = sql_verbs(statement.text)
        assert {t for t, v in verbs.items() if "R" in v} == set(reads)
        assert {t for t, v in verbs.items() if v & set("CUD")} == set(writes)


JAVA_A = """package p;

import java.sql.Connection;

public class A {
    private static final String BASE = "SELECT ID FROM CLIENTI c " + "JOIN ORDINI o ON o.COD_CLI = c.ID_CLIENTE";
    private Object once = prepare("SELECT ID FROM ARTICOLI");
    static {
        run("DELETE FROM ORD_TMP");
    }

    public void load(Connection con) throws Exception {
        con.prepareStatement(BASE + " WHERE o.X = ?");
        con.prepareStatement("INSERT INTO FATTURE (A) "
                + "VALUES (?)");
        con.prepareStatement(BASE);
    }

    void other() {
        run("{call PKG_X.GO(?)}");
    }
}
"""


def synthetic(sources: dict[str, str] | None = None) -> list[SqlStatement]:
    return sql_statements_of([parse_java(path, text) for path, text in ({"p/A.java": JAVA_A} if sources is None else sources).items()], "r")


def test_a_method_gives_its_literals_and_the_constants_it_names_and_an_initializer_gives_the_type() -> None:
    found = [(s.src, s.line, s.text) for s in synthetic()]
    base = "SELECT ID FROM CLIENTI c JOIN ORDINI o ON o.COD_CLI = c.ID_CLIENTE"
    assert found == [
        ("T:p.A", 7, "SELECT ID FROM ARTICOLI"),  # a field initializer: the type is its source
        ("T:p.A", 9, "DELETE FROM ORD_TMP"),  # an initializer block
        ("M:p.A#load/1", 13, " WHERE o.X = ?"),  # the literal next to the constant ...
        ("M:p.A#load/1", 13, base),  # ... and the constant the method names, on the line where it names it
        ("M:p.A#load/1", 14, "INSERT INTO FATTURE (A)  VALUES (?)"),  # the group starts on its first line
        ("M:p.A#load/1", 16, base),
        ("M:p.A#other/0", 20, "{call PKG_X.GO(?)}"),
    ]
    assert {(s.repo, s.path) for s in synthetic()} == {("r", "p/A.java")}


def test_the_initializer_of_a_string_constant_is_no_statement_of_the_type() -> None:
    assert not any(s.line == 6 for s in synthetic())  # BASE itself, line 6: read where a method names it


def test_the_result_does_not_depend_on_the_order_of_the_files() -> None:
    b = "package p;\npublic class B {\n    void m() { run(\"UPDATE ORDINI SET X = 1\"); }\n}\n"
    forward = synthetic({"p/A.java": JAVA_A, "p/B.java": b})
    assert synthetic({"p/B.java": b, "p/A.java": JAVA_A}) == forward
    assert [s.path for s in forward] == sorted(s.path for s in forward)


def test_a_statement_carries_no_literal_of_the_customer() -> None:
    src = (
        "package p;\npublic class C {\n    void m() {\n"
        "        run(\"SELECT ID FROM CLIENTI WHERE RAG_SOC = 'Mario Rossi' AND NOTE = 'it''s secret' -- keep\");\n    }\n}\n"
    )
    [statement] = synthetic({"p/C.java": src})
    assert "Rossi" not in statement.text and "secret" not in statement.text
    assert sql_uses(statement.text) == (["CLIENTI"], [], [])
    assert statement.text and statement.text not in repr(statement)  # the text is no part of the repr
    assert (statement.src, statement.line) == ("M:p.C#m/0", 4)


def test_a_method_without_a_body_and_an_enum_give_nothing() -> None:
    src = "package p;\npublic interface I {\n    void m();\n}\n"
    enum = "package p;\npublic enum E {\n    X;\n    private String s = \"SELECT 1 FROM ORDINI\";\n}\n"
    assert synthetic({"p/I.java": src, "p/E.java": enum}) == []


def test_no_file_gives_no_statement() -> None:
    assert synthetic({}) == []


# ---------------------------------------------------------------------------
# sql_joins
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("SELECT * FROM ORDINI o JOIN CLIENTI c ON c.ID_CLIENTE = o.COD_CLI", [JOIN]),
        ("SELECT * FROM ORDINI o JOIN CLIENTI c ON o.COD_CLI = c.ID_CLIENTE", [("ORDINI", "COD_CLI", "CLIENTI", "ID_CLIENTE")]),
        ("SELECT * FROM ORDINI JOIN CLIENTI ON ORDINI.COD_CLI = CLIENTI.ID_CLIENTE", [("ORDINI", "COD_CLI", "CLIENTI", "ID_CLIENTE")]),
        ("select * from ofowner.ordini as o inner join ofowner.clienti as c on c.id_cliente=o.cod_cli", [JOIN]),
        ('SELECT * FROM "Ordini" o LEFT OUTER JOIN "Clienti" c ON c."Id_Cliente" = o."Cod_Cli"', [JOIN]),
        ("SELECT * FROM ofowner.ordini o JOIN ofowner.clienti ON ofowner.clienti.id_cliente = o.cod_cli", [JOIN]),
        ("SELECT * FROM ORDINI o JOIN CLIENTI c USING (COD_CLI)", [("ORDINI", "COD_CLI", "CLIENTI", "COD_CLI")]),
        (
            "SELECT * FROM ORDINI o JOIN CLIENTI c USING (COD_CLI, ID_X) JOIN FATTURE f USING (ID_X)",
            [("ORDINI", "COD_CLI", "CLIENTI", "COD_CLI"), ("ORDINI", "ID_X", "CLIENTI", "ID_X"), ("CLIENTI", "ID_X", "FATTURE", "ID_X")],
        ),
        ("SELECT * FROM ORDINI o, CLIENTI c WHERE c.ID_CLIENTE = o.COD_CLI AND o.STATO = 'A'", [JOIN]),
        ("SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = c.ID_CLIENTE (+)", [("ORDINI", "COD_CLI", "CLIENTI", "ID_CLIENTE")]),
        ("SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI (+) = c.ID_CLIENTE", [("ORDINI", "COD_CLI", "CLIENTI", "ID_CLIENTE")]),
        (
            "SELECT * FROM ORDINI o, CLIENTI c, FATTURE f WHERE f.ID_ORDINE = o.ID_ORDINE AND c.ID_CLIENTE = o.COD_CLI",
            [("FATTURE", "ID_ORDINE", "ORDINI", "ID_ORDINE"), ("CLIENTI", "ID_CLIENTE", "ORDINI", "COD_CLI")],
        ),
        (  # several equalities of one ON, in the order they are written; a repeated one is repeated
            "SELECT * FROM ORDINI o JOIN RIGHE_ORDINE r ON r.ID_ORDINE = o.ID_ORDINE AND r.ANNO = o.ANNO AND r.ID_ORDINE = o.ID_ORDINE",
            [("RIGHE_ORDINE", "ID_ORDINE", "ORDINI", "ID_ORDINE"), ("RIGHE_ORDINE", "ANNO", "ORDINI", "ANNO"), ("RIGHE_ORDINE", "ID_ORDINE", "ORDINI", "ID_ORDINE")],
        ),
        (  # two aliases of one table: a self-join is a join between two elements
            "SELECT * FROM ARTICOLI a JOIN ARTICOLI p ON a.ID_PADRE = p.ID_ARTICOLO",
            [("ARTICOLI", "ID_PADRE", "ARTICOLI", "ID_ARTICOLO")],
        ),
        (  # a correlated subquery names the alias of the outer query
            "SELECT * FROM ORDINI o WHERE EXISTS (SELECT 1 FROM CLIENTI c WHERE c.ID_CLIENTE = o.COD_CLI)", [JOIN]
        ),
        (  # the alias of the outer query is defined after the subquery that uses it
            "SELECT (SELECT c.RAG_SOC FROM CLIENTI c WHERE c.ID_CLIENTE = o.COD_CLI) FROM ORDINI o", [JOIN]
        ),
        ("UPDATE ORDINI o SET STATO = 'X' WHERE EXISTS (SELECT 1 FROM CLIENTI c WHERE c.ID_CLIENTE = o.COD_CLI)", [JOIN]),
        ("DELETE FROM ORDINI o WHERE EXISTS (SELECT 1 FROM CLIENTI c WHERE c.ID_CLIENTE = o.COD_CLI)", [JOIN]),
        ("MERGE INTO ORDINI o USING CLIENTI c ON (o.COD_CLI = c.ID_CLIENTE) WHEN MATCHED THEN UPDATE SET o.X = 1", [("ORDINI", "COD_CLI", "CLIENTI", "ID_CLIENTE")]),
        ("MERGE INTO ORDINI o USING (SELECT * FROM CLIENTI) c ON (o.COD_CLI = c.ID_CLIENTE)", []),
        ("SELECT * FROM ORDINI o JOIN (SELECT ID_CLIENTE FROM CLIENTI) c ON c.ID_CLIENTE = o.COD_CLI", []),
        (  # the inner alias hides the outer one inside its own query
            "SELECT * FROM ORDINI x WHERE x.ID IN (SELECT 1 FROM CLIENTI x, FATTURE f WHERE f.ID_CLIENTE = x.ID_CLIENTE)",
            [("FATTURE", "ID_CLIENTE", "CLIENTI", "ID_CLIENTE")],
        ),
        (  # a table of a nested join group
            "SELECT * FROM (ORDINI o JOIN CLIENTI c ON c.ID_CLIENTE = o.COD_CLI)", [JOIN]
        ),
        ("SELECT EXTRACT(YEAR FROM o.DT) FROM ORDINI o JOIN CLIENTI c ON c.ID_CLIENTE = o.COD_CLI", [JOIN]),
        ("SELECT * FROM ONLY ordini o JOIN ONLY clienti c ON c.id_cliente = o.cod_cli", [JOIN]),
        (  # the USING list closes inside a subquery, and the rest of the subquery is still its own
            "SELECT * FROM ORDINI o WHERE EXISTS (SELECT 1 FROM CLIENTI c JOIN FATTURE f USING (ID_CLIENTE) "
            "WHERE f.ID_ORDINE = o.ID_ORDINE)",
            [("CLIENTI", "ID_CLIENTE", "FATTURE", "ID_CLIENTE"), ("FATTURE", "ID_ORDINE", "ORDINI", "ID_ORDINE")],
        ),
        (  # a subquery of a SET clause is a query like any other
            "UPDATE ORDINI o SET o.NOTE = (SELECT c.RAG_SOC FROM CLIENTI c WHERE c.ID_CLIENTE = o.COD_CLI) WHERE o.ID = 1", [JOIN]
        ),
        (  # the SET clause of a MERGE assigns; the ON and the DELETE WHERE join
            "MERGE INTO ORDINI o USING CLIENTI c ON (o.COD_CLI = c.ID_CLIENTE) WHEN MATCHED THEN UPDATE SET o.NOME = c.RAG_SOC, "
            "o.X = c.Y DELETE WHERE o.Z = c.W",
            [("ORDINI", "COD_CLI", "CLIENTI", "ID_CLIENTE"), ("ORDINI", "Z", "CLIENTI", "W")],
        ),
        (  # the WHERE of a MERGE clause is not a SET clause
            "MERGE INTO ORDINI o USING CLIENTI c ON (o.COD_CLI = c.ID_CLIENTE) WHEN MATCHED THEN UPDATE SET o.X = 1 WHERE o.Z = c.W",
            [("ORDINI", "COD_CLI", "CLIENTI", "ID_CLIENTE"), ("ORDINI", "Z", "CLIENTI", "W")],
        ),
        ("SELECT o.ID, c.ID_CLIENTE = o.COD_CLI AS SAME FROM ORDINI o, CLIENTI c", [JOIN]),  # a comma of a select list
        ("SELECT * FROM ORDINI o, CLIENTI c WHERE EXTRACT(YEAR FROM o.c) = 2020 AND c.ID_CLIENTE = o.COD_CLI", [JOIN]),
        ("SELECT * FROM ORDINI o, CLIENTI c WHERE o.NOTE = 'CLIENTI AS (SELECT' AND c.ID_CLIENTE = o.COD_CLI", [JOIN]),  # in a literal
        (  # functions, a FROM that is no clause, a comma list that is no FROM list, FOR UPDATE: only the two joins
            "SELECT EXTRACT(YEAR FROM o.DT_ORDINE) AS ANNO, TRIM(BOTH ' ' FROM c.RAG_SOC) AS NOME, NVL(f.TOT, 0) AS TOT "
            "FROM ORDINI o, CLIENTI c, FATTURE f WHERE c.ID_CLIENTE = o.COD_CLI AND f.ID_ORDINE (+) = o.ID_ORDINE "
            "AND NVL(o.NOTE, c.NOTE) IS NOT NULL GROUP BY o.STATO, c.RAG_SOC ORDER BY o.ID_ORDINE, c.ID_CLIENTE FOR UPDATE OF o.STATO",
            [JOIN, ("FATTURE", "ID_ORDINE", "ORDINI", "ID_ORDINE")],
        ),
        ("SELECT * FROM ORDINI o\n  JOIN CLIENTI c\n    ON c.ID_CLIENTE\n       = o.COD_CLI\n WHERE 1 = 1", [JOIN]),
    ],
)
def test_sql_joins_reads_the_equalities_between_two_elements_of_the_query(statement: str, expected: list) -> None:
    assert sql_joins(statement) == expected


@pytest.mark.parametrize(
    "statement",
    [
        "",
        "read from STDIN",
        "{call PKG.R(?)}",
        "SELECT * FROM ORDINI o WHERE o.COD_CLI = o.ID_CLIENTE",  # two columns of ONE element
        "SELECT * FROM ORDINI o JOIN CLIENTI c ON 1 = 1 AND o.A = o.B",
        "SELECT * FROM ORDINI o, CLIENTI c WHERE COD_CLI = ID_CLIENTE",  # no qualifier
        "SELECT * FROM ORDINI o, CLIENTI c WHERE x.COD_CLI = c.ID_CLIENTE",  # a qualifier that is no element of the query
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = ? AND c.ID_CLIENTE = :id AND o.STATO = 'A'",
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = 'c.ID_CLIENTE'",  # inside a literal
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = c.ID_CLIENTE + 1",  # an expression, not a column
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI + 1 = c.ID_CLIENTE",
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = NVL(c.ID_CLIENTE, 0)",
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI >= c.ID_CLIENTE AND o.A <> c.B AND o.C != c.D",
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = c.ID_CLIENTE".replace("WHERE", "-- WHERE"),
        "SELECT * FROM ORDINI o JOIN CLIENTI c ON 1 = 1 /* c.ID_CLIENTE = o.COD_CLI */",
        "SELECT * FROM ORDINI o NATURAL JOIN CLIENTI c",
        "SELECT * FROM ORDINI o, CLIENTI c WHERE 1 + o.COD_CLI = c.ID_CLIENTE",
        "SELECT * FROM ORDINI o, CLIENTI c WHERE 'x' || o.COD_CLI = c.ID_CLIENTE",
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = c.GETID(1)",  # a function, not a column
        "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = ID_CLIENTE",  # no qualifier on the right
        "MERGE INTO ORDINI o USING CLIENTI c ON (1 = 1) WHEN MATCHED THEN UPDATE SET o.NOME = c.RAG_SOC",  # an assignment
        "SELECT * FROM ORDINI v WHERE EXISTS (SELECT 1 FROM (SELECT ID FROM CLIENTI) AS v, FATTURE f WHERE f.ID_CLIENTE = v.ID)",
        "SELECT * FROM TABLE(F(1)) t JOIN CLIENTI c USING (ID_CLIENTE)",  # a table function is no element to join
        "MERGE INTO ORDINI o USING (SELECT * FROM CLIENTI) c ON (o.COD_CLI = CLIENTI.ID_CLIENTE)",  # CLIENTI is inside the subquery
        "WITH v AS (SELECT ID_CLIENTE FROM CLIENTI) SELECT * FROM ORDINI o JOIN v ON v.ID_CLIENTE = o.COD_CLI",  # a CTE is no table
        "WITH v (ID_CLIENTE) AS (SELECT 1 FROM CLIENTI) SELECT * FROM ORDINI o, v WHERE v.ID_CLIENTE = o.COD_CLI",
        "INSERT INTO FATTURE (ID_X) SELECT o.ID_X FROM ORDINI o",
    ],
)
def test_sql_joins_ignores_what_is_not_a_join_of_two_elements(statement: str) -> None:
    assert sql_joins(statement) == []


def test_sql_joins_reads_a_statement_with_unbalanced_parentheses_as_far_as_it_goes() -> None:
    assert sql_joins("SELECT * FROM ORDINI o) JOIN CLIENTI c ON c.ID_CLIENTE = o.COD_CLI") == [JOIN]
    assert sql_joins("SELECT * FROM ORDINI o JOIN CLIENTI c ON (c.ID_CLIENTE = o.COD_CLI") == [JOIN]


def test_sql_joins_is_not_misled_by_prose_or_by_a_from_that_is_no_clause() -> None:
    assert sql_joins("SELECT x FROM y WHERE a.b = c.d") == []  # a and c are no elements
    assert sql_joins("TRIM(BOTH ' ' FROM o.NOTE) = c.RAG_SOC") == []


def test_the_order_of_the_names_is_the_order_they_are_written_in_and_the_pair_is_the_same_either_way() -> None:
    one = sql_joins("SELECT * FROM ORDINI o JOIN CLIENTI c ON c.ID_CLIENTE = o.COD_CLI")
    other = sql_joins("SELECT * FROM ORDINI o JOIN CLIENTI c ON o.COD_CLI = c.ID_CLIENTE")
    assert one == [JOIN]  # R04a-60: as written in SELECT_TESTATA
    assert {frozenset({(a, b), (c, d)}) for a, b, c, d in one} == {frozenset({(a, b), (c, d)}) for a, b, c, d in other}


def test_sql_joins_in_a_big_statement_takes_linear_time() -> None:
    def statement(count: int) -> str:
        items = " ".join(f"JOIN T{i} t{i} ON t{i}.ID = t{i - 1}.ID_T" for i in range(1, count))
        return f"SELECT * FROM T0 t0 {items} WHERE t0.X = 1 AND t0.Y IN (SELECT 1 FROM Z z WHERE z.A = t1.B)"

    def best(count: int) -> float:
        text, times = statement(count), []
        for _ in range(3):
            started = time.perf_counter()
            found = sql_joins(text)
            times.append(time.perf_counter() - started)
        assert len(found) == count  # count - 1 joins and the correlated one
        return min(times)

    small, large = best(500), best(2000)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.3f}s, {large:.3f}s)"


# ---------------------------------------------------------------------------
# code_joins
# ---------------------------------------------------------------------------


def test_the_demo_has_one_join_in_the_code_and_its_evidence_is_the_line_of_the_statement(demo_statements, demo_plsql) -> None:
    found = code_joins(demo_statements, demo_plsql.statements)
    assert found == [JoinEvidence(*JOIN, REPO, ORDER_DAO, 29), JoinEvidence(*JOIN, REPO, ORDER_DAO, 45)]
    methods = {s.src: s.line for s in demo_statements if s.path == ORDER_DAO and sql_joins(s.text) == [JOIN]}
    assert methods == {  # the lines where the method names SELECT_TESTATA, not the line 26 of the equality in the constant
        "M:it.demo.of.ordini.OrderDao#findById/2": 29, "M:it.demo.of.ordini.OrderDao#search/5": 45,
    }


def test_code_joins_reads_the_java_statements_and_the_plsql_ones_and_drops_the_repeated() -> None:
    java = SqlStatement("M:p.A#m/0", "r", "p/A.java", 7, "SELECT * FROM ORDINI o JOIN CLIENTI c ON c.ID_CLIENTE = o.COD_CLI")
    twice = SqlStatement("M:p.A#n/0", "r", "p/A.java", 7, java.text)  # another unit, the same line: one evidence
    plsql = ("r", "db/p.sql", 50, "SELECT 1 FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = c.ID_CLIENTE AND o.COD_CLI = c.ID_CLIENTE")
    found = code_joins([java, twice, java], [plsql, plsql])
    assert found == [
        JoinEvidence("CLIENTI", "ID_CLIENTE", "ORDINI", "COD_CLI", "r", "p/A.java", 7),
        JoinEvidence("ORDINI", "COD_CLI", "CLIENTI", "ID_CLIENTE", "r", "db/p.sql", 50),
    ]


def test_code_joins_does_not_depend_on_the_order_of_its_input() -> None:
    a = SqlStatement("M:p.A#m/0", "r", "p/A.java", 9, "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = c.ID_CLIENTE")
    b = SqlStatement("M:p.B#m/0", "r", "p/B.java", 3, "SELECT * FROM FATTURE f, ORDINI o WHERE f.ID_ORDINE = o.ID_ORDINE")
    plsql = [("r", "db/p.sql", 4, "SELECT 1 FROM RIGHE_ORDINE r, ORDINI o WHERE r.ID_ORDINE = o.ID_ORDINE")]
    assert code_joins([a, b], plsql) == code_joins([b, a], list(reversed(plsql)))
    assert len(code_joins([a, b], plsql)) == 3
    assert code_joins([], []) == []


def test_code_joins_takes_any_iterable() -> None:
    a = SqlStatement("M:p.A#m/0", "r", "p/A.java", 9, "SELECT * FROM ORDINI o, CLIENTI c WHERE o.COD_CLI = c.ID_CLIENTE")
    assert code_joins(iter([a]), iter([])) == code_joins([a], [])


# ---------------------------------------------------------------------------
# crud_rows
# ---------------------------------------------------------------------------

DEMO_CRUD = {  # (table, unit) -> (verbs, lines): what the demo code does to its tables
    ("ARTICOLI", "InvoiceDao#completaDaArticolo/2"): ("R", (81,)),
    ("ARTICOLI", "OrderDao#prezzoListino/2"): ("R", (119,)),
    ("ARTICOLI", "M:PKG_FATTURAZIONE.E_IN_PROMO"): ("R", (66,)),
    ("AUDIT_EVENTI", "M:PKG_FATTURAZIONE.SCRIVI_AUDIT"): ("C", (50,)),
    ("CLIENTI", "CustomerDao#findAttivi/1"): ("R", (39,)),
    ("CLIENTI", "CustomerDao#findById/2"): ("R", (23,)),
    ("CLIENTI", "CustomerDao#insert/2"): ("C", (57,)),
    ("CLIENTI", "CustomerDao#update/2"): ("U", (71,)),
    ("CLIENTI", "OrderDao#findById/2"): ("R", (29,)),
    ("CLIENTI", "OrderDao#search/5"): ("R", (45,)),
    ("CLIENTI", "M:PKG_FATTURAZIONE.PAGA_ANTICIPATO"): ("R", (80,)),
    ("FATTURE", "CustomerDao#sommaFattureAperte/2"): ("R", (85,)),
    ("FATTURE", "InvoiceDao#esisteFatturaPerOrdine/2"): ("R", (64,)),
    ("FATTURE", "InvoiceDao#findById/2"): ("R", (25,)),
    ("FATTURE", "InvoiceDao#findDaEsportare/1"): ("R", (47,)),
    ("FATTURE", "InvoiceDao#segnaEsportata/2"): ("U", (109,)),
    ("FATTURE", "InvoiceDao#segnaPagata/2"): ("U", (99,)),
    ("FATTURE", "InvoiceNumbering#next/2"): ("R", (37,)),
    ("FATTURE", "InvoiceService#emettiFattura/3"): ("CU", (76, 148)),
    ("ORDINI", "CustomerDao#sommaOrdiniInCorso/2"): ("R", (90,)),
    ("ORDINI", "InvoiceService#emettiFattura/3"): ("U", (160,)),
    ("ORDINI", "OrderDao#findById/2"): ("R", (29,)),
    ("ORDINI", "OrderDao#insert/2"): ("C", (135,)),
    ("ORDINI", "OrderDao#search/5"): ("R", (45,)),
    ("ORDINI", "OrderDao#updateStato/4"): ("U", (175,)),
    ("ORDINI", "M:PKG_FATTURAZIONE.ORDINI_EVASI_ULTIMO_ANNO"): ("R", (94,)),
    ("RIGHE_FATTURA", "InvoiceDao#loadRighe/2"): ("R", (121,)),
    ("RIGHE_FATTURA", "InvoiceService#emettiFattura/3"): ("C", (94,)),
    ("RIGHE_ORDINE", "OrderDao#insertRiga/2"): ("C", (154,)),
    ("RIGHE_ORDINE", "OrderDao#loadRighe/2"): ("R", (90,)),
}


def test_the_demo_matrix_has_the_verb_of_each_unit_and_table(demo_statements, demo_plsql) -> None:
    rows = crud_rows(demo_statements, demo_plsql)
    assert {(r.table, short(r.unit)): ("".join(sorted(r.verbs, key="CRUD".index)), r.lines) for r in rows} == DEMO_CRUD
    assert len(rows) == len(DEMO_CRUD)
    assert all(isinstance(r, CrudRow) and isinstance(r.verbs, frozenset) for r in rows)


def test_the_demo_matrix_has_the_rows_the_plan_names(demo_statements, demo_plsql) -> None:
    by = {(r.table, short(r.unit)): r for r in crud_rows(demo_statements, demo_plsql)}
    emit = "InvoiceService#emettiFattura/3"
    assert by["FATTURE", emit].verbs == {"C", "U"}
    assert by["RIGHE_FATTURA", emit].verbs == {"C"}
    assert by["ORDINI", emit].verbs == {"U"}
    assert by["CLIENTI", "CustomerDao#insert/2"].verbs == {"C"}
    assert by["CLIENTI", "CustomerDao#update/2"].verbs == {"U"}
    audit = by["AUDIT_EVENTI", "M:PKG_FATTURAZIONE.SCRIVI_AUDIT"]
    assert (audit.verbs, audit.repo, audit.path, audit.lines) == ({"C"}, REPO, PACKAGE_SQL, (50,))
    assert (by["FATTURE", emit].repo, by["FATTURE", emit].path) == (REPO, "be/src/main/java/it/demo/of/fatturazione/InvoiceService.java")


def test_no_row_of_the_demo_deletes_and_two_tables_are_never_touched(demo_statements, demo_plsql) -> None:
    rows = crud_rows(demo_statements, demo_plsql)
    assert not any("D" in r.verbs for r in rows)
    assert {r.table for r in rows}.isdisjoint({"STATI_ORDINE", "ORD_STORICO_2009"})
    assert {r.table for r in rows} == {"ARTICOLI", "AUDIT_EVENTI", "CLIENTI", "FATTURE", "ORDINI", "RIGHE_FATTURA", "RIGHE_ORDINE"}


def test_the_rows_are_sorted_by_table_and_unit(demo_statements, demo_plsql) -> None:
    rows = crud_rows(demo_statements, demo_plsql)
    assert [(r.table, r.unit) for r in rows] == sorted((r.table, r.unit) for r in rows)


def _statement(unit: str, line: int, text: str, path: str = "p/A.java") -> SqlStatement:
    return SqlStatement(unit, "r", path, line, text)


def test_the_statements_of_one_unit_and_table_are_one_row_with_the_verbs_and_the_lines_of_all() -> None:
    rows = crud_rows(
        [
            _statement("M:p.A#m/0", 30, "UPDATE ORDINI SET X = 1"),
            _statement("M:p.A#m/0", 10, "INSERT INTO ORDINI (X) VALUES (1)"),
            _statement("M:p.A#m/0", 10, "SELECT X FROM ORDINI"),  # the same line twice: once
            _statement("M:p.A#m/0", 20, "DELETE FROM ORDINI WHERE X = 1"),
            _statement("M:p.A#n/0", 5, "SELECT X FROM ORDINI"),
        ],
        EMPTY_PLSQL,
    )
    assert rows == [
        CrudRow("M:p.A#m/0", "ORDINI", frozenset("CRUD"), "r", "p/A.java", (10, 20, 30)),
        CrudRow("M:p.A#n/0", "ORDINI", frozenset("R"), "r", "p/A.java", (5,)),
    ]


def test_a_merge_is_a_create_and_an_update_and_the_other_table_is_read() -> None:
    merge = "MERGE INTO ORDINI o USING CLIENTI c ON (o.ID = c.ID) WHEN MATCHED THEN UPDATE SET o.X = 1"
    assert [(r.table, set(r.verbs)) for r in crud_rows([_statement("M:p.A#m/0", 3, merge)], EMPTY_PLSQL)] == [
        ("CLIENTI", {"R"}), ("ORDINI", {"C", "U"}),
    ]


def test_a_statement_with_no_table_gives_no_row() -> None:
    texts = ["{call PKG_X.GO(?)}", "SELECT SEQ.NEXTVAL FROM DUAL", "read from STDIN", ""]
    assert crud_rows([_statement("M:p.A#m/0", 1, text) for text in texts], EMPTY_PLSQL) == []


def test_the_name_of_a_cte_is_no_table_when_it_is_only_read() -> None:
    cte = "WITH VISTA AS (SELECT ID FROM CLIENTI) SELECT * FROM VISTA JOIN ORDINI o ON o.COD_CLI = VISTA.ID"
    columns = "WITH VISTA (ID) AS (SELECT ID FROM CLIENTI), ALTRA AS (SELECT 1 FROM ORDINI) SELECT * FROM VISTA, ALTRA"
    rows = crud_rows([_statement("M:p.A#m/0", 3, cte), _statement("M:p.A#n/0", 4, columns)], EMPTY_PLSQL)
    assert [(r.unit, r.table) for r in rows] == [
        ("M:p.A#m/0", "CLIENTI"), ("M:p.A#n/0", "CLIENTI"), ("M:p.A#m/0", "ORDINI"), ("M:p.A#n/0", "ORDINI"),
    ]


def test_a_cte_name_is_a_table_in_the_statements_that_do_not_define_it() -> None:
    cte = _statement("M:p.A#m/0", 3, "WITH VISTA AS (SELECT 1 FROM CLIENTI) SELECT * FROM VISTA")
    plain = _statement("M:p.A#n/0", 4, "SELECT * FROM VISTA")
    written = _statement("M:p.A#o/0", 5, "WITH VISTA AS (SELECT 1 FROM DUAL) INSERT INTO VISTA SELECT 1 FROM VISTA")
    updated = _statement("M:p.A#p/0", 6, "WITH VISTA AS (SELECT 1 FROM DUAL) UPDATE VISTA SET X = (SELECT MAX(X) FROM VISTA)")
    rows = {(r.unit, r.table): r.verbs for r in crud_rows([cte, plain, written, updated], EMPTY_PLSQL)}
    assert rows["M:p.A#p/0", "VISTA"] == {"R", "U"}
    assert ("M:p.A#m/0", "VISTA") not in rows
    assert rows["M:p.A#n/0", "VISTA"] == {"R"}
    assert rows["M:p.A#o/0", "VISTA"] == {"C", "R"}  # a write is a write: nothing is dropped from it


PLSQL_UNITS = (
    "CREATE OR REPLACE PACKAGE BODY PKG_T AS\n"
    "PROCEDURE P IS\nBEGIN\n  INSERT INTO AUDIT_EVENTI (A) VALUES (1);\n  UPDATE ORDINI SET X = 1;\n"
    "  UPDATE ORDINI SET Y = 2;\nEND P;\n"
    "FUNCTION F RETURN NUMBER IS\n  l NUMBER;\nBEGIN\n  WITH V AS (SELECT 1 AS N FROM CLIENTI) SELECT N INTO l FROM V;\n  RETURN l;\nEND F;\n"
    "END PKG_T;\n/\n"
)


def plsql_result() -> PlsqlResult:
    return parse_plsql(parse_ddl([DdlFile("r", "db/pkg_t.sql", PLSQL_UNITS, "code")]).statements)


def test_the_routines_of_the_plsql_give_rows_with_their_file_and_the_cte_is_dropped_there_too() -> None:
    rows = crud_rows([], plsql_result())
    assert [(r.unit, r.table, set(r.verbs), r.repo, r.path, r.lines) for r in rows] == [
        ("M:PKG_T.P", "AUDIT_EVENTI", {"C"}, "r", "db/pkg_t.sql", (4,)),
        ("M:PKG_T.F", "CLIENTI", {"R"}, "r", "db/pkg_t.sql", (11,)),
        ("M:PKG_T.P", "ORDINI", {"U"}, "r", "db/pkg_t.sql", (5, 6)),
    ]


def test_a_cte_of_a_plsql_statement_that_is_written_is_kept() -> None:
    routine = Routine("M:PKG_T.P", "PKG_T", "P", "procedure", "r", "db/pkg_t.sql", 1, 9)
    text = "WITH VISTA AS (SELECT 1 FROM DUAL) INSERT INTO VISTA SELECT 1 FROM VISTA"
    plsql = PlsqlResult(
        [routine], [RoutineAccess("M:PKG_T.P", "VISTA", frozenset("CR"), 5), RoutineAccess("M:PKG_T.P", "VISTA", frozenset("R"), 5)],
        [], [("r", "db/pkg_t.sql", 5, text)], [], [], [],
    )
    assert [(r.table, set(r.verbs)) for r in crud_rows([], plsql)] == [("VISTA", {"C", "R"})]


def test_a_unit_that_is_in_two_files_keeps_the_first_one_by_name() -> None:
    rows = crud_rows(
        [_statement("M:p.A#m/0", 3, "SELECT * FROM ORDINI", "p/Z.java"), _statement("M:p.A#m/0", 8, "SELECT * FROM ORDINI", "p/B.java")],
        EMPTY_PLSQL,
    )
    assert [(r.path, r.lines) for r in rows] == [("p/B.java", (3, 8))]


def test_the_java_and_the_plsql_rows_are_in_one_matrix_in_table_and_unit_order() -> None:
    java = _statement("M:p.A#m/0", 8, "SELECT * FROM ORDINI")
    rows = crud_rows([java], plsql_result())
    assert [(r.table, r.unit) for r in rows] == [
        ("AUDIT_EVENTI", "M:PKG_T.P"), ("CLIENTI", "M:PKG_T.F"), ("ORDINI", "M:PKG_T.P"), ("ORDINI", "M:p.A#m/0"),
    ]
    assert crud_rows(iter([java]), plsql_result()) == rows


def test_crud_rows_takes_the_statements_of_sql_statements_of() -> None:
    rows = crud_rows(synthetic(), EMPTY_PLSQL)
    assert {(r.table, r.unit): (set(r.verbs), r.lines) for r in rows} == {
        ("ARTICOLI", "T:p.A"): ({"R"}, (7,)),
        ("ORD_TMP", "T:p.A"): ({"D"}, (9,)),
        ("CLIENTI", "M:p.A#load/1"): ({"R"}, (13, 16)),
        ("ORDINI", "M:p.A#load/1"): ({"R"}, (13, 16)),
        ("FATTURE", "M:p.A#load/1"): ({"C"}, (14,)),
    }


def test_four_times_the_statements_take_about_four_times_the_time() -> None:
    def statements(count: int) -> list[SqlStatement]:
        return [
            _statement(f"M:p.C{i}#m/0", i % 90 + 1, f"UPDATE ORDINI SET X = {i} WHERE ID IN (SELECT ID FROM CLIENTI c, FATTURE f WHERE f.ID_C = c.ID)")
            for i in range(count)
        ]

    def best(count: int) -> float:
        data, times = statements(count), []
        for _ in range(3):
            started = time.perf_counter()
            rows = crud_rows(data, EMPTY_PLSQL)
            joins = code_joins(data, [])
            times.append(time.perf_counter() - started)
        assert len(rows) == 3 * count and len(joins) <= count
        return min(times)

    small, large = best(1000), best(4000)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.2f}s, {large:.2f}s)"


def test_four_times_the_methods_take_about_four_times_the_time() -> None:
    def files(count: int):
        return [
            parse_java(
                f"p/C{i}.java",
                f"package p;\npublic class C{i} {{\n    void a() {{ run(\"SELECT * FROM ORDINI o JOIN CLIENTI c ON c.ID = o.COD\"); }}\n"
                f"    void b() {{ run(\"UPDATE FATTURE SET X = 1\"); }}\n    private Object s = prepare(\"SELECT 1 FROM ARTICOLI\");\n}}\n",
            )
            for i in range(count)
        ]

    def best(count: int) -> float:
        data, times = files(count), []
        for _ in range(3):
            started = time.perf_counter()
            found = sql_statements_of(data, "r")
            times.append(time.perf_counter() - started)
        assert len(found) == 3 * count
        return min(times)

    small, large = best(300), best(1200)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.2f}s, {large:.2f}s)"


# ---------------------------------------------------------------------------
# fix round 1 (R04a-111): the branches of a set operation, the text of a split group, a CTE named like a table
# ---------------------------------------------------------------------------

OLD = ("CLIENTI", "ID", "ORDINI", "CID")
HISTORY = ("CLIENTI", "ID", "ORDINI_STORICO", "CID")
BRANCH = "SELECT * FROM {table} o JOIN CLIENTI c ON c.ID = o.CID"


def two_branches(operator: str) -> str:
    return f"{BRANCH.format(table='ORDINI')} {operator} {BRANCH.format(table='ORDINI_STORICO')}"


@pytest.mark.parametrize("operator", ["UNION", "UNION ALL", "INTERSECT", "MINUS", "EXCEPT", "union all", ";"])
def test_each_branch_of_a_set_operation_resolves_its_own_aliases(operator: str) -> None:
    assert sql_joins(two_branches(operator)) == [OLD, HISTORY]


def test_the_aliases_of_a_branch_do_not_leak_into_the_next_one_and_three_branches_work() -> None:
    swapped = "SELECT * FROM CLIENTI o JOIN ORDINI c ON o.ID = c.CID"  # the same aliases over the other tables
    statement = f"{two_branches('UNION')} UNION ALL {swapped}"
    assert sql_joins(statement) == [OLD, HISTORY, ("CLIENTI", "ID", "ORDINI", "CID")]
    assert sql_joins(f"{BRANCH.format(table='ORDINI')} UNION SELECT * FROM FATTURE o WHERE o.X = 1") == [OLD]


def test_a_set_operation_inside_a_cte_a_subquery_or_a_derived_table_keeps_its_branches_apart() -> None:
    cte = f"WITH v AS ({two_branches('UNION ALL')}) SELECT * FROM v"
    assert sql_joins(cte) == [OLD, HISTORY]
    in_subquery = f"SELECT * FROM FATTURE f WHERE f.ID IN ({two_branches('UNION')})"
    assert sql_joins(in_subquery) == [OLD, HISTORY]
    derived = f"SELECT * FROM ({two_branches('MINUS')}) d JOIN FATTURE f ON f.ID = d.ID"
    assert sql_joins(derived) == [OLD, HISTORY]
    parenthesized = f"({BRANCH.format(table='ORDINI')}) UNION ALL ({BRANCH.format(table='ORDINI_STORICO')})"
    assert sql_joins(parenthesized) == [OLD, HISTORY]


def test_a_branch_still_sees_an_alias_of_the_outer_query_that_is_defined_after_it() -> None:
    statement = (
        "SELECT (SELECT 1 FROM ARTICOLI a WHERE a.K = x.K UNION SELECT 1 FROM FATTURE a WHERE a.K = x.K) FROM ORDINI x"
    )
    assert sql_joins(statement) == [("ARTICOLI", "K", "ORDINI", "K"), ("FATTURE", "K", "ORDINI", "K")]


def test_a_set_operation_gives_the_joins_of_its_branches_in_the_evidence_of_the_code() -> None:
    statement = SqlStatement("M:p.A#m/0", "r", "p/A.java", 3, two_branches("UNION ALL"))
    assert [(j.table_a, j.table_b) for j in code_joins([statement], [])] == [("CLIENTI", "ORDINI"), ("CLIENTI", "ORDINI_STORICO")]


SPLIT = (
    "package p;\npublic class S {\n    void m(String n) {\n        run(\"SELECT ID FROM CLIENTI WHERE COD = '\" + esc(n) "
    "+ \"' AND RAG_SOC = 'Mario Rossi' AND NOTE = 'note segreta'\");\n    }\n}\n"
)


def test_a_group_cut_inside_a_sql_literal_by_a_call_leaves_no_value_in_clear() -> None:
    statements = synthetic({"p/S.java": SPLIT})
    assert len(statements) == 2
    assert all("Rossi" not in s.text and "segreta" not in s.text for s in statements)
    assert any(sql_uses(s.text) == (["CLIENTI"], [], []) for s in statements)  # the part before the quote is read


@pytest.mark.parametrize(
    "java",
    [
        "run(\"SELECT ID FROM CLIENTI WHERE RAG_SOC = '\" + (n == null ? \"x\" : n) + \"Mario Rossi' AND ID = 1\");",
        "sb.append(\"SELECT ID FROM CLIENTI WHERE RAG_SOC = '\"); sb.append(esc(n)); sb.append(\"Mario Rossi' AND ID = 1\");",
        "run(\"SELECT ID FROM CLIENTI WHERE RAG_SOC = '\" + esc(n) + \"Mario\" + esc(m) + \" Rossi' AND ID = 1\");",
        "run(\"SELECT ID FROM CLIENTI WHERE A = 'x\" + esc(n) + \"' AND RAG_SOC = 'Mario Rossi'\");",
    ],
)
def test_no_value_of_the_customer_is_left_whatever_expression_cuts_the_group(java: str) -> None:
    src = f"package p;\npublic class S {{\n    void m(String n, String m, StringBuilder sb) {{\n        {java}\n    }}\n}}\n"
    statements = synthetic({"p/S.java": src})
    assert len(statements) >= 2
    assert not any("Rossi" in s.text or "Mario" in s.text for s in statements)
    assert any("CLIENTI" in sql_uses(s.text)[0] for s in statements)


def test_a_literal_that_is_closed_in_a_later_group_does_not_blank_the_statements_after_it() -> None:
    src = (
        "package p;\npublic class S {\n    void m(String n) {\n"
        "        run(\"SELECT ID FROM CLIENTI WHERE COD = '\" + esc(n) + \"' AND X = 1\");\n"
        "        run(\"SELECT ID FROM ORDINI\");\n    }\n}\n"
    )
    assert [s.text for s in synthetic({"p/S.java": src}) if s.line == 5] == ["SELECT ID FROM ORDINI"]


def test_an_apostrophe_inside_a_word_opens_no_literal() -> None:
    src = (
        "package p;\npublic class S {\n    void m() {\n"
        "        log(\"L'ordine non e' stato trovato\");\n        run(\"SELECT ID FROM ORDINI\");\n    }\n}\n"
    )
    assert [s.text for s in synthetic({"p/S.java": src}) if s.line == 5] == ["SELECT ID FROM ORDINI"]


def test_the_text_of_a_statement_is_only_for_reading_in_memory() -> None:
    assert "memory" in (SqlStatement.__doc__ or "") and "never written" in (SqlStatement.__doc__ or "")


def test_the_statement_of_a_cte_that_reads_the_table_it_is_named_after_keeps_the_read() -> None:
    text = "WITH ORDINI AS (SELECT * FROM ORDINI WHERE STATO = 1) SELECT * FROM ORDINI"
    assert [(r.table, set(r.verbs)) for r in crud_rows([_statement("M:p.A#m/0", 3, text)], EMPTY_PLSQL)] == [("ORDINI", {"R"})]
    joined = "WITH ORDINI AS (SELECT * FROM ORDINI o, CLIENTI c WHERE c.ID = o.CID) SELECT * FROM ORDINI"
    assert [r.table for r in crud_rows([_statement("M:p.A#m/0", 3, joined)], EMPTY_PLSQL)] == ["CLIENTI", "ORDINI"]


def test_a_cte_that_reads_another_table_or_is_recursive_is_still_no_table() -> None:
    other = "WITH VISTA AS (SELECT * FROM ORDINI) SELECT * FROM VISTA"
    recursive = "WITH RECURSIVE VISTA (N) AS (SELECT 1 FROM DUAL UNION ALL SELECT N FROM VISTA) SELECT * FROM VISTA"
    rows = crud_rows([_statement("M:p.A#m/0", 3, other), _statement("M:p.A#n/0", 4, recursive)], EMPTY_PLSQL)
    assert [(r.unit, r.table) for r in rows] == [("M:p.A#m/0", "ORDINI")]


def test_a_cte_of_a_plsql_statement_named_like_the_table_it_reads_keeps_the_read() -> None:
    routine = Routine("M:PKG_T.P", "PKG_T", "P", "procedure", "r", "db/pkg_t.sql", 1, 9)
    text = "WITH ORDINI AS (SELECT * FROM ORDINI WHERE STATO = 1) SELECT COUNT(*) FROM ORDINI"
    plsql = PlsqlResult(
        [routine], [RoutineAccess("M:PKG_T.P", "ORDINI", frozenset("R"), 5)], [], [("r", "db/pkg_t.sql", 5, text)], [], [], [],
    )
    assert [(r.table, set(r.verbs)) for r in crud_rows([], plsql)] == [("ORDINI", {"R"})]


@pytest.mark.parametrize("modifier", ["MATERIALIZED", "NOT MATERIALIZED", "not materialized"])
def test_a_materialized_cte_is_a_cte(modifier: str) -> None:
    text = f"WITH VISTA AS {modifier} (SELECT ID FROM CLIENTI) SELECT * FROM VISTA JOIN ORDINI o ON o.CID = VISTA.ID"
    assert [r.table for r in crud_rows([_statement("M:p.A#m/0", 3, text)], EMPTY_PLSQL)] == ["CLIENTI", "ORDINI"]
    assert sql_joins(text) == []  # a CTE is no table to join


def test_a_table_with_a_database_link_keeps_its_alias_for_the_joins() -> None:
    assert sql_joins("SELECT * FROM ORDINI@LNK o JOIN CLIENTI@LNK c ON c.ID = o.CID") == [OLD]
    assert sql_joins("SELECT * FROM ORDINI@LNK JOIN CLIENTI ON CLIENTI.ID = ORDINI.CID") == [OLD]


def java_method(*lines: str) -> str:
    body = "\n".join(f"        {line}" for line in lines)
    return f"package p;\npublic class S {{\n    void m(String n) {{\n{body}\n    }}\n}}\n"


@pytest.mark.parametrize(
    "opener",
    [
        "SELECT ID FROM CLIENTI WHERE RAG_SOC = N'",  # a national literal: the N is a prefix, not a word before an apostrophe
        "SELECT ID FROM CLIENTI WHERE RAG_SOC = q'[",  # an alternative quoting literal that the cut leaves open
    ],
)
def test_a_literal_with_a_prefix_that_is_cut_by_a_call_is_open_too(opener: str) -> None:
    src = java_method(f'run("{opener}" + esc(n) + "Mario Rossi]\'");')
    statements = synthetic({"p/S.java": src})
    assert len(statements) == 2 and not any("Rossi" in s.text for s in statements)
    assert any(sql_uses(s.text)[0] == ["CLIENTI"] for s in statements)


def test_a_group_after_a_literal_that_is_never_closed_is_blanked_whole_whichever_parity_it_has() -> None:
    src = java_method(
        "run(\"SELECT ID FROM CLIENTI WHERE COD = '\" + esc(n));",
        "run(\"SELECT ID FROM ORDINI WHERE RAG_SOC = 'Mario Rossi'\");",
    )
    texts = {s.line: s.text for s in synthetic({"p/S.java": src})}
    assert sql_uses(texts[4]) == (["CLIENTI"], [], [])
    assert texts[5].strip() == ""  # the statement after the open literal may be inside it: nothing of it stays


def test_a_group_that_ends_with_a_closed_literal_leaves_the_next_group_as_it_is() -> None:
    src = java_method("run(\"SELECT ID FROM CLIENTI WHERE A = 'x'\");", "run(\"SELECT ID FROM ORDINI WHERE B = 1\");")
    assert [s.text for s in synthetic({"p/S.java": src}) if s.line == 5] == ["SELECT ID FROM ORDINI WHERE B = 1"]


def test_a_database_link_with_a_dotted_name_keeps_its_alias_too() -> None:
    assert sql_joins("SELECT * FROM ORDINI@LNK.WORLD o JOIN CLIENTI c ON c.ID = o.CID") == [OLD]
