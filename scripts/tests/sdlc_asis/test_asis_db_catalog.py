"""Plan 04a, Task 8 - ``db_catalog``: the export of a database catalog (CSV files read by path) and its merge with the DDL.

Every name is invented. The export of the tests is written the way a DBA would hand it over: some files, a header, rows.
"""
from __future__ import annotations

import csv
import io
import random
import re
import time
from pathlib import Path

import pytest

from sdlc_asis.db_catalog import (
    CATALOG_FILES,
    MAX_BYTES,
    MAX_ROWS,
    CatalogError,
    column_type,
    merge_catalog,
    normalized_files,
    read_catalog,
)
from sdlc_asis.db_ddl import DdlFile, parse_ddl

EMAIL = "mario.rossi@example.com"
IBAN = "IT60X0542811101000000123456"
CF = "RSSMRA85T10A562S"
SECRET = "password='hunter2abc'"


def export_files() -> dict[str, list[tuple[str, ...]]]:
    """A small export: two tables, keys, a foreign key, indexes (one for the PK, one functional), comments."""
    return {
        "columns.csv": [
            ("OFAPP", "CLIENTI", "ID_CLIENTE", "1", "NUMBER", "22", "10", "0", "N", ""),
            ("OFAPP", "CLIENTI", "RAGIONE_SOCIALE", "2", "VARCHAR2", "30", "", "", "Y", ""),
            ("OFAPP", "CLIENTI", "FIDO", "3", "NUMBER", "22", "10", "2", "Y", "0 "),
            ("OFAPP", "ORDINI", "ID_ORDINE", "1", "NUMBER", "22", "", "", "N", ""),
            ("OFAPP", "ORDINI", "ID_CLIENTE", "2", "NUMBER", "22", "10", "0", "N", ""),
            ("OFAPP", "ORDINI", "TS", "3", "TIMESTAMP(6)", "11", "", "6", "Y", "SYSTIMESTAMP"),
            ("OFAPP", "ORDINI", "NOTE", "4", "CLOB", "4000", "", "", "Y", ""),
        ],
        "constraints.csv": [
            ("OFAPP", "PK_CLIENTI", "P", "CLIENTI", "", "", "ENABLED", ""),
            ("OFAPP", "PK_ORDINI", "P", "ORDINI", "", "", "ENABLED", ""),
            ("OFAPP", "FK_ORDINI_CLIENTI", "R", "ORDINI", "OFAPP", "PK_CLIENTI", "ENABLED", ""),
            ("OFAPP", "UQ_CLIENTI_RS", "U", "CLIENTI", "", "", "ENABLED", ""),
            ("OFAPP", "CK_CLIENTI_FIDO", "C", "CLIENTI", "", "", "ENABLED", "FIDO >= 0"),
            ("OFAPP", "SYS_C001", "C", "CLIENTI", "", "", "ENABLED", '"ID_CLIENTE" IS NOT NULL'),
            ("OFAPP", "SYS_V001", "V", "ORDINI", "", "", "ENABLED", ""),
            ("OFAPP", "SYS_O001", "O", "ORDINI", "", "", "ENABLED", ""),
        ],
        "constraint_columns.csv": [
            ("OFAPP", "PK_CLIENTI", "CLIENTI", "ID_CLIENTE", "1"),
            ("OFAPP", "PK_ORDINI", "ORDINI", "ID_ORDINE", "1"),
            ("OFAPP", "FK_ORDINI_CLIENTI", "ORDINI", "ID_CLIENTE", "1"),
            ("OFAPP", "UQ_CLIENTI_RS", "CLIENTI", "RAGIONE_SOCIALE", "1"),
            ("OFAPP", "CK_CLIENTI_FIDO", "CLIENTI", "FIDO", ""),
        ],
        "indexes.csv": [
            ("OFAPP", "PK_CLIENTI", "CLIENTI", "UNIQUE"),
            ("OFAPP", "UQ_CLIENTI_RS", "CLIENTI", "UNIQUE"),
            ("OFAPP", "IX_ORDINI_CLIENTE", "ORDINI", "NONUNIQUE"),
            ("OFAPP", "UX_ORDINI_TS", "ORDINI", "UNIQUE"),
            ("OFAPP", "IX_CLIENTI_UPPER", "CLIENTI", "NONUNIQUE"),
        ],
        "index_columns.csv": [
            ("OFAPP", "PK_CLIENTI", "CLIENTI", "ID_CLIENTE", "1"),
            ("OFAPP", "UQ_CLIENTI_RS", "CLIENTI", "RAGIONE_SOCIALE", "1"),
            ("OFAPP", "IX_ORDINI_CLIENTE", "ORDINI", "ID_CLIENTE", "1"),
            ("OFAPP", "UX_ORDINI_TS", "ORDINI", "TS", "1"),
            ("OFAPP", "IX_CLIENTI_UPPER", "CLIENTI", "SYS_NC00004$", "1"),
        ],
        "table_comments.csv": [("OFAPP", "CLIENTI", "Customer master")],
        "column_comments.csv": [("OFAPP", "CLIENTI", "FIDO", "Credit line, in euro")],
    }


def csv_text(name: str, rows: list[tuple[str, ...]], *, eol: str = "\n", upper: bool = False) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator=eol)
    writer.writerow([h.upper() if upper else h for h in CATALOG_FILES[name]])
    writer.writerows(rows)
    return buffer.getvalue()


def write_export(folder: Path, files: dict, **options) -> Path:
    """Write ``files`` (name -> rows, or raw text, or raw bytes) in ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        if isinstance(content, bytes):
            data = content
        else:
            text = content if isinstance(content, str) else csv_text(name, content, **options)
            data = text.encode("utf-8")
        (folder / name).write_bytes(data)
    return folder


def load(tmp_path: Path, files: dict | None = None, **options):
    return read_catalog(write_export(tmp_path / "export", export_files() if files is None else files, **options))


def with_rows(name: str, rows: list[tuple[str, ...]]) -> dict:
    files = export_files()
    files[name] = rows
    return files


def ddl_of(text: str, *data: str):
    files = [DdlFile("repo", "db/a.sql", text, "code")]
    files += [DdlFile("repo", f"db/seed{i}.sql", seed, "data") for i, seed in enumerate(data)]
    return parse_ddl(files)


EMPTY_DDL = ddl_of("")


def merged(tmp_path: Path, files: dict | None = None, ddl=EMPTY_DDL, database: str = "OFPROD"):
    return merge_catalog(ddl, load(tmp_path, files), database)


def refusal(tmp_path: Path, files: dict, **limits) -> str:
    with pytest.raises(CatalogError) as caught:
        read_catalog(write_export(tmp_path / "bad", files), **limits)
    return str(caught.value)


# ---------------------------------------------------------------------------
# the model of an export
# ---------------------------------------------------------------------------


def test_a_minimal_export_gives_the_tables_the_keys_and_the_declared_foreign_key(tmp_path: Path) -> None:
    schema = merged(tmp_path)
    clienti, ordini = schema.tables["CLIENTI"], schema.tables["ORDINI"]
    assert sorted(schema.tables) == ["CLIENTI", "ORDINI"]
    assert (clienti.source, ordini.source, clienti.database, clienti.schema, clienti.kind) == ("catalog", "catalog", "OFPROD", "OFAPP", "table")
    assert (clienti.repo, clienti.path, clienti.line) == (None, None, None)
    assert [c.name for c in clienti.columns] == ["ID_CLIENTE", "RAGIONE_SOCIALE", "FIDO"]
    assert clienti.primary_key is not None and (clienti.primary_key.name, clienti.primary_key.columns) == ("PK_CLIENTI", ("ID_CLIENTE",))
    assert [(u.name, u.columns) for u in clienti.unique] == [("UQ_CLIENTI_RS", ("RAGIONE_SOCIALE",))]
    (fk,) = ordini.foreign_keys
    assert (fk.name, fk.columns, fk.parent_table, fk.parent_columns, fk.status) == (
        "FK_ORDINI_CLIENTI", ("ID_CLIENTE",), "CLIENTI", ("ID_CLIENTE",), "ENABLED")
    assert clienti.comment == "Customer master" and clienti.columns[2].comment == "Credit line, in euro"
    assert (schema.only_in_ddl, schema.only_in_catalog) == ((), ("CLIENTI", "ORDINI"))


def test_the_real_export_noise_does_not_enter_the_model(tmp_path: Path) -> None:
    schema = merged(tmp_path)
    clienti, ordini = schema.tables["CLIENTI"], schema.tables["ORDINI"]
    assert [c.name for c in clienti.checks] == ["CK_CLIENTI_FIDO"]  # the NOT NULL row and V and O are not checks
    assert clienti.checks[0].condition == "FIDO >= 0"
    assert [i.name for i in clienti.indexes] == []  # PK and UQ are held by their constraints, the other is functional
    assert [(i.name, i.columns, i.unique) for i in ordini.indexes] == [
        ("IX_ORDINI_CLIENTE", ("ID_CLIENTE",), False), ("UX_ORDINI_TS", ("TS",), True)]
    assert all(i.line is None for i in ordini.indexes)
    assert ordini.checks == () and len(ordini.unique) == 0
    assert "SYS_NC" not in repr(schema)


@pytest.mark.parametrize("args, expected", [
    (("VARCHAR2", "30", "", ""), "VARCHAR2(30)"), (("NVARCHAR2", "10", "", ""), "NVARCHAR2(10)"),
    (("CHAR", "1", "", ""), "CHAR(1)"), (("NCHAR", "2", "", ""), "NCHAR(2)"), (("RAW", "16", "", ""), "RAW(16)"),
    (("NUMBER", "22", "", ""), "NUMBER"), (("NUMBER", "22", "10", ""), "NUMBER(10)"),
    (("NUMBER", "22", "10", "0"), "NUMBER(10)"), (("NUMBER", "22", "10", "2"), "NUMBER(10,2)"),
    (("NUMBER", "22", "", "0"), "NUMBER"), (("NUMBER", "22", "", "2"), "NUMBER(*,2)"),
    (("NUMBER", "22", "5", "-2"), "NUMBER(5,-2)"), (("DATE", "7", "", ""), "DATE"),
    (("TIMESTAMP(6)", "11", "", "6"), "TIMESTAMP(6)"), (("clob", "4000", "", ""), "CLOB"), (("VARCHAR2", "", "", ""), "VARCHAR2"),
])
def test_the_type_of_a_column_is_synthesized_from_the_dictionary_columns(args: tuple, expected: str) -> None:
    assert column_type(*args) == expected


def test_the_types_nullability_and_defaults_come_from_the_export(tmp_path: Path) -> None:
    columns = {c.name: c for c in merged(tmp_path).tables["CLIENTI"].columns}
    assert [columns[n].type for n in columns] == ["NUMBER(10)", "VARCHAR2(30)", "NUMBER(10,2)"]
    assert [columns[n].nullable for n in columns] == [False, True, True]
    assert [columns[n].default for n in columns] == [None, None, "0"]  # the blank at the end of a default goes


def test_a_foreign_key_status_is_enabled_disabled_or_empty_for_enabled(tmp_path: Path) -> None:
    for status, expected in (("DISABLED", "DISABLED"), ("ENABLED", "ENABLED"), ("", "ENABLED")):
        rows = [r if r[1] != "FK_ORDINI_CLIENTI" else r[:6] + (status, "") for r in export_files()["constraints.csv"]]
        fk = merged(tmp_path / (status or "empty"), with_rows("constraints.csv", rows)).tables["ORDINI"].foreign_keys[0]
        assert fk.status == expected


def test_a_foreign_key_can_point_at_a_key_of_another_owner(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"] += [("OFREF", "STATI", "COD", "1", "CHAR", "2", "", "", "N", "")]
    files["constraints.csv"] += [
        ("OFREF", "PK_STATI", "P", "STATI", "", "", "ENABLED", ""),
        ("OFAPP", "FK_ORDINI_STATI", "R", "ORDINI", "OFREF", "PK_STATI", "ENABLED", ""),
    ]
    files["constraint_columns.csv"] += [
        ("OFREF", "PK_STATI", "STATI", "COD", "1"), ("OFAPP", "FK_ORDINI_STATI", "ORDINI", "ID_ORDINE", "1")]
    fks = {f.name: f for f in merged(tmp_path, files).tables["ORDINI"].foreign_keys}
    assert (fks["FK_ORDINI_STATI"].parent_table, fks["FK_ORDINI_STATI"].parent_columns) == ("STATI", ("COD",))


# ---------------------------------------------------------------------------
# the merge with the DDL
# ---------------------------------------------------------------------------

DDL = """\
-- customers
CREATE TABLE CLIENTI (
  ID_CLIENTE NUMBER(8) NOT NULL,
  RAGIONE_SOCIALE VARCHAR2(20),
  FIDO NUMBER(8,1) NOT NULL,
  ONLY_DDL_COL DATE,
  CONSTRAINT PK_DDL PRIMARY KEY (ID_CLIENTE)
);
COMMENT ON TABLE CLIENTI IS 'Customers from the script';
COMMENT ON COLUMN OFAPP.CLIENTI.ONLY_DDL_COL IS 'Only the script knows it';
COMMENT ON COLUMN OFAPP.CLIENTI.RAGIONE_SOCIALE IS 'Name from the script';
CREATE INDEX IX_DDL ON OFAPP.CLIENTI (RAGIONE_SOCIALE);
GRANT SELECT ON OFAPP.CLIENTI TO REPORTING;
CREATE TABLE OFAPP.LEGACY_ONLY (ID NUMBER);
CREATE VIEW OFAPP.ORDINI AS SELECT * FROM OFAPP.CLIENTI;
"""


def test_the_merge_keeps_the_sources_the_ddl_only_tables_and_the_catalog_only_tables(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"] += [("OFAPP", "NUOVA", "ID", "1", "NUMBER", "22", "", "", "N", "")]
    schema = merged(tmp_path, files, ddl_of(DDL))
    assert schema.only_in_ddl == ("LEGACY_ONLY",)
    assert schema.only_in_catalog == ("NUOVA",)
    assert {n: t.source for n, t in schema.tables.items()} == {
        "CLIENTI": "ddl+catalog", "LEGACY_ONLY": "ddl", "NUOVA": "catalog", "ORDINI": "ddl+catalog"}
    assert list(schema.tables) == sorted(schema.tables)
    assert schema.tables["LEGACY_ONLY"].database is None and schema.tables["CLIENTI"].database == "OFPROD"


def test_a_common_table_keeps_the_place_in_the_ddl_and_the_catalog_wins_on_the_structure(tmp_path: Path) -> None:
    ddl = ddl_of(DDL)
    old = ddl.schema.tables["CLIENTI"]
    new = merged(tmp_path, ddl=ddl).tables["CLIENTI"]
    assert (new.repo, new.path, new.line) == (old.repo, old.path, old.line) and old.line == 2
    assert (old.schema, new.schema) == ('', 'OFAPP')  # the owner of the export is the schema
    assert new.grants == old.grants and new.grants[0].grantee == "REPORTING"
    assert [c.name for c in new.columns] == ["ID_CLIENTE", "RAGIONE_SOCIALE", "FIDO"]  # ONLY_DDL_COL is not in the catalog
    by_name = {c.name: c for c in new.columns}
    assert by_name["FIDO"].nullable is True and by_name["FIDO"].type == "NUMBER(10,2)"  # the DDL said NOT NULL, NUMBER(8,1)
    assert by_name["ID_CLIENTE"].type == "NUMBER(10)" and new.primary_key.name == "PK_CLIENTI"  # and PK_DDL
    assert by_name["FIDO"].line == {c.name: c.line for c in old.columns}["FIDO"] == 5  # the line of the DDL stays (the export has 4)


def test_a_comment_of_the_export_wins_and_one_it_lacks_stays_the_one_of_the_ddl(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"] += [("OFAPP", "CLIENTI", "ONLY_DDL_COL", "4", "DATE", "7", "", "", "Y", "")]
    new = merged(tmp_path, files, ddl_of(DDL)).tables["CLIENTI"]
    by_name = {c.name: c for c in new.columns}
    assert new.comment == "Customer master"
    assert by_name["ONLY_DDL_COL"].comment == "Only the script knows it" and by_name["RAGIONE_SOCIALE"].comment == "Name from the script"
    assert by_name["FIDO"].comment == "Credit line, in euro"
    plain = {k: v for k, v in export_files().items() if k not in ("table_comments.csv", "column_comments.csv")}
    assert merged(tmp_path / "b", plain, ddl_of(DDL)).tables["CLIENTI"].comment == "Customers from the script"


def test_a_file_without_rows_leaves_the_constraints_and_the_indexes_of_the_ddl(tmp_path: Path) -> None:
    files = {"columns.csv": export_files()["columns.csv"]}
    old = ddl_of(DDL).schema.tables["CLIENTI"]
    new = merged(tmp_path, files, ddl_of(DDL)).tables["CLIENTI"]
    assert (new.primary_key, new.indexes) == (old.primary_key, old.indexes) and new.primary_key.name == "PK_DDL"
    assert new.indexes[0].name == "IX_DDL" and new.indexes[0].line == 12
    with_files = merged(tmp_path / "b", export_files(), ddl_of(DDL)).tables["CLIENTI"]
    assert with_files.primary_key.name == "PK_CLIENTI" and with_files.indexes == ()  # the export lists indexes: it wins


def test_an_index_of_the_export_keeps_the_line_of_the_same_index_in_the_ddl(tmp_path: Path) -> None:
    files = export_files()
    files["indexes.csv"] += [("OFAPP", "IX_DDL", "CLIENTI", "NONUNIQUE")]
    files["index_columns.csv"] += [("OFAPP", "IX_DDL", "CLIENTI", "RAGIONE_SOCIALE", "1")]
    (index,) = merged(tmp_path, files, ddl_of(DDL)).tables["CLIENTI"].indexes
    assert (index.name, index.columns, index.line) == ("IX_DDL", ("RAGIONE_SOCIALE",), 12)


def test_a_view_of_the_ddl_stays_a_view_and_one_only_of_the_catalog_reads_as_a_table(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"] += [("OFAPP", "V_ONLY", "X", "1", "NUMBER", "22", "", "", "Y", "")]
    schema = merged(tmp_path, files, ddl_of(DDL))
    assert schema.tables["ORDINI"].kind == "view" and schema.tables["V_ONLY"].kind == "table"
    assert schema.tables["ORDINI"].source == "ddl+catalog" and schema.views["ORDINI"] == ("CLIENTI",)


def test_the_seed_count_of_a_table_only_in_the_catalog_comes_from_the_data_files(tmp_path: Path) -> None:
    ddl = ddl_of("", "INSERT INTO ORDINI (ID_ORDINE) VALUES (1);\nINSERT INTO ORDINI (ID_ORDINE) VALUES (2);\n")
    schema = merged(tmp_path, ddl=ddl)
    assert schema.tables["ORDINI"].seed_rows == 2 and schema.tables["CLIENTI"].seed_rows == 0


def test_free_text_of_the_export_is_redacted_like_the_free_text_of_the_ddl(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"] += [("OFAPP", "CLIENTI", "TEL", "4", "VARCHAR2", "20", "", "", "Y", "'+39 333 1234567'")]
    files["constraints.csv"] += [("OFAPP", "CK_TEL", "C", "CLIENTI", "", "", "ENABLED", "TEL <> '02 1234567'")]
    files["constraint_columns.csv"] += [("OFAPP", "CK_TEL", "CLIENTI", "TEL", "")]
    clienti = merged(tmp_path, files).tables["CLIENTI"]
    default = {c.name: c.default for c in clienti.columns}["TEL"]
    condition = {c.name: c.condition for c in clienti.checks}["CK_TEL"]
    assert default is not None and "333" not in default and "PHONE" in default
    assert "1234567" not in condition and "PHONE" in condition


def test_a_name_that_two_owners_share_is_one_table_and_one_collision(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"] += [("OFOLD", "CLIENTI", "VECCHIA", "1", "DATE", "7", "", "", "Y", "")]
    schema = merged(tmp_path, files)
    assert schema.collisions == [{"name": "CLIENTI", "schemas": ["OFAPP", "OFOLD"]}]
    assert [c.name for c in schema.tables["CLIENTI"].columns] == ["VECCHIA"]  # the last owner wins, nothing is mixed
    known = ddl_of("CREATE TABLE OFX.CLIENTI (A NUMBER); CREATE TABLE OFY.CLIENTI (B NUMBER);")
    assert merged(tmp_path / "b", files, known).collisions == [{"name": "CLIENTI", "schemas": ["OFAPP", "OFOLD", "OFX", "OFY"]}]


def test_the_merge_does_not_change_the_ddl_result(tmp_path: Path) -> None:
    ddl = ddl_of(DDL)
    before = repr(ddl.schema)
    merged(tmp_path, ddl=ddl)
    assert repr(ddl.schema) == before and ddl.schema.only_in_ddl == ()


# ---------------------------------------------------------------------------
# the lines of a column that only the catalog knows
# ---------------------------------------------------------------------------


def test_a_column_only_of_the_catalog_has_the_line_it_has_in_the_normalized_columns_file(tmp_path: Path) -> None:
    schema = merged(tmp_path)
    lines = normalized_files(load(tmp_path / "again"))["columns.csv"].split("\n")
    for table, name in (("CLIENTI", "FIDO"), ("ORDINI", "NOTE"), ("CLIENTI", "ID_CLIENTE")):
        column = {c.name: c for c in schema.tables[table].columns}[name]
        assert lines[column.line - 1].startswith(f"OFAPP,{table},{name},")
    assert lines[0].startswith("owner,table_name,column_name,column_id")


def test_the_line_counts_the_line_breaks_inside_the_cells_that_come_before(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"][0] = ("OFAPP", "CLIENTI", "ID_CLIENTE", "1", "NUMBER", "22", "10", "0", "N", "CASE\nWHEN 1=1\nTHEN 2 END")
    schema = merged(tmp_path, files)
    text = normalized_files(load(tmp_path / "again", files))["columns.csv"]
    column = {c.name: c for c in schema.tables["CLIENTI"].columns}["RAGIONE_SOCIALE"]
    assert text.split("\n")[column.line - 1].startswith("OFAPP,CLIENTI,RAGIONE_SOCIALE,")
    assert column.line == 5  # the header, a record of three lines, then this one


# ---------------------------------------------------------------------------
# reading: files, headers, rows
# ---------------------------------------------------------------------------


def test_a_bom_crlf_an_upper_case_header_and_quoted_cells_read_the_same_as_the_plain_export(tmp_path: Path) -> None:
    files = export_files()
    files["table_comments.csv"] = [("OFAPP", "CLIENTI", 'Say "hello", then\nleave')]
    plain = load(tmp_path / "plain", files)
    raw = {n: ("﻿" + csv_text(n, r, eol="\r\n", upper=True)).encode("utf-8") for n, r in files.items()}
    odd = read_catalog(write_export(tmp_path / "odd", raw))
    assert odd.files == plain.files
    assert odd.files["table_comments.csv"][0][2] == 'Say "hello", then\nleave'
    assert normalized_files(odd) == normalized_files(plain)


def test_the_files_are_found_whatever_the_case_of_their_name(tmp_path: Path) -> None:
    folder = write_export(tmp_path / "x", {"COLUMNS.CSV": csv_text("columns.csv", export_files()["columns.csv"])})
    assert len(read_catalog(folder).files["columns.csv"]) == 7


def test_a_folder_called_columns_csv_is_not_the_file(tmp_path: Path) -> None:
    folder = write_export(tmp_path / "x", {"table_comments.csv": [("OFAPP", "CLIENTI", "Customer master")]})
    (folder / "columns.csv").mkdir()
    message = str(pytest.raises(CatalogError, read_catalog, folder).value)
    assert "columns.csv" in message and "not a file" in message


def test_only_columns_csv_is_required_and_the_others_read_as_empty(tmp_path: Path) -> None:
    catalog = load(tmp_path, {"columns.csv": export_files()["columns.csv"]})
    assert set(catalog.files) == set(CATALOG_FILES) and catalog.files["constraints.csv"] == ()
    assert all(rows == () for name, rows in catalog.files.items() if name != "columns.csv")


def test_a_missing_columns_file_a_missing_folder_and_an_empty_file_are_refused(tmp_path: Path) -> None:
    assert "columns.csv" in refusal(tmp_path, {"constraints.csv": export_files()["constraints.csv"]})
    with pytest.raises(CatalogError, match="folder"):
        read_catalog(tmp_path / "nowhere")
    message = refusal(tmp_path / "e", {"columns.csv": ""})
    assert "columns.csv" in message and "header" in message


@pytest.mark.parametrize("name", list(CATALOG_FILES))
def test_a_header_that_differs_is_refused_with_the_file_the_line_and_the_column(tmp_path: Path, name: str) -> None:
    header = list(CATALOG_FILES[name])
    wrong = header[:1] + ["nonsense"] + header[2:]
    text = ",".join(wrong) + "\n"
    files = {"columns.csv": export_files()["columns.csv"]}
    files[name] = text
    message = refusal(tmp_path, files)
    assert name in message and "line 1" in message and f"column 2 must be '{header[1]}'" in message
    assert "nonsense" not in message  # a header that is really a row of data is never repeated


def test_a_header_with_a_column_missing_or_with_an_extra_one_is_refused(tmp_path: Path) -> None:
    short = ",".join(CATALOG_FILES["columns.csv"][:-1]) + "\n"
    assert "column 10 ('data_default') is missing" in refusal(tmp_path, {"columns.csv": short})
    extra = ",".join(CATALOG_FILES["columns.csv"]) + ",more\n"
    assert "11 columns, expected 10" in refusal(tmp_path / "b", {"columns.csv": extra})


def test_a_row_of_another_width_is_refused_with_the_first_missing_column(tmp_path: Path) -> None:
    rows = export_files()["columns.csv"]
    short = refusal(tmp_path, {"columns.csv": rows[:2] + [("OFAPP", "CLIENTI", "FIDO", "3", "NUMBER", "22")]})
    assert "columns.csv line 4" in short and "6 cells" in short and "first missing column 'data_precision'" in short
    long = refusal(tmp_path / "b", {"columns.csv": rows[:1] + [rows[0] + ("extra",)]})
    assert "columns.csv line 3" in long and "11 cells, the header has 10" in long and "missing" not in long


def test_the_line_of_an_error_is_the_first_line_of_the_record(tmp_path: Path) -> None:
    text = "owner,table_name,comments\nOFAPP,T1,\"one\ntwo\nthree\"\nOFAPP,T2,ok\nOFAPP,T3,\"fine\"\nOFAPP,T4\n"
    assert "table_comments.csv line 7" in refusal(tmp_path, {"columns.csv": export_files()["columns.csv"], "table_comments.csv": text})
    bad = "owner,table_name,comments\nOFAPP,T1,\"one\ntwo\"\nOFAPP,T2," + EMAIL + "\n"
    assert "table_comments.csv line 4" in refusal(tmp_path / "b", {"columns.csv": export_files()["columns.csv"], "table_comments.csv": bad})


NUMBERS = [
    ("columns.csv", 3, "column_id"), ("columns.csv", 5, "data_length"), ("columns.csv", 6, "data_precision"),
    ("columns.csv", 7, "data_scale"), ("constraint_columns.csv", 4, "position"), ("index_columns.csv", 4, "column_position"),
]


@pytest.mark.parametrize("name, index, column", NUMBERS)
@pytest.mark.parametrize("cell", ["abc", "1.5", "1e3", "+4", "1_0", "٣", "9" * 40])
def test_a_cell_that_is_not_an_integer_is_refused_with_file_line_and_column(tmp_path: Path, name: str, index: int, column: str, cell: str) -> None:
    files = export_files()
    row = list(files[name][0])
    row[index] = cell
    files[name][0] = tuple(row)
    message = refusal(tmp_path, files)
    assert f"{name} line 2, column '{column}': is not an integer" in message
    assert cell not in message


def test_an_integer_is_canonicalized_and_the_optional_ones_may_be_empty(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"][0] = ("OFAPP", "CLIENTI", "ID_CLIENTE", "007", "NUMBER", "", "", "-0", "N", "")
    row = load(tmp_path, files).files["columns.csv"][0]
    assert (row[3], row[5], row[6], row[7]) == ("7", "", "", "0")
    files["columns.csv"][0] = files["columns.csv"][0][:3] + ("",) + files["columns.csv"][0][4:]
    assert "column 'column_id': is not an integer" in refusal(tmp_path / "b", files)  # the order of the columns needs it


ENUMS = [
    ("constraints.csv", 2, "constraint_type", "X"), ("constraints.csv", 6, "status", "BROKEN"),
    ("columns.csv", 8, "nullable", "MAYBE"), ("columns.csv", 8, "nullable", ""), ("columns.csv", 8, "nullable", "y"),
    ("indexes.csv", 3, "uniqueness", "SOMETIMES"),
]


@pytest.mark.parametrize("name, index, column, cell", ENUMS)
def test_a_value_outside_its_enumeration_is_refused(tmp_path: Path, name: str, index: int, column: str, cell: str) -> None:
    files = export_files()
    files[name][0] = files[name][0][:index] + (cell,) + files[name][0][index + 1:]
    message = refusal(tmp_path, files)
    assert f"{name} line 2, column '{column}': must be one of" in message
    assert f"'{cell}'" not in message


def test_every_constraint_type_the_dictionary_has_is_accepted(tmp_path: Path) -> None:
    for kind in ("P", "U", "R", "C", "V", "O"):
        rows = export_files()["constraints.csv"]
        rows[3] = ("OFAPP", "UQ_CLIENTI_RS", kind, "CLIENTI", "OFAPP", "PK_CLIENTI", "", "FIDO > 0")
        assert len(load(tmp_path / kind, with_rows("constraints.csv", rows)).files["constraints.csv"]) == 8


def test_a_status_may_be_empty_and_the_required_names_may_not(tmp_path: Path) -> None:
    rows = export_files()["constraints.csv"]
    assert load(tmp_path, with_rows("constraints.csv", [r[:6] + ("", r[7]) for r in rows]))
    rows[0] = ("OFAPP", "", "P", "CLIENTI", "", "", "ENABLED", "")
    assert "constraints.csv line 2, column 'constraint_name': must not be empty" in refusal(tmp_path / "b", with_rows("constraints.csv", rows))


def test_a_foreign_key_whose_parent_constraint_is_not_in_the_export_is_refused(tmp_path: Path) -> None:
    rows = export_files()["constraints.csv"]
    rows[2] = ("OFAPP", "FK_ORDINI_CLIENTI", "R", "ORDINI", "OFAPP", "PK_NOWHERE", "ENABLED", "")
    message = refusal(tmp_path, with_rows("constraints.csv", rows))
    assert "constraints.csv line 4, column 'r_constraint_name'" in message and "PK_NOWHERE" not in message
    rows[2] = ("OFAPP", "FK_ORDINI_CLIENTI", "R", "ORDINI", "OFAPP", "", "ENABLED", "")
    assert "line 4, column 'r_constraint_name'" in refusal(tmp_path / "b", with_rows("constraints.csv", rows))
    rows[2] = ("OFAPP", "FK_ORDINI_CLIENTI", "R", "ORDINI", "OFELSE", "PK_CLIENTI", "ENABLED", "")  # right name, wrong owner
    assert "line 4, column 'r_constraint_name'" in refusal(tmp_path / "c", with_rows("constraints.csv", rows))


def test_the_parent_constraint_may_come_after_the_foreign_key_and_the_owner_may_be_empty(tmp_path: Path) -> None:
    rows = export_files()["constraints.csv"]
    rows.append(rows.pop(0))  # the primary key is now the last row
    rows[1] = ("OFAPP", "FK_ORDINI_CLIENTI", "R", "ORDINI", "", "PK_CLIENTI", "ENABLED", "")
    assert merged(tmp_path, with_rows("constraints.csv", rows)).tables["ORDINI"].foreign_keys[0].parent_table == "CLIENTI"


FREE_TEXT = [
    ("table_comments.csv", 2, "comments"), ("column_comments.csv", 3, "comments"),
    ("columns.csv", 9, "data_default"), ("constraints.csv", 7, "search_condition"),
]


@pytest.mark.parametrize("name, index, column", FREE_TEXT)
@pytest.mark.parametrize("cell, detector", [
    (f"Owner {EMAIL}", "EMAIL"), (f"Pay to {IBAN}", "IBAN"), (f"Tax code {CF}", "CF"), (SECRET, "SECRET")])
def test_a_free_text_with_personal_data_is_refused_without_repeating_it(tmp_path: Path, name: str, index: int, column: str, cell: str, detector: str) -> None:
    files = export_files()
    row = list(files[name][0])
    row[index] = cell
    files[name][0] = tuple(row)
    message = refusal(tmp_path, files)
    assert f"{name} line 2, column '{column}'" in message and f"{detector}=1" in message
    for fragment in (EMAIL, IBAN, CF, "hunter2abc", "Owner", "Pay to"):
        assert fragment not in message


def test_an_identifier_that_looks_like_a_tax_code_or_an_iban_is_not_screened(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"][0] = ("OFAPP", "CLIENTI", CF, "1", "NUMBER", "22", "10", "0", "N", "")
    files["table_comments.csv"] = [("OFAPP", "CLIENTI", "Customer master")]
    files["constraints.csv"][1] = ("OFAPP", IBAN, "P", "ORDINI", "", "", "ENABLED", "")
    files["constraint_columns.csv"][1] = ("OFAPP", IBAN, "ORDINI", "ID_ORDINE", "1")
    assert load(tmp_path, files).files["columns.csv"][0][2] == CF


def test_the_repr_of_a_catalog_holds_no_cell(tmp_path: Path) -> None:
    files = export_files()
    files["table_comments.csv"] = [("OFAPP", "CLIENTI", "Customer master")]
    assert "Customer master" not in repr(load(tmp_path, files))


def test_the_size_and_the_rows_of_a_file_are_limited(tmp_path: Path) -> None:
    files = {"columns.csv": export_files()["columns.csv"]}
    size = len(csv_text("columns.csv", files["columns.csv"]).encode("utf-8"))
    assert MAX_BYTES == 50 * 1024 * 1024 and MAX_ROWS == 2_000_000
    assert read_catalog(write_export(tmp_path / "ok", files), max_bytes=size, max_rows=7)
    message = refusal(tmp_path, files, max_bytes=size - 1)
    assert "columns.csv" in message and str(size) in message
    message = refusal(tmp_path / "r", files, max_rows=6)
    assert "columns.csv" in message and "more than 6 rows" in message
    blank = {"columns.csv": csv_text("columns.csv", files["columns.csv"]) + "\n\n"}
    assert read_catalog(write_export(tmp_path / "blank", blank), max_rows=7)  # a blank line is not a row


def test_a_file_that_is_not_utf8_is_refused_by_name(tmp_path: Path) -> None:
    raw = csv_text("table_comments.csv", [("OFAPP", "CLIENTI", "caffè")]).encode("latin-1")
    message = refusal(tmp_path, {"columns.csv": export_files()["columns.csv"], "table_comments.csv": raw})
    assert "table_comments.csv" in message and "export as UTF-8" in message and "caff" not in message


@pytest.mark.parametrize("text", [
    'owner,table_name,comments\nOFAPP,T,"abc"def\n',          # text after a closing quote
    'owner,table_name,comments\nOFAPP,T,"never closed\n',      # the quote does not close
])
def test_malformed_quotes_are_refused_with_file_and_line(tmp_path: Path, text: str) -> None:
    message = refusal(tmp_path, {"columns.csv": export_files()["columns.csv"], "table_comments.csv": text})
    assert "table_comments.csv line 2" in message and "malformed CSV" in message and "abc" not in message


def test_a_cell_over_the_field_limit_is_refused(tmp_path: Path) -> None:
    big = csv_text("table_comments.csv", [("OFAPP", "T", "x" * 131_073)])
    message = refusal(tmp_path, {"columns.csv": export_files()["columns.csv"], "table_comments.csv": big})
    assert "table_comments.csv line 2" in message and "longer than 131072" in message
    ok = csv_text("table_comments.csv", [("OFAPP", "T", "x" * 131_072)])
    assert load(tmp_path / "ok", {"columns.csv": export_files()["columns.csv"], "table_comments.csv": ok})


@pytest.mark.parametrize("files, message", [
    ({"constraints.csv": [("OFAPP", "PK_A", "P", "CLIENTI", "", "", "ENABLED", "")]}, "constraint_columns.csv: no rows"),
    ({"constraint_columns.csv": [("OFAPP", "PK_A", "CLIENTI", "ID_CLIENTE", "1")]}, "constraints.csv: no rows"),
    ({"indexes.csv": [("OFAPP", "IX_A", "CLIENTI", "NONUNIQUE")]}, "index_columns.csv: no rows"),
    ({"index_columns.csv": [("OFAPP", "IX_A", "CLIENTI", "ID_CLIENTE", "1")]}, "indexes.csv: no rows"),
])
def test_a_file_without_the_file_that_completes_it_is_an_incomplete_export(tmp_path: Path, files: dict, message: str) -> None:
    files = {"columns.csv": export_files()["columns.csv"], **files}
    assert message in refusal(tmp_path, files)


def test_a_key_constraint_or_an_index_without_a_row_of_columns_is_refused_with_its_line(tmp_path: Path) -> None:
    rows = export_files()["constraint_columns.csv"]
    message = refusal(tmp_path, with_rows("constraint_columns.csv", [r for r in rows if r[1] != "UQ_CLIENTI_RS"]))
    assert "constraints.csv line 5, column 'constraint_name': the constraint has no row in constraint_columns.csv" in message
    no_fk = [r for r in rows if r[1] != "FK_ORDINI_CLIENTI"]
    assert "constraints.csv line 4" in refusal(tmp_path / "b", with_rows("constraint_columns.csv", no_fk))
    rows = export_files()["index_columns.csv"]
    message = refusal(tmp_path / "c", with_rows("index_columns.csv", [r for r in rows if r[1] != "IX_ORDINI_CLIENTE"]))
    assert "indexes.csv line 4, column 'index_name': the index has no row in index_columns.csv" in message
    check_only = [r for r in export_files()["constraint_columns.csv"] if r[1] != "CK_CLIENTI_FIDO"]
    assert load(tmp_path / "d", with_rows("constraint_columns.csv", check_only))  # a CHECK may have no column row


def test_constraints_that_have_no_columns_to_name_do_not_need_the_other_file(tmp_path: Path) -> None:
    rows = [("OFAPP", "CK_A", "C", "CLIENTI", "", "", "ENABLED", "FIDO > 0"), ("OFAPP", "SYS_V", "V", "ORDINI", "", "", "", "")]
    assert load(tmp_path, {"columns.csv": export_files()["columns.csv"], "constraints.csv": rows})


# ---------------------------------------------------------------------------
# the normalized files
# ---------------------------------------------------------------------------


def test_the_normalized_files_are_always_the_seven_names_with_the_header_alone_for_the_missing_ones(tmp_path: Path) -> None:
    texts = normalized_files(load(tmp_path, {"columns.csv": export_files()["columns.csv"]}))
    assert list(texts) == list(CATALOG_FILES)
    assert texts["indexes.csv"] == "owner,index_name,table_name,uniqueness\n"
    assert texts["columns.csv"].splitlines()[0] == ",".join(CATALOG_FILES["columns.csv"]) and len(texts["columns.csv"].splitlines()) == 8


def test_two_imports_of_the_same_export_in_a_different_order_give_the_same_bytes(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"] += [("OFAPP", "CLIENTI", f"C{n}", str(n), "NUMBER", "22", "", "", "Y", "") for n in (9, 10, 100, 2)]
    reference = normalized_files(load(tmp_path / "ref", files))
    rng = random.Random(7)
    for attempt in range(5):
        shuffled = {name: rng.sample(rows, len(rows)) for name, rows in files.items()}
        again = normalized_files(load(tmp_path / f"s{attempt}", shuffled))
        assert {n: t.encode("utf-8") for n, t in again.items()} == {n: t.encode("utf-8") for n, t in reference.items()}
    ids = [line.split(",")[3] for line in reference["columns.csv"].splitlines()[1:] if line.startswith("OFAPP,CLIENTI,")]
    assert ids == ["1", "2", "2", "3", "9", "10", "100"]


def test_the_order_of_each_file_is_the_one_of_the_contract(tmp_path: Path) -> None:
    texts = normalized_files(load(tmp_path, {
        "columns.csv": [
            ("B", "T", "C10", "10", "DATE", "", "", "", "Y", ""), ("B", "T", "C9", "9", "DATE", "", "", "", "Y", ""),
            ("A", "U", "C1", "1", "DATE", "", "", "", "Y", ""), ("A", "T", "C2", "2", "DATE", "", "", "", "Y", ""),
        ],
        "constraints.csv": [("A", "Z", "C", "T", "", "", "", "X > 1"), ("A", "Y", "C", "T", "", "", "", "X > 2"), ("A", "A", "C", "S", "", "", "", "X > 3")],
        "constraint_columns.csv": [("A", "K", "T", "C10", "10"), ("A", "K", "T", "C9", "9"), ("A", "J", "T", "C1", "")],
        "indexes.csv": [("A", "Y", "T", "UNIQUE"), ("A", "X", "T", "UNIQUE"), ("A", "W", "S", "UNIQUE")],
        "index_columns.csv": [("A", "Y", "T", "C10", "10"), ("A", "Y", "T", "C9", "9"), ("A", "X", "T", "C1", "1"), ("A", "W", "S", "C1", "1")],
        "table_comments.csv": [("B", "T", "x"), ("A", "T", "y")],
        "column_comments.csv": [("A", "T", "C2", "x"), ("A", "T", "C1", "y")],
    }))
    first = {name: [line.split(",")[:3] for line in text.splitlines()[1:]] for name, text in texts.items()}
    assert [r[2] for r in first["columns.csv"]] == ["C2", "C1", "C9", "C10"]
    assert [r[1] for r in first["constraints.csv"]] == ["A", "Y", "Z"]
    assert [r[3] for r in (line.split(",") for line in texts["constraint_columns.csv"].splitlines()[1:])] == ["C1", "C9", "C10"]
    assert [r[1] for r in first["indexes.csv"]] == ["W", "X", "Y"]
    assert [line.split(",")[3] for line in texts["index_columns.csv"].splitlines()[1:]] == ["C1", "C1", "C9", "C10"]
    assert [r[0] for r in first["table_comments.csv"]] == ["A", "B"]
    assert [r[2] for r in first["column_comments.csv"]] == ["C1", "C2"]


def test_the_normalized_text_is_lf_only_and_reads_back_to_the_same_catalog(tmp_path: Path) -> None:
    files = export_files()
    files["table_comments.csv"] = [("OFAPP", "CLIENTI", 'Say "hello", then\nleave')]
    original = load(tmp_path / "a", files)
    texts = normalized_files(original)
    assert all("\r" not in text and text.endswith("\n") for text in texts.values())
    folder = tmp_path / "norm"
    folder.mkdir()
    for name, text in texts.items():
        (folder / name).write_bytes(text.encode("utf-8"))
    again = read_catalog(folder)
    assert normalized_files(again) == texts
    assert again.files["table_comments.csv"] == original.files["table_comments.csv"]
    # the re-read export, whose optional files are header-only or full, merges to the same schema
    assert repr(merge_catalog(EMPTY_DDL, again, "X")) == repr(merge_catalog(EMPTY_DDL, original, "X"))


def test_a_re_read_of_the_normalized_files_keeps_the_ddl_constraints_when_the_export_had_none(tmp_path: Path) -> None:
    original = load(tmp_path / "a", {"columns.csv": export_files()["columns.csv"]})
    folder = tmp_path / "norm"
    folder.mkdir()
    for name, text in normalized_files(original).items():
        (folder / name).write_bytes(text.encode("utf-8"))
    ddl = ddl_of(DDL)
    assert repr(merge_catalog(ddl, read_catalog(folder), "X")) == repr(merge_catalog(ddl, original, "X"))


# ---------------------------------------------------------------------------
# linear time
# ---------------------------------------------------------------------------


def big_export(tables: int, per_table: int) -> dict:
    rows, comments = [], []
    for t in range(tables):
        for c in range(per_table):
            rows.append(("OFAPP", f"TAB_{t:05d}", f"COL_{c:03d}", str(c + 1), "VARCHAR2", "30", "", "", "Y" if c else "N", "'N'" if c % 5 == 0 else ""))
            comments.append(("OFAPP", f"TAB_{t:05d}", f"COL_{c:03d}", f"Column {c} of the table number {t}"))
    return {"columns.csv": rows, "column_comments.csv": comments}


def test_a_catalog_of_a_hundred_thousand_columns_is_read_merged_and_normalized_in_seconds(tmp_path: Path) -> None:
    folder = write_export(tmp_path / "big", big_export(5000, 20))
    started = time.perf_counter()
    catalog = read_catalog(folder)
    schema = merge_catalog(EMPTY_DDL, catalog, "OFPROD")
    texts = normalized_files(catalog)
    elapsed = time.perf_counter() - started
    assert len(schema.tables) == 5000 and len(texts["columns.csv"].splitlines()) == 100_001
    assert elapsed < 12, f"{elapsed:.1f}s for 100000 columns"
