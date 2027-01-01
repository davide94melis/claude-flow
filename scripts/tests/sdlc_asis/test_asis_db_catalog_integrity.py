"""Plan 04a, Task 8, fix round 1 (R04a-109) - ``db_catalog``: what an export may not hold or repeat.

Control characters, free text redacted once at read time (the catalog, the model and the normalized files hold the same
text), repeated keys, and the minor holes of the first round. Every name is invented.
"""
from __future__ import annotations

import csv
import io
import random
import time
from pathlib import Path

import pytest
from catalog_data import (
    EMPTY_DDL,
    csv_text,
    export_files,
    load,
    merged,
    refusal,
    with_rows,
    write_export,
)

from sdlc_asis import db_catalog, db_catalog_csv
from sdlc_asis.discovery_screen import personal_data
from sdlc_asis.db_catalog import merge_catalog, normalized_files, read_catalog
from sdlc_asis.egress import redact

PHONE = "+39 333 1234567"
MARKER = "<X>"


# ---------------------------------------------------------------------------
# (1) control characters
# ---------------------------------------------------------------------------

CONTROLS = ["\x00", "\x01", "\x08", "\x0b", "\x0c", "\x0e", "\x1f", "\x7f"]
PLACES = [  # file, row of the file, index of the cell, the cell with a marker where the character goes
    ("columns.csv", 3, 2, "COL<X>"),  # an identifier
    ("column_comments.csv", 0, 3, "Credit<X>line"),  # a comment
    ("column_comments.csv", 0, 3, "mario.rossi<X>@example.com"),  # an e-mail split by the character
    ("table_comments.csv", 0, 2, "Customer<X>master"),
    ("constraints.csv", 4, 7, "FIDO <X>>= 0"),
]


@pytest.mark.parametrize("control", CONTROLS)
@pytest.mark.parametrize("name, row, index, cell", PLACES)
def test_a_control_character_is_refused_with_file_and_line_and_never_repeated(
    tmp_path: Path, control: str, name: str, row: int, index: int, cell: str
) -> None:
    files = export_files()
    rows = files[name]
    rows[row] = rows[row][:index] + (cell,) + rows[row][index + 1:]
    files[name] = csv_text(name, rows).replace(MARKER, control)
    message = refusal(tmp_path, files)
    assert f"{name} line {row + 2}: " in message and "control character" in message
    assert control not in message and "mario" not in message and "Credit" not in message


def test_a_control_character_in_the_header_is_refused_on_line_one(tmp_path: Path) -> None:
    text = csv_text("columns.csv", export_files()["columns.csv"]).replace("owner", "own\x00er", 1)
    assert "columns.csv line 1: " in refusal(tmp_path, {"columns.csv": text})


def test_the_line_of_a_control_character_counts_the_line_breaks_inside_the_cells(tmp_path: Path) -> None:
    rows = [("OFAPP", "A", "one\ntwo\nthree"), ("OFAPP", "B", "x<X>y")]
    text = csv_text("table_comments.csv", rows).replace(MARKER, "\x00")
    message = refusal(tmp_path, {"columns.csv": export_files()["columns.csv"], "table_comments.csv": text})
    assert "table_comments.csv line 5: " in message  # the header, a record of three lines, then this one


def test_a_tab_and_a_line_break_inside_a_comment_are_not_control_characters(tmp_path: Path) -> None:
    files = export_files()
    files["table_comments.csv"] = [("OFAPP", "CLIENTI", "a\tb\nc")]
    assert load(tmp_path, files).files["table_comments.csv"][0][2] == "a b c"  # accepted, and on one line (R04a-112)


# ---------------------------------------------------------------------------
# (2) free text redacted once, at read time
# ---------------------------------------------------------------------------


def phone_export() -> dict:
    files = export_files()
    files["table_comments.csv"] = [("OFAPP", "CLIENTI", f"Call {PHONE} for the master")]
    files["column_comments.csv"] = [("OFAPP", "CLIENTI", "FIDO", f"Ask 02 1234567, then {PHONE}")]
    files["columns.csv"][2] = files["columns.csv"][2][:9] + (f"'{PHONE}'",)
    files["constraints.csv"][4] = files["constraints.csv"][4][:7] + (f"FIDO <> '{PHONE}'",)
    return files


def test_a_phone_number_in_free_text_reaches_neither_the_model_nor_the_normalized_files(tmp_path: Path) -> None:
    catalog = load(tmp_path, phone_export())
    schema = merge_catalog(EMPTY_DDL, catalog, "OFPROD")
    texts = normalized_files(catalog)
    for text in (repr(schema), repr(catalog.files), *texts.values()):
        assert "1234567" not in text and "+39" not in text
    for name in ("table_comments.csv", "column_comments.csv", "columns.csv", "constraints.csv"):
        assert "PHONE" in texts[name]
    clienti = schema.tables["CLIENTI"]
    fido = {c.name: c for c in clienti.columns}["FIDO"]
    assert clienti.comment == redact(f"Call {PHONE} for the master", language=None).text
    assert fido.comment == redact(f"Ask 02 1234567, then {PHONE}", language=None).text
    assert fido.default == redact(f"'{PHONE}'", language=None).text
    assert clienti.checks[0].condition == redact(f"FIDO <> '{PHONE}'", language=None).text
    assert "PHONE" in clienti.comment and "PHONE" in fido.comment and "PHONE" in fido.default


def test_the_catalog_the_model_and_the_normalized_files_hold_the_same_redacted_text(tmp_path: Path) -> None:
    catalog = load(tmp_path, phone_export())
    schema = merge_catalog(EMPTY_DDL, catalog, "OFPROD")
    texts = normalized_files(catalog)
    table_comment = list(csv.reader(io.StringIO(texts["table_comments.csv"])))[1][2]
    column_comment = list(csv.reader(io.StringIO(texts["column_comments.csv"])))[1][3]
    default = [r for r in csv.reader(io.StringIO(texts["columns.csv"])) if r[2] == "FIDO"][0][9]
    condition = [r for r in csv.reader(io.StringIO(texts["constraints.csv"])) if r[1] == "CK_CLIENTI_FIDO"][0][7]
    clienti = schema.tables["CLIENTI"]
    fido = {c.name: c for c in clienti.columns}["FIDO"]
    assert table_comment == clienti.comment == catalog.files["table_comments.csv"][0][2]
    assert column_comment == fido.comment == catalog.files["column_comments.csv"][0][3]
    assert default == fido.default
    assert condition == clienti.checks[0].condition


def test_reading_the_normalized_folder_again_changes_nothing(tmp_path: Path) -> None:
    original = load(tmp_path / "a", phone_export())
    texts = normalized_files(original)
    folder = tmp_path / "norm"
    folder.mkdir()
    for name, text in texts.items():
        (folder / name).write_bytes(text.encode("utf-8"))
    again = read_catalog(folder)  # the placeholders pass the screen
    assert {n: t.encode("utf-8") for n, t in normalized_files(again).items()} == {
        n: t.encode("utf-8") for n, t in texts.items()}
    assert repr(merge_catalog(EMPTY_DDL, again, "X")) == repr(merge_catalog(EMPTY_DDL, original, "X"))


def test_a_redaction_that_leaves_a_line_break_at_the_end_still_reads_back_byte_for_byte(tmp_path: Path) -> None:
    files = export_files()  # a data tuple on two lines ends in a line break once it is a placeholder
    files["table_comments.csv"] = [("OFAPP", "CLIENTI", "INSERT INTO T VALUES ('Mario',\n'Rossi')")]
    original = load(tmp_path / "a", files)
    comment = original.files["table_comments.csv"][0][2]
    assert "VALUES" in comment and comment == comment.strip()
    texts = normalized_files(original)
    folder = tmp_path / "norm"
    folder.mkdir()
    for name, text in texts.items():
        (folder / name).write_bytes(text.encode("utf-8"))
    assert normalized_files(read_catalog(folder)) == texts


@pytest.mark.parametrize("text", [
    f"Call {PHONE}", "Ask 02 1234567 or 02 7654321", f"{PHONE}RSSMRA85T10A562S", "one 0212345678\ntwo +39 333 1234567",
    "order 123456789012345", "INSERT INTO T VALUES ('Mario', 'Rossi')", "plain text", "",
])
def test_the_redaction_of_a_redacted_text_changes_nothing(text: str) -> None:
    once = redact(text, language=None).text
    assert redact(once, language=None).text == once and not personal_data(once)


def test_a_free_text_is_redacted_once_when_it_is_read_and_never_again(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []
    real = db_catalog_csv.redact

    def counting(text: str, **options):
        calls.append(text)
        return real(text, **options)

    monkeypatch.setattr(db_catalog_csv, "redact", counting)
    rows = [("OFAPP", "T", f"C{n}", str(n), "CHAR", "1", "", "", "Y", "'N'") for n in range(1, 201)]
    catalog = load(tmp_path, {"columns.csv": rows})
    assert calls == ["'N'"]  # one call for two hundred equal defaults
    merge_catalog(EMPTY_DDL, catalog, "OFPROD")
    normalized_files(catalog)
    assert calls == ["'N'"] and not hasattr(db_catalog, "redact")


# ---------------------------------------------------------------------------
# (2b) free text on one line: whitespace collapses before the detectors (R04a-112)
# ---------------------------------------------------------------------------

DUPLICATES = [  # file, the row to repeat, the cell to change, its new value, the column the message names
    ("columns.csv", 1, 3, "9", "column_name"),
    ("constraints.csv", 4, 6, "DISABLED", "constraint_name"),
    ("constraint_columns.csv", 3, 4, "2", "column_name"),
    ("indexes.csv", 2, 3, "UNIQUE", "index_name"),
    ("index_columns.csv", 2, 4, "2", "column_name"),
    ("table_comments.csv", 0, 2, "Another text", "table_name"),
    ("column_comments.csv", 0, 3, "Another text", "column_name"),
]

FREE_TEXT_PLACES = [  # file, row of the file, index of the cell, the cell with a marker where the text goes
    ("table_comments.csv", 0, 2, "Call <X> now"),
    ("column_comments.csv", 0, 3, "Ask <X>"),
    ("columns.csv", 2, 9, "'<X>'"),  # data_default
    ("constraints.csv", 4, 7, "FIDO <> '<X>'"),  # search_condition
]
SPLIT_PHONES = [
    "+39 333\n1234567", "333\t1234567", "+39\u00a0333\u00a01234567", "+39\n333\n1234567", "+39 333 \n\n  1234567",
    "0039\u2003333\t1234567",
]
SPLIT_IBANS = ["IT60X0542811\n101000000123456", "IT60 X054 2811\n1010 0000 0123 456", "IT60X0542811\t101000000123456"]
SPLIT_NAMES = ["mario.rossi\n@example.com", "RSSMRA85T\n10A562S"]  # no detector reads either once it is on one line
ORDINARY = "Credit line,\n  in euro\t\t(EUR)\u00a0only\n\n"


def free_text_export(place: tuple, text: str) -> dict:
    name, row, index, cell = place
    files = export_files()
    rows = files[name]
    rows[row] = rows[row][:index] + (cell.replace(MARKER, text),) + rows[row][index + 1:]
    return files


def one_line(text: str) -> str:
    return " ".join(text.split())


def free_text_cells(schema) -> list[str]:
    """The four free texts of the model, in the order of ``FREE_TEXT_PLACES``."""
    clienti = schema.tables["CLIENTI"]
    fido = {c.name: c for c in clienti.columns}["FIDO"]
    return [clienti.comment, fido.comment, fido.default, clienti.checks[0].condition]


@pytest.mark.parametrize("place", FREE_TEXT_PLACES, ids=lambda p: p[0])
@pytest.mark.parametrize("phone", SPLIT_PHONES, ids=repr)
def test_a_phone_number_split_by_a_line_break_a_tab_or_a_space_is_redacted(tmp_path: Path, place: tuple, phone: str) -> None:
    catalog = load(tmp_path, free_text_export(place, phone))
    schema = merge_catalog(EMPTY_DDL, catalog, "OFPROD")
    texts = normalized_files(catalog)
    for text in (repr(schema), repr(catalog.files), *texts.values()):
        assert "1234567" not in text and "333" not in text and "+39" not in text and "0039" not in text
    assert "PHONE" in texts[place[0]] and "PHONE" in free_text_cells(schema)[FREE_TEXT_PLACES.index(place)]


@pytest.mark.parametrize("place", FREE_TEXT_PLACES, ids=lambda p: p[0])
@pytest.mark.parametrize("iban", SPLIT_IBANS, ids=repr)
def test_an_iban_split_by_a_line_break_or_a_tab_is_refused_without_repeating_it(tmp_path: Path, place: tuple, iban: str) -> None:
    message = refusal(tmp_path, free_text_export(place, iban))
    assert f"{place[0]} line {place[1] + 2}" in message and "IBAN=1" in message
    assert "0542811" not in message and "101000000" not in message and "X054" not in message


@pytest.mark.parametrize("place", FREE_TEXT_PLACES, ids=lambda p: p[0])
@pytest.mark.parametrize("name", SPLIT_NAMES, ids=repr)
def test_an_email_or_a_tax_code_split_by_a_line_break_is_joined_by_one_space(tmp_path: Path, place: tuple, name: str) -> None:
    # the detectors of ``egress`` read neither ``mario.rossi @example.com`` nor ``RSSMRA85T 10A562S`` (a limit of
    # theirs, egress is frozen): what is pinned here is that the line break is gone, the same in every place
    catalog = load(tmp_path, free_text_export(place, name))
    schema = merge_catalog(EMPTY_DDL, catalog, "OFPROD")
    assert all("\n" not in cell for cell in free_text_cells(schema))
    assert one_line(name) in free_text_cells(schema)[FREE_TEXT_PLACES.index(place)]
    assert one_line(name) in normalized_files(catalog)[place[0]]


@pytest.mark.parametrize("place", FREE_TEXT_PLACES, ids=lambda p: p[0])
def test_an_ordinary_multi_line_free_text_becomes_one_line_in_the_catalog_the_model_and_the_files(
    tmp_path: Path, place: tuple
) -> None:
    catalog = load(tmp_path, free_text_export(place, ORDINARY))
    schema = merge_catalog(EMPTY_DDL, catalog, "OFPROD")
    cells = free_text_cells(schema)
    expected = one_line(ORDINARY)
    assert expected == "Credit line, in euro (EUR) only"
    assert expected in cells[FREE_TEXT_PLACES.index(place)]
    assert all(cell == one_line(cell) for cell in cells)
    assert expected in repr(catalog.files[place[0]]) and expected in normalized_files(catalog)[place[0]]


@pytest.mark.parametrize("text", [ORDINARY, *SPLIT_PHONES, *SPLIT_NAMES, "INSERT INTO T VALUES ('Mario',\n'Rossi')"], ids=repr)
def test_a_free_text_with_whitespace_reads_back_byte_for_byte_from_the_normalized_folder(tmp_path: Path, text: str) -> None:
    original = load(tmp_path / "a", free_text_export(FREE_TEXT_PLACES[1], text))
    texts = normalized_files(original)
    folder = tmp_path / "norm"
    folder.mkdir()
    for name, content in texts.items():
        (folder / name).write_bytes(content.encode("utf-8"))
    assert normalized_files(read_catalog(folder)) == texts


def test_whitespace_and_phone_fragments_in_any_mix_read_back_byte_for_byte(tmp_path: Path) -> None:
    rng = random.Random(112)
    pieces = ["alpha", "beta", "+39", "333", "1234567", "02", "'x'", "(", ")", "VALUES", "INSERT INTO T", ",", "<>", "1"]
    spaces = [" ", "  ", "\n", "\t", "\u00a0", " \n ", "\n\n", "\u2003", ""]
    rows = []
    for n in range(1, 401):
        text = "".join(rng.choice(pieces) + rng.choice(spaces) for _ in range(rng.randint(1, 9)))
        if personal_data(one_line(text)):
            continue  # a refusal is tested above: here only what the screen lets through
        rows.append(("OFAPP", "T", f"C{n}", str(n), "CHAR", "1", "", "", "Y", text))
    assert len(rows) > 200  # most of the mixes pass the screen, so the test is not empty
    original = load(tmp_path / "a", {"columns.csv": rows})
    texts = normalized_files(original)
    folder = tmp_path / "norm"
    folder.mkdir()
    for name, content in texts.items():
        (folder / name).write_bytes(content.encode("utf-8"))
    again = read_catalog(folder)
    assert normalized_files(again) == texts and again.files == original.files
    assert all(row[9] == one_line(row[9]) for row in original.files["columns.csv"])


def test_a_free_text_is_screened_and_redacted_on_its_one_line_form_once(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []
    real = db_catalog_csv.redact

    def counting(text: str, **options):
        calls.append(text)
        return real(text, **options)

    monkeypatch.setattr(db_catalog_csv, "redact", counting)
    rows = [("OFAPP", "T", f"C{n}", str(n), "CHAR", "1", "", "", "Y", "'a'\n\t'b'") for n in range(1, 51)]
    load(tmp_path, {"columns.csv": rows})
    assert calls == ["'a' 'b'"]  # the detectors never saw the line break; one call for fifty equal defaults


def test_a_cell_is_one_line_whatever_the_redaction_hands_back(tmp_path: Path, monkeypatch) -> None:
    class Redacted:
        text = " one\ntwo  three\n"

    monkeypatch.setattr(db_catalog_csv, "redact", lambda text, **options: Redacted)
    files = export_files()
    files["table_comments.csv"] = [("OFAPP", "CLIENTI", "anything")]
    assert load(tmp_path, files).files["table_comments.csv"][0][2] == "one two three"


# ---------------------------------------------------------------------------
# (2c) the strip of every cell is pinned: a padded key repeats, a padded integer is read
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pad", [" {} ", "\t{}", "{}\u00a0"], ids=repr)
@pytest.mark.parametrize("name, k, change, value, column", DUPLICATES)
def test_a_key_written_with_padding_is_the_same_key(
    tmp_path: Path, name: str, k: int, change: int, value: str, column: str, pad: str
) -> None:
    files = export_files()
    repeat = list(files[name][k])
    repeat[change] = value
    repeat[0] = pad.format("ofapp")  # ' ofapp ' against OFAPP: the owner is the first cell of every file
    files[name].append(tuple(repeat))
    message = refusal(tmp_path, files)
    assert f"{name} line {len(files[name]) + 1}, column '{column}'" in message and "repeated" in message
    assert f"first on line {k + 2}" in message


def test_the_other_cells_of_a_key_written_with_padding_are_the_same_key(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"].append((" OFAPP", "CLIENTI ", " FIDO ", "9", "DATE", "", "", "", "Y", ""))
    message = refusal(tmp_path, files)
    assert "columns.csv line 9, column 'column_name'" in message and "first on line 4" in message


@pytest.mark.parametrize("name, row, index, padded, expected", [
    ("columns.csv", 2, 3, " 3 ", "3"),  # column_id
    ("columns.csv", 2, 5, "  22\t", "22"),  # data_length
    ("columns.csv", 2, 7, " 2 ", "2"),  # data_scale
    ("constraint_columns.csv", 0, 4, " 1 ", "1"),  # position
    ("index_columns.csv", 0, 4, "\t1", "1"),  # column_position
    ("columns.csv", 2, 8, " N ", "N"),  # nullable (an enumerated cell)
    ("constraints.csv", 0, 6, " ENABLED ", "ENABLED"),  # status
    ("indexes.csv", 0, 3, " UNIQUE", "UNIQUE"),  # uniqueness
])
def test_a_padded_integer_or_enumerated_cell_reads_as_its_value(
    tmp_path: Path, name: str, row: int, index: int, padded: str, expected: str
) -> None:
    files = export_files()
    rows = files[name]
    rows[row] = rows[row][:index] + (padded,) + rows[row][index + 1:]
    assert load(tmp_path, files).files[name][row][index] == expected


# ---------------------------------------------------------------------------
# (3) repeated keys
# ---------------------------------------------------------------------------



@pytest.mark.parametrize("lower_owner", [False, True])
@pytest.mark.parametrize("name, k, change, value, column", DUPLICATES)
def test_a_repeated_key_is_refused_with_file_line_and_column_and_no_cell(
    tmp_path: Path, name: str, k: int, change: int, value: str, column: str, lower_owner: bool
) -> None:
    files = export_files()
    repeat = list(files[name][k])
    repeat[change] = value
    if lower_owner:
        repeat[0] = repeat[0].lower()  # ofapp and OFAPP are one owner for the merge
    original = files[name][k]
    files[name].append(tuple(repeat))
    message = refusal(tmp_path, files)
    assert f"{name} line {len(files[name]) + 1}, column '{column}'" in message and "repeated" in message
    assert f"first on line {k + 2}" in message
    for cell in (*original, *repeat):
        assert len(cell) < 4 or cell not in message


def test_a_repeated_key_is_refused_whatever_the_order_of_the_rows(tmp_path: Path) -> None:
    rng = random.Random(11)
    for attempt in range(6):
        files = export_files()
        files["column_comments.csv"] += [("OFAPP", "CLIENTI", "FIDO", "Another comment"), ("OFAPP", "ORDINI", "NOTE", "x")]
        shuffled = {name: rng.sample(rows, len(rows)) for name, rows in files.items()}
        message = refusal(tmp_path / f"s{attempt}", shuffled)
        assert "column_comments.csv" in message and "'column_name'" in message and "repeated" in message


def test_a_column_written_with_two_spellings_of_its_owner_and_table_is_one_repeated_column(tmp_path: Path) -> None:
    files = export_files()
    files["columns.csv"].append(("ofapp", "clienti", "fido", "9", "DATE", "", "", "", "Y", ""))
    message = refusal(tmp_path, files)
    assert "columns.csv line 9, column 'column_name'" in message and "first on line 4" in message


# ---------------------------------------------------------------------------
# (4) the minor holes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("constraint, line", [("PK_CLIENTI", 2), ("PK_ORDINI", 3), ("FK_ORDINI_CLIENTI", 4), ("UQ_CLIENTI_RS", 5)])
def test_the_column_of_a_key_without_a_position_is_refused(tmp_path: Path, constraint: str, line: int) -> None:
    rows = [r[:4] + ("",) if r[1] == constraint else r for r in export_files()["constraint_columns.csv"]]
    message = refusal(tmp_path, with_rows("constraint_columns.csv", rows))
    assert f"constraint_columns.csv line {line}, column 'position'" in message and "P, U or R" in message


def test_the_column_of_a_check_may_have_no_position(tmp_path: Path) -> None:
    rows = export_files()["constraint_columns.csv"]
    assert rows[4][1] == "CK_CLIENTI_FIDO" and rows[4][4] == ""
    assert len(load(tmp_path, with_rows("constraint_columns.csv", rows)).files["constraint_columns.csv"]) == 5


def test_an_index_column_without_a_name_is_refused_not_taken_for_a_functional_index(tmp_path: Path) -> None:
    rows = export_files()["index_columns.csv"]
    rows[2] = rows[2][:3] + ("",) + rows[2][4:]
    message = refusal(tmp_path, with_rows("index_columns.csv", rows))
    assert "index_columns.csv line 4, column 'column_name': must not be empty" in message


def test_a_line_of_two_quotes_is_a_record_of_one_cell_and_a_line_of_blanks_is_not_a_record(tmp_path: Path) -> None:
    rows = export_files()["columns.csv"]
    head = csv_text("columns.csv", rows[:2])
    message = refusal(tmp_path, {"columns.csv": head + '""\n'})
    assert "columns.csv line 4: 1 cells, the header has 10" in message
    assert refusal(tmp_path / "b", {"columns.csv": head + '"",,\n'}).startswith("columns.csv line 4: 3 cells")
    blank = csv_text("columns.csv", rows) + "   \n\n\t\n"
    assert len(load(tmp_path / "c", {"columns.csv": blank}).files["columns.csv"]) == 7


def test_a_columns_file_without_rows_is_refused_by_name(tmp_path: Path) -> None:
    for attempt, files in enumerate(({"columns.csv": []}, with_rows("columns.csv", []))):
        message = refusal(tmp_path / str(attempt), files)
        assert "columns.csv" in message and "no rows" in message


@pytest.mark.parametrize("parent", ["CK_CLIENTI_FIDO", "SYS_V001", "SYS_O001", "FK_ORDINI_CLIENTI"])
def test_a_foreign_key_must_point_at_a_primary_or_a_unique_constraint(tmp_path: Path, parent: str) -> None:
    rows = export_files()["constraints.csv"]
    rows[2] = ("OFAPP", "FK_ORDINI_CLIENTI", "R", "ORDINI", "OFAPP", parent, "ENABLED", "")
    message = refusal(tmp_path, with_rows("constraints.csv", rows))
    assert "constraints.csv line 4, column 'r_constraint_name'" in message and parent not in message


def test_a_foreign_key_may_point_at_a_unique_constraint(tmp_path: Path) -> None:
    rows = export_files()["constraints.csv"]
    rows[2] = ("OFAPP", "FK_ORDINI_CLIENTI", "R", "ORDINI", "OFAPP", "UQ_CLIENTI_RS", "ENABLED", "")
    (fk,) = merged(tmp_path, with_rows("constraints.csv", rows)).tables["ORDINI"].foreign_keys
    assert fk.parent_columns == ("RAGIONE_SOCIALE",)


@pytest.mark.parametrize("constraint, line, elsewhere", [
    ("PK_CLIENTI", 2, "NOTE"), ("FK_ORDINI_CLIENTI", 4, "FIDO"), ("UQ_CLIENTI_RS", 5, "NOTE")])
@pytest.mark.parametrize("column", ["GHOST", None])  # None: a column of another table than the one of the key
def test_the_column_of_a_key_must_be_a_column_of_its_table(
    tmp_path: Path, constraint: str, line: int, elsewhere: str, column: str | None
) -> None:
    column = column or elsewhere
    rows = [r[:3] + (column,) + r[4:] if r[1] == constraint else r for r in export_files()["constraint_columns.csv"]]
    message = refusal(tmp_path, with_rows("constraint_columns.csv", rows))
    assert f"constraint_columns.csv line {line}, column 'column_name'" in message and column not in message


def test_the_columns_of_a_key_are_matched_in_any_letter_case(tmp_path: Path) -> None:
    rows = [r[:3] + (r[3].lower(),) + r[4:] for r in export_files()["constraint_columns.csv"]]
    clienti = merged(tmp_path, with_rows("constraint_columns.csv", rows)).tables["CLIENTI"]
    assert clienti.primary_key is not None and clienti.primary_key.columns == ("ID_CLIENTE",)


def test_the_keys_of_a_table_the_export_does_not_list_are_not_checked_and_not_in_the_model(tmp_path: Path) -> None:
    files = export_files()
    files["constraints.csv"] += [("OFAPP", "PK_ELSEWHERE", "P", "ELSEWHERE", "", "", "ENABLED", "")]
    files["constraint_columns.csv"] += [("OFAPP", "PK_ELSEWHERE", "ELSEWHERE", "ID", "1")]
    assert "ELSEWHERE" not in merged(tmp_path, files).tables


def test_a_quote_that_never_closes_in_a_big_file_gets_the_message_of_a_cell_over_the_limit(tmp_path: Path) -> None:
    text = 'owner,table_name,comments\nOFAPP,T,"never closed\n' + "OFAPP,U,line\n" * 20_000  # about 260 KB
    message = refusal(tmp_path, {"columns.csv": export_files()["columns.csv"], "table_comments.csv": text})
    assert "table_comments.csv line 2: a cell is longer than 131072 characters, or a quote on this line never closes" in message
    assert "never closed" not in message


# ---------------------------------------------------------------------------
# linear time: four times the rows cost less than eight times the time
# ---------------------------------------------------------------------------


def big_export(tables: int, per_table: int) -> dict:
    rows, comments = [], []
    for t in range(tables):
        for c in range(per_table):
            default = "'N'" if c % 5 == 0 else ""
            rows.append(("OFAPP", f"TAB_{t:05d}", f"COL_{c:03d}", str(c + 1), "VARCHAR2", "30", "", "", "Y" if c else "N", default))
            comments.append(("OFAPP", f"TAB_{t:05d}", f"COL_{c:03d}", f"Column {c} of the table number {t}"))
    return {"columns.csv": rows, "column_comments.csv": comments}


def test_four_times_the_columns_cost_less_than_eight_times_the_time(tmp_path: Path) -> None:
    def best(tables: int) -> float:
        folder = write_export(tmp_path / f"big{tables}", big_export(tables, 20))
        times = []
        for _ in range(2):
            started = time.perf_counter()
            catalog = read_catalog(folder)
            schema = merge_catalog(EMPTY_DDL, catalog, "OFPROD")
            texts = normalized_files(catalog)
            times.append(time.perf_counter() - started)
        assert len(schema.tables) == tables and len(texts["columns.csv"].splitlines()) == tables * 20 + 1
        return min(times)

    small = best(400)
    large = best(1600)
    assert large < 8 * max(small, 0.01), (small, large)
