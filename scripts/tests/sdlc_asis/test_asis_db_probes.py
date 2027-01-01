"""Plan 04a, Task 12 - phase 2, the probes (``db_probes``): which database may be probed, the anti-join query, the import
of its counts and the CSV file that records them. The package never connects to a database: the queries are text for a human
to run, the counts come back as a CSV file.
"""
from __future__ import annotations

import dataclasses
import re
import sqlite3
from pathlib import Path

import pytest

from sdlc_asis.db_candidates import Candidate
from sdlc_asis.db_probes import (
    PRODUCTION_TOKENS, IdentifierRefused, ProbeError, ProbePlan, ProbeResult, import_blocks, plan_probes, probe_date, probe_sql,
    probe_status, probes_csv, read_probe_results, read_stored_results,
)
from sdlc_asis.scan import ScanRefused

HEADER = "candidate,child_rows,child_nonnull,orphan_rows,parent_rows,parent_distinct"
COD_CLI = "ORDINI.COD_CLI=CLIENTI.ID_CLIENTE"
GRANTED = {"access": "granted", "probe_allowed": True, "env": "collaudo"}


def cand(table="ORDINI", columns=("COD_CLI",), parent="CLIENTI", keys=("ID_CLIENTE",), database="DB1") -> Candidate:
    ident = f"{table}.{'+'.join(columns)}={parent}.{'+'.join(keys)}"
    return Candidate(ident, table, tuple(columns), parent, tuple(keys), database, 50, ("name-match",), ())


def result(ident: str = COD_CLI, *numbers: int, date: str = "2026-12-31") -> ProbeResult:
    values = numbers or (100, 90, 2, 40, 40)
    return ProbeResult(ident, *values, date)


# ---------------------------------------------------------------------------
# which database may be probed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "asset, expected",
    [
        (None, "not-allowed: access"),
        ({"access": "pending", "probe_allowed": True, "env": "test"}, "not-allowed: access"),
        ({"access": "", "probe_allowed": True, "env": "test"}, "not-allowed: access"),
        ({"access": "granted", "probe_allowed": False, "env": "test"}, "not-allowed: probe_allowed"),
        ({"access": "granted", "env": "test"}, "not-allowed: probe_allowed"),
        ({"access": "granted", "probe_allowed": "true", "env": "test"}, "not-allowed: probe_allowed"),
        ({"access": "granted", "probe_allowed": True, "env": "Produzione"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "prd"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "pre-produzione"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "UAT / PROD"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "prod_01"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "Production-EU"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "prod2"}, "not-allowed: production"),  # a production word and digits
        ({"access": "granted", "probe_allowed": True, "env": "prod1"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "prd01"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "Produzione2"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "eu-prod7 / uat"}, "not-allowed: production"),
        ({"access": "granted", "probe_allowed": True, "env": "2prd"}, "pending"),
        ({"access": "granted", "probe_allowed": True, "env": "preprod"}, "pending"),
        ({"access": "granted", "probe_allowed": True, "env": "prodotti"}, "pending"),
        ({"access": "granted", "probe_allowed": True, "env": "collaudo"}, "pending"),
        ({"access": "granted", "probe_allowed": True, "env": ""}, "not-allowed: env"),  # no environment: fail closed
        ({"access": "granted", "probe_allowed": True, "env": "  "}, "not-allowed: env"),
        ({"access": "granted", "probe_allowed": True, "env": "---"}, "not-allowed: env"),
        ({"access": "granted", "probe_allowed": True}, "not-allowed: env"),
        ({"access": "granted", "probe_allowed": True, "env": None}, "not-allowed: env"),
        ({"access": "granted", "probe_allowed": True, "env": 3}, "not-allowed: env"),
        ({"access": "granted", "probe_allowed": True, "env": ["prod"]}, "not-allowed: env"),
        ({"access": "granted", "probe_allowed": False, "env": ""}, "not-allowed: probe_allowed"),  # the first reason wins
        ({"access": "pending", "probe_allowed": True, "env": ""}, "not-allowed: access"),
        ({"access": "pending", "probe_allowed": False, "env": "produzione"}, "not-allowed: access"),  # the first reason wins
        ({"access": "granted", "probe_allowed": False, "env": "produzione"}, "not-allowed: probe_allowed"),
    ],
)
def test_the_status_of_a_database_follows_the_rule_of_the_plan(asset, expected) -> None:
    assert probe_status(asset) == expected


def test_the_production_words_are_the_four_of_the_plan() -> None:
    assert PRODUCTION_TOKENS == ("prod", "produzione", "production", "prd")


def test_a_probe_error_is_a_refusal_of_the_scan_so_the_command_line_closes_with_one() -> None:
    assert issubclass(ProbeError, ScanRefused)


# ---------------------------------------------------------------------------
# the query
# ---------------------------------------------------------------------------

EXPECTED_SQL = """SELECT 'ORDINI.COD_CLI=CLIENTI.ID_CLIENTE' AS candidate,
       COUNT(*) AS child_rows,
       COUNT(CASE WHEN c."COD_CLI" IS NOT NULL THEN 1 END) AS child_nonnull,
       (SELECT COUNT(*) FROM "ORDINI" o WHERE o."COD_CLI" IS NOT NULL AND NOT EXISTS (SELECT 1 FROM "CLIENTI" p WHERE p."ID_CLIENTE" = o."COD_CLI")) AS orphan_rows,
       (SELECT COUNT(*) FROM "CLIENTI" WHERE "ID_CLIENTE" IS NOT NULL) AS parent_rows,
       (SELECT COUNT(*) FROM (SELECT DISTINCT "ID_CLIENTE" FROM "CLIENTI" WHERE "ID_CLIENTE" IS NOT NULL) d) AS parent_distinct
FROM "ORDINI" c;"""


def test_the_query_is_an_anti_join_with_not_exists_and_the_null_safe_clause() -> None:
    assert probe_sql(cand(), {}) == EXPECTED_SQL
    assert "\r" not in EXPECTED_SQL


def test_the_query_holds_names_and_no_value() -> None:
    sql = probe_sql(cand(), {})
    assert sql.count("'") == 2  # the id of the candidate, and nothing else between quotes
    assert set(re.findall(r"[0-9]+", sql.replace(COD_CLI, ""))) == {"1"}  # no number but the 1 of SELECT 1 and THEN 1: no value
    forged = dataclasses.replace(cand(), id="X'; DROP TABLE Y; --")
    assert probe_sql(forged, {}) == sql  # the literal is built from the names that passed, never from the id given


def test_schemas_composite_keys_and_self_references_come_out_quoted_and_complete() -> None:
    sql = probe_sql(cand(), {"ORDINI": "OFAPP", "CLIENTI": "OFOWNER"})
    assert 'FROM "OFAPP"."ORDINI" c;' in sql and 'FROM "OFOWNER"."CLIENTI" p' in sql and 'FROM "OFOWNER"."CLIENTI" WHERE' in sql
    composite = probe_sql(cand("NOTE", ("ID_ORD", "NUM_R"), "RIGHE", ("ID_ORD", "NUM_R")), {})
    assert 'c."ID_ORD" IS NOT NULL AND c."NUM_R" IS NOT NULL THEN 1' in composite
    assert 'o."ID_ORD" IS NOT NULL AND o."NUM_R" IS NOT NULL AND NOT EXISTS' in composite
    assert 'p."ID_ORD" = o."ID_ORD" AND p."NUM_R" = o."NUM_R"' in composite
    assert 'SELECT DISTINCT "ID_ORD", "NUM_R" FROM "RIGHE" WHERE "ID_ORD" IS NOT NULL AND "NUM_R" IS NOT NULL' in composite
    own = probe_sql(cand("EMP", ("ID_EMP_PADRE",), "EMP", ("ID_EMP",)), {})
    assert 'FROM "EMP" o WHERE' in own and 'FROM "EMP" p WHERE p."ID_EMP" = o."ID_EMP_PADRE"' in own and own.endswith('FROM "EMP" c;')


@pytest.mark.parametrize(
    "bad", ["Ordini Storici", 'A"B', "A;B", "A--B", "A'B", "A\nB", "", "9ORD", "$TMP", "#TMP", "A.B", "ORDINI;DROP TABLE X", "Aè"],
)
def test_a_name_outside_the_identifier_grammar_refuses_the_candidate_without_repeating_the_name(bad) -> None:
    for item in (cand(table=bad), cand(columns=(bad,)), cand(parent=bad), cand(keys=("ID_CLIENTE", bad))):
        with pytest.raises(IdentifierRefused) as caught:
            probe_sql(item, {})
        assert bad == "" or bad not in str(caught.value)
    with pytest.raises(IdentifierRefused):
        probe_sql(cand(), {"ORDINI": bad or "x y"})  # a schema is an identifier too


def test_the_names_of_the_grammar_are_quoted_whatever_they_hold() -> None:
    sql = probe_sql(cand("T_1$#", ("_C9",), "P$", ("K#",)), {})
    assert '"T_1$#"' in sql and '"_C9"' in sql and '"P$"' in sql and '"K#"' in sql


# ---------------------------------------------------------------------------
# the import of the counts
# ---------------------------------------------------------------------------


def write(tmp_path: Path, text: str, name: str = "probes.csv") -> Path:
    target = tmp_path / name
    target.write_bytes(text.encode("utf-8"))
    return target


def test_a_valid_import_gives_one_result_per_candidate_with_the_run_date_of_the_command(tmp_path) -> None:
    path = write(tmp_path, f"{HEADER}\n{COD_CLI},100,90,2,40,39\nFATTURE.ID_ORDINE=ORDINI.ID_ORDINE,5,5,0,9,9\n")
    known = {COD_CLI, "FATTURE.ID_ORDINE=ORDINI.ID_ORDINE", "OTHER.X=Y.Z"}
    got = read_probe_results(path, known, date="2026-12-31")
    assert got == {
        COD_CLI: ProbeResult(COD_CLI, 100, 90, 2, 40, 39, "2026-12-31"),
        "FATTURE.ID_ORDINE=ORDINI.ID_ORDINE": ProbeResult("FATTURE.ID_ORDINE=ORDINI.ID_ORDINE", 5, 5, 0, 9, 9, "2026-12-31"),
    }


def test_the_header_may_be_upper_case_reordered_longer_and_start_with_a_byte_order_mark(tmp_path) -> None:
    text = f"\ufeffPARENT_DISTINCT,Candidate,ORPHAN_ROWS,child_nonnull,x,CHILD_ROWS,parent_rows\n3,{COD_CLI},2,90,zz,100,4\n"
    got = read_probe_results(write(tmp_path, text), {COD_CLI}, date="2026-01-02")
    assert got[COD_CLI] == ProbeResult(COD_CLI, 100, 90, 2, 4, 3, "2026-01-02")
    assert read_probe_results(write(tmp_path, f"{HEADER}\n"), {COD_CLI}, date="2026-01-02") == {}  # a header with no row


def test_a_cell_that_is_not_a_non_negative_integer_is_refused_by_file_line_and_column_never_by_its_text(tmp_path) -> None:
    path = write(tmp_path, f"{HEADER}\n{COD_CLI},100,90,2,40,39\nFATTURE.ID_ORDINE=ORDINI.ID_ORDINE,5,5,12a,9,9\n")
    known = {COD_CLI, "FATTURE.ID_ORDINE=ORDINI.ID_ORDINE"}
    with pytest.raises(ProbeError) as caught:
        read_probe_results(path, known, date="2026-12-31")
    message = str(caught.value)
    assert "probes.csv" in message and "line 3" in message and "orphan_rows" in message and "12a" not in message
    for cell in ("-1", "+3", "1.0", "1e3", "", " ", "١٢", "0x10", "1_0", "12 34"):
        text = f"{HEADER}\n{COD_CLI},100,{cell if cell.strip() else chr(34) + cell + chr(34)},2,40,39\n"
        with pytest.raises(ProbeError) as again:
            read_probe_results(write(tmp_path, text), known, date="2026-12-31")
        assert "child_nonnull" in str(again.value) and "line 2" in str(again.value)
    padded = write(tmp_path, f'{HEADER}\n{COD_CLI}," 7 ",2,0,1,1\n')  # blanks around a number are not a value
    assert read_probe_results(padded, known, date="2026-12-31")[COD_CLI].child_rows == 7


def test_a_candidate_that_this_extraction_does_not_have_is_refused_without_repeating_its_id(tmp_path) -> None:
    path = write(tmp_path, f"{HEADER}\nSECRET.X=SECRET.Y,1,1,0,1,1\n")
    with pytest.raises(ProbeError) as caught:
        read_probe_results(path, {COD_CLI}, date="2026-12-31")
    assert "SECRET" not in str(caught.value) and "line 2" in str(caught.value) and "candidate" in str(caught.value)


def test_a_candidate_of_a_database_that_may_not_be_probed_is_refused_with_the_reason(tmp_path) -> None:
    path = write(tmp_path, f"{HEADER}\n{COD_CLI},1,1,0,1,1\n")
    with pytest.raises(ProbeError) as caught:
        read_probe_results(path, {COD_CLI}, date="2026-12-31", blocked={COD_CLI: "not-allowed: production"})
    assert "not-allowed: production" in str(caught.value) and "line 2" in str(caught.value)
    assert read_probe_results(path, {COD_CLI}, date="2026-12-31", blocked={"OTHER.X=Y.Z": "no database"})  # others do not matter


def test_a_candidate_given_twice_in_the_import_is_refused(tmp_path) -> None:
    path = write(tmp_path, f"{HEADER}\n{COD_CLI},1,1,0,1,1\n{COD_CLI},2,2,0,2,2\n")
    with pytest.raises(ProbeError) as caught:
        read_probe_results(path, {COD_CLI}, date="2026-12-31")
    assert "line 3" in str(caught.value) and "line 2" in str(caught.value)


@pytest.mark.parametrize("date", [None, "", "   ", "2026-13-40", "31/12/2026", "2026-1-5", "20261231", "2026-12-31\n", "yesterday"])
def test_an_import_without_a_valid_run_date_is_refused_before_the_file_is_read(tmp_path, date) -> None:
    path = tmp_path / "does-not-exist.csv"  # the date is checked first
    with pytest.raises(ProbeError) as caught:
        read_probe_results(path, {COD_CLI}, date=date)  # type: ignore[arg-type]
    assert "--date" in str(caught.value)
    with pytest.raises(ProbeError):
        probe_date(date)
    assert probe_date("2026-12-31") == "2026-12-31"


def test_a_file_that_cannot_be_read_or_has_no_header_or_misses_a_column_is_refused(tmp_path) -> None:
    with pytest.raises(ProbeError) as missing:
        read_probe_results(tmp_path / "nope.csv", {COD_CLI}, date="2026-12-31")
    assert "nope.csv" in str(missing.value)
    for text, word in (
        ("", "header"), (f"{HEADER}\n".replace("parent_distinct", "parent_dist"), "parent_distinct"),
        ("candidate,child_rows\nx,1\n", "child_nonnull"),
    ):
        with pytest.raises(ProbeError) as caught:
            read_probe_results(write(tmp_path, text), {COD_CLI}, date="2026-12-31")
        assert word in str(caught.value)
    with pytest.raises(ProbeError) as short:
        read_probe_results(write(tmp_path, f"{HEADER}\n{COD_CLI},1,1\n"), {COD_CLI}, date="2026-12-31")
    assert "line 2" in str(short.value) and "orphan_rows" in str(short.value)
    binary = tmp_path / "binary.csv"
    binary.write_bytes(b"\xff\xfe\xfa")
    with pytest.raises(ProbeError):
        read_probe_results(binary, {COD_CLI}, date="2026-12-31")  # not UTF-8


# ---------------------------------------------------------------------------
# the file that records them
# ---------------------------------------------------------------------------


def test_the_probes_file_has_one_row_per_candidate_with_a_status_ordered_by_id_and_written_with_line_feeds() -> None:
    second = cand("FATTURE", ("ID_ORDINE",), "ORDINI", ("ID_ORDINE",))
    third = cand("RIGHE", ("ID_X",), "ORDINI", ("ID_ORDINE",), database="")
    statuses = {COD_CLI: "done", second.id: "not-allowed: access"}
    text = probes_csv([cand(), second, third], statuses, {COD_CLI: result(COD_CLI, 100, 90, 2, 40, 39, date="2026-12-31")})
    assert text == (
        "candidate,database,status,child_rows,child_nonnull,orphan_rows,parent_rows,parent_distinct,run_date\n"
        "FATTURE.ID_ORDINE=ORDINI.ID_ORDINE,DB1,not-allowed: access,,,,,,\n"
        f"{COD_CLI},DB1,done,100,90,2,40,39,2026-12-31\n"
    )  # no row for a candidate with no status (no database); "FATTURE" < "ORDINI" by id
    assert "\r" not in text and probes_csv([], {}, {}) == (
        "candidate,database,status,child_rows,child_nonnull,orphan_rows,parent_rows,parent_distinct,run_date\n"
    )
    stale = probes_csv([cand()], {COD_CLI: "pending"}, {COD_CLI: result(COD_CLI)})  # the counts only go with a done row
    assert stale.splitlines()[1] == f"{COD_CLI},DB1,pending,,,,,,"


def test_the_stored_results_are_the_done_rows_of_the_file_and_the_other_rows_are_ignored(tmp_path) -> None:
    pending = cand("FATTURE", ("ID_ORDINE",), "ORDINI", ("ID_ORDINE",))
    text = probes_csv([cand(), pending], {COD_CLI: "done", pending.id: "pending"}, {COD_CLI: result(COD_CLI, 7, 6, 1, 5, 5)})
    assert read_stored_results(write(tmp_path, text)) == {COD_CLI: result(COD_CLI, 7, 6, 1, 5, 5)}
    assert read_stored_results(tmp_path / "missing.csv") == {}
    assert read_stored_results(write(tmp_path, "", "empty.csv")) == {} and read_stored_results(write(tmp_path, " \n", "blank.csv")) == {}


@pytest.mark.parametrize(
    "row", [f"{COD_CLI},DB1,done,1,1,x,1,1,2026-12-31", f"{COD_CLI},DB1,done,1,1,0,1,1,", f"{COD_CLI},DB1,done,1,1,0,1,1,31/12/2026", f"{COD_CLI},DB1,done,1,1"]
)
def test_a_stored_done_row_that_cannot_be_read_stops_the_extraction_rather_than_lose_the_results(tmp_path, row) -> None:
    header = "candidate,database,status,child_rows,child_nonnull,orphan_rows,parent_rows,parent_distinct,run_date"
    with pytest.raises(ProbeError) as caught:
        read_stored_results(write(tmp_path, f"{header}\n{row}\n", "relations.probes.csv"))
    assert "relations.probes.csv" in str(caught.value) and "line 2" in str(caught.value)


# ---------------------------------------------------------------------------
# the plan: statuses, script and refusals together
# ---------------------------------------------------------------------------

ASSETS = {"DB1": GRANTED, "DB2": {"access": "pending", "probe_allowed": True, "env": "test"}}


def test_the_plan_gives_a_status_to_each_candidate_with_a_database_and_a_query_to_each_pending_one() -> None:
    first = cand()
    refused = cand("ORDINI STORICI", ("ID_ORDINE",), "ORDINI", ("ID_ORDINE",))
    elsewhere = cand("FATTURE", ("ID_ORDINE",), "ORDINI", ("ID_ORDINE",), database="DB2")
    nowhere = cand("RIGHE", ("ID_ORDINE",), "ORDINI", ("ID_ORDINE",), database="")
    known = cand("RIGHE", ("ID_X",), "ORDINI", ("ID_ORDINE",))
    plan = plan_probes([first, refused, elsewhere, nowhere, known], ASSETS, {known.id: result(known.id)}, {})
    assert isinstance(plan, ProbePlan)
    assert plan.statuses == {
        first.id: "pending", refused.id: "pending", elsewhere.id: "not-allowed: access", known.id: "done",
    }
    assert plan.refused == [refused.id] and nowhere.id not in plan.statuses
    assert probe_sql(first, {}) in plan.script and plan.script.count("SELECT '") == 1  # the others have no query
    assert "-- database: DB1" in plan.script and "DB2" not in plan.script
    assert plan.counts() == {"not_allowed": 1, "pending": 2, "done": 1, "refused": [refused.id]}
    assert plan.results == {known.id: result(known.id)}


def test_the_script_of_each_database_has_a_header_and_the_queries_are_ordered_by_database_and_id() -> None:
    a = cand("ZETA", ("ID_Z",), "ORDINI", ("ID_ORDINE",), database="DB1")
    b = cand("ALFA", ("ID_A",), "ORDINI", ("ID_ORDINE",), database="DB1")
    other = {"DB1": GRANTED, "DB0": GRANTED}
    c = cand("MID", ("ID_M",), "ORDINI", ("ID_ORDINE",), database="DB0")
    script = plan_probes([a, b, c], other, {}, {"ALFA": "S1"}).script
    assert script.index("-- database: DB0") < script.index("-- database: DB1")
    assert script.index("'ALFA.ID_A") < script.index("'ZETA.ID_Z")
    assert '"S1"."ALFA"' in script and "\r" not in script and script.endswith(";\n")
    assert script.splitlines()[0].startswith("-- ") and "read-only" in script.splitlines()[0].lower()


def test_the_plan_has_no_script_when_nothing_is_pending_or_every_pending_one_is_refused() -> None:
    assert plan_probes([cand(database="DB2")], ASSETS, {}, {}).script == ""
    only_refused = plan_probes([cand("A B", ("X",), "ORDINI", ("ID_ORDINE",))], ASSETS, {}, {})
    assert only_refused.script == "" and only_refused.counts()["pending"] == 1
    assert plan_probes([], ASSETS, {}, {}).script == ""


def test_the_name_of_a_database_that_would_break_a_comment_never_reaches_the_script() -> None:
    assets = {"DB1\nDROP TABLE X;": GRANTED}
    script = plan_probes([cand(database="DB1\nDROP TABLE X;")], assets, {}, {}).script
    assert "-- database: DB1?DROP?TABLE?X?" in script and "DROP TABLE" not in script
    assert all(not line or line.startswith(("--", "SELECT", " ", "FROM")) for line in script.splitlines())


def test_the_import_is_blocked_for_a_candidate_that_has_no_row_or_whose_database_may_not_be_probed() -> None:
    open_one = cand()
    closed = cand("FATTURE", ("ID_ORDINE",), "ORDINI", ("ID_ORDINE",), database="DB2")
    nowhere = cand("RIGHE", ("ID_ORDINE",), "ORDINI", ("ID_ORDINE",), database="")
    assert import_blocks([open_one, closed, nowhere], ASSETS) == {closed.id: "not-allowed: access", nowhere.id: "no database"}


# ---------------------------------------------------------------------------
# R04a-118: a result is never lost, a number has a size, the counts make sense, the query runs
# ---------------------------------------------------------------------------


def test_a_done_result_keeps_its_row_when_its_candidate_no_longer_has_a_database() -> None:
    nowhere = cand("RIGHE", ("ID_X",), "ORDINI", ("ID_ORDINE",), database="")
    other = cand("FATTURE", ("ID_ORDINE",), "ORDINI", ("ID_ORDINE",), database="")
    stored = result(nowhere.id, 7, 6, 1, 5, 5, date="2026-12-01")
    plan = plan_probes([nowhere, other], ASSETS, {nowhere.id: stored}, {})
    assert plan.statuses == {nowhere.id: "done"} and plan.results == {nowhere.id: stored}  # the other one has no row: no result
    text = probes_csv([nowhere, other], plan.statuses, plan.results)
    assert text.splitlines()[1] == f"{nowhere.id},,done,7,6,1,5,5,2026-12-01" and len(text.splitlines()) == 2
    assert plan.counts() == {"not_allowed": 0, "pending": 0, "done": 1, "refused": []}


HUGE = "9" * 5000


def test_a_number_over_eighteen_digits_is_a_probe_error_that_names_the_place_and_never_a_value_error(tmp_path) -> None:
    known = {COD_CLI}
    for cell in (HUGE, "9" * 19, "1" + "0" * 18):
        with pytest.raises(ProbeError) as caught:
            read_probe_results(write(tmp_path, f"{HEADER}\n{COD_CLI},1,{cell},0,1,1\n"), known, date="2026-12-31")
        message = str(caught.value)
        assert "probes.csv" in message and "line 2" in message and "child_nonnull" in message and "999999" not in message
    assert read_probe_results(write(tmp_path, f"{HEADER}\n{COD_CLI},{'9' * 18},0,0,1,1\n"), known, date="2026-12-31")[COD_CLI].child_rows == 10**18 - 1
    header = "candidate,database,status,child_rows,child_nonnull,orphan_rows,parent_rows,parent_distinct,run_date"
    with pytest.raises(ProbeError) as stored:
        read_stored_results(write(tmp_path, f"{header}\n{COD_CLI},DB1,done,1,1,0,{HUGE},1,2026-12-31\n", "relations.probes.csv"))
    assert "relations.probes.csv" in str(stored.value) and "line 2" in str(stored.value) and "parent_rows" in str(stored.value)


@pytest.mark.parametrize("row", ["1,5,9,3,3", "5,5,0,1,2", "4,5,0,3,3"])
def test_counts_that_cannot_be_true_are_refused_by_line_without_a_cell(tmp_path, row) -> None:
    with pytest.raises(ProbeError) as caught:
        read_probe_results(write(tmp_path, f"{HEADER}\n{COD_CLI},{row}\n"), {COD_CLI}, date="2026-12-31")
    assert "line 2" in str(caught.value) and "probes.csv" in str(caught.value)
    assert not any(cell in str(caught.value) for cell in (COD_CLI,))


def test_a_semicolon_separated_export_is_refused_with_a_hint_about_the_comma(tmp_path) -> None:
    with pytest.raises(ProbeError) as caught:
        read_probe_results(write(tmp_path, HEADER.replace(",", ";") + f"\n{COD_CLI};1;1;0;1;1\n"), {COD_CLI}, date="2026-12-31")
    assert "comma" in str(caught.value) and "line 1" in str(caught.value)


def test_the_query_runs_and_counts_nulls_orphans_and_parents_with_a_key_on_a_single_and_a_composite_key() -> None:
    db = sqlite3.connect(":memory:")
    db.executescript(
        """
        CREATE TABLE PADRE (ID INTEGER, SUB INTEGER, UNICO INTEGER);
        INSERT INTO PADRE VALUES (1, 10, 1), (2, 20, 2), (3, 30, NULL), (4, 40, NULL);
        CREATE TABLE FIGLIO (ID_P INTEGER, SUB_P INTEGER);
        INSERT INTO FIGLIO VALUES (1, 10), (1, 10), (2, 20), (9, 90), (NULL, 10), (3, NULL), (NULL, NULL);
        """
    )
    single = db.execute(probe_sql(cand("FIGLIO", ("ID_P",), "PADRE", ("ID",)), {})).fetchall()
    assert single == [("FIGLIO.ID_P=PADRE.ID", 7, 5, 1, 4, 4)]  # 9 is the only orphan; the NULLs are not
    composite = db.execute(probe_sql(cand("FIGLIO", ("ID_P", "SUB_P"), "PADRE", ("ID", "SUB")), {})).fetchall()
    assert composite == [("FIGLIO.ID_P+SUB_P=PADRE.ID+SUB", 7, 4, 1, 4, 4)]
    unique = db.execute(probe_sql(cand("FIGLIO", ("ID_P",), "PADRE", ("UNICO",)), {})).fetchall()
    assert unique == [("FIGLIO.ID_P=PADRE.UNICO", 7, 5, 2, 2, 2)]  # the two parents with no key are not rows of the key: unique, so clean
