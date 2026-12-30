"""Plan 04a, Task 6 - ``db_ddl``: the schema declared by the DDL files (tables, columns, keys, indexes, grants, seeds).

The demo files are read through ``spans.normalize_text``. Synthetic scripts use invented names.
"""
from __future__ import annotations

import random
from pathlib import Path

import pytest

from sdlc_asis.db_ddl import DdlFile, DdlResult, normalize_name, parse_ddl
from sdlc_asis.db_model import ForeignKey
from sdlc_asis.db_sql import Problem
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DB = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "code" / "db"
REPO = "of-legacy"


def demo(rel: str, role: str = "code") -> DdlFile:
    return DdlFile(REPO, f"db/{rel}", normalize_text((DB / rel).read_bytes()), role)


def demo_ddl() -> DdlFile:
    return demo("ddl/01_tabelle.sql")


def demo_all() -> list[DdlFile]:
    return [demo_ddl(), demo("plsql/pkg_fatturazione.sql"), demo("seed/01_stati_ordine.sql", "data"), demo("seed/02_clienti.sql", "data")]


def run(*texts: str, role: str = "code") -> DdlResult:
    return parse_ddl([DdlFile("r", f"f{i:02d}.sql", text, role) for i, text in enumerate(texts)])


# ---------------------------------------------------------------------------
# the demo DDL
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def ddl() -> DdlResult:
    return parse_ddl([demo_ddl()])


def test_the_demo_ddl_has_nine_tables_and_82_columns(ddl: DdlResult) -> None:
    tables = ddl.schema.tables
    assert len(tables) == 9 and sum(len(t.columns) for t in tables.values()) == 82
    assert {name: len(t.columns) for name, t in tables.items()} == {
        "CLIENTI": 16, "ARTICOLI": 9, "STATI_ORDINE": 4, "ORDINI": 10, "RIGHE_ORDINE": 7, "FATTURE": 12,
        "RIGHE_FATTURA": 10, "AUDIT_EVENTI": 7, "ORD_STORICO_2009": 7,
    }
    assert list(tables) == sorted(tables)
    assert ddl.problems == [] and ddl.ignored == {"GRANT": 6}


def test_the_create_line_of_a_table_and_the_line_of_a_column(ddl: DdlResult) -> None:
    tables = ddl.schema.tables
    assert {name: t.line for name, t in tables.items()} == {
        "CLIENTI": 26, "ARTICOLI": 50, "STATI_ORDINE": 67, "ORDINI": 79, "RIGHE_ORDINE": 93, "FATTURE": 108,
        "RIGHE_FATTURA": 124, "AUDIT_EVENTI": 141, "ORD_STORICO_2009": 155,
    }
    assert all((t.repo, t.path, t.kind, t.source, t.schema, t.database) == (REPO, "db/ddl/01_tabelle.sql", "table", "ddl", "", None) for t in tables.values())
    clienti = {c.name: c for c in tables["CLIENTI"].columns}
    assert clienti["PARTITA_IVA"].line == 30
    assert (tables["CLIENTI"].columns[0].line, tables["CLIENTI"].columns[-1].line) == (27, 42)
    assert (tables["ORDINI"].columns[0].line, tables["ORDINI"].columns[-1].line) == (80, 89)


def test_types_defaults_and_nullability_of_the_columns(ddl: DdlResult) -> None:
    clienti = {c.name: c for c in ddl.schema.tables["CLIENTI"].columns}
    assert (clienti["ID_CLIENTE"].type, clienti["ID_CLIENTE"].nullable) == ("NUMBER(10)", False)
    assert (clienti["FIDO"].type, clienti["FIDO"].default, clienti["FIDO"].nullable) == ("NUMBER(12,2)", "0", True)
    assert (clienti["TIPO_PAG"].type, clienti["TIPO_PAG"].default, clienti["TIPO_PAG"].nullable) == ("VARCHAR2(2)", "'RB'", False)
    assert (clienti["PROV"].type, clienti["PROV"].default) == ("CHAR(2)", None)
    assert (clienti["DT_INSERIMENTO"].type, clienti["DT_INSERIMENTO"].default) == ("DATE", "SYSDATE")
    audit = {c.name: c for c in ddl.schema.tables["AUDIT_EVENTI"].columns}
    assert (audit["TS_EVENTO"].type, audit["TS_EVENTO"].default, audit["TS_EVENTO"].nullable) == ("TIMESTAMP", "SYSTIMESTAMP", False)
    assert {c.name: c.default for c in ddl.schema.tables["ORDINI"].columns if c.default} == {
        "DT_ORDINE": "SYSDATE", "STATO": "'BZ'", "TOT_ORDINE": "0",
    }


def test_the_primary_keys_have_their_names_and_columns_and_there_is_no_foreign_key(ddl: DdlResult) -> None:
    keys = {name: (t.primary_key.name, t.primary_key.columns) for name, t in ddl.schema.tables.items() if t.primary_key}
    assert keys["ORDINI"] == ("PK_ORDINI", ("ID_ORDINE",))
    assert keys["STATI_ORDINE"] == ("PK_STATI_ORDINE", ("COD_STATO",))
    assert len(keys) == 9 and all(name == "PK_" + table for table, (name, _) in keys.items())
    assert [fk for t in ddl.schema.tables.values() for fk in t.foreign_keys] == []
    assert all(t.unique == () for t in ddl.schema.tables.values())


def test_the_two_check_constraints_keep_their_condition(ddl: DdlResult) -> None:
    checks = {name: t.checks for name, t in ddl.schema.tables.items() if t.checks}
    assert {name: [(c.name, c.condition) for c in found] for name, found in checks.items()} == {
        "CLIENTI": [("CK_CLIENTI_ATTIVO", "FLG_ATTIVO IN ('S', 'N')")],
        "ARTICOLI": [("CK_ARTICOLI_PROMO", "FLG_PROMO IN ('S', 'N')")],
    }


def test_twelve_indexes_three_of_them_unique_and_seven_sequences(ddl: DdlResult) -> None:
    tables = ddl.schema.tables
    indexes = [(t.name, i.name, i.columns, i.unique, i.line) for t in tables.values() for i in t.indexes]
    assert len(indexes) == 12
    assert sorted(name for _, name, _, unique, _ in indexes if unique) == ["UQ_ARTICOLI_COD", "UQ_FATTURE_NUM", "UQ_ORDINI_NUM"]
    assert ("ORDINI", "IDX_ORDINI_STATO", ("STATO", "DT_EVASIONE"), False, 184) in indexes
    assert ("ARTICOLI", "UQ_ARTICOLI_COD", ("COD_ART",), True, 180) in indexes
    assert ddl.schema.sequences == (
        "SEQ_ARTICOLI", "SEQ_AUDIT", "SEQ_CLIENTI", "SEQ_FATTURE", "SEQ_ORDINI", "SEQ_RIGHE_FATTURA", "SEQ_RIGHE_ORDINE",
    )


def test_the_grants_are_privileges_by_grantee(ddl: DdlResult) -> None:
    tables = ddl.schema.tables
    assert [(g.grantee, g.privileges) for g in tables["STATI_ORDINE"].grants] == [("OFAPP", ("SELECT",))]
    assert [(g.grantee, g.privileges) for g in tables["RIGHE_ORDINE"].grants] == [("OFAPP", ("SELECT", "INSERT", "UPDATE", "DELETE"))]
    assert [(g.grantee, g.privileges) for g in tables["CLIENTI"].grants] == [("OFAPP", ("SELECT", "INSERT", "UPDATE"))]
    assert tables["AUDIT_EVENTI"].grants == () and tables["ORD_STORICO_2009"].grants == ()


def test_the_comments_on_tables_and_columns_with_the_doubled_apostrophe(ddl: DdlResult) -> None:
    tables = ddl.schema.tables
    assert {name: t.comment for name, t in tables.items() if t.comment} == {
        "CLIENTI": "Anagrafica clienti", "ORDINI": "Testata ordini di vendita", "FATTURE": "Fatture emesse",
        "ORD_STORICO_2009": "Riversamento ordini 2009",
    }
    columns = {(t.name, c.name): c.comment for t in tables.values() for c in t.columns if c.comment}
    assert len(columns) == 7
    assert columns[("CLIENTI", "TIPO_PAG")] == "Modalita' di pagamento abituale"
    assert columns[("ORDINI", "STATO")] == "Stato dell'ordine"
    assert columns[("ARTICOLI", "FLG_PROMO")] == "S se l'articolo e' in promozione"


def test_the_comment_blocks_above_the_create_table_statements(ddl: DdlResult) -> None:
    blocks = ddl.comment_blocks
    first_lines = {name: first for name, (_, first) in blocks.items()}
    assert first_lines == {
        "CLIENTI": 21, "ARTICOLI": 47, "STATI_ORDINE": 64, "ORDINI": 75, "FATTURE": 104, "AUDIT_EVENTI": 138,
        "ORD_STORICO_2009": 152,
    }
    ends = {name: first + text.count("\n") for name, (text, first) in blocks.items()}
    assert ends == {
        "CLIENTI": 25, "ARTICOLI": 49, "STATI_ORDINE": 66, "ORDINI": 78, "FATTURE": 107, "AUDIT_EVENTI": 140,
        "ORD_STORICO_2009": 154,
    }
    assert "STATO contiene un COD_STATO di STATI_ORDINE" in blocks["ORDINI"][0]
    assert "RIGHE_ORDINE" not in blocks and "RIGHE_FATTURA" not in blocks
    assert all(text.startswith("--") for text, _ in blocks.values())


# ---------------------------------------------------------------------------
# the demo seeds and package
# ---------------------------------------------------------------------------


def test_the_seed_files_count_their_insert_statements_and_leak_no_value() -> None:
    result = parse_ddl(demo_all())
    assert result.schema.tables["STATI_ORDINE"].seed_rows == 5 and result.schema.tables["CLIENTI"].seed_rows == 26
    assert all(t.seed_rows == 0 for name, t in result.schema.tables.items() if name not in ("STATI_ORDINE", "CLIENTI"))
    assert result.seed_counts == {"CLIENTI": 26, "STATI_ORDINE": 5}
    shown = repr(result)
    for leak in ("example.com", "example.org", "IT62B05", "RSSMRA80A01H501U", "Ferramenta Rossi", "Bozza", "INSERT INTO"):
        assert leak not in shown
    assert not any(file.role == "data" for file, _ in result.statements + result.problems)
    assert all(file.path != "db/seed/02_clienti.sql" for file, _ in result.statements + result.problems)


def test_ddl_and_package_together_ignore_the_grants_on_sequences_and_on_the_package() -> None:
    result = parse_ddl([demo_ddl(), demo("plsql/pkg_fatturazione.sql")])
    assert result.ignored == {"GRANT": 7}
    assert len(result.schema.tables) == 9
    assert [(file.path, stmt.keyword, stmt.start_line) for file, stmt in result.statements] == [
        ("db/plsql/pkg_fatturazione.sql", "CREATE PACKAGE", 19), ("db/plsql/pkg_fatturazione.sql", "CREATE PACKAGE BODY", 36),
    ]


def test_a_grant_script_that_sorts_before_the_tables_does_not_lose_its_grants() -> None:
    grants = DdlFile(REPO, "db/ddl/00_grants.sql", "GRANT SELECT, UPDATE ON CLIENTI TO OFAPP;\nGRANT SELECT ON SEQ_X TO OFAPP;\n", "code")
    result = parse_ddl([demo_ddl(), grants])
    assert [(g.grantee, g.privileges) for g in result.schema.tables["CLIENTI"].grants] == [("OFAPP", ("SELECT", "UPDATE", "INSERT"))]
    assert result.ignored == {"GRANT": 7} and len(result.schema.tables) == 9


def test_the_result_does_not_depend_on_the_order_of_the_files() -> None:
    files = demo_all()
    expected = parse_ddl(files)
    for seed in range(4):
        shuffled = files[:]
        random.Random(seed).shuffle(shuffled)
        assert parse_ddl(shuffled) == expected


def test_the_text_of_a_file_is_not_in_the_repr() -> None:
    file = DdlFile("r", "a.sql", "CREATE TABLE SECRET_NAME_X (a NUMBER);", "code")
    assert "SECRET_NAME_X" not in repr(file)
    assert "SECRET_NAME_X" not in repr(parse_ddl([file]).statements)


# ---------------------------------------------------------------------------
# synthetic DDL
# ---------------------------------------------------------------------------


def test_semicolons_comments_and_slashes_inside_literals_do_not_split() -> None:
    result = run(
        "CREATE TABLE T (\n  a VARCHAR2(10) DEFAULT 'x;y -- z /* w' NOT NULL,\n  b NUMBER DEFAULT 1\n);\n"
        "COMMENT ON TABLE T IS q'[one; two -- three / four]';\n"
        "COMMENT ON COLUMN T.b IS 'a/b;c';\n"
    )
    table = result.schema.tables["T"]
    assert [(c.name, c.default) for c in table.columns] == [("A", "'x;y -- z /* w'"), ("B", "1")]
    assert table.comment == "one; two -- three / four" and table.columns[1].comment == "a/b;c"


def test_an_inline_references_without_columns_points_at_the_primary_key_of_the_parent() -> None:
    result = run(
        "CREATE TABLE child (id NUMBER, parent_id NUMBER REFERENCES parent, CONSTRAINT pk_child PRIMARY KEY (id));\n"
        "CREATE TABLE parent (code VARCHAR2(5) PRIMARY KEY, name VARCHAR2(30));\n"
    )
    child = result.schema.tables["CHILD"]
    assert child.foreign_keys == (ForeignKey(None, ("PARENT_ID",), "PARENT", ("CODE",), "ENABLED"),)
    parent = result.schema.tables["PARENT"]
    assert parent.primary_key is not None and parent.primary_key.name is None and parent.primary_key.columns == ("CODE",)
    assert parent.columns[0].nullable is False


def test_an_inline_references_with_columns_and_a_named_inline_constraint() -> None:
    result = run(
        "CREATE TABLE child (a NUMBER NOT NULL CONSTRAINT fk_a REFERENCES other.parent (id) ON DELETE SET NULL,"
        " b NUMBER REFERENCES parent (id) ON DELETE CASCADE NOT NULL);"
    )
    child = result.schema.tables["CHILD"]
    assert child.foreign_keys == (
        ForeignKey("FK_A", ("A",), "PARENT", ("ID",), "ENABLED"), ForeignKey(None, ("B",), "PARENT", ("ID",), "ENABLED"),
    )
    assert [c.nullable for c in child.columns] == [False, False]  # `ON DELETE SET NULL` is not the NULL of the column


def test_the_columns_of_an_out_of_line_primary_key_are_not_nullable() -> None:
    result = run("CREATE TABLE t (a NUMBER, b NUMBER, c NUMBER, CONSTRAINT pk PRIMARY KEY (a, b));")
    assert [(c.name, c.nullable) for c in result.schema.tables["T"].columns] == [("A", False), ("B", False), ("C", True)]


def test_a_composite_out_of_line_foreign_key_and_a_disabled_one() -> None:
    result = run(
        "CREATE TABLE line_item (\n  a NUMBER, b NUMBER, c NUMBER,\n"
        "  CONSTRAINT fk_ab FOREIGN KEY (a, b) REFERENCES head (a, b) ON DELETE CASCADE,\n"
        "  CONSTRAINT fk_c FOREIGN KEY (c) REFERENCES other_head (c) DISABLE NOVALIDATE\n);"
    )
    keys = result.schema.tables["LINE_ITEM"].foreign_keys
    assert keys == (
        ForeignKey("FK_AB", ("A", "B"), "HEAD", ("A", "B"), "ENABLED"),
        ForeignKey("FK_C", ("C",), "OTHER_HEAD", ("C",), "DISABLED"),
    )


def test_alter_table_add_constraint_and_the_other_actions_replay_in_order() -> None:
    result = run(
        "CREATE TABLE t (id NUMBER, k NUMBER, old_name NUMBER, gone NUMBER);\n"
        "ALTER TABLE t ADD CONSTRAINT pk_t PRIMARY KEY (id);\n"
        "ALTER TABLE t ADD CONSTRAINT fk_k FOREIGN KEY (k) REFERENCES other (id);\n"
        "ALTER TABLE t ADD CONSTRAINT uq_k UNIQUE (k, old_name);\n"
        "ALTER TABLE t ADD CONSTRAINT ck CHECK (k > 0 AND old_name < (10 + 5));\n"
        "ALTER TABLE t ADD (extra1 VARCHAR2(5) DEFAULT 'a' NOT NULL, extra2 DATE);\n"
        "ALTER TABLE t ADD extra3 NUMBER(5,1);\n"
        "ALTER TABLE t RENAME COLUMN old_name TO new_name;\n"
        "ALTER TABLE t DROP COLUMN gone;\n"
    )
    table = result.schema.tables["T"]
    assert [c.name for c in table.columns] == ["ID", "K", "NEW_NAME", "EXTRA1", "EXTRA2", "EXTRA3"]
    assert table.primary_key is not None and table.primary_key.name == "PK_T"
    assert [(f.name, f.columns, f.parent_table) for f in table.foreign_keys] == [("FK_K", ("K",), "OTHER")]
    assert [(u.name, u.columns) for u in table.unique] == [("UQ_K", ("K", "NEW_NAME"))]
    assert [(c.name, c.condition) for c in table.checks] == [("CK", "k > 0 AND old_name < (10 + 5)")]
    extra = {c.name: c for c in table.columns}
    assert (extra["EXTRA1"].nullable, extra["EXTRA1"].default, extra["EXTRA3"].type) == (False, "'a'", "NUMBER(5,1)")
    assert result.ignored == {}


def test_dropping_a_column_drops_the_keys_that_hold_it_and_dropping_a_constraint_removes_it() -> None:
    result = run(
        "CREATE TABLE t (a NUMBER, b NUMBER, c NUMBER, CONSTRAINT pk PRIMARY KEY (a), CONSTRAINT u UNIQUE (b),"
        " CONSTRAINT fk FOREIGN KEY (c) REFERENCES p (x), CONSTRAINT ck CHECK (c > 0));\n"
        "ALTER TABLE t DROP CONSTRAINT ck;\nALTER TABLE t DROP COLUMN a;\nALTER TABLE t DROP COLUMN (b);\n"
    )
    table = result.schema.tables["T"]
    assert [c.name for c in table.columns] == ["C"]
    assert (table.primary_key, table.unique, table.checks) == (None, (), ())
    assert [f.name for f in table.foreign_keys] == ["FK"]
    again = run("CREATE TABLE t (a NUMBER, CONSTRAINT pk PRIMARY KEY (a));\nALTER TABLE t DROP PRIMARY KEY;\n")
    assert again.schema.tables["T"].primary_key is None


def test_alter_table_actions_it_does_not_apply_are_counted_and_never_lost_silently() -> None:
    result = run(
        "CREATE TABLE t (a NUMBER);\nALTER TABLE t MODIFY (a NUMBER(5));\nALTER TABLE t RENAME TO t2;\n"
        "ALTER TABLE missing ADD b NUMBER;\n"
    )
    assert result.ignored == {"ALTER TABLE": 1, "ALTER TABLE MODIFY": 1, "ALTER TABLE RENAME": 1}
    assert [c.name for c in result.schema.tables["T"].columns] == ["A"]


def test_sql_server_and_postgresql_alter_forms() -> None:
    result = run(
        "CREATE TABLE [dbo].[T] ([a] int, [b] int);\nGO\n"
        "ALTER TABLE [dbo].[T] WITH CHECK ADD CONSTRAINT [FK_B] FOREIGN KEY ([b]) REFERENCES [dbo].[P] ([id]);\nGO\n"
        "ALTER TABLE [dbo].[T] ADD [c] int, [d] int;\nGO\n"
        "ALTER TABLE pg ADD COLUMN IF NOT EXISTS z int, DROP COLUMN IF EXISTS y;\n"
    )
    table = result.schema.tables["T"]
    assert (table.schema, [c.name for c in table.columns]) == ("DBO", ["A", "B", "C", "D"])
    assert [(f.name, f.parent_table, f.parent_columns) for f in table.foreign_keys] == [("FK_B", "P", ("ID",))]
    assert result.ignored == {"ALTER TABLE": 1}


def test_a_table_declared_under_two_schemas_is_one_table_and_one_collision_and_no_duplicate() -> None:
    result = run("CREATE TABLE OFAPP.CLIENTI (a NUMBER);\nCREATE TABLE OFOWNER.CLIENTI (b NUMBER);\n")
    assert list(result.schema.tables) == ["CLIENTI"]
    assert result.schema.collisions == [{"name": "CLIENTI", "schemas": ["OFAPP", "OFOWNER"]}]
    assert result.schema.duplicates == []
    assert result.schema.tables["CLIENTI"].schema == "OFOWNER" and result.schema.tables["CLIENTI"].columns[0].name == "B"


def test_a_quoted_name_that_differs_in_case_collides_with_the_plain_one() -> None:
    result = run('CREATE TABLE "Clienti" (a NUMBER);\nCREATE TABLE CLIENTI (a NUMBER);\n')
    assert list(result.schema.tables) == ["CLIENTI"]
    assert result.schema.collisions == [{"name": "CLIENTI", "schemas": ["", ""]}]
    assert run('CREATE TABLE "CLIENTI" (a NUMBER);\nCREATE TABLE clienti (a NUMBER);\n').schema.collisions == []


def test_a_repeated_create_wins_and_is_listed_as_a_duplicate() -> None:
    files = [
        DdlFile("r", "a.sql", "CREATE TABLE T (old_col NUMBER);\n", "code"),
        DdlFile("r", "b.sql", "\n\nCREATE TABLE T (new_col NUMBER);\nCREATE TABLE U (x NUMBER);\n", "code"),
    ]
    result = parse_ddl(files)
    assert [c.name for c in result.schema.tables["T"].columns] == ["NEW_COL"]
    assert result.schema.tables["T"].path == "b.sql" and result.schema.tables["T"].line == 3
    assert result.schema.duplicates == [{"name": "T", "repo": "r", "path": "b.sql", "line": 3}]
    assert result.schema.collisions == []


def test_a_create_after_a_drop_is_not_a_duplicate() -> None:
    result = run("CREATE TABLE T (a NUMBER);\nDROP TABLE T;\nCREATE TABLE T (b NUMBER);\n")
    assert result.schema.duplicates == [] and [c.name for c in result.schema.tables["T"].columns] == ["B"]
    assert run("CREATE TABLE T (a NUMBER);\nDROP TABLE IF EXISTS T CASCADE CONSTRAINTS;\n").schema.tables == {}


def test_a_comment_with_an_email_leaves_a_placeholder_and_a_default_or_check_too() -> None:
    result = run(
        "CREATE TABLE T (a VARCHAR2(80) DEFAULT 'boss@example.com', b NUMBER CHECK (b <> 7 OR a = 'x@example.org'));\n"
        "COMMENT ON TABLE T IS 'ask mario.rossi@example.com';\nCOMMENT ON COLUMN T.b IS 'see x@example.net';\n"
    )
    table = result.schema.tables["T"]
    shown = repr(result)
    assert "example." not in shown
    assert table.comment is not None and "‹EMAIL#1›" in table.comment
    assert table.columns[0].default is not None and "‹EMAIL#1›" in table.columns[0].default
    assert table.checks[0].condition.startswith("b <> 7 OR a = ") and "‹EMAIL#1›" in table.checks[0].condition
    assert table.columns[1].comment is not None and "‹EMAIL#1›" in table.columns[1].comment


def test_a_database_link_keeps_its_name_and_never_its_password() -> None:
    result = run(
        "CREATE PUBLIC DATABASE LINK remote_one CONNECT TO scott IDENTIFIED BY pw USING 'tns_x';\n"
        "CREATE DATABASE LINK sales.world CONNECT TO u IDENTIFIED BY \"p;w\" USING 'y';\nCREATE TABLE T (a NUMBER);\n"
    )
    assert result.schema.links == ("REMOTE_ONE", "SALES.WORLD") and list(result.schema.tables) == ["T"]
    shown = repr(result)
    assert "pw" not in shown and "scott" not in shown.lower() and "p;w" not in shown and "tns_x" not in shown


def test_a_view_has_its_base_tables_in_order_without_duplicates_ctes_or_commented_names() -> None:
    result = run(
        "CREATE OR REPLACE FORCE VIEW v_orders (a, b) AS\n"
        "  WITH recent AS (SELECT * FROM orders), other AS (SELECT 1 FROM lines)\n"
        "  SELECT r.a, c.b -- read from STDIN\n  FROM recent r JOIN customers c ON c.id = r.cust JOIN other o ON 1 = 1\n"
        "  WHERE EXISTS (SELECT 1 FROM orders)\n  AND note = 'FROM hidden_table';\n"
        "CREATE VIEW plain AS SELECT * FROM only_one;\nCREATE MATERIALIZED VIEW mv BUILD IMMEDIATE AS SELECT x FROM base_t;\n"
    )
    assert result.schema.views == {"MV": ("BASE_T",), "PLAIN": ("ONLY_ONE",), "V_ORDERS": ("ORDERS", "LINES", "CUSTOMERS")}
    view = result.schema.tables["V_ORDERS"]
    assert (view.kind, view.columns, view.line) == ("view", (), 1)
    assert result.schema.tables["MV"].kind == "view"
    assert "STDIN" not in repr(result.schema.views) and "HIDDEN_TABLE" not in repr(result.schema.views)


def test_a_table_name_that_sql_uses_treats_as_a_word_is_not_a_base_table() -> None:
    assert run("CREATE VIEW v AS SELECT x FROM it JOIN real_t ON 1 = 1;").schema.views == {"V": ("REAL_T",)}


def test_synonyms_sequences_and_their_drops() -> None:
    result = run(
        "CREATE PUBLIC SYNONYM clienti_syn FOR ofowner.clienti;\nCREATE SYNONYM r FOR t@lnk;\n"
        "CREATE SEQUENCE s1 START WITH 1;\nCREATE SEQUENCE ofowner.s2;\nDROP SEQUENCE s1;\nDROP PUBLIC SYNONYM r;\n"
    )
    assert result.schema.synonyms == (("CLIENTI_SYN", "CLIENTI"),) and result.schema.sequences == ("S2",)


def test_an_index_expression_is_kept_as_text_and_an_index_on_a_missing_column_is_ignored() -> None:
    result = run(
        "CREATE TABLE t (a NUMBER, b VARCHAR2(5), c NUMBER);\n"
        "CREATE INDEX i_expr ON t (UPPER(b), a DESC);\nCREATE BITMAP INDEX i_bm ON t (c);\n"
        "CREATE INDEX i_gone ON t (c);\nCREATE INDEX i_missing ON t (nope);\nCREATE INDEX i_no_table ON nowhere (a);\n"
        "ALTER TABLE t DROP COLUMN c;\nCREATE INDEX ON t USING gin (b);\n"
    )
    table = result.schema.tables["T"]
    assert [(i.name, i.columns, i.unique) for i in table.indexes] == [("I_EXPR", ("UPPER(b)", "A"), False), (None, ("B",), False)]
    assert result.ignored == {"CREATE INDEX": 4}


def test_drop_index_removes_it_and_an_unknown_one_is_counted() -> None:
    result = run("CREATE TABLE t (a NUMBER);\nCREATE INDEX i1 ON t (a);\nDROP INDEX i1;\nDROP INDEX nothing;\n")
    assert result.schema.tables["T"].indexes == () and result.ignored == {"DROP INDEX": 1}


def test_a_comment_or_a_grant_on_an_object_that_is_not_a_table_never_creates_one() -> None:
    result = run(
        "COMMENT ON TABLE ghost IS 'x';\nCOMMENT ON COLUMN ghost.c IS 'x';\nGRANT SELECT ON ghost TO u;\n"
        "GRANT EXECUTE ON some_pkg TO u;\nGRANT CREATE SESSION TO u;\nGRANT SELECT ON DIRECTORY d TO u;\n"
        "CREATE TABLE real_t (a NUMBER);\nCOMMENT ON COLUMN real_t.nope IS 'x';\nREVOKE SELECT ON real_t FROM u;\n"
    )
    assert list(result.schema.tables) == ["REAL_T"]
    assert result.ignored == {"COMMENT": 3, "GRANT": 4, "REVOKE": 1}


def test_grants_merge_per_grantee_without_repeating_a_privilege() -> None:
    result = run(
        "CREATE TABLE t (a NUMBER);\nGRANT SELECT, INSERT ON t TO u1, u2;\nGRANT INSERT, DELETE ON TABLE ofowner.t TO u1 WITH GRANT OPTION;\n"
        "GRANT UPDATE (a) ON t TO PUBLIC;\n"
    )
    assert [(g.grantee, g.privileges) for g in result.schema.tables["T"].grants] == [
        ("PUBLIC", ("UPDATE",)), ("U1", ("SELECT", "INSERT", "DELETE")), ("U2", ("SELECT", "INSERT")),
    ]


def test_column_forms_types_defaults_and_inline_constraints() -> None:
    result = run(
        "CREATE GLOBAL TEMPORARY TABLE t (\n"
        "  a NUMBER GENERATED ALWAYS AS IDENTITY,\n  b VARCHAR2(80 CHAR) DEFAULT NULL,\n  c TIMESTAMP(6) WITH TIME ZONE NOT NULL,\n"
        "  d DOUBLE PRECISION DEFAULT f(1, 2) NOT NULL,\n  e NUMBER GENERATED ALWAYS AS (a * 2) VIRTUAL,\n"
        "  f INTERVAL DAY(2) TO SECOND(6) DEFAULT ON NULL 'x' NOT NULL,\n  g my_schema.my_type NULL UNIQUE,\n"
        "  h NUMBER CONSTRAINT nn NOT NULL ENABLE,\n  \"Mixed Case\" CHAR(1)\n) ON COMMIT DELETE ROWS;"
    )
    table = result.schema.tables["T"]
    by = {c.name: c for c in table.columns}
    assert [(c.name, c.type) for c in table.columns] == [
        ("A", "NUMBER"), ("B", "VARCHAR2(80 CHAR)"), ("C", "TIMESTAMP(6) WITH TIME ZONE"), ("D", "DOUBLE PRECISION"),
        ("E", "NUMBER"), ("F", "INTERVAL DAY(2) TO SECOND(6)"), ("G", "MY_SCHEMA.MY_TYPE"), ("H", "NUMBER"), ("MIXED CASE", "CHAR(1)"),
    ]
    assert (by["B"].default, by["B"].nullable) == ("NULL", True)
    assert (by["D"].default, by["D"].nullable) == ("f(1, 2)", False)
    assert (by["F"].default, by["F"].nullable, by["H"].nullable, by["G"].nullable) == ("'x'", False, False, True)
    assert [u.columns for u in table.unique] == [("G",)]


def test_a_create_table_as_select_and_a_table_without_a_body_have_no_columns() -> None:
    result = run("CREATE TABLE copy AS SELECT * FROM src;\nCREATE TABLE copy2 (a, b) AS SELECT 1, 2 FROM dual;\nCREATE TABLE typed OF some_type;\n")
    assert sorted(result.schema.tables) == ["COPY", "COPY2", "TYPED"]
    assert all(t.columns == () for t in result.schema.tables.values())


def test_a_data_file_contributes_only_its_insert_counts() -> None:
    data = DdlFile(
        "r", "db/data/seed.sql",
        "CREATE TABLE T (a NUMBER);\nALTER TABLE T ADD b NUMBER;\nDROP TABLE T;\n"
        "INSERT INTO T (a) VALUES (1);\n  insert\n into\n ofowner.t(a) values ('x');\nINSERT ALL INTO u (a) VALUES (1) INTO u (a) VALUES (2) SELECT 1 FROM dual;\n"
        "-- insert into t values (1);\nSELECT 'insert into t values (1);' FROM dual;\nCOMMIT;\n",
        "data",
    )
    result = parse_ddl([data, DdlFile("r", "ddl.sql", "CREATE TABLE T (a NUMBER);\n", "code")])
    assert result.schema.tables["T"].seed_rows == 2 and result.seed_counts == {"T": 2, "U": 1}
    assert result.ignored == {"CREATE TABLE": 1, "ALTER TABLE": 1, "DROP TABLE": 1}
    assert result.statements == [] and result.problems == []


def test_a_data_file_with_a_ddl_table_declares_no_table() -> None:
    result = parse_ddl([DdlFile("r", "db/data/schema.sql", "CREATE TABLE T (a NUMBER);\n", "data")])
    assert result.schema.tables == {} and result.ignored == {"CREATE TABLE": 1}


def test_a_problem_in_a_data_file_is_counted_in_ignored_and_not_listed() -> None:
    data = DdlFile("r", "seed.sql", "CREATE PACKAGE P AS\n  x NUMBER;\nEND;\n", "data")
    result = parse_ddl([data])
    assert result.problems == [] and result.statements == []
    assert result.ignored == {"CREATE PACKAGE": 1, "PROBLEM: unterminated PL/SQL unit": 1}


def test_an_insert_in_a_ddl_file_is_ignored_and_not_a_seed() -> None:
    result = run("CREATE TABLE T (a NUMBER);\nINSERT INTO T VALUES (1);\nCOMMIT;\n")
    assert result.schema.tables["T"].seed_rows == 0 and result.ignored == {"COMMIT": 1, "INSERT": 1}


def test_units_are_the_input_of_the_routine_reader_and_unread_bodies_are_problems() -> None:
    text = (
        "CREATE TABLE t (a NUMBER);\n"
        "CREATE OR REPLACE PACKAGE pkg AS\n  PROCEDURE p;\nEND pkg;\n/\n"
        "CREATE FUNCTION pg() RETURNS int AS $$ BEGIN RETURN 1; END; $$ LANGUAGE plpgsql;\n"
        "CREATE PROCEDURE [dbo].[tp] AS SELECT 1\nGO\nCREATE TABLE u (b NUMBER);\n"
    )
    result = run(text)
    assert sorted(result.schema.tables) == ["T", "U"]
    assert [stmt.keyword for _, stmt in result.statements] == ["CREATE PACKAGE"]
    assert [(p.line, p.reason) for _, p in result.problems] == [(6, "PL/pgSQL body not read"), (7, "T-SQL body not read")]


def test_an_unterminated_package_is_a_problem_on_its_create_and_the_unit_is_still_listed() -> None:
    result = run("CREATE TABLE t (a NUMBER);\nCREATE PACKAGE BODY p AS\n  x NUMBER;\nEND p;\n")
    assert [(p.line, p.reason) for _, p in result.problems] == [(2, "unterminated PL/SQL unit")]
    assert [stmt.keyword for _, stmt in result.statements] == ["CREATE PACKAGE BODY"]
    assert list(result.schema.tables) == ["T"]


def test_the_comment_block_is_the_run_of_comment_lines_right_above_the_create() -> None:
    result = run("-- header\n\n-- one\n--two\nCREATE TABLE A (x NUMBER);\n\n-- gap\n\nCREATE TABLE B (x NUMBER);\n-- below\nCREATE TABLE C (x NUMBER);\n")
    assert result.comment_blocks == {"A": ("-- one\n--two", 3), "C": ("-- below", 10)}


def test_files_replay_in_order_of_repo_and_path_not_of_the_argument() -> None:
    first = DdlFile("r", "10_create.sql", "CREATE TABLE T (a NUMBER);\n", "code")
    second = DdlFile("r", "20_alter.sql", "ALTER TABLE T ADD b NUMBER;\n", "code")
    assert parse_ddl([second, first]) == parse_ddl([first, second])
    assert [c.name for c in parse_ddl([second, first]).schema.tables["T"].columns] == ["A", "B"]
    assert parse_ddl([DdlFile("r", "10_alter.sql", "ALTER TABLE T ADD b NUMBER;\n", "code"), DdlFile("r", "20_create.sql", "CREATE TABLE T (a NUMBER);\n", "code")]).ignored == {"ALTER TABLE": 1}


def test_a_crlf_script_normalized_gives_the_same_schema_as_its_lf_twin() -> None:
    lf = "-- c\nCREATE TABLE T (\n  a NUMBER,\n  b DATE\n);\nCOMMENT ON TABLE T IS 'x';\n"
    crlf = normalize_text(lf.replace("\n", "\r\n").encode("utf-8"))
    assert run(crlf) == run(lf)


def test_a_form_feed_and_a_line_separator_in_a_comment_do_not_move_the_lines() -> None:
    result = run("-- a\x0c page   break\nCREATE TABLE T (\n  a NUMBER,\n  b NUMBER\n);\n")
    table = result.schema.tables["T"]
    assert (table.line, [c.line for c in table.columns]) == (2, [3, 4])


def test_normalize_name_is_reexported_by_the_ddl_module() -> None:
    assert normalize_name('"ofapp".[Clienti]') == ("OFAPP", "CLIENTI")


def test_an_empty_input_is_an_empty_schema() -> None:
    result = parse_ddl([])
    assert (result.schema.tables, result.statements, result.problems, result.ignored, result.comment_blocks) == ({}, [], [], {}, {})
    assert result.schema.sequences == () and result.schema.collisions == []


# ---------------------------------------------------------------------------
# fix round 1
# ---------------------------------------------------------------------------


def test_show_errors_between_a_package_and_a_table_loses_neither() -> None:
    result = run(
        "CREATE OR REPLACE PACKAGE BODY p AS\n  x NUMBER;\nEND p;\n/\nSHOW ERRORS\nCREATE TABLE t (x NUMBER);\n"
    )
    assert list(result.schema.tables) == ["T"] and result.problems == []
    assert [stmt.keyword for _, stmt in result.statements] == ["CREATE PACKAGE BODY"]
    assert result.ignored == {}


def test_comments_never_reach_the_text_of_a_check_a_default_or_an_index_expression() -> None:
    result = run(
        "CREATE TABLE t (\n"
        "  status VARCHAR2(2) DEFAULT 'A' /* default note */ NOT NULL,\n"
        "  kind VARCHAR2(5) DEFAULT 1 /* one */ + 2 -- why\n    NOT NULL,\n"
        "  tag VARCHAR2(9) DEFAULT 'x -- not a comment',\n"
        "  CONSTRAINT ck CHECK (status IN ('A', -- active\n"
        "                                  'B', /* blocked */\n"
        "                                  'C'))\n);\n"
        "CREATE INDEX i_expr ON t (UPPER(kind /* c */), -- c2\n   LOWER(/* d */ tag), status);\n"
    )
    table = result.schema.tables["T"]
    assert table.checks[0].condition == "status IN ('A', 'B', 'C')"
    assert [c.default for c in table.columns] == ["'A'", "1 + 2", "'x -- not a comment'"]
    assert table.indexes[0].columns == ("UPPER(kind)", "LOWER(tag)", "STATUS")
    shown = repr(result)
    for leak in ("active", "blocked", "default note", "why", "c2"):
        assert leak not in shown


def test_begin_that_opens_no_block_is_not_a_unit_of_the_result() -> None:
    result = run("BEGIN;\nCREATE TABLE t (x int);\nCOMMIT;\nBEGIN TRANSACTION;\n")
    assert result.statements == [] and list(result.schema.tables) == ["T"]
    assert result.ignored == {"BEGIN": 2, "COMMIT": 1}


def test_postgresql_types_and_triggers_keep_the_tables_after_them_and_are_not_units() -> None:
    result = run(
        "CREATE TYPE mood AS ENUM ('sad', 'ok');\nCREATE TABLE a (x int);\n"
        "CREATE TRIGGER trg BEFORE INSERT ON a FOR EACH ROW EXECUTE FUNCTION f();\nCREATE TABLE b (y int);\n"
    )
    assert sorted(result.schema.tables) == ["A", "B"] and result.statements == [] and result.problems == []
    assert result.ignored == {"CREATE TRIGGER": 1, "CREATE TYPE": 1}


def test_two_oracle_directives_in_two_packages_keep_the_table_between_them() -> None:
    result = run(
        "CREATE OR REPLACE PACKAGE BODY a AS\n  FUNCTION f RETURN VARCHAR2 IS BEGIN RETURN $$PLSQL_UNIT; END;\nEND a;\n/\n"
        "CREATE TABLE t_after (x NUMBER);\n"
        "CREATE OR REPLACE PACKAGE BODY b AS\n  FUNCTION g RETURN NUMBER IS BEGIN RETURN $$PLSQL_LINE; END;\nEND b;\n/\n"
        "CREATE TABLE t_last (y NUMBER);\n"
    )
    assert sorted(result.schema.tables) == ["T_AFTER", "T_LAST"] and result.problems == []
    assert [stmt.start_line for _, stmt in result.statements] == [1, 6]


def test_a_statement_that_starts_with_a_literal_is_counted_under_a_printable_key() -> None:
    assert run("'stray';\nCREATE TABLE t (x int);\n").ignored == {"LITERAL": 1}


def test_postgresql_triggers_with_is_in_their_when_clause_keep_the_table_after_them() -> None:
    result = run(
        "CREATE TRIGGER t1 BEFORE UPDATE ON a FOR EACH ROW WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION f();\n"
        "CREATE TABLE a (x int);\n"
        "CREATE TRIGGER t2 BEFORE UPDATE ON a FOR EACH ROW WHEN (NEW.x IS NOT NULL) EXECUTE FUNCTION f();\n"
        "CREATE TABLE b (y int);\n"
    )
    assert sorted(result.schema.tables) == ["A", "B"] and result.statements == [] and result.problems == []
    assert result.ignored == {"CREATE TRIGGER": 2}


def test_a_postgresql_body_with_a_slash_on_its_own_line_keeps_the_table_after_it() -> None:
    result = run(
        "CREATE FUNCTION half(x int) RETURNS int AS $$\nBEGIN\n  RETURN x\n/\n  2;\nEND\n$$ LANGUAGE plpgsql;\n"
        "CREATE TABLE after_it (x int);\n"
    )
    assert list(result.schema.tables) == ["AFTER_IT"] and result.statements == []
    assert [(f.path, problem) for f, problem in result.problems] == [("f00.sql", Problem(1, "PL/pgSQL body not read"))]


def test_shell_types_keep_the_tables_after_them_and_are_not_units() -> None:
    result = run("CREATE TYPE box;\nCREATE TABLE a (x int);\nCREATE TYPE n (INPUT = n_in, OUTPUT = n_out);\nCREATE TABLE b (y int);\n")
    assert sorted(result.schema.tables) == ["A", "B"] and result.statements == [] and result.problems == []
    assert result.ignored == {"CREATE TYPE": 2}
