"""Task 4 (plan 04a) - egress limit (a): data written in code leaves only as shape.

A table of literals (``new String[][]{{"Mario","Rossi"},...}``), a flat list of names, a CSV in a text block or
in a string literal is seed data that is not an ``INSERT ... VALUES``: it enters a payload as ``‹VALUES›`` (R41,
invariant 3 point c). The counter-examples matter as much as the positives: a list of column names, a mapping
table of identifiers, the column list of a ``SELECT`` and a call with arguments are code, and stay as they are.
"""
from __future__ import annotations

import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from sdlc_asis import egress, egress_embedded
from sdlc_asis.egress import EgressBlocked, PayloadSource, Redaction, build_payload, findings, redact
from sdlc_asis.egress_embedded import EMBEDDED_LANGUAGES, MIN_DATA_DIGITS, MIN_DATA_STRING, NUMBER, embedded_spans
from sdlc_asis.lexing import literal_spans

_NOW = datetime(2026, 12, 29, 10, 0, 0, tzinfo=timezone.utc)
_NAMES = ("Mario", "Rossi", "Luigi", "Bianchi", "Anna", "Verdi", "Carla", "Neri", "Ugo", "Bassi")


def _now() -> datetime:
    return _NOW


def _build(tmp_path: Path, sources: list[PayloadSource]):
    log = tmp_path / "as-is" / "egress-log.jsonl"
    payload = build_payload(sources, prompt="asis-backend-rules", prompt_version="1.0", log_path=log, now=_now)
    return payload, log


def _assert_shaped(text: str, language: str, expected: str | None = None) -> str:
    """The text left in a payload: no name, same line count, no finding, and redacting it again changes nothing."""
    redaction = redact(text, language=language)
    assert not any(name in redaction.text for name in _NAMES), redaction.text
    assert redaction.text.count("\n") == text.count("\n")
    assert redaction.counts.get("VALUES", 0) >= 1, redaction
    assert findings(redaction.text, language=language) == {}
    again = redact(redaction.text, language=language)
    assert again.text == redaction.text and again.counts == {}
    if expected is not None:
        assert redaction.text == expected
    return redaction.text


def _assert_intact(text: str, language: str | None) -> None:
    assert embedded_spans(text, language) == [], text
    assert redact(text, language=language).text == text


# ---------------------------------------------------------------------------
# the measure of a datum is one source (R04a-9)
# ---------------------------------------------------------------------------


def test_the_measure_of_a_datum_is_defined_here_and_used_by_egress():
    assert (MIN_DATA_STRING, MIN_DATA_DIGITS) == (4, 5)
    assert egress._MIN_DATA_STRING == MIN_DATA_STRING and egress._MIN_DATA_DIGITS == MIN_DATA_DIGITS
    assert egress._NUMBER is NUMBER
    assert EMBEDDED_LANGUAGES == frozenset({"java", "jsp", "javascript", "typescript", "csharp", "json"})
    egress_source = Path(egress.__file__).read_text("utf-8").splitlines()
    assert not any(line.startswith(("_MIN_DATA_STRING =", "_MIN_DATA_DIGITS =", "_NUMBER =")) for line in egress_source)
    source = Path(egress_embedded.__file__).read_text("utf-8")
    assert "egress import" not in source and "import egress" not in source  # no cycle (R04a-9)


# ---------------------------------------------------------------------------
# literal_spans: a literal is not a comment
# ---------------------------------------------------------------------------


def test_literal_spans_tell_a_literal_from_a_comment_with_quotes():
    text = '// "not a literal"\nString a = "yes"; /* \'no\' */ char c = \'x\'; // "nor this"\n'
    assert [text[start:end] for start, end in literal_spans(text, "java")] == ['"yes"', "'x'"]


def test_literal_spans_include_the_delimiters_and_cover_text_blocks_and_templates():
    block = 'String t = """\n  a "b" c\n  """;\n'
    assert [block[s:e] for s, e in literal_spans(block, "java")] == ['"""\n  a "b" c\n  """']
    template = "const t = `a ${b + `c`} d`; // `no`\n"
    assert [template[s:e] for s, e in literal_spans(template, "javascript")] == ["`a ${b + `c`} d`"]
    jsp = '<%-- "x" --%><% String a = "y"; %><!-- "z" -->'
    assert [jsp[s:e] for s, e in literal_spans(jsp, "jsp")] == ['"y"']
    sql = "select 'a', q'[it's]' from t -- 'b'\n"
    assert [sql[s:e] for s, e in literal_spans(sql, "sql")] == ["'a'", "q'[it's]'"]


@pytest.mark.parametrize("language", [None, "cobol", "markdown", "properties", "json", ""])
def test_literal_spans_of_an_unknown_language_or_one_with_no_string_syntax_are_empty(language):
    assert literal_spans('a = "b" # "c"\n', language) == []


# ---------------------------------------------------------------------------
# what is shaped: tables, flat lists, CSV
# ---------------------------------------------------------------------------


def test_a_java_table_of_literals_leaves_as_shape():
    text = 'String[][] T = new String[][]{{"Mario","Rossi"},{"Luigi","Bianchi"},{"Anna","Verdi"}};\n'
    _assert_shaped(text, "java", "String[][] T = new String[][]‹VALUES›;\n")


def test_a_java_table_on_many_lines_keeps_its_line_count():
    text = 'String[][] T = {\n    {"Mario", "Rossi"},\n    {"Luigi", "Bianchi"},\n    {"Anna", "Verdi"},\n};\nint n = 1;\n'
    _assert_shaped(text, "java", "String[][] T = ‹VALUES›\n\n\n\n;\nint n = 1;\n")


def test_a_javascript_array_of_objects_leaves_as_shape():
    text = (
        "const people = [{name:'Mario Rossi', city:'Roma'}, {name:'Luigi Bianchi', city:'Milano'}, "
        "{name:'Anna Verdi', city:'Torino'}];\n"
    )
    _assert_shaped(text, "javascript", "const people = ‹VALUES›;\n")


def test_a_json_array_of_objects_leaves_as_shape():
    text = (
        '[\n  {"name": "Mario Rossi", "city": "Roma", "vip": true},\n  {"name": "Luigi Bianchi", "city": "Milano", '
        '"vip": null},\n  {"name": "Anna Verdi", "city": "Torino", "vip": false}\n]\n'
    )
    _assert_shaped(text, "json", "‹VALUES›" + "\n" * 5)


def test_a_json_document_that_wraps_the_array_keeps_its_key():
    text = '{"customers": [{"n": "Mario Rossi", "c": 1}, {"n": "Luigi Bianchi", "c": 2}, {"n": "Anna Verdi", "c": 3}]}\n'
    _assert_shaped(text, "json", '{"customers": ‹VALUES›}\n')


def test_a_java_text_block_with_csv_rows_leaves_as_shape():
    text = 'String csv = """\n    Mario,Rossi,Roma\n    Luigi,Bianchi,Milano\n    Anna,Verdi,Torino\n    """;\nint n = 1;\n'
    _assert_shaped(text, "java", "String csv = ‹VALUES›\n\n\n\n;\nint n = 1;\n")


def test_a_literal_with_csv_rows_in_escapes_leaves_as_shape():
    text = 'String c = "Mario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi\\n";\n'
    _assert_shaped(text, "java", "String c = ‹VALUES›;\n")


def test_a_flat_list_of_names_with_spaces_leaves_as_shape():
    text = 'String[] NAMES = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri","Ugo Bassi"};\n'
    _assert_shaped(text, "java", "String[] NAMES = ‹VALUES›;\n")


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("typescript", 'const t: string[][] = [["Mario", "Rossi"], ["Luigi", "Bianchi"], ["Anna", "Verdi"]];\n'),
        ("csharp", 'var t = new string[,] {{"Mario", "Rossi"}, {"Luigi", "Bianchi"}, {"Anna", "Verdi"}};\n'),
        ("jsp", '<% String[][] t = {{"Mario", "Rossi"}, {"Luigi", "Bianchi"}, {"Anna", "Verdi"}}; %>\n'),
        ("javascript", "const t = [['Mario', 'Rossi', 12345], ['Luigi', 'Bianchi', 67890], ['Anna', 'Verdi', 11111]];\n"),
        ("java", 'List<String> l = List.of("Mario Rossi", "Luigi Bianchi", "Anna Verdi", "Carla Neri", "Ugo Bassi");\n'),
    ],
)
def test_the_other_languages_and_shapes_leave_as_shape(language, text):
    _assert_shaped(text, language)


@pytest.mark.parametrize("delimiter", [";", "|", "\t"])
def test_the_other_delimiters_of_a_csv_are_read_too(delimiter):
    rows = "\\n".join(delimiter.join(row).replace("\t", "\\t") for row in (("Mario", "Rossi"), ("Luigi", "Bianchi"), ("Anna", "Verdi")))
    _assert_shaped(f'String c = "{rows}";\n', "java", "String c = ‹VALUES›;\n")


def test_a_csv_sequence_inside_a_longer_text_is_shaped_whole():
    text = 'String c = "Names (see below)\\nMario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi\\nthat is all";\n'
    _assert_shaped(text, "java", "String c = ‹VALUES›;\n")


def test_a_quoted_csv_field_may_hold_what_the_rows_may_not():
    rows = '"Mario (Jr), A=B",Roma\\n"Luigi {x}",Milano\\n"Anna",Torino\\n'.replace('"', '\\"')
    _assert_shaped(f'String c = "{rows}";\n', "java", "String c = ‹VALUES›;\n")


def test_an_outer_table_is_one_span_and_a_table_in_a_call_keeps_the_call():
    text = 'load(new String[][]{{"Mario","Rossi"},{"Luigi","Bianchi"},{"Anna","Verdi"}}, true);\n'
    assert _assert_shaped(text, "java", "load(new String[][]‹VALUES›, true);\n")
    spans = embedded_spans(text, "java")
    assert len(spans) == 1 and text[spans[0][0]] == "{" and text[spans[0][1] - 1] == "}"


def test_data_in_a_table_next_to_identifiers_is_still_data():
    text = 'String[][] T = {{"ID_CLIENTE","Mario"},{"RAG_SOC","Rossi"},{"DT_INS","Verdi"}};\n'
    _assert_shaped(text, "java", "String[][] T = ‹VALUES›;\n")


def test_a_table_with_a_long_number_is_data():
    text = "int[][] T = {{1, 12345}, {2, 22222}, {3, 3}};\n"
    assert redact(text, language="java").text == "int[][] T = ‹VALUES›;\n"


def test_brackets_in_strings_and_comments_do_not_count():
    text = (
        'String[][] T = { // }\n    {"Mario (", "Rossi"}, /* ] */\n    {"Luigi }", "Bianchi"},\n    {"Anna", "Ve]rdi"},\n};\n'
    )
    _assert_shaped(text, "java", "String[][] T = ‹VALUES›\n\n\n\n;\n")


# ---------------------------------------------------------------------------
# what is not shaped
# ---------------------------------------------------------------------------


def test_a_list_of_three_column_names_is_code():
    _assert_intact('String[] COLS = {"CUSTOMER_ID","NAME","CREATED_AT"};\n', "java")


def test_a_mapping_table_of_identifiers_is_code():
    # R04a-11: the table the model of phase 2 reads, column to field
    _assert_intact('String[][] MAP = {{"ID_CLIENTE","idCliente"},{"RAG_SOC","ragSoc"},{"DT_INS","dtInserimento"}};\n', "java")


def test_a_longer_list_of_identifiers_is_code_and_a_list_of_names_is_not():
    cols = '{"CUSTOMER_ID","FIRST_NAME","LAST_NAME","CREATED_AT","customer.id","dtInserimento"}'
    _assert_intact(f"String[] COLS = {cols};\n", "java")
    names = '{"Mario","Rossi","Luigi","Bianchi","Anna"}'
    _assert_intact(f"String[] N = {names};\n", "java")  # single words: a known limit, documented in egress.py


def test_the_column_list_of_a_select_in_a_text_block_is_code():
    # R04a-10: a trailing delimiter disqualifies the sequence
    text = 'String q = """\n    SELECT a,\n           b,\n           c,\n           d FROM t\n    """;\n'
    _assert_intact(text, "java")


def test_a_select_list_with_two_columns_per_line_is_code():
    text = 'String q = """\n    SELECT a, b,\n           c, d,\n           e, f FROM t\n    """;\n'
    _assert_intact(text, "java")


@pytest.mark.parametrize(
    "text",
    [
        'String q = "SELECT NAME FROM CUSTOMER WHERE ID = ?";\n',
        "import java.util.List;\nimport java.util.Map;\nimport java.util.Set;\nimport java.io.File;\n",
        "foo(a,\n    b,\n    c);\n",
        "enum Status { ACTIVE, PASSIVE, SUSPENDED, CLOSED, DELETED }\n",
        'enum Status { ACTIVE("Attivo"), PASSIVE("Passivo"), CLOSED("Chiuso") }\n',
        'log.info("Starting the batch", id, name);\n',
        'String c = "Mario,Rossi\\nLuigi,Bianchi\\n";\n',  # two rows
        'String c = "Mario,Rossi\\nLuigi,Bianchi,Roma\\nAnna,Verdi\\n";\n',  # 1, 2, 1 delimiters
        'String c = "Mario,Rossi,\\nLuigi,Bianchi,\\nAnna,Verdi,\\n";\n',  # a trailing delimiter
        'String c = "Mario,\\n,Rossi\\nAnna,Verdi\\n";\n',  # empty cells
        'String c = "name=Mario,city=Roma\\nname=Luigi,city=Milano\\nname=Anna,city=Torino\\n";\n',  # assignments
        'String c = "add(Mario,Rossi)\\nadd(Luigi,Bianchi)\\nadd(Anna,Verdi)\\n";\n',  # calls
        'String c = "{Mario,Rossi}\\n{Luigi,Bianchi}\\n{Anna,Verdi}\\n";\n',  # braces
        'String c = "a,b\\nc,d\\ne,f\\n";\n',  # no datum
        'String c = "Mario\\nLuigi\\nAnna\\nCarla\\n";\n',  # no delimiter
    ],
)
def test_code_that_looks_a_little_like_data_is_kept(text):
    _assert_intact(text, "java")


@pytest.mark.parametrize(
    "text",
    [
        'String[][] T = {{"Mario","Rossi"},{"Luigi","Bianchi"}};\n',  # two rows
        'String[][] T = {{"Mario","Rossi"},{"Luigi","Bianchi","Roma"},{"Anna","Verdi"}};\n',  # rows of different size
        'String[][] T = {{"Mario"},{"Luigi"},{"Anna"}};\n',  # rows of one element
        'String[][] T = {{"Mario","Rossi"},{"Luigi","Bianchi"},{"Anna",x}};\n',  # a row that is not all literals
        'String[][] T = {{"Mario","Rossi"},{"Luigi","Bianchi"},"Anna"};\n',  # a child that is not a group
        'String[] T = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri"};\n',  # four strings
        'String[] T = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri",x};\n',  # not all strings
        'String[] T = {"Mario Rossi","Luigi Bianchi","CUSTOMER_ID","CREATED_AT","NAME"};\n',  # two with a space
        'String[] T = {"Mario Rossi","Luigi","Anna","Carla","Ugo"};\n',  # one with a space
        'String[] T = {"Mario Rossi","Luigi Bianchi","Anna Verdi",,"Carla Neri","Ugo Bassi"};\n',  # an empty item
        'String s = "Mario" + "Rossi" + "Luigi" + "Bianchi" + "Anna Verdi";\n',  # no group
        "int[][] T = {{1, 2}, {3, 4}, {5, 6}};\n",  # no datum
        'void f() { String a = "Mario Rossi"; String b = "Luigi Bianchi"; }\n',  # statements
    ],
)
def test_a_table_or_a_list_that_does_not_meet_the_rule_is_kept(text):
    _assert_intact(text, "java")


@pytest.mark.parametrize(
    "text",
    [
        'Object[][] T = {new String[]{"Mario","Rossi"}, new String[]{"Luigi","Bianchi"}, new String[]{"Anna","Verdi"}};\n',
        'var t = List.of(List.of("Mario","Rossi"), List.of("Luigi","Bianchi"), List.of("Anna","Verdi"));\n',
        'enum Country { ITALY("Italia", "IT"), FRANCE("Francia", "FR"), SPAIN("Spagna", "ES") }\n',
    ],
)
def test_a_table_of_calls_is_a_documented_limit_and_stays_as_it_is(text):
    _assert_intact(text, "java")


def test_unbalanced_text_and_mismatched_closers_are_read_as_nothing():
    for text in ('{{"Mario","Rossi"},{"Luigi","Bianchi"},{"Anna","Verdi"}', ')}]{', '{"Mario Rossi", ) "Luigi Bianchi"}', "}}}}{{{{"):
        assert embedded_spans(text, "java") == [], text
    table = '{{"Mario","Rossi"},{"Luigi","Bianchi"},{"Anna","Verdi"}}'
    assert len(embedded_spans("{" * 5 + table + "}" * 5, "java")) == 1
    assert embedded_spans("{" * 40 + table + "}" * 40, "java") == []  # nobody nests data that deep


@pytest.mark.parametrize("language", [None, "sql", "python", "markdown", "properties", "yaml", "shell"])
def test_a_language_outside_the_list_is_not_read(language):
    text = '[["Mario","Rossi"],["Luigi","Bianchi"],["Anna","Verdi"]]\nMario,Rossi\nLuigi,Bianchi\nAnna,Verdi\n'
    assert embedded_spans(text, language) == []
    assert "Mario" in redact(text, language=language).text


def test_three_bullet_lines_with_commas_in_an_unknown_language_are_text():
    _assert_intact("- Mario, Roma\n- Luigi, Milano\n- Anna, Torino\n", None)


def test_an_sql_file_is_left_to_the_insert_rule():
    _assert_intact("select name, city from customer where code in ('Mario Rossi', 'Luigi Bianchi', 'Anna Verdi');\n", "sql")


# ---------------------------------------------------------------------------
# the spans
# ---------------------------------------------------------------------------


def test_the_spans_are_sorted_and_disjoint_and_a_table_swallows_what_is_inside():
    text = (
        'a = {{"Mario","Rossi"},{"Luigi","Bianchi"},{"Anna","Verdi"}};\n'
        'b = "Mario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi";\n'
        'c = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri","Ugo Bassi"};\n'
        'd = {{"Mario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi", "x"}, {"y", "z"}, {"Anna", "Verdi"}};\n'
    )
    spans = embedded_spans(text, "java")
    assert len(spans) == 4
    assert all(start < end for start, end in spans) and all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
    assert [text[start:start + 2] for start, _ in spans] == ["{{", '"M', '{"', "{{"]
    assert text[spans[3][0]:spans[3][1]].endswith('"Verdi"}}')


def test_a_literal_with_csv_rows_inside_a_table_is_shaped_with_it():
    text = 'String[] T = {"Mario Rossi", "Luigi Bianchi", "Anna Verdi", "Carla Neri", "a,b\\nc,d\\nMario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi"};\n'
    _assert_shaped(text, "java", "String[] T = ‹VALUES›;\n")


def test_the_language_is_read_in_any_case():
    text = 'String[] T = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri","Ugo Bassi"};\n'
    assert embedded_spans(text, "JAVA") == embedded_spans(text, "java") != []


# ---------------------------------------------------------------------------
# the second layer and the payload
# ---------------------------------------------------------------------------

_DATA_JS = (
    "export const people = [\n  {name: 'Mario Rossi', city: 'Roma'},\n  {name: 'Luigi Bianchi', city: 'Milano'},\n"
    "  {name: 'Anna Verdi', city: 'Torino'},\n];\n"
)
_DATA_JAVA = (
    'class Seed {\n  static final String[] NAMES = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri","Ugo Bassi"};\n'
    '  static final String CSV = "Mario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi\\n";\n}\n'
)


def test_a_javascript_file_of_data_enters_a_payload_as_shape(tmp_path):
    payload, log = _build(tmp_path, [PayloadSource("@app/people.js", _DATA_JS, "code", "javascript")])
    assert payload.redactions["VALUES"] >= 1
    assert not any(name in payload.text for name in _NAMES), payload.text
    assert payload.text.count("\n") == 1 + _DATA_JS.count("\n")  # the header and the same lines
    assert json.loads(log.read_text("utf-8"))["blocked"] is False


def test_a_java_file_with_two_blocks_counts_two_redactions(tmp_path):
    payload, _ = _build(tmp_path, [PayloadSource("@app/Seed.java", _DATA_JAVA, "code", "java")])
    assert payload.redactions == {"VALUES": 2}
    assert "Rossi" not in payload.text and "Verdi" not in payload.text and "class Seed" in payload.text


def test_embedded_data_that_the_shaper_missed_blocks_the_payload(tmp_path, monkeypatch):
    # R04a-12: `embedded_spans` is not patched (`_detect` needs it too); a redactor that did nothing is
    monkeypatch.setattr(egress, "redact", lambda text, **kwargs: Redaction(text, {}))
    with pytest.raises(EgressBlocked) as blocked:
        _build(tmp_path, [PayloadSource("@app/Seed.java", _DATA_JAVA, "code", "java")])
    assert blocked.value.findings == {"VALUES": 2}
    assert not any(name in str(blocked.value) for name in _NAMES)
    raw = (tmp_path / "as-is" / "egress-log.jsonl").read_text("utf-8")
    assert json.loads(raw)["blocked"] is True and not any(name in raw for name in _NAMES)


def test_the_second_layer_counts_a_table_of_a_javascript_source(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "redact", lambda text, **kwargs: Redaction(text, {}))
    with pytest.raises(EgressBlocked) as blocked:
        _build(tmp_path, [PayloadSource("@app/people.js", _DATA_JS, "code", "javascript")])
    assert blocked.value.findings == {"VALUES": 1}


def test_code_with_no_embedded_data_is_not_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "redact", lambda text, **kwargs: Redaction(text, {}))
    code = 'class A {\n  String[] COLS = {"CUSTOMER_ID","NAME","CREATED_AT"};\n  void f() { g(a,\n b,\n c); }\n}\n'
    payload, _ = _build(tmp_path, [PayloadSource("@app/A.java", code, "code", "java")])
    assert "COLS" in payload.text


# ---------------------------------------------------------------------------
# hostile input: linear time
# ---------------------------------------------------------------------------


def _mix(size: int) -> str:
    rng = random.Random(4)
    pieces = ["{", "}", "[", "]", "(", ")", ",", ",", '","', '"a b"', '"Mario"', "'x'", "\n", "12345", ":", "null", "key", "// \"",
              "/*", "*/", '"""', "\\n", "Mario,Rossi", "=", ";", " ", "`", "${"]
    out: list[str] = []
    length = 0
    while length < size:
        piece = rng.choice(pieces)
        out.append(piece)
        length += len(piece)
    return "".join(out)


_HOSTILE = {
    "open braces": "{" * 100_000,
    "closing braces": "}" * 100_000,
    "mixed closers": "{[(" * 30_000 + ")]}" * 30_000 + "}]" * 20_000,
    "string pairs": '","' * 100_000,
    "braces and strings": '{"Mario Rossi",' * 40_000,
    "rows without end": '{{"Mario","Rossi"},' * 30_000,
    "csv lines": 'String c = """\n' + "Mario,Rossi,Roma\n" * 10_000 + '""";\n',
    "csv lines in a literal": 'String c = "' + "Mario,Rossi\\n" * 10_000 + '";\n',
    "one csv row per line": "Mario,Rossi\n" * 10_000,
    "escapes": '"' + "\\n" * 200_000 + '"',
    "a megabyte of everything": _mix(1_000_000),
}


@pytest.mark.parametrize("name", list(_HOSTILE))
def test_hostile_input_is_scanned_in_linear_time(name):
    text = _HOSTILE[name]
    for language in ("java", "javascript"):
        started = time.perf_counter()
        embedded_spans(text, language)
        assert time.perf_counter() - started < 2, (name, language)


@pytest.mark.parametrize("name", ["open braces", "string pairs", "csv lines", "csv lines in a literal", "rows without end"])
def test_hostile_input_goes_through_redact_in_linear_time(name):
    started = time.perf_counter()
    redact(_HOSTILE[name], language="java")
    assert time.perf_counter() - started < 4, name


def test_a_long_table_is_read_once():
    rows = ",".join('{"Mario%d","Rossi%d"}' % (n, n) for n in range(20_000))
    text = "String[][] T = {" + rows + "};\n"
    started = time.perf_counter()
    spans = embedded_spans(text, "java")
    assert time.perf_counter() - started < 2
    assert spans == [(len("String[][] T = "), len(text) - 2)]
