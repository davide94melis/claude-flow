"""Plan 04a, Task 6 - ``db_sql``: the SQL lexicon (masking, statement splitting, tokens, names).

The demo files are read through ``spans.normalize_text``, as the production code reads every file.
"""
from __future__ import annotations

import time
from collections import Counter
from pathlib import Path

import pytest

from sdlc_asis import db_sql, lexing
from sdlc_asis.db_sql import (
    Problem,
    Statement,
    Token,
    body_not_read,
    free_text,
    header_length,
    mask_sql,
    match_paren,
    normalize_name,
    raw_text,
    read_qname,
    skip_if_exists,
    split_statements,
    split_top_level,
    tokenize,
    tokens,
)
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DB = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "code" / "db"
DDL_FILE = DB / "ddl" / "01_tabelle.sql"
PACKAGE_FILE = DB / "plsql" / "pkg_fatturazione.sql"
SEED_FILES = (DB / "seed" / "01_stati_ordine.sql", DB / "seed" / "02_clienti.sql")


def demo(path: Path) -> str:
    return normalize_text(path.read_bytes())


def split(text: str) -> list[Statement]:
    return split_statements(text)[0]


def keywords(text: str) -> list[str]:
    return [stmt.keyword for stmt in split(text)]


# ---------------------------------------------------------------------------
# mask_sql
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", [DDL_FILE, PACKAGE_FILE, *SEED_FILES], ids=lambda p: p.name)
def test_mask_sql_equals_lexing_mask_on_the_demo_files(path: Path) -> None:
    text = demo(path)
    assert mask_sql(text) == lexing.mask(text, "sql")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "SELECT 1 FROM DUAL; -- fine\nSELECT 'a;b' FROM T /* x */;",
        "x := q'[it's ; -- /* ]' || nq'#a'b#' || 'it''s';",
        "/* never closed",
        "'never closed",
        "a -- b\n-- c\nd\n",
    ],
)
def test_mask_sql_equals_lexing_mask_without_the_new_constructs(text: str) -> None:
    assert mask_sql(text) == lexing.mask(text, "sql")


def test_mask_sql_blanks_comments_and_literals_and_keeps_the_layout() -> None:
    text = "SELECT 'a' -- note\nFROM T /* c\nd */ WHERE x = q'[y]';\n"
    masked = mask_sql(text)
    assert len(masked) == len(text)
    assert [i for i, c in enumerate(masked) if c == "\n"] == [i for i, c in enumerate(text) if c == "\n"]
    assert "a" not in masked.replace("FROM", "").replace("WHERE", "").replace("SELECT", "")
    assert masked.split("\n")[0].strip() == "SELECT"


def test_mask_sql_keeps_the_quoted_identifiers_and_does_not_open_a_literal_on_their_apostrophe() -> None:
    text = 'SELECT "it\'s" FROM [it\'s] WHERE x = \'a\'; SELECT 2;'
    masked = mask_sql(text)
    assert '"it\'s"' in masked and "[it's]" in masked
    assert masked.endswith("SELECT 2;")  # lexing.mask would have blanked the rest of the text
    assert lexing.mask(text, "sql") != masked


def test_mask_sql_blanks_a_dollar_quoted_body_but_not_a_name_with_a_dollar() -> None:
    text = "CREATE FUNCTION f() AS $body$ it's ; -- x $body$ LANGUAGE sql;\nSELECT * FROM V$SESSION WHERE SYS_NC0001$ = 1;\n"
    masked = mask_sql(text)
    assert "it's" not in masked and "$body$" not in masked
    assert "V$SESSION" in masked and "SYS_NC0001$" in masked
    assert len(masked) == len(text)


def test_mask_sql_blanks_a_prompt_or_rem_line_with_an_apostrophe() -> None:
    text = "PROMPT Creo l'ordine\nREM nota dell'anagrafica\n  rem  altro l'ordine\nCREATE TABLE T (X NUMBER);\n"
    masked = mask_sql(text)
    assert "CREATE TABLE T (X NUMBER);" in masked
    assert "l'ordine" not in masked and "dell'anagrafica" not in masked
    assert lexing.mask(text, "sql").count("CREATE TABLE") == 0  # the reason the module has its own scanner


def test_a_prompt_or_rem_line_does_not_swallow_the_next_create_table() -> None:
    text = "PROMPT Creo l'ordine\nCREATE TABLE T (X NUMBER);\nREM dell'altro\nCREATE TABLE U (Y NUMBER);\n"
    assert keywords(text) == ["CREATE TABLE", "CREATE TABLE"]


def test_remarks_and_prompts_as_names_are_not_comments() -> None:
    assert mask_sql("SELECT remarks, prompted FROM T;") == "SELECT remarks, prompted FROM T;"


def test_an_unclosed_quoted_identifier_is_not_one_and_masks_nothing_after_it() -> None:
    text = 'SELECT "oops FROM T;\nSELECT 2;\n'
    assert mask_sql(text) == text


# ---------------------------------------------------------------------------
# split_statements: the demo
# ---------------------------------------------------------------------------


def test_the_demo_ddl_is_52_statements_with_the_lines_of_their_first_character() -> None:
    statements, problems = split_statements(demo(DDL_FILE))
    assert problems == []
    assert Counter(stmt.keyword for stmt in statements) == {
        "CREATE TABLE": 9, "CREATE SEQUENCE": 7, "CREATE INDEX": 12, "COMMENT": 11, "GRANT": 13,
    }
    tables = {stmt.text.split()[2]: (stmt.start_line, stmt.end_line) for stmt in statements if stmt.keyword == "CREATE TABLE"}
    assert tables == {
        "CLIENTI": (26, 45), "ARTICOLI": (50, 62), "STATI_ORDINE": (67, 73), "ORDINI": (79, 91),
        "RIGHE_ORDINE": (93, 102), "FATTURE": (108, 122), "RIGHE_FATTURA": (124, 136),
        "AUDIT_EVENTI": (141, 150), "ORD_STORICO_2009": (155, 164),
    }


def test_a_statement_starts_at_its_first_character_not_at_the_comment_above_it() -> None:
    first = split(demo(DDL_FILE))[0]
    assert first.text.startswith("CREATE TABLE CLIENTI (") and first.start_line == 26
    assert first.text.endswith(")") and not first.text.endswith(";")


def test_the_demo_package_is_two_units_closed_by_a_slash_and_a_grant() -> None:
    statements, problems = split_statements(demo(PACKAGE_FILE))
    assert problems == []
    assert [(s.keyword, s.start_line, s.end_line) for s in statements] == [
        ("CREATE PACKAGE", 19, 33), ("CREATE PACKAGE BODY", 36, 141), ("GRANT", 144, 144),
    ]
    assert statements[0].text.endswith("END PKG_FATTURAZIONE;")
    assert "SCRIVI_AUDIT" in statements[1].text and "AUDIT_EVENTI" in statements[1].text


def test_the_commented_manual_test_of_the_package_is_not_a_statement() -> None:
    assert keywords(demo(PACKAGE_FILE)) == ["CREATE PACKAGE", "CREATE PACKAGE BODY", "GRANT"]


def test_the_demo_seed_files_are_inserts_and_a_commit() -> None:
    counts = [Counter(stmt.keyword for stmt in split(demo(path))) for path in SEED_FILES]
    assert counts == [{"INSERT": 5, "COMMIT": 1}, {"INSERT": 26, "COMMIT": 1}]


# ---------------------------------------------------------------------------
# split_statements: lexical traps
# ---------------------------------------------------------------------------


def test_a_semicolon_a_comment_and_a_slash_inside_literals_do_not_split_the_statement() -> None:
    text = (
        "INSERT INTO T VALUES ('a;b', 'c -- d', '/* e', q'[f; g -- h ']', nq'#i;j#', 'it''s;');\n"
        "SELECT 1;\n"
    )
    statements = split(text)
    assert [s.keyword for s in statements] == ["INSERT", "SELECT"]
    assert statements[0].text.endswith("'it''s;')")
    assert statements[0].end_line == 1 and statements[1].start_line == 2


def test_a_statement_that_ends_with_a_literal_keeps_it() -> None:
    statement = split("COMMENT ON TABLE T IS 'last words'; -- c\n")[0]
    assert statement.text == "COMMENT ON TABLE T IS 'last words'"


def test_trailing_comments_are_not_part_of_the_statement() -> None:
    statement = split("SELECT 1 -- one\n  /* two */ ;\n")[0]
    assert statement.text == "SELECT 1"
    assert statement.end_line == 2


def test_a_semicolon_in_a_quoted_identifier_does_not_split() -> None:
    statements = split('CREATE TABLE "a;b" (x NUMBER);\nCREATE TABLE [c;d] (y NUMBER);\n')
    assert [s.keyword for s in statements] == ["CREATE TABLE", "CREATE TABLE"]
    assert '"a;b"' in statements[0].text and "[c;d]" in statements[1].text


def test_lines_follow_the_text_count_rule_even_with_a_form_feed_and_a_line_separator() -> None:
    text = "-- page\x0c break  here\nCREATE TABLE A (x NUMBER);\n/* a\x0b\x85b */\nCREATE TABLE B (y NUMBER);\n"
    first, second = split(text)
    assert (first.start_line, second.start_line) == (2, 4)
    assert text.splitlines()[1] != "CREATE TABLE A (x NUMBER);"  # splitlines() would have moved the lines


def test_a_crlf_text_normalized_gives_the_lines_of_its_lf_twin() -> None:
    lf = "-- c\nCREATE TABLE A (\n  x NUMBER\n);\n\nCREATE TABLE B (y NUMBER);\n"
    crlf = normalize_text(lf.replace("\n", "\r\n").encode("utf-8"))
    assert split_statements(crlf) == split_statements(lf)


def test_a_statement_without_a_terminator_at_the_end_of_the_text_is_returned() -> None:
    statement = split("SELECT 1;\nSELECT 2 FROM T")[1]
    assert (statement.text, statement.start_line, statement.end_line) == ("SELECT 2 FROM T", 2, 2)


def test_empty_and_comment_only_texts_have_no_statements() -> None:
    assert split_statements("") == ([], [])
    assert split_statements("-- only\n/* comments */\n\n") == ([], [])


# ---------------------------------------------------------------------------
# split_statements: units, SQL*Plus, other dialects
# ---------------------------------------------------------------------------


def test_a_package_without_the_final_slash_is_a_problem_on_the_line_of_its_create_and_is_still_returned() -> None:
    text = "CREATE TABLE T (x NUMBER);\n\nCREATE OR REPLACE PACKAGE P AS\n  PROCEDURE R;\nEND P;\n"
    statements, problems = split_statements(text)
    assert problems == [Problem(3, "unterminated PL/SQL unit")]
    assert [s.keyword for s in statements] == ["CREATE TABLE", "CREATE PACKAGE"]
    assert statements[1].text.endswith("END P;") and statements[1].start_line == 3


def test_a_unit_holds_semicolons_and_ends_at_the_slash_line_or_go() -> None:
    text = (
        "CREATE PROCEDURE P IS BEGIN NULL; END;\n/\n"
        "CREATE OR REPLACE EDITIONABLE FUNCTION F RETURN NUMBER IS BEGIN RETURN 1; END;\n  /  \n"
        "CREATE TYPE BODY T AS END;\n/\nDECLARE x NUMBER; BEGIN x := 1; END;\n/\nBEGIN NULL; END;\n/\n"
    )
    statements, problems = split_statements(text)
    assert problems == []
    assert [s.keyword for s in statements] == [
        "CREATE PROCEDURE", "CREATE FUNCTION", "CREATE TYPE BODY", "DECLARE", "BEGIN",
    ]
    assert statements[0].text == "CREATE PROCEDURE P IS BEGIN NULL; END;" and statements[0].end_line == 1


def test_a_slash_inside_a_comment_or_a_literal_ends_no_unit() -> None:
    text = "CREATE PROCEDURE P IS\nBEGIN\n  /*\n/\n*/\n  x := '\n/\n';\nEND;\n/\nSELECT 1;\n"
    statements, problems = split_statements(text)
    assert problems == [] and [s.keyword for s in statements] == ["CREATE PROCEDURE", "SELECT"]
    assert statements[0].end_line == 9


def test_begin_followed_by_a_semicolon_or_a_transaction_word_is_an_ordinary_statement() -> None:
    text = "BEGIN;\nSELECT 1;\nCOMMIT;\nBEGIN TRANSACTION;\nBEGIN TRAN;\nBEGIN WORK;\nBEGIN ISOLATION LEVEL READ COMMITTED;\nSELECT 2;\n"
    statements, problems = split_statements(text)
    assert problems == []
    assert [s.keyword for s in statements] == ["BEGIN", "SELECT", "COMMIT", "BEGIN", "BEGIN", "BEGIN", "BEGIN", "SELECT"]
    assert statements[3].text == "BEGIN TRANSACTION" and statements[3].start_line == 4


def test_a_lone_slash_outside_a_unit_is_dropped_and_swallows_nothing() -> None:
    text = "SELECT 1 FROM DUAL;\n/\nCREATE TABLE T (x NUMBER);\n  /\nSELECT 2 FROM DUAL;\n"
    assert keywords(text) == ["SELECT", "CREATE TABLE", "SELECT"]


def test_a_plain_statement_may_end_at_a_slash_or_go_line_without_a_semicolon() -> None:
    text = "CREATE TABLE [dbo].[T] (\n  [x] int\n)\nGO\nCREATE TABLE [dbo].[U] ([y] int)\ngo\n"
    statements = split(text)
    assert [s.keyword for s in statements] == ["CREATE TABLE", "CREATE TABLE"]
    assert (statements[0].start_line, statements[0].end_line, statements[1].start_line) == (1, 3, 5)


def test_postgresql_function_with_a_dollar_body_is_one_statement_and_a_problem_and_the_table_after_it_stays() -> None:
    text = (
        "CREATE FUNCTION f() RETURNS int AS $$\nBEGIN\n  RETURN 1;\nEND;\n$$ LANGUAGE plpgsql;\n\n"
        "CREATE TABLE after_it (x int);\n"
    )
    statements, problems = split_statements(text)
    assert [s.keyword for s in statements] == ["CREATE FUNCTION", "CREATE TABLE"]
    assert problems == [Problem(1, "PL/pgSQL body not read")]
    assert statements[0].end_line == 5 and statements[1].start_line == 7
    assert body_not_read(problems) == frozenset({1})


def test_postgresql_function_with_a_tagged_or_quoted_body() -> None:
    text = (
        "CREATE OR REPLACE FUNCTION g() RETURNS int AS $fn$ SELECT 1; SELECT 2; $fn$ LANGUAGE sql;\n"
        "CREATE FUNCTION h() RETURNS int AS 'SELECT 1; SELECT 2;' LANGUAGE sql;\n"
        "CREATE TABLE after_it (x int);\n"
    )
    statements, problems = split_statements(text)
    assert [s.keyword for s in statements] == ["CREATE FUNCTION", "CREATE FUNCTION", "CREATE TABLE"]
    assert [p.reason for p in problems] == ["PL/pgSQL body not read"] * 2


def test_sql_server_procedure_ended_by_go_is_a_problem_and_the_table_after_it_stays() -> None:
    text = (
        "CREATE PROCEDURE [dbo].[p] AS\nBEGIN\n  SELECT 1;\n  SELECT 2;\nEND\nGO\n\n"
        "CREATE TABLE [dbo].[T] ([x] int);\nGO\n"
    )
    statements, problems = split_statements(text)
    assert [s.keyword for s in statements] == ["CREATE PROCEDURE", "CREATE TABLE"]
    assert problems == [Problem(1, "T-SQL body not read")]
    assert statements[0].end_line == 5 and statements[1].start_line == 8


def test_an_oracle_unit_with_a_dollar_inquiry_directive_is_not_taken_for_a_postgresql_body() -> None:
    text = "CREATE FUNCTION f RETURN NUMBER IS BEGIN RETURN $$PLSQL_LINE + $$PLSQL_LINE; END;\n/\nSELECT 1;\n"
    statements, problems = split_statements(text)
    assert problems == [] and [s.keyword for s in statements] == ["CREATE FUNCTION", "SELECT"]


def test_sqlplus_commands_are_skipped_by_line() -> None:
    text = (
        "SET DEFINE OFF\nSET SERVEROUTPUT ON;\nSPOOL out.log\nWHENEVER SQLERROR EXIT 1\nDEFINE x = 1\n"
        "EXEC dbms_stats.gather_schema_stats('X')\nEXECUTE p;\n@other.sql\n@@sub/more.sql\nCONNECT u/p@db\n"
        "CREATE TABLE T (x NUMBER);\nexec q\n"
    )
    statements, problems = split_statements(text)
    assert problems == [] and [(s.keyword, s.start_line) for s in statements] == [("CREATE TABLE", 11)]


def test_the_keyword_of_a_statement_is_its_composite_form() -> None:
    text = (
        "CREATE GLOBAL TEMPORARY TABLE t (x int);\nCREATE UNIQUE INDEX i ON t (x);\nCREATE OR REPLACE FORCE VIEW v AS SELECT 1 FROM t;\n"
        "CREATE MATERIALIZED VIEW m AS SELECT 1 FROM t;\nCREATE PUBLIC SYNONYM s FOR t;\nCREATE PUBLIC DATABASE LINK l USING 'x';\n"
        "ALTER TABLE t ADD y int;\nDROP TABLE t;\nDROP PUBLIC SYNONYM s;\nCOMMENT ON TABLE t IS 'c';\nGRANT SELECT ON t TO u;\n"
        "create or replace trigger trg before insert on t begin null; end;\n/\nalter session set nls_date_format = 'x';\n"
    )
    assert keywords(text) == [
        "CREATE TABLE", "CREATE INDEX", "CREATE VIEW", "CREATE MATERIALIZED VIEW", "CREATE SYNONYM",
        "CREATE DATABASE LINK", "ALTER TABLE", "DROP TABLE", "DROP SYNONYM", "COMMENT", "GRANT", "CREATE TRIGGER",
        "ALTER SESSION",
    ]


def test_header_length_counts_the_tokens_of_the_keyword() -> None:
    assert header_length(tokenize("CREATE OR REPLACE FORCE VIEW v AS SELECT 1")) == 5
    assert header_length(tokenize("CREATE TABLE t (x int)")) == 2
    assert header_length(tokenize("GRANT SELECT ON t TO u")) == 1
    assert header_length(tokenize("")) == 0


def test_statement_text_is_not_in_the_repr() -> None:
    statement = split("SELECT 'secret@example.com' FROM T;")[0]
    assert "secret" not in repr(statement) and "example.com" not in repr(split_statements("SELECT 'x@example.com';"))


# ---------------------------------------------------------------------------
# tokens
# ---------------------------------------------------------------------------


def test_tokens_kinds_values_and_the_lines_of_the_file() -> None:
    statement = split("\n\nCOMMENT ON COLUMN a.b IS 'it''s' -- c\n /* d\n */ ;")[0]
    toks = tokens(statement)
    assert [(t.kind, t.value, t.line) for t in toks] == [
        ("ident", "COMMENT", 3), ("ident", "ON", 3), ("ident", "COLUMN", 3), ("ident", "a", 3), ("symbol", ".", 3),
        ("ident", "b", 3), ("ident", "IS", 3), ("string", "it's", 3),
    ]


def test_tokens_of_the_literal_forms_and_the_symbols() -> None:
    toks = tokenize("x := q'[a]' || nq'#b#' || $t$c$t$ ; \"Q\"\"x\" [br] 12.5e3 a<>b a>=b => !=", 7)
    pairs = [(t.kind, t.value) for t in toks]
    assert pairs[:7] == [
        ("ident", "x"), ("symbol", ":="), ("string", "a"), ("symbol", "||"), ("string", "b"), ("symbol", "||"), ("string", "c"),
    ]
    assert ("quoted", 'Q"x') in pairs and ("quoted", "br") in pairs and ("number", "12.5e3") in pairs
    assert [v for k, v in pairs if k == "symbol"][-4:] == ["<>", ">=", "=>", "!="]
    assert {t.line for t in toks} == {7}


def test_a_token_knows_its_offsets_and_they_do_not_take_part_in_comparison() -> None:
    text = "SELECT  'a b' ,x"
    toks = tokenize(text)
    assert [text[t.start : t.end] for t in toks] == ["SELECT", "'a b'", ",", "x"]
    assert Token("ident", "SELECT", 1) == toks[0]


def test_an_unterminated_literal_ends_with_the_text() -> None:
    assert [(t.kind, t.value) for t in tokenize("a 'open")] == [("ident", "a"), ("string", "open")]
    assert [(t.kind, t.value) for t in tokenize("a q'[open")] == [("ident", "a"), ("string", "open")]


def test_read_qname_and_normalize_name() -> None:
    assert normalize_name("OFAPP.clienti") == ("OFAPP", "CLIENTI")
    assert normalize_name("clienti") == ("", "CLIENTI")
    assert normalize_name("[dbo].[T]") == ("DBO", "T")
    assert normalize_name('"Sch"."Tbl"') == ("SCH", "TBL")
    assert normalize_name("srv.db.sch.obj") == ("SCH", "OBJ")
    assert normalize_name("OFAPP . CLIENTI") == ("OFAPP", "CLIENTI")
    assert normalize_name("T@LINK") == ("", "T@LINK")
    with pytest.raises(ValueError):
        normalize_name("  -- nothing\n")


def test_a_qname_keeps_the_spelling_of_a_quoted_part_and_upper_cases_the_others() -> None:
    quoted, _ = read_qname(tokenize('"Clienti"'), 0)
    plain, nxt = read_qname(tokenize("ofapp.clienti x"), 0)
    assert quoted is not None and plain is not None
    assert (quoted.name, quoted.name_spelling) == ("CLIENTI", "Clienti")
    assert (plain.schema, plain.schema_spelling, plain.name_spelling, plain.parts, nxt) == ("OFAPP", "OFAPP", "CLIENTI", ("OFAPP", "CLIENTI"), 3)
    assert read_qname(tokenize("(x)"), 0) == (None, 0)


def test_match_paren_split_top_level_raw_text_and_skip_if_exists() -> None:
    text = "t (a NUMBER(12,2), b f(x, y) DEFAULT 'a,b',\n   c)"
    toks = tokenize(text)
    open_at = 1
    close = match_paren(toks, open_at)
    assert toks[close].value == ")" and close == len(toks) - 1
    ranges = split_top_level(toks, open_at + 1, close)
    assert [raw_text(text, toks[lo:hi]) for lo, hi in ranges] == ["a NUMBER(12,2)", "b f(x, y) DEFAULT 'a,b'", "c"]
    assert match_paren(tokenize("( ( x )"), 0) == len(tokenize("( ( x )"))
    assert split_top_level(tokenize(", a , , b ,"), 0, 6) == [(1, 2), (4, 5)]
    assert skip_if_exists(tokenize("IF NOT EXISTS t"), 0) == 3 and skip_if_exists(tokenize("IF EXISTS t"), 0) == 2
    assert skip_if_exists(tokenize("t"), 0) == 0


def test_free_text_redacts_personal_data_and_leaves_prose_alone() -> None:
    assert "example.com" not in free_text("write to mario.rossi@example.com") and "‹EMAIL#1›" in free_text("a@example.com")
    assert free_text("Modalita' di pagamento abituale") == "Modalita' di pagamento abituale"


@pytest.mark.parametrize("name", ["db_sql", "db_mask", "db_tokens", "db_model", "db_ddl", "db_ddl_draft", "db_ddl_table", "db_ddl_objects"])
def test_every_module_of_the_task_is_below_the_size_limit(name: str) -> None:
    source = (Path(db_sql.__file__).parent / f"{name}.py").read_text(encoding="utf-8")
    assert len(source.splitlines()) < 400


def test_the_lexicon_modules_do_not_import_the_ddl_modules() -> None:
    for name in ("db_sql", "db_mask", "db_tokens"):
        source = (Path(db_sql.__file__).parent / f"{name}.py").read_text(encoding="utf-8")
        assert "from .db_ddl" not in source and "import db_ddl" not in source


# ---------------------------------------------------------------------------
# fix round 1
# ---------------------------------------------------------------------------


def test_sqlplus_commands_without_a_semicolon_between_a_unit_and_a_table_do_not_glue_to_the_next_statement() -> None:
    text = (
        "CREATE OR REPLACE PACKAGE BODY p AS\n  x NUMBER;\nEND p;\n/\nSHOW ERRORS\n"
        "CREATE TABLE t (x NUMBER);\nEXIT\nCOL name FORMAT a20\nVAR v NUMBER\nPRINT v\nDESC t\nSTART other.sql\n"
        "ACCEPT a PROMPT 'x'\nHOST dir\nCONN u/p\nCREATE TABLE u (y NUMBER);\nQUIT\n"
    )
    statements, problems = split_statements(text)
    assert problems == []
    assert [(s.keyword, s.start_line) for s in statements] == [("CREATE PACKAGE BODY", 1), ("CREATE TABLE", 6), ("CREATE TABLE", 16)]


@pytest.mark.parametrize(
    "command",
    "SHOW EXIT QUIT COLUMN COL VARIABLE VAR PRINT ACCEPT CLEAR BREAK TTITLE BTITLE TIMING UNDEFINE START STORE HOST CONN "
    "DISCONNECT PAUSE DESC DESCRIBE SET PROMPT SPOOL WHENEVER DEFINE EXEC EXECUTE CONNECT".split(),
)
def test_every_sqlplus_command_is_skipped_by_line(command: str) -> None:
    assert command in db_sql.SQLPLUS_COMMANDS
    statements = split(f"{command.lower()} something\nCREATE TABLE t (x NUMBER);\n")
    assert [s.keyword for s in statements] == ["CREATE TABLE"]


def test_a_statement_that_starts_with_a_literal_has_a_printable_keyword() -> None:
    assert [s.keyword for s in split("'just text';\nq'[more]';\n$$ body $$;\n(SELECT 1);\n")] == ["LITERAL", "LITERAL", "LITERAL", "("]
    assert all(s.keyword.strip() for s in split("'x';"))


def test_postgresql_create_type_and_create_trigger_end_at_their_semicolon_without_a_slash() -> None:
    text = (
        "CREATE TYPE mood AS ENUM ('sad', 'ok; fine');\nCREATE TYPE pt AS (x int, y int);\nCREATE TYPE r AS RANGE (subtype = int);\n"
        "CREATE TABLE after_it (x int);\n"
        "CREATE TRIGGER trg BEFORE INSERT ON after_it FOR EACH ROW EXECUTE FUNCTION f();\n"
        "CREATE TRIGGER trg2 AFTER UPDATE ON after_it EXECUTE PROCEDURE g();\nCREATE TABLE last_one (y int);\n"
    )
    statements, problems = split_statements(text)
    assert problems == []
    assert [s.keyword for s in statements] == [
        "CREATE TYPE", "CREATE TYPE", "CREATE TYPE", "CREATE TABLE", "CREATE TRIGGER", "CREATE TRIGGER", "CREATE TABLE",
    ]
    assert not any(db_sql.is_unit_statement(s) for s in statements)


def test_oracle_types_and_triggers_are_still_units_that_end_at_the_slash() -> None:
    text = (
        "CREATE TYPE t_obj AS OBJECT (a NUMBER, b NUMBER);\n/\nCREATE OR REPLACE TYPE t_tab AS TABLE OF NUMBER;\n/\n"
        "CREATE TYPE t_sub UNDER t_obj (c NUMBER);\n/\n"
        "CREATE TRIGGER trg BEFORE INSERT ON x FOR EACH ROW\nBEGIN\n  :new.a := 1;\nEND;\n/\nCREATE TABLE after_it (x int);\n"
    )
    statements, problems = split_statements(text)
    assert problems == []
    assert [s.keyword for s in statements] == ["CREATE TYPE", "CREATE TYPE", "CREATE TYPE", "CREATE TRIGGER", "CREATE TABLE"]
    assert all(db_sql.is_unit_statement(s) for s in statements[:4]) and not db_sql.is_unit_statement(statements[4])
    assert (statements[3].start_line, statements[3].end_line) == (7, 10)


def test_begin_that_opens_no_block_is_not_a_unit_statement() -> None:
    statements = split("BEGIN;\nSELECT 1;\nBEGIN TRANSACTION;\nBEGIN\n  NULL;\nEND;\n/\n")
    assert [(s.keyword, db_sql.is_unit_statement(s)) for s in statements] == [
        ("BEGIN", False), ("SELECT", False), ("BEGIN", False), ("BEGIN", True),
    ]


def test_two_oracle_inquiry_directives_in_two_units_do_not_make_a_dollar_body_across_them() -> None:
    text = (
        "CREATE OR REPLACE PACKAGE BODY a AS\n  FUNCTION f RETURN VARCHAR2 IS BEGIN RETURN $$PLSQL_UNIT; END;\nEND a;\n/\n"
        "CREATE TABLE t_after (x NUMBER);\n"
        "CREATE OR REPLACE PACKAGE BODY b AS\n  FUNCTION g RETURN NUMBER IS BEGIN RETURN $$PLSQL_LINE; END;\nEND b;\n/\n"
        "CREATE TABLE t_last (y NUMBER);\n"
    )
    statements, problems = split_statements(text)
    assert problems == []
    assert [(s.keyword, s.start_line) for s in statements] == [
        ("CREATE PACKAGE BODY", 1), ("CREATE TABLE", 5), ("CREATE PACKAGE BODY", 6), ("CREATE TABLE", 10),
    ]
    assert "CREATE TABLE t_after" in mask_sql(text) and "CREATE TABLE t_last" in mask_sql(text)


def test_a_dollar_body_written_without_a_blank_after_the_opening_is_still_a_body() -> None:
    text = "CREATE FUNCTION f() RETURNS int AS $$SELECT 1; SELECT 2$$ LANGUAGE sql;\nCREATE TABLE after_it (x int);\n"
    statements, problems = split_statements(text)
    assert [s.keyword for s in statements] == ["CREATE FUNCTION", "CREATE TABLE"]
    assert problems == [Problem(1, "PL/pgSQL body not read")]
    assert "SELECT 2" not in mask_sql(text)


def test_raw_text_drops_comments_and_joins_the_lines() -> None:
    text = "IN ('A', -- active\n     'B', /* blocked */\n     'C') /* tail */"
    toks = tokenize(text)
    assert raw_text(text, toks) == "IN ('A', 'B', 'C')"
    assert raw_text("f(/* c */ x /* d */)", tokenize("f(/* c */ x /* d */)")) == "f(x)"
    assert raw_text("'a -- b' /* c */ + 1", tokenize("'a -- b' /* c */ + 1")) == "'a -- b' + 1"


# ---------------------------------------------------------------------------
# fix round 2
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "trigger",
    [
        "CREATE TRIGGER t BEFORE UPDATE ON a FOR EACH ROW WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION f();",
        "CREATE TRIGGER t BEFORE UPDATE ON a FOR EACH ROW WHEN (NEW.x IS NOT NULL) EXECUTE FUNCTION f();",
        "CREATE OR REPLACE TRIGGER t AFTER INSERT ON a FOR EACH ROW WHEN (NEW.x IS NULL)\n  EXECUTE PROCEDURE f();",
    ],
)
def test_a_postgresql_trigger_with_is_in_its_when_clause_is_not_a_unit(trigger: str) -> None:
    statements, problems = split_statements(f"{trigger}\nCREATE TABLE after_it (x int);\n")
    assert problems == []
    assert [s.keyword for s in statements] == ["CREATE TRIGGER", "CREATE TABLE"]
    assert not any(db_sql.is_unit_statement(s) for s in statements)
    assert statements[1].start_line == statements[0].end_line + 1


def test_oracle_types_written_with_is_are_still_units_and_so_is_a_trigger_with_a_when_is_not_null_and_a_body() -> None:
    text = (
        "CREATE TYPE t_obj IS OBJECT (a NUMBER, b NUMBER);\n/\nCREATE TYPE t_opq AS OPAQUE VARYING (x) USING LIBRARY l;\n/\n"
        "CREATE TYPE t_arr IS VARRAY(5) OF NUMBER;\n/\nCREATE TYPE t_tab IS TABLE OF NUMBER;\n/\n"
        "CREATE TRIGGER trg BEFORE UPDATE ON x FOR EACH ROW WHEN (new.a IS NOT NULL)\nBEGIN\n  :new.b := 1;\nEND;\n/\n"
        "CREATE TRIGGER trg2 BEFORE UPDATE ON x FOR EACH ROW\nDECLARE n NUMBER;\nBEGIN\n  n := 1;\nEND;\n/\nCREATE TABLE after_it (x int);\n"
    )
    statements, problems = split_statements(text)
    assert problems == []
    assert [s.keyword for s in statements] == ["CREATE TYPE"] * 4 + ["CREATE TRIGGER"] * 2 + ["CREATE TABLE"]
    assert [db_sql.is_unit_statement(s) for s in statements] == [True] * 6 + [False]


@pytest.mark.parametrize("opener", ["AS", "as", "As\n  "])
def test_a_postgresql_body_with_a_line_that_holds_only_a_slash_is_still_a_body(opener: str) -> None:
    text = (
        f"CREATE FUNCTION half(x int) RETURNS int {opener} $$BEGIN\n  RETURN x\n/\n  2;\nEND$$ LANGUAGE plpgsql;\n"
        "CREATE TABLE after_it (x int);\nCREATE TABLE last_one (y int);\n"
    )
    first_table = text.count("\n", 0, text.index("CREATE TABLE after_it")) + 1
    statements, problems = split_statements(text)
    assert [(s.keyword, s.start_line) for s in statements] == [("CREATE FUNCTION", 1), ("CREATE TABLE", first_table), ("CREATE TABLE", first_table + 1)]
    assert problems == [Problem(1, "PL/pgSQL body not read")]
    assert "RETURN x" not in mask_sql(text) and "CREATE TABLE after_it" in mask_sql(text)


@pytest.mark.parametrize("opener", ["DO", "do"])
def test_a_do_block_with_a_line_that_holds_only_a_slash_is_still_a_body(opener: str) -> None:
    text = f"{opener} $$BEGIN\n  PERFORM 1\n/\n  2;\nEND$$;\nCREATE TABLE after_it (x int);\n"
    statements, problems = split_statements(text)
    assert [(s.keyword, s.start_line) for s in statements] == [(opener.upper(), 1), ("CREATE TABLE", 6)]
    assert problems == [] and "PERFORM" not in mask_sql(text)


def test_a_word_that_merely_ends_in_as_or_do_does_not_make_a_directive_a_body_opener() -> None:
    text = "SELECT alias $$PLSQL_UNIT FROM t;\n/\nCREATE TABLE after_it (x int);\nSELECT undo $$PLSQL_LINE FROM t;\n"
    assert [(s.keyword, s.start_line) for s in split(text)] == [("SELECT", 1), ("CREATE TABLE", 3), ("SELECT", 4)]


def test_a_dollar_quote_followed_by_a_blank_is_never_an_oracle_directive() -> None:
    text = "SELECT $$ a\n/\n b $$;\nCREATE TABLE after_it (x int);\n"
    statements, problems = split_statements(text)
    assert [(s.keyword, s.start_line) for s in statements] == [("SELECT", 1), ("CREATE TABLE", 4)] and problems == []


def test_a_postgresql_body_with_a_go_line_is_still_a_body() -> None:
    text = "CREATE FUNCTION f() RETURNS int AS $$\n  SELECT 1\nGO\n$$ LANGUAGE sql;\nCREATE TABLE after_it (x int);\n"
    statements, problems = split_statements(text)
    assert [s.keyword for s in statements] == ["CREATE FUNCTION", "CREATE TABLE"]
    assert problems == [Problem(1, "PL/pgSQL body not read")]


def _storm(count: int) -> str:
    return "".join(f"CREATE TYPE t_{n} AS OBJECT (a NUMBER, b NUMBER)\n/\n" for n in range(count))


def test_many_oracle_types_closed_by_a_slash_and_without_a_semicolon_are_read_in_linear_time() -> None:
    text = _storm(3000)
    started = time.perf_counter()
    statements, problems = split_statements(text)
    elapsed = time.perf_counter() - started
    assert problems == [] and len(statements) == 3000 and all(s.keyword == "CREATE TYPE" for s in statements)
    assert elapsed < 1.0, f"{elapsed:.2f}s for 3000 types"


def test_the_head_of_a_type_or_trigger_stops_at_the_next_line_with_only_a_slash_or_go() -> None:
    # a T-SQL trigger without `;`, then a PostgreSQL type: the `AS ENUM` of the second must not make the first a plain statement
    text = "CREATE TRIGGER trg ON t AFTER INSERT AS UPDATE u SET x = 1\nGO\nCREATE TYPE mood AS ENUM ('a', 'b');\nCREATE TABLE after_it (x int);\n"
    statements, problems = split_statements(text)
    assert [s.keyword for s in statements] == ["CREATE TRIGGER", "CREATE TYPE", "CREATE TABLE"]
    assert problems == [Problem(1, "T-SQL body not read")]
    assert [db_sql.is_unit_statement(s) for s in statements] == [True, False, False]


@pytest.mark.parametrize(
    "shell",
    [
        "CREATE TYPE box;",
        "CREATE TYPE n (INPUT = n_in, OUTPUT = n_out, LIKE = int4);",
        "CREATE TYPE t_forward;",
        "create or replace type t_forward;",
    ],
)
def test_a_shell_or_base_type_without_any_marker_ends_at_its_semicolon(shell: str) -> None:
    statements, problems = split_statements(f"{shell}\nCREATE TABLE after_it (x int);\nCREATE TABLE last_one (y int);\n")
    assert problems == []
    assert [(s.keyword, s.start_line) for s in statements] == [("CREATE TYPE", 1), ("CREATE TABLE", 2), ("CREATE TABLE", 3)]
    assert not any(db_sql.is_unit_statement(s) for s in statements)


def test_a_forward_type_closed_by_a_slash_ends_there_and_an_object_type_closed_by_a_slash_is_a_unit() -> None:
    statements, problems = split_statements(
        "CREATE TYPE t_forward\n/\nCREATE TYPE t_obj AS OBJECT (a NUMBER)\n/\nCREATE TABLE after_it (x int);\nCREATE TYPE t_end"
    )
    assert problems == [] and [s.keyword for s in statements] == ["CREATE TYPE", "CREATE TYPE", "CREATE TABLE", "CREATE TYPE"]
    assert [db_sql.is_unit_statement(s) for s in statements] == [False, True, False, False]
    assert [(s.start_line, s.end_line) for s in statements] == [(1, 1), (3, 3), (5, 5), (6, 6)]
