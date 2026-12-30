"""Plan 04a, Task 7 - ``backend_sql.sql_verbs``: the verbs (C, R, U, D) of the tables of one statement.

Real table names are used (``ORDINI``, ``CLIENTI``), never the stop-words that ``sql_uses`` discards (``A``, ``AN``, ``IT``).
Split out of ``test_asis_db_plsql.py`` (file size); ``sql_uses`` is pinned to what it gave before ``sql_verbs`` existed.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from sdlc_asis import backend_sql, lexing
from sdlc_asis.backend_sql import sql_uses, sql_verbs
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("INSERT INTO ORDINI (ID) VALUES (1)", {"ORDINI": "C"}),
        ("UPDATE ORDINI SET STATO = 'X' WHERE ID = 1", {"ORDINI": "U"}),
        ("DELETE FROM ORDINI WHERE ID = 1", {"ORDINI": "D"}),
        ("MERGE INTO ORDINI USING CLIENTI ON (ORDINI.ID = CLIENTI.ID) WHEN MATCHED THEN UPDATE SET X = 1", {"ORDINI": "CU", "CLIENTI": "R"}),
        ("SELECT O.ID FROM ORDINI O JOIN CLIENTI C ON C.ID = O.COD_CLI", {"ORDINI": "R", "CLIENTI": "R"}),
        ("INSERT INTO ORDINI SELECT ID FROM CLIENTI", {"ORDINI": "C", "CLIENTI": "R"}),
        ("UPDATE ORDINI SET X = (SELECT MAX(X) FROM ORDINI)", {"ORDINI": "RU"}),
        ("merge into ofowner.ordini o using (select id from clienti) c on (o.id = c.id)", {"ORDINI": "CU", "CLIENTI": "R"}),
        ("DELETE FROM ORDINI WHERE ID IN (SELECT ID FROM CLIENTI)", {"ORDINI": "D", "CLIENTI": "R"}),
        ("SELECT * FROM ORDINI, CLIENTI WHERE 1 = 1", {"ORDINI": "R", "CLIENTI": "R"}),
        ("{call PKG.R(?)}", {}),
        ("read from STDIN", {}),
        ("", {}),
    ],
)
def test_sql_verbs_gives_each_table_its_verbs(statement: str, expected: dict[str, str]) -> None:
    assert sql_verbs(statement) == {table: frozenset(letters) for table, letters in expected.items()}


def test_sql_verbs_lists_the_reads_first_in_order_of_appearance() -> None:
    assert list(sql_verbs("INSERT INTO FATTURE SELECT * FROM ORDINI JOIN CLIENTI ON 1 = 1")) == ["ORDINI", "CLIENTI", "FATTURE"]


def test_sql_verbs_does_not_change_sql_uses_or_the_stop_words() -> None:
    assert sql_uses("INSERT INTO ORDINI SELECT 1 FROM CLIENTI") == (["CLIENTI"], ["ORDINI"], [])
    assert "A" in backend_sql._NOT_TABLES and "THE" in backend_sql._NOT_TABLES  # R04a-38: why the tests use real names
    assert sql_verbs("INSERT INTO A SELECT 1 FROM AN") == {}  # a stop-word is no table, for the verbs either


def java_groups() -> list[str]:
    groups: list[str] = []
    for path in sorted((DEMO / "code" / "be").rglob("*.java")):
        text = normalize_text(path.read_bytes())
        groups.extend(group for _, group in backend_sql.string_groups(text, lexing.mask(text, "java"), 0, len(text)))
    return groups


def test_on_the_308_string_groups_of_the_demo_java_the_verbs_agree_with_sql_uses() -> None:
    groups = java_groups()
    assert len(groups) == 308
    tables: set[str] = set()
    with_tables = 0
    for group in groups:
        reads, writes, _ = sql_uses(group)
        verbs = sql_verbs(group)
        assert {t for t, v in verbs.items() if "R" in v} == set(reads), group
        assert {t for t, v in verbs.items() if v & set("CUD")} == set(writes), group
        assert set(verbs) == set(reads) | set(writes), group
        tables |= set(verbs)
        with_tables += bool(verbs)
    assert with_tables == 22
    nodes = (DEMO / "expected" / "golden" / "phase3" / "graph" / "layers" / "backend.nodes.csv").read_text(encoding="utf-8")
    assert tables == {"ARTICOLI", "CLIENTI", "FATTURE", "ORDINI", "RIGHE_FATTURA", "RIGHE_ORDINE"}
    assert all(f"TBL:{table}," in nodes for table in tables)  # the union is in the TBL: nodes of the phase-3 golden


def test_sql_uses_gives_on_the_demo_java_what_it_gave_before_sql_verbs_existed() -> None:
    rows = [list(sql_uses(group)) for group in java_groups()]
    digest = hashlib.sha256(json.dumps(rows).encode("utf-8")).hexdigest()
    assert digest == "6a3f8c10f9a9f0be7c929a534b77345572d7d810474cd01ca95316960a1d65c6"  # computed on the code before the change
