"""Plan 04a, Task 12 - phase 2, the candidates and the probes through ``db_extract``: ``relations.candidates.jsonl``,
``relations.probes.csv``, ``probes.sql`` and the report counts, on the demo code and on a repo with odd table names.

The demo project (one database, ``OF_ORA``) is extracted on a copy for each landscape that a test needs; a copy costs about a
second. Nothing under ``examples/`` is written: the golden of phase 2 is Task 18.
"""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest

from sdlc_asis.db_extract import db_extract
from sdlc_asis.db_probes import ProbeError
from sdlc_asis.rules import check_project_report
from sdlc_asis.scan import ScanRefused
from sdlc_asis.writer import refresh_manifest

REPO = "ba-back-end"
LANDSCAPE = "as-is/discovery/landscape.yaml"
DB = "as-is/db"
SQL = "as-is/.work/db/probes.sql"
COD_CLI = "ORDINI.COD_CLI=CLIENTI.ID_CLIENTE"
ORDER_DAO = f"@{REPO}/be/src/main/java/it/demo/of/ordini/OrderDao.java"
CLEAN = "ORDINI.COD_CLI=CLIENTI.ID_CLIENTE"
ORPHANS = "FATTURE.ID_ORDINE=ORDINI.ID_ORDINE"
HEADER = "candidate,child_rows,child_nonnull,orphan_rows,parent_rows,parent_distinct"
PROBE_HEADER = ["candidate", "database", "status", "child_rows", "child_nonnull", "orphan_rows", "parent_rows", "parent_distinct", "run_date"]


def jsonl(root: Path) -> list[dict]:
    return [json.loads(line) for line in (root / DB / "relations.candidates.jsonl").read_text("utf-8").splitlines()]


def probe_rows(root: Path) -> list[dict[str, str]]:
    with (root / DB / "relations.probes.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def report(root: Path) -> dict:
    return json.loads((root / DB / "extraction-report.json").read_text("utf-8"))


def snapshot(root: Path) -> dict[Path, bytes]:
    return {p: p.read_bytes() for p in (root / "as-is").rglob("*") if p.is_file() and ".checkouts" not in p.parts}


def set_database(root: Path, *, access: str = "granted", probe_allowed: bool = True, env: str = "collaudo") -> Path:
    """Replace the ``databases:`` section (last in the landscape) by one database, ``OF_ORA``, and refresh the manifest."""
    text = (root / LANDSCAPE).read_text("utf-8")
    facts = [json.loads(line) for line in (root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()]
    proof = f'      access_evidence: "{facts[1]["fact_id"]}"\n' if access == "granted" else '      blocker: "not released yet"\n'
    block = (
        "  databases:\n"
        '    - id: "OF_ORA"\n'
        f'      access: "{access}"\n'
        '      owner: "team-dba"\n'
        f"{proof}"
        f"      probe_allowed: {'true' if probe_allowed else 'false'}\n"
        '      engine: "oracle"\n'
        f'      env: "{env}"\n'
    )
    (root / LANDSCAPE).write_bytes((text[: text.index("  databases:")] + block).encode("utf-8"))
    refresh_manifest(root)
    return root


def write_import(tmp_path: Path, *rows: str, header: str = HEADER) -> Path:
    path = tmp_path / "results.csv"
    path.write_bytes(("\n".join([header, *rows]) + "\n").encode("utf-8"))
    return path


@pytest.fixture(scope="module")
def pending_demo(built_db_demo_project: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("probes-pending") / "project"
    shutil.copytree(built_db_demo_project, root)
    db_extract(root)
    return root


@pytest.fixture
def open_demo(built_db_demo_project: Path, tmp_path: Path) -> Path:
    """A copy of the demo project whose database may be probed (granted, ``probe_allowed``, a test environment)."""
    root = tmp_path / "project"
    shutil.copytree(built_db_demo_project, root)
    return set_database(root)


# ---------------------------------------------------------------------------
# the demo, its database not granted
# ---------------------------------------------------------------------------


def test_the_demo_writes_twenty_six_candidates_and_a_probes_row_for_each_that_says_the_database_is_not_granted(pending_demo) -> None:
    root = pending_demo
    items = jsonl(root)
    assert len(items) == 26 and sum(1 for item in items if item["score"] <= 0) == 5
    assert [(-item["score"], item["id"]) for item in items] == sorted((-item["score"], item["id"]) for item in items)
    rows = probe_rows(root)
    assert len(rows) == 26 and {row["status"] for row in rows} == {"not-allowed: access"} and {row["database"] for row in rows} == {"OF_ORA"}
    assert [row["candidate"] for row in rows] == sorted(item["id"] for item in items)  # ordered by id
    assert all(not row[column] for row in rows for column in PROBE_HEADER[3:])
    assert (root / DB / "relations.probes.csv").read_text("utf-8").splitlines()[0] == ",".join(PROBE_HEADER)
    assert not (root / SQL).exists()
    assert (report(root)["candidates"], report(root)["candidates_skipped"], report(root)["candidates_capped"]) == (26, 0, 0)
    assert report(root)["probes"] == {"not_allowed": 26, "pending": 0, "done": 0, "refused": []}


def test_the_demo_candidate_of_the_join_has_the_two_lines_of_its_statements_and_the_line_of_its_column(pending_demo) -> None:
    item = next(item for item in jsonl(pending_demo) if item["id"] == COD_CLI)
    assert {f"{ORDER_DAO}#L29", f"{ORDER_DAO}#L45"} <= set(item["evidence"]) and item["evidence"][:2] == [f"{ORDER_DAO}#L29", f"{ORDER_DAO}#L45"]
    assert item["evidence"][-1] == f"@{REPO}/db/ddl/01_tabelle.sql#L82"
    assert item["signals"] == ["join-in-code", "name-similar", "child-indexed", "type-exact"] and item["score"] == 55
    assert (item["table"], item["columns"], item["parent_table"], item["parent_columns"], item["database"]) == (
        "ORDINI", ["COD_CLI"], "CLIENTI", ["ID_CLIENTE"], "OF_ORA",
    )


def test_the_project_validates_and_a_second_extraction_gives_the_same_bytes(pending_demo) -> None:
    root = pending_demo
    assert check_project_report(root, None, None).violations == []
    before = snapshot(root)
    run = db_extract(root)
    assert snapshot(root) == before and f"{DB}/relations.candidates.jsonl" in run.written and f"{DB}/relations.probes.csv" in run.written
    assert (root / DB / "relations.candidates.jsonl").read_bytes().count(b"\r") == 0
    assert (root / DB / "relations.probes.csv").read_bytes().count(b"\r") == 0


def test_the_import_of_counts_for_a_database_that_is_not_granted_is_refused_with_the_reason_and_writes_nothing(built_db_demo_project, tmp_path) -> None:
    root = tmp_path / "project"
    shutil.copytree(built_db_demo_project, root)
    db_extract(root)
    before = snapshot(root)
    path = write_import(tmp_path, f"{CLEAN},10,10,0,5,5")
    with pytest.raises(ProbeError) as caught:
        db_extract(root, probes=path, date="2026-12-31")
    assert "not-allowed: access" in str(caught.value) and isinstance(caught.value, ScanRefused)
    assert snapshot(root) == before


# ---------------------------------------------------------------------------
# the database may be probed
# ---------------------------------------------------------------------------


def test_a_database_that_may_be_probed_gives_pending_rows_and_a_script_with_a_query_per_candidate(open_demo) -> None:
    root = open_demo
    run = db_extract(root)
    assert {row["status"] for row in probe_rows(root)} == {"pending"} and len(probe_rows(root)) == 26
    assert SQL in run.written
    script = (root / SQL).read_text("utf-8")
    assert script.count("SELECT '") == 26 and script.count("NOT EXISTS") == 26 and "-- database: OF_ORA" in script
    assert 'FROM "ORDINI" c;' in script and f"'{COD_CLI}'" in script and "\r" not in script
    for rel in (SQL, f"{DB}/relations.candidates.jsonl", f"{DB}/relations.probes.csv"):
        data = (root / rel).read_text("utf-8").lower()
        # names, never a value of the seed and never the text of a comment of the DDL
        assert not [word for word in ("example.com", "ferramenta", "'rb'", "contiene", "testata", "anagrafica") if word in data], rel
    assert report(root)["probes"] == {"not_allowed": 0, "pending": 26, "done": 0, "refused": []}
    assert check_project_report(root, None, None).violations == []


@pytest.mark.parametrize(
    "keywords, status",
    [
        ({"env": "Produzione"}, "not-allowed: production"),
        ({"env": "prd"}, "not-allowed: production"),
        ({"env": "pre-produzione"}, "not-allowed: production"),
        ({"env": "prod2"}, "not-allowed: production"),
        ({"env": ""}, "not-allowed: env"),
        ({"probe_allowed": False}, "not-allowed: probe_allowed"),
        ({"access": "pending"}, "not-allowed: access"),
    ],
)
def test_a_production_database_or_one_not_marked_or_not_granted_has_no_query(built_db_demo_project, tmp_path, keywords, status) -> None:
    root = tmp_path / "project"
    shutil.copytree(built_db_demo_project, root)
    set_database(root, **keywords)
    db_extract(root)
    assert {row["status"] for row in probe_rows(root)} == {status} and not (root / SQL).exists()
    assert report(root)["probes"] == {"not_allowed": 26, "pending": 0, "done": 0, "refused": []}


@pytest.mark.parametrize("env", ["preprod", "prodotti", "Collaudo"])
def test_an_environment_whose_words_are_not_a_production_word_may_be_probed(built_db_demo_project, tmp_path, env) -> None:
    root = tmp_path / "project"
    shutil.copytree(built_db_demo_project, root)
    set_database(root, env=env)
    db_extract(root)
    assert {row["status"] for row in probe_rows(root)} == {"pending"} and (root / SQL).is_file()


def test_a_valid_import_makes_the_rows_done_with_the_date_of_the_command_and_changes_the_scores(open_demo, tmp_path) -> None:
    root = open_demo
    db_extract(root)
    path = write_import(tmp_path, f"{CLEAN},100,100,0,26,26", f"{ORPHANS},50,40,3,100,100")
    run = db_extract(root, probes=path, date="2026-12-31")
    done = {row["candidate"]: row for row in probe_rows(root) if row["status"] == "done"}
    assert set(done) == {CLEAN, ORPHANS}
    assert [done[CLEAN][c] for c in PROBE_HEADER[3:]] == ["100", "100", "0", "26", "26", "2026-12-31"]
    assert [done[ORPHANS][c] for c in PROBE_HEADER[3:]] == ["50", "40", "3", "100", "100", "2026-12-31"]
    items = {item["id"]: item for item in jsonl(root)}
    assert items[CLEAN]["signals"] == ["join-in-code", "probe-clean", "name-similar", "child-indexed", "type-exact"]
    assert items[CLEAN]["score"] == 85 and jsonl(root)[0]["id"] == CLEAN
    assert items[ORPHANS]["signals"] == ["name-match", "parent-name", "child-indexed", "type-exact", "probe-orphans"]
    assert items[ORPHANS]["score"] == -5
    assert len(items) == 26 and sum(1 for item in items.values() if item["score"] <= 0) == 6
    assert report(root)["probes"] == {"not_allowed": 0, "pending": 24, "done": 2, "refused": []}
    script = (root / SQL).read_text("utf-8")
    assert script.count("SELECT '") == 24 and f"'{CLEAN}'" not in script and f"'{ORPHANS}'" not in script
    assert SQL in run.written


def test_the_results_already_stored_survive_a_later_extraction_and_a_new_import_replaces_only_what_it_names(open_demo, tmp_path) -> None:
    root = open_demo
    db_extract(root)
    db_extract(root, probes=write_import(tmp_path, f"{CLEAN},100,100,0,26,26", f"{ORPHANS},50,40,3,100,100"), date="2026-12-30")
    after_import = snapshot(root)
    db_extract(root)  # no --probes: the done rows and their signals stay
    assert snapshot(root) == after_import
    assert {row["run_date"] for row in probe_rows(root) if row["status"] == "done"} == {"2026-12-30"}
    other = tmp_path / "second"
    other.mkdir()
    db_extract(root, probes=write_import(other, f"{ORPHANS},50,40,0,100,100"), date="2026-12-31")
    done = {row["candidate"]: row for row in probe_rows(root) if row["status"] == "done"}
    assert done[CLEAN]["run_date"] == "2026-12-30" and done[ORPHANS]["run_date"] == "2026-12-31" and done[ORPHANS]["orphan_rows"] == "0"
    assert next(item for item in jsonl(root) if item["id"] == ORPHANS)["signals"][0] == "probe-clean"


def test_an_import_without_a_date_is_refused_before_the_project_is_even_looked_at(tmp_path) -> None:
    with pytest.raises(ProbeError) as caught:
        db_extract(tmp_path / "no-such-project", probes=tmp_path / "results.csv", date=None)
    assert "--date" in str(caught.value)


def test_a_stored_result_whose_candidate_is_gone_is_dropped_with_a_warning(open_demo, tmp_path) -> None:
    root = open_demo
    db_extract(root, probes=write_import(tmp_path, f"{CLEAN},100,100,0,26,26"), date="2026-12-31")
    path = root / DB / "relations.probes.csv"
    text = path.read_text("utf-8").replace(CLEAN, "ORDINI.COD_CLI=CLIENTI.ID_GONE")
    path.write_bytes(text.encode("utf-8"))
    run = db_extract(root)
    assert not [row for row in probe_rows(root) if row["status"] == "done"]
    assert any("probe" in warning and "1" in warning for warning in run.warnings)


def test_a_stored_done_row_that_does_not_read_stops_the_extraction_and_writes_nothing(open_demo, tmp_path) -> None:
    root = open_demo
    db_extract(root, probes=write_import(tmp_path, f"{CLEAN},100,100,0,26,26"), date="2026-12-31")
    path = root / DB / "relations.probes.csv"
    path.write_bytes(path.read_text("utf-8").replace(",100,100,0,26,26,", ",100,1x0,0,26,26,").encode("utf-8"))
    before = snapshot(root)
    with pytest.raises(ProbeError) as caught:
        db_extract(root)
    assert "relations.probes.csv" in str(caught.value) and "child_nonnull" in str(caught.value)
    assert snapshot(root) == before


def test_the_script_is_deleted_when_no_query_is_left(open_demo, tmp_path) -> None:
    root = open_demo
    db_extract(root)
    assert (root / SQL).is_file()
    set_database(root, access="pending")  # the database is no longer granted
    db_extract(root)
    assert not (root / SQL).exists() and {row["status"] for row in probe_rows(root)} == {"not-allowed: access"}
    set_database(root)
    db_extract(root)
    assert (root / SQL).is_file()
    every = [item["id"] for item in jsonl(root)]
    db_extract(root, probes=write_import(tmp_path, *[f"{ident},9,9,0,3,3" for ident in every]), date="2026-12-31")
    assert not (root / SQL).exists() and {row["status"] for row in probe_rows(root)} == {"done"}
    assert report(root)["probes"] == {"not_allowed": 0, "pending": 0, "done": 26, "refused": []}


def test_a_stored_done_row_stays_done_when_the_database_is_closed_later(open_demo, tmp_path) -> None:
    root = open_demo
    db_extract(root, probes=write_import(tmp_path, f"{CLEAN},100,100,0,26,26"), date="2026-12-31")
    set_database(root, probe_allowed=False)
    db_extract(root)
    statuses = {row["candidate"]: row["status"] for row in probe_rows(root)}
    assert statuses[CLEAN] == "done" and {s for ident, s in statuses.items() if ident != CLEAN} == {"not-allowed: probe_allowed"}


@pytest.mark.parametrize(
    "rows, header, date, word",
    [
        ([f"{CLEAN},10,10,12a,5,5"], HEADER, "2026-12-31", "orphan_rows"),
        (["NOPE.X=NOPE.Y,10,10,0,5,5"], HEADER, "2026-12-31", "candidate"),
        ([f"{CLEAN},10,10,0,5,5"], HEADER, None, "--date"),
        ([f"{CLEAN},10,10,0,5,5"], HEADER, "", "--date"),
        ([f"{CLEAN},10,10,0,5,5"], "candidate,child_rows", "2026-12-31", "child_nonnull"),
    ],
)
def test_a_refused_import_is_a_probe_error_that_names_where_and_leaves_every_file_as_it_was(open_demo, tmp_path, rows, header, date, word) -> None:
    root = open_demo
    db_extract(root)
    before = snapshot(root)
    path = write_import(tmp_path, *rows, header=header)
    with pytest.raises(ProbeError) as caught:
        db_extract(root, probes=path, date=date)
    message = str(caught.value)
    assert word in message and "12a" not in message and "NOPE" not in message
    assert snapshot(root) == before


# ---------------------------------------------------------------------------
# names that the claim grammar or the probe grammar do not accept
# ---------------------------------------------------------------------------

ODD_DDL = """-- tables with names a claim or a query cannot hold
CREATE TABLE ORDINI (ID_ORDINE NUMBER(12) NOT NULL, CONSTRAINT PK_ORDINI PRIMARY KEY (ID_ORDINE));
CREATE TABLE "Ordini Storici" (ID_STORICO NUMBER(12) NOT NULL, ID_ORDINE NUMBER(12), CONSTRAINT PK_STORICI PRIMARY KEY (ID_STORICO));
CREATE TABLE "2009_ORDINI" (ID_ARCH NUMBER(12) NOT NULL, ID_ORDINE NUMBER(12), CONSTRAINT PK_ARCH PRIMARY KEY (ID_ARCH));
"""


@pytest.fixture(scope="module")
def db_repo_template(scan_repo_template, tmp_path_factory, git_run) -> tuple[Path, str]:
    """The repo of the project of this module (it replaces the one of conftest, as ``make_db_project`` reads it): the
    churn repo plus one DDL file with the odd names."""
    base, _head = scan_repo_template
    repo = tmp_path_factory.mktemp("odd-template")
    shutil.copytree(base, repo, dirs_exist_ok=True)
    git_run(repo, "reset", "-q", "--hard", "HEAD")
    (repo / "db").mkdir()
    (repo / "db" / "odd.sql").write_bytes(ODD_DDL.encode("utf-8"))
    git_run(repo, "add", "-A")
    git_run(repo, "commit", "-q", "-m", "odd names")
    return repo, git_run(repo, "rev-parse", "HEAD")


def test_a_table_name_outside_the_claim_grammar_has_no_candidate_and_is_counted(make_db_project) -> None:
    root = set_database(make_db_project)
    db_extract(root)
    ids = [item["id"] for item in jsonl(root)]
    assert not [i for i in ids if "ORDINI STORICI" in i.upper()] and "ORDINI STORICI" not in (root / DB / "relations.probes.csv").read_text("utf-8").upper()
    assert report(root)["candidates_skipped"] == 1 and report(root)["candidates"] == len(ids)
    assert "2009_ORDINI.ID_ORDINE=ORDINI.ID_ORDINE" in ids  # a name of the claim grammar, even if it starts with a digit


def test_a_name_that_a_query_cannot_quote_is_refused_and_stays_pending_without_a_query(make_db_project) -> None:
    root = set_database(make_db_project)
    db_extract(root)
    ident = "2009_ORDINI.ID_ORDINE=ORDINI.ID_ORDINE"
    assert next(row for row in probe_rows(root) if row["candidate"] == ident)["status"] == "pending"
    assert report(root)["probes"]["refused"] == [ident]
    assert report(root)["probes"]["pending"] >= 1
    assert not (root / SQL).exists() or "2009_ORDINI" not in (root / SQL).read_text("utf-8")


# ---------------------------------------------------------------------------
# R04a-118: results are never lost, a huge number is a refusal
# ---------------------------------------------------------------------------


def test_a_stored_result_and_its_score_survive_a_second_database_that_leaves_the_candidates_without_one(open_demo, tmp_path) -> None:
    root = open_demo
    db_extract(root, probes=write_import(tmp_path, f"{CLEAN},100,100,0,26,26", f"{ORPHANS},50,40,3,100,100"), date="2026-12-30")
    landscape = (root / LANDSCAPE).read_bytes().decode("utf-8")
    second = (
        '    - id: "OTHER_ORA"\n      access: "pending"\n      owner: "team-dba"\n      blocker: "not released yet"\n'
        '      probe_allowed: false\n      engine: "oracle"\n      env: "test"\n'
    )
    (root / LANDSCAPE).write_bytes((landscape + second).encode("utf-8"))
    refresh_manifest(root)  # two databases and no catalog: no table names its database, so no candidate has one
    run = db_extract(root)
    rows = {row["candidate"]: row for row in probe_rows(root)}
    assert set(rows) == {CLEAN, ORPHANS} and {row["status"] for row in rows.values()} == {"done"} and {row["database"] for row in rows.values()} == {""}
    assert [rows[CLEAN][c] for c in PROBE_HEADER[3:]] == ["100", "100", "0", "26", "26", "2026-12-30"]
    items = {item["id"]: item for item in jsonl(root)}
    assert items[CLEAN]["score"] == 85 and items[ORPHANS]["score"] == -5 and items[CLEAN]["database"] == ""
    assert report(root)["probes"] == {"not_allowed": 0, "pending": 0, "done": 2, "refused": []}
    assert not any("dropped" in warning for warning in run.warnings)
    assert snapshot(root) == snapshot(root) and not (root / SQL).exists()


def test_a_number_of_five_thousand_digits_in_an_import_is_a_probe_error_and_writes_nothing(open_demo, tmp_path) -> None:
    root = open_demo
    db_extract(root)
    before = snapshot(root)
    with pytest.raises(ProbeError) as caught:
        db_extract(root, probes=write_import(tmp_path, f"{CLEAN},10,{'9' * 5000},0,5,5"), date="2026-12-31")
    assert "line 2" in str(caught.value) and "child_nonnull" in str(caught.value) and "9999" not in str(caught.value)
    assert snapshot(root) == before
