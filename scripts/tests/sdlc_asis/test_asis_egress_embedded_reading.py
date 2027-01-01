"""Task 4 (plan 04a), fix round 2 (R04a-110) - egress limit (a): what the first round did not read, and how it is read.

Numeric keys, rows of one pair, maps from a key to a record, numbers with an exponent, the indented comment of a ``properties``
file; one lexing and one reading per text; a quick look that never hides a span (checked against the full reading on fuzzed
text); the known limits listed once, in ``egress_embedded``. The helpers are those of ``test_asis_egress_embedded``.
"""
from __future__ import annotations

import random
from pathlib import Path

import pytest
from test_asis_egress_embedded import _assert_intact, _assert_shaped, _build

from sdlc_asis import egress, egress_embedded
from sdlc_asis.egress import PayloadSource
from sdlc_asis.egress_embedded import embedded_spans
from sdlc_asis.lexing import literal_spans


@pytest.fixture(autouse=True)
def _fresh_reading():
    egress_embedded._read.cache_clear()
    yield
    egress_embedded._read.cache_clear()


# ---------------------------------------------------------------------------
# fix round 2 (R04a-110): numeric keys, one-key rows, maps of records, numbers with an exponent, one reading per text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "text"),
    [
        (
            "javascript",
            "const owners = {101: 'Mario Rossi', 102: 'Luigi Bianchi', 103: 'Anna Verdi', 104: 'Carla Neri', 105: 'Ugo Bassi'};\n",
        ),
        (
            "typescript",
            'const o: Record<number, string> = {1: "Mario Rossi", 2: "Luigi Bianchi", 3: "Anna Verdi", 4: "Carla Neri", 5: "Ugo Bassi"};\n',
        ),
        ("javascript", "const o = {1.5: 'Mario Rossi', 2: 'Luigi Bianchi', 0x3: 'Anna Verdi', 4: 'Carla Neri', 5: 'Ugo Bassi'};\n"),
    ],
)
def test_an_object_keyed_by_numbers_leaves_as_shape(language, text):
    _assert_shaped(text, language)


def test_an_object_keyed_by_numbers_that_does_not_meet_the_rule_is_kept():
    _assert_intact("const o = {101: 'Mario Rossi', 102: 'Luigi Bianchi', 103: 'Anna Verdi', 104: 'Carla Neri'};\n", "javascript")
    _assert_intact("const o = {1: 'Roma', 2: 'Bari', 3: 'Pisa', 4: 'Lecce', 5: 'Siena'};\n", "javascript")


_ONE_KEY = '[{"name":"Mario Rossi"},{"name":"Luigi Bianchi"},{"name":"Anna Verdi"},{"name":"Carla Neri"},{"name":"Ugo Bassi"}]\n'


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("json", _ONE_KEY),
        ("java", "Object[] N = " + _ONE_KEY.replace("[", "{", 1).replace("]", "}")),
        (
            "javascript",
            "const n = [{name: 'Mario Rossi'}, {name: 'Luigi Bianchi'}, {name: 'Anna Verdi'}, {name: 'Carla Neri'}, "
            "{name: 'Ugo Bassi'}, {name: 'Gina Rossi'}];\n",
        ),
        (  # five rows, three with a space in the value; the others are single words
            "json",
            '[{"n":"Mario Rossi"},{"n":"Luigi Bianchi"},{"n":"Anna Verdi"},{"n":"Carla"},{"n":"Ugo"}]\n',
        ),
    ],
)
def test_rows_of_one_pair_leave_as_shape_from_five_rows_with_three_spaced_values(language, text):
    _assert_shaped(text, language)


@pytest.mark.parametrize(
    "text",
    [
        '[{"name":"Mario Rossi"},{"name":"Luigi Bianchi"},{"name":"Anna Verdi"},{"name":"Carla Neri"}]\n',  # four rows
        '[{"n":"Mario Rossi"},{"n":"Luigi Bianchi"},{"n":"Anna"},{"n":"Carla"},{"n":"Ugo"}]\n',  # two spaced values
        '[{"n":"Roma"},{"n":"Bari"},{"n":"Pisa"},{"n":"Lecce"},{"n":"Siena"}]\n',  # single words
        '[{"n":"CUSTOMER_ID"},{"n":"FIRST_NAME"},{"n":"dtInserimento"},{"n":"customer.id"},{"n":"LAST_NAME"}]\n',
        '{"name": "Mario Rossi", "city": "Roma Centro", "street": "Via Dante 12", "note": "ok ok ok"}\n',  # one record
    ],
)
def test_rows_of_one_pair_that_do_not_meet_the_rule_are_kept(text):
    _assert_intact(text, "json")


@pytest.mark.parametrize(
    ("language", "text"),
    [
        (
            "json",
            '{"c1": {"name": "Mario Rossi", "city": "Roma"}, "c2": {"name": "Luigi Bianchi", "city": "Milano"}, '
            '"c3": {"name": "Anna Verdi", "city": "Torino"}}\n',
        ),
        (
            "javascript",
            "const byId = {101: {name: 'Mario Rossi', city: 'Roma'}, 102: {name: 'Luigi Bianchi', city: 'Milano'}, "
            "103: {name: 'Anna Verdi', city: 'Torino'}};\n",
        ),
        (
            "json",
            '{"mario": ["Roma", "Milano"], "luigi": ["Torino", "Pisa"], "anna": ["Bari", "Lecce"], "carla": ["Siena", "Prato"]}\n',
        ),
    ],
)
def test_a_map_from_a_key_to_a_record_or_a_list_leaves_as_shape(language, text):
    _assert_shaped(text, language)


@pytest.mark.parametrize(
    "text",
    [
        # an environment configuration: URLs, ports and flags are code
        '{"dev": {"url": "http://localhost:8080/api", "port": 8080}, "test": {"url": "http://test.local:8081/api", "port": 8081},'
        ' "prod": {"url": "https://prod.example.it/api", "port": 443}}\n',
        '{"dev": {"profile": "dev", "debug": true}, "qa": {"profile": "qa", "debug": true}, "prd": {"profile": "prd", "debug": false}}\n',
        '{"a": {"name": "Mario Rossi", "city": "Roma"}, "b": {"name": "Luigi Bianchi", "city": "Milano"}}\n',  # two entries
        '{"id": 1, "owner": {"name": "Mario Rossi", "city": "Roma"}, "tags": ["Roma", "Bari"]}\n',
    ],
)
def test_a_configuration_map_or_a_small_map_of_records_is_kept(text):
    _assert_intact(text, "json")


@pytest.mark.parametrize(
    "number",
    [
        "1.5e3", "1e-3", "2E+4", "0x1F", "0XfF", ".5", "-.5e2", "1_000L", "3.0f", "1.2.3",
        "0b101", "0B11", "0b1_0", "0b101L", "0o17", "0O7", "-0b11", "0o1_7n",  # binary and octal forms (R04a-113)
        "NaN", "Infinity", "-Infinity", "+Infinity",  # the numeric constants of JavaScript, bare
    ],
)
def test_a_table_may_hold_numbers_with_an_exponent_a_hex_form_or_a_leading_dot(number):
    text = 'double[][] T = {{"Mario",1},{"Luigi",%s},{"Anna",2}};\n' % number
    spans = embedded_spans(text, "java")
    assert len(spans) == 1 and text[spans[0][0]:spans[0][1]].startswith("{{")


@pytest.mark.parametrize("word", ["1.5e+", "e3", "x1F", "1 2", "1..e-", "0x-1", "0b2", "0o8", "0b1.1", "NaNa", "nan", "infinity", "Inf"])
def test_a_word_that_is_not_a_number_does_not_make_a_row_of_literals(word):
    text = 'double[][] T = {{"Mario",1},{"Luigi",%s},{"Anna",2}};\n' % word
    assert embedded_spans(text, "java") == [], word


def test_a_row_of_a_javascript_table_may_hold_nan_or_infinity():
    text = 'const T = [["Mario Rossi", 1], ["Luigi Bianchi", NaN], ["Anna Verdi", -Infinity]];\n'
    spans = embedded_spans(text, "javascript")
    assert len(spans) == 1 and text[spans[0][0]:spans[0][1]].startswith('[["Mario')


def test_a_properties_comment_may_be_indented():
    from sdlc_asis.lexing import mask

    assert literal_spans("a=1\n  ! c\n", "properties") == []
    assert literal_spans("a=1\n\t! c\nb=2\n", "properties") == []
    assert literal_spans('a="1"\n! "c"\n', "properties") == []
    assert mask("a=1\n  ! c\n", "properties") == "a=1\n" + " " * 5 + "\n"


_SEED = 'class Seed {\n  static final String[] NAMES = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri","Ugo Bassi"};\n}\n'


def test_a_text_is_lexed_and_read_once_whatever_the_number_of_calls(monkeypatch):
    from sdlc_asis import lexing

    calls = []
    real = lexing._spans
    monkeypatch.setattr(lexing, "_spans", lambda *args: calls.append(1) or real(*args))
    first = embedded_spans(_SEED, "java")
    assert embedded_spans(_SEED, "java") == first == embedded_spans(_SEED, "JAVA")
    assert len(first) == 1 and len(calls) == 1


def test_the_reading_is_keyed_by_the_language_too():
    text = '[["Mario", "Rossi"], ["Luigi", "Bianchi"], ["Anna", "Verdi"]]\n'
    assert len(embedded_spans(text, "json")) == 1
    assert embedded_spans(text, "python") == [] and embedded_spans(text, None) == []
    assert len(embedded_spans(text, "javascript")) == 1


def test_the_spans_given_back_are_a_copy_nobody_can_corrupt():
    first = embedded_spans(_SEED, "java")
    first.clear()
    assert len(embedded_spans(_SEED, "java")) == 1


def test_the_cache_is_small():
    size = egress_embedded._read.cache_info().maxsize
    assert size is not None and size <= 8
    texts = [_SEED + "// %d\n" % number for number in range(size + 1)]  # one more than the cache holds
    for text in texts:
        embedded_spans(text, "java")
    info = egress_embedded._read.cache_info()
    assert (info.misses, info.hits, info.currsize) == (size + 1, 0, size)
    embedded_spans(texts[-1], "java")  # the newest is still remembered...
    assert egress_embedded._read.cache_info().hits == 1
    embedded_spans(texts[0], "java")  # ...and the oldest was evicted by the one that did not fit: read again
    assert egress_embedded._read.cache_info().misses == size + 2


def test_a_payload_reads_each_text_at_most_twice(tmp_path, monkeypatch):
    """The shaper reads the text and its redacted form; the second layer takes the second reading from the cache."""
    from sdlc_asis import lexing

    calls = []
    real = lexing._spans
    monkeypatch.setattr(lexing, "_spans", lambda *args: calls.append(1) or real(*args))
    text = _SEED + "// write to mario.rossi@example.com\n"
    _build(tmp_path, [PayloadSource("Seed.java", text, "code", "java")])
    assert len(calls) == 2


def test_the_egress_module_did_not_grow():
    # R04a-107: egress.py is at its cap; the logic of limit (a) lives in egress_embedded
    assert len(Path(egress.__file__).read_text(encoding="utf-8").splitlines()) <= 1060


# ---------------------------------------------------------------------------
# fix round 2 (R04a-110): the quick look never hides a span, and the limits are listed once
# ---------------------------------------------------------------------------

_SOUP = (
    "{", "}", "[", "]", "(", ")", ",", ",", ",", ":", " ", "\n", "\n", '"Mario Rossi"', '"Luigi Bianchi"', "'Anna Verdi'",
    '"abcd"', '"xy"', '"A_B"', '"a\\nb\\nc"', '"Mario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi"', "12", "123456", "1.5e3", "null", "foo",
    "key", "//c\n", "/* , { */", "`t\n,\n`", '"""\n a,b\n c,d\n e,f\n"""', "'", '"', "new ", "\\", ";",
)
_POSITIVES = (
    'String[][] T = {{"Mario","Rossi"},{"Luigi","Bianchi"},{"Anna","Verdi"}};\n',
    '{"c1": "Mario Rossi", "c2": "Luigi Bianchi", "c3": "Anna Verdi", "c4": "Carla Neri", "c5": "Ugo Bassi"}\n',
    '[{"n":"Mario Rossi"},{"n":"Luigi Bianchi"},{"n":"Anna Verdi"},{"n":"Carla"},{"n":"Ugo"}]\n',
    'String c = "Mario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi\\n";\n',
    'String[] N = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri","Ugo Bassi"};\n',
    "const b = {101: {name: 'Mario Rossi', city: 'Roma'}, 102: {name: 'Luigi Bianchi', city: 'Milano'}, 103: {name: 'Anna Verdi', city: 'Torino'}};\n",
    'String h = """\n    Mario,Rossi\n    Luigi,Bianchi\n    Anna,Verdi\n    """;\n',
)


def _read_in_full(text: str, language: str):
    from sdlc_asis.lexing import mask_with_literals

    masked, literals = mask_with_literals(text, "javascript" if language == "json" else language)
    return egress_embedded._Reader(text).read(masked, literals)


def _mutations(seed: int, count: int):
    rng = random.Random(seed)
    for _ in range(count):
        chars = list(rng.choice(_POSITIVES))
        for _ in range(rng.randint(0, 3)):
            at = rng.randrange(len(chars) + 1)
            kind = rng.randrange(3)
            if kind == 0 and chars:
                del chars[min(at, len(chars) - 1)]
            elif kind == 1:
                chars.insert(at, rng.choice(_SOUP))
            elif chars:
                chars[min(at, len(chars) - 1)] = rng.choice(_SOUP)
        yield "".join(chars)


def _soups(seed: int, count: int):
    rng = random.Random(seed)
    for _ in range(count):
        yield "".join(rng.choice(_SOUP) for _ in range(rng.randint(1, 45)))


@pytest.mark.parametrize("language", ["java", "javascript", "typescript", "csharp", "jsp", "json"])
def test_the_quick_look_never_hides_a_span_that_the_full_reading_finds(language):
    found = total = 0
    for seed in (1, 2):
        for text in [*_soups(seed, 1500), *_mutations(seed, 1500), *_POSITIVES]:
            total += 1
            expected = _read_in_full(text, language)
            assert embedded_spans(text, language) == expected, repr(text)
            found += bool(expected)
    assert found > total // 20, (found, total)  # the fuzz must find spans, or it proves nothing


_PLAIN_LITERALS = (  # a literal that opens with ONE quote must end at its line, whatever follows (R04a-113)
    'a = "x\ny,1\nz,2";\n',
    "a = 'x\ny,1\nz,2';\n",
    'a = @"x\ny,1\nz,2";\n',  # a C# verbatim string
    'a = $"x\ny,1\nz,2";\n',
    'a = "x\\\ny,1\\\nz,2";\n',  # a backslash at the end of the line
    'a = "x\r\ny,1\r\nz,2";\r\n',
    'a = "x\ny,1\nz,2\n',  # not closed
    "a = 'x\\\ny' + \"z\n\";\n",
)


@pytest.mark.parametrize("language", ["java", "javascript", "typescript", "csharp", "jsp", "json"])
def test_the_quick_look_relies_on_a_lexer_that_never_breaks_a_plain_literal_across_lines(language):
    """``_may_hold_data`` looks for real line breaks only in a text block and a template: the lexer must keep that true.

    If this fails, a literal that opens with one quote (a C# verbatim ``@"..."``, say) now spans lines: add its opener to
    ``_MULTILINE_LITERALS`` in ``egress_embedded`` before changing this test.
    """
    from sdlc_asis.lexing import literal_spans

    for text in _PLAIN_LITERALS:
        for start, end in literal_spans(text, "javascript" if language == "json" else language):
            literal = text[start:end]
            if "\n" in literal:
                assert literal.startswith(egress_embedded._MULTILINE_LITERALS), (language, text, literal)
    # the two literals that DO hold real line breaks are the ones the quick look knows about
    assert literal_spans('a = """\nx,1\ny,2\n""";\n', "java") == [(4, 19)]
    assert literal_spans("a = `x\ny`;\n", "javascript") == [(4, 9)]


_TSCONFIG = '{\n  "compilerOptions": {"target": "es2015", "strict": true},\n  "include": ["src/**/*", "test/**/*"],\n  "exclude": ["node_modules", "dist"]\n}\n'
_ESLINTRC = '{\n  "rules": {"quotes": ["error", "single"], "semi": ["error", "always"], "indent": ["error", 2]}\n}\n'


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        (_TSCONFIG, 0, _TSCONFIG.rindex("}") + 1),
        (_ESLINTRC, _ESLINTRC.index('{"quotes"'), _ESLINTRC.index("}\n}") + 1),
    ],
)
def test_a_tsconfig_or_an_eslintrc_is_reduced_whole_an_accepted_cost(text, start, end):
    # keyed groups of literals are rows (see the known limits): not personal data, but the same shape; the safe direction
    assert embedded_spans(text, "json") == [(start, end)]


def test_a_text_that_cannot_hold_a_span_is_not_read(monkeypatch):
    monkeypatch.setattr(egress_embedded._Reader, "read", lambda *args: pytest.fail("the reader ran"))
    for text in (
        "INSERT INTO t VALUES ('a', 'x'), ('b', 'y'), ('c', 'z');\n" * 50,  # groups of two, side by side
        'String q = "select a, b, c, d, e, f from t"; int x = f(1, 2);\n',  # commas outside a group, one level
        'String m = "one\\ntwo"; String n = "three four";\n',  # one line break escaped in a literal
        "int[] a = {1, 2, 3};\n",
    ):
        assert embedded_spans(text, "java") == [], text


@pytest.mark.parametrize(
    "text",
    [
        'String[][] T = {{"Mario","Rossi"},{"Luigi","Bianchi"},{"Anna","Verdi"}};\n',  # a group that holds a group
        'String[] N = {"Mario Rossi","Luigi Bianchi","Anna Verdi","Carla Neri","Ugo Bassi"};\n',  # five items in one group
        'String c = "Mario,Rossi\\nLuigi,Bianchi\\nAnna,Verdi\\n";\n',  # three line breaks escaped in a literal
        'String c = """\n  Mario,Rossi\n  Luigi,Bianchi\n  Anna,Verdi\n  """;\n',  # a text block
    ],
)
def test_the_quick_look_lets_each_shape_through(text):
    assert len(embedded_spans(text, "java")) == 1


def test_the_known_limits_are_listed_once_in_the_embedded_module_and_egress_points_to_it():
    doc = egress_embedded.__doc__ or ""
    assert "Known limits" in doc
    for phrase in (
        "@CsvSource", "sb.append", "concatenated", "Python", "Kotlin", "Go", "PHP", "calls", "enum", "identifier",
        "deeper than 4", "JSON written inside a string", "as T", "jagged", "Object.freeze", "two rows", "fewer than 5",
        "package.json", "i18n", "rule C", "tsconfig.json", ".eslintrc",
    ):
        assert phrase in doc, phrase
    egress_doc = egress.__doc__ or ""
    assert "egress_embedded" in egress_doc and "single source" in egress_doc
    assert "@CsvSource" not in egress_doc and "package.json" not in egress_doc  # the list is not repeated
