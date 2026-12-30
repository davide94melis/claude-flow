"""Task 9 - ``egress_guard``: the deterministic filter every LLM payload goes through.

Invariant 3 / decision D12 of the as-is spec: no personal data or secret of the client's code
reaches the model, data files never do, every payload leaves one content-free line in the log,
and a payload that still matches after redaction does not leave. Pure unit tests: no git.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sdlc_asis import egress
from sdlc_asis.egress import (
    EGRESS_LOG,
    TYPES,
    EgressBlocked,
    EgressRefused,
    Payload,
    PayloadSource,
    Redaction,
    ValueNumbering,
    build_payload,
    findings,
    redact,
)

JAVA = (
    'String a = "mario.rossi@example.com";\nString b = "IT60X0542811101000000123456";\n'
    'String c = "RSSMRA85T10A562S";\nString d = "4111 1111 1111 1111";\n'
)
_LEAKS_OF_JAVA = ("mario.rossi", "example.com", "IT60X0542811101000000123456", "RSSMRA85T10A562S", "4111")
_NOW = datetime(2026, 12, 21, 10, 30, 45, 987654, tzinfo=timezone.utc)
_PEM = "-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu\n-----END RSA PRIVATE KEY-----"


def _now() -> datetime:
    return _NOW


def _build(tmp_path: Path, sources: list[PayloadSource], name: str = "egress-log.jsonl") -> tuple[Payload, Path]:
    log = tmp_path / "as-is" / name
    payload = build_payload(sources, prompt="asis-backend-rules", prompt_version="1.0", log_path=log, now=_now)
    return payload, log


def _luhn_valid(prefix: str, length: int) -> str:
    """A number of ``length`` digits that starts with ``prefix`` and passes the Luhn check."""
    body = prefix + "0" * (length - len(prefix) - 1)
    for check in "0123456789":
        digits = body + check
        total = 0
        for position, char in enumerate(reversed(digits)):
            digit = int(char)
            if position % 2:
                digit = digit * 2 - 9 if digit > 4 else digit * 2
            total += digit
        if total % 10 == 0:
            return digits
    raise AssertionError("unreachable")


# ---------------------------------------------------------------------------
# redact: personal literals and secrets
# ---------------------------------------------------------------------------


def test_types_are_the_closed_set_of_dp16():
    assert TYPES == ("EMAIL", "IBAN", "CF", "CARD", "PHONE", "SECRET", "VALUES")
    assert EGRESS_LOG == "as-is/egress-log.jsonl"


def test_personal_literals_are_redacted_with_typed_placeholders():
    r = redact(JAVA, language="java")
    assert isinstance(r, Redaction)
    assert "‹EMAIL#1›" in r.text and "‹IBAN#1›" in r.text and "‹CF#1›" in r.text and "‹CARD#1›" in r.text
    assert r.counts == {"EMAIL": 1, "IBAN": 1, "CF": 1, "CARD": 1}
    assert r.text.count("\n") == JAVA.count("\n")
    assert not any(leak in r.text for leak in _LEAKS_OF_JAVA)
    assert r.text.startswith('String a = "‹EMAIL#1›";\n')


def test_redacted_text_has_no_findings_left():
    assert findings(redact(JAVA, language="java").text) == {}


def test_same_value_same_placeholder_and_numbering_by_first_appearance():
    text = "a=x@one.org b=y@two.org c=x@one.org d=Y@TWO.ORG\nIT60X0542811101000000123456 DE89370400440532013000\n"
    r = redact(text)
    assert r.text == "a=‹EMAIL#1› b=‹EMAIL#2› c=‹EMAIL#1› d=‹EMAIL#2›\n‹IBAN#1› ‹IBAN#2›\n"
    assert r.counts == {"EMAIL": 4, "IBAN": 2}  # occurrences, not distinct values


def test_spaced_and_compact_iban_are_the_same_value():
    r = redact("IT60 X054 2811 1010 0000 0123 456; IT60X0542811101000000123456;")
    assert r.text == "‹IBAN#1›; ‹IBAN#1›;"


def test_codice_fiscale_is_matched_without_regard_to_case():
    r = redact("cf=rssmra85t10a562s")
    assert r.text == "cf=‹CF#1›" and r.counts == {"CF": 1}


@pytest.mark.parametrize("value", ["4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111"])
def test_valid_card_numbers_are_redacted_whatever_the_grouping(value):
    r = redact(f"pan={value};")
    assert r.text == "pan=‹CARD#1›;" and r.counts == {"CARD": 1}


@pytest.mark.parametrize("length", [13, 15, 16, 19])
def test_card_lengths_from_13_to_19_digits(length):
    number = _luhn_valid("4", length)
    assert redact(f"n={number}").counts == {"CARD": 1}


def test_luhn_invalid_digits_are_not_a_card():
    text = "a=4111 1111 1111 1112; b=" + _luhn_valid("4", 12) + "; c=" + _luhn_valid("4", 20) + ";"
    r = redact(text)
    assert r.text == text and r.counts == {}


def test_card_next_to_other_numbers_is_still_found():
    r = redact("order 12 4111 1111 1111 1111 done")
    assert "4111" not in r.text and r.counts == {"CARD": 1}


@pytest.mark.parametrize(
    "value",
    ["+39 333 1234567", "+393331234567", "333 1234567", "333-1234567", "06 12345678", "02/1234567", "0039 333 1234567"],
)
def test_phone_numbers_are_redacted(value):
    r = redact(f"tel = {value};")
    assert value not in r.text and r.text.startswith("tel = ‹") and r.counts and set(r.counts) <= {"PHONE", "CARD"}


@pytest.mark.parametrize("value", ["2026-11-20", "v1.2.3", "12345", "x = 0.123456", "int n = 100000;"])
def test_dates_versions_and_small_numbers_are_not_phones(value):
    assert redact(value).counts == {}


def test_secret_value_only_is_redacted():
    r = redact("db.password=Segreto123\n")
    assert r.text == "db.password=‹SECRET#1›\n" and r.counts == {"SECRET": 1}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('password: "hunter22"', 'password: "‹SECRET#1›"'),
        ("api_key = abcd1234;", "api_key = ‹SECRET#1›;"),
        ("API-KEY=xyz9", "API-KEY=‹SECRET#1›"),
        ("Token : 'tok_live_77'", "Token : '‹SECRET#1›'"),
        ("pwd=abc", "pwd=abc"),  # fewer than 4 characters: not a match of DP16
        ('password=""', 'password=""'),
    ],
)
def test_secret_assignments_keep_the_key_and_the_quotes(source, expected):
    assert redact(source).text == expected


def test_same_secret_same_placeholder():
    assert redact("a.password=Segreto123\nb.token=Altro456\nc.secret=Segreto123\n").text == (
        "a.password=‹SECRET#1›\nb.token=‹SECRET#2›\nc.secret=‹SECRET#1›\n"
    )


def test_aws_keys_and_jwt_are_secrets():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc-DEF_123"
    r = redact(f'k = "AKIAIOSFODNN7EXAMPLE"; t = "{jwt}";')
    assert r.text == 'k = "‹SECRET#1›"; t = "‹SECRET#2›";' and r.counts == {"SECRET": 2}


def test_private_key_block_keeps_the_line_count():
    text = f"before\nkey = \"\n{_PEM}\n\";\nafter\n"
    r = redact(text)
    assert r.text == 'before\nkey = "\n‹SECRET#1›\n\n\n";\nafter\n'
    assert r.text.count("\n") == text.count("\n") and r.counts == {"SECRET": 1}
    assert "MIIB" not in r.text


def test_secret_wins_over_the_personal_literal_it_contains():
    r = redact("token=mario.rossi@example.com;")
    assert r.text == "token=‹SECRET#1›;" and r.counts == {"SECRET": 1}


def test_iban_wins_over_the_digits_of_a_card_inside_it():
    iban = "GB29NWBK60161331926819"
    r = redact(f"x={iban};")
    assert r.text == "x=‹IBAN#1›;" and r.counts == {"IBAN": 1}


def test_comments_are_scanned_too():
    r = redact("// referente: mario.rossi@example.com\nint x;\n", language="java")
    assert r.text == "// referente: ‹EMAIL#1›\nint x;\n"


def test_redaction_is_idempotent():
    once = redact(JAVA + "p.password=Segreto123\n" + _PEM + "\n")
    twice = redact(once.text)
    assert twice.text == once.text and twice.counts == {}


def test_a_placeholder_never_contains_a_line_break():
    r = redact(JAVA + _PEM + "\n")
    assert all("\n" not in token for token in re.findall("‹[^›]*›", r.text))


def test_text_without_personal_data_is_returned_unchanged():
    code = '@Override\npublic String toString() {\n    return "total=" + total + " v1.2";\n}\n'
    r = redact(code, language="java")
    assert r.text == code and r.counts == {}
    assert redact("") == Redaction("", {})


def test_numbering_object_carries_the_numbers_across_calls():
    numbering = ValueNumbering()
    first = redact("a@one.org\n", numbering=numbering)
    second = redact("b@two.org a@one.org\n", numbering=numbering)
    assert first.text == "‹EMAIL#1›\n" and second.text == "‹EMAIL#2› ‹EMAIL#1›\n"
    assert redact("b@two.org\n").text == "‹EMAIL#1›\n"  # a call without the object numbers by itself


def test_large_inputs_are_scanned_in_linear_time():
    # The bound is generous on purpose (the test takes about a second): a quadratic detector takes minutes.
    started = time.perf_counter()
    hostile = "1 " * 40_000 + "\n" + "x" * 200_000 + "\n" + "IT60 " * 20_000 + "\n" + "token" * 30_000 + "\n"
    redact(hostile)
    redact(hostile, language="java")
    many = "INSERT INTO t (a) VALUES\n" + ",\n".join(f"  ({n}, 'v{n}')" for n in range(20_000)) + ";\n"
    r = redact(many, language="sql")
    assert r.counts == {"VALUES": 20_000} and r.text.count("\n") == many.count("\n")
    assert time.perf_counter() - started < 15


# ---------------------------------------------------------------------------
# redact: sql INSERT ... VALUES
# ---------------------------------------------------------------------------

SQL = (
    "-- seed\n"
    "INSERT INTO customer (id, name, email) VALUES\n"
    "  (1, 'Mario Rossi', 'mario.rossi@example.com'),\n"
    "  (2, 'Anna ''Bianchi''', TO_DATE('2020-01-01', 'YYYY-MM-DD')),\n"
    "  (3, 'multi\nline', 'x;y');\n"
    "SELECT name FROM customer WHERE id = 7;\n"
)


def test_sql_insert_values_lose_their_values():
    r = redact(SQL, language="sql")
    assert r.text == (
        "-- seed\n"
        "INSERT INTO customer (id, name, email) VALUES\n"
        "  ‹VALUES›,\n"
        "  ‹VALUES›,\n"
        "  ‹VALUES›\n"
        ";\n"
        "SELECT name FROM customer WHERE id = 7;\n"
    )
    assert r.counts == {"VALUES": 3}
    assert r.text.count("\n") == SQL.count("\n")
    assert not any(leak in r.text for leak in ("Mario", "Rossi", "example", "Bianchi", "2020", "x;y", "multi"))
    assert findings(r.text) == {}


def test_sql_shapes_every_tuple_and_other_languages_only_those_with_data():
    text = "INSERT INTO t (a, b) VALUES (?, 'BZ'), (SEQ.NEXTVAL, NULL);\n"
    assert redact(text, language="sql").text == "INSERT INTO t (a, b) VALUES ‹VALUES›, ‹VALUES›;\n"
    assert redact(text, language="java") == Redaction(text, {})
    assert redact(text) == Redaction(text, {})


def test_sql_every_statement_and_multi_table_insert_is_covered():
    text = (
        "INSERT INTO a VALUES (1, 'x'); insert into b (c) values ('y');\n"
        "INSERT ALL INTO a VALUES (2) INTO b VALUES (3) SELECT * FROM dual;\n"
        "INSERT INTO c (x) SELECT y FROM d WHERE z IN (1, 2);\n"
    )
    r = redact(text, language="sql")
    assert r.text == (
        "INSERT INTO a VALUES ‹VALUES›; insert into b (c) values ‹VALUES›;\n"
        "INSERT ALL INTO a VALUES ‹VALUES› INTO b VALUES ‹VALUES› SELECT * FROM dual;\n"
        "INSERT INTO c (x) SELECT y FROM d WHERE z IN (1, 2);\n"
    )
    assert r.counts == {"VALUES": 4}


def test_sql_parentheses_and_semicolons_inside_strings_do_not_end_a_tuple():
    text = "INSERT INTO t VALUES ('a)', 'b;', q'[it's (x]', f(1, (2)));\nSELECT 1;\n"
    assert redact(text, language="sql").text == "INSERT INTO t VALUES ‹VALUES›;\nSELECT 1;\n"


def test_sql_unterminated_tuple_is_redacted_to_the_end_of_the_text():
    text = "INSERT INTO t VALUES (1,\n'secret\nrow'\n"
    r = redact(text, language="sql")
    assert r.text == "INSERT INTO t VALUES ‹VALUES›\n\n\n" and r.text.count("\n") == text.count("\n")


def test_sql_ddl_is_left_alone_and_commented_seed_data_is_shaped():
    ddl = "CREATE TABLE t (a INT) PARTITION BY RANGE (a) (PARTITION p VALUES LESS THAN (10));\n"
    assert redact(ddl, language="sql") == Redaction(ddl, {})
    r = redact("-- INSERT INTO t VALUES (1, 'Mario');\n", language="sql")
    assert r.text == "-- INSERT INTO t VALUES ‹VALUES›;\n"


# ---------------------------------------------------------------------------
# findings
# ---------------------------------------------------------------------------


def test_findings_counts_what_redact_would_redact():
    assert findings(JAVA) == {"EMAIL": 1, "IBAN": 1, "CF": 1, "CARD": 1}
    assert findings("a@b.org c@d.org\n") == {"EMAIL": 2}
    assert findings("nothing here\n") == {}


def test_paths_and_annotations_are_not_emails(tmp_path):
    text = "=== @of-legacy/x.java ===\n1| @Override\n2| public void a() {}\n"
    assert findings(text) == {}
    assert findings("@Override\n") == {} and redact("@Override\n").counts == {}
    # a path may hold an `@`: a file name is checked with every detector but EMAIL
    payload, _ = _build(tmp_path, [PayloadSource("@app/img@2x.png", "x\n", "doc", None)])
    assert payload.text.startswith("=== @app/img@2x.png ===\n")


def test_findings_ignore_placeholders():
    text = '1| String a = "‹EMAIL#1›"; // ‹IBAN#1› ‹CARD#2› ‹CF#1› ‹PHONE#3›\n2| password=‹SECRET#1›\n3| ‹VALUES›\n'
    assert findings(text) == {}


def test_findings_still_see_a_real_match_next_to_a_placeholder():
    assert findings("1| ‹EMAIL#1› and real@example.com\n") == {"EMAIL": 1}


def test_a_content_line_that_mimics_a_header_is_still_scanned_in_a_payload(tmp_path):
    source = PayloadSource("@app/README.md", "=== mario.rossi@example.com ===\n", "doc", None)
    payload, _ = _build(tmp_path, [source])
    assert "mario.rossi" not in payload.text and "1| === ‹EMAIL#1› ===" in payload.text


# ---------------------------------------------------------------------------
# build_payload
# ---------------------------------------------------------------------------


def test_data_role_is_refused(tmp_path):
    ok = PayloadSource("@app/src/A.java", "class A {}\n", "code", "java")
    bad = PayloadSource("@app/db/seed/users.sql", "INSERT INTO u VALUES ('x');\n", "data", "sql")
    with pytest.raises(EgressRefused, match=re.escape("@app/db/seed/users.sql")):
        _build(tmp_path, [ok, bad])
    assert not (tmp_path / "as-is").exists()  # nothing was built, nothing was logged
    with pytest.raises(EgressRefused):
        _build(tmp_path, [PayloadSource("@app/x.csv", "a,b\n", " Data ", None)])


@pytest.mark.parametrize("role", ["data", "binary", "link", "submodule", "unknown", "", "Code", " code", "DATA"])
def test_only_code_config_build_and_doc_may_enter_a_payload(tmp_path, role):
    with pytest.raises(EgressRefused, match=re.escape("@app/f.bin")) as refused:
        _build(tmp_path, [PayloadSource("@app/f.bin", "text\n", role, None)])
    assert refused.value.source_file == "@app/f.bin" and refused.value.role == role
    assert not (tmp_path / "as-is").exists()


@pytest.mark.parametrize("role", ["code", "config", "build", "doc"])
def test_the_four_readable_roles_are_admitted(tmp_path, role):
    payload, _ = _build(tmp_path, [PayloadSource("@app/f.txt", "text\n", role, None)])
    assert payload.text == "=== @app/f.txt ===\n1| text\n"


def test_a_line_break_in_a_file_name_is_a_value_error_and_logs_nothing(tmp_path):
    for name in ("@app/a\n=== evil@example.com", "@app/a\rb"):
        with pytest.raises(ValueError, match="line break"):
            _build(tmp_path, [PayloadSource(name, "x\n", "code", None)])
    assert not (tmp_path / "as-is").exists()


def test_payload_keeps_original_line_numbers(tmp_path):
    text = f'line1\nString e = "mario.rossi@example.com";\n\n{_PEM}\nlast\n'
    payload, _ = _build(tmp_path, [PayloadSource("@app/src/A.java", text, "code", "java")])
    assert payload.text == (
        "=== @app/src/A.java ===\n"
        "1| line1\n"
        '2| String e = "‹EMAIL#1›";\n'
        "3| \n"
        "4| ‹SECRET#1›\n"
        "5| \n"
        "6| \n"
        "7| last\n"
    )
    assert isinstance(payload, Payload)
    assert payload.sources == ("@app/src/A.java",)
    assert payload.redactions == {"EMAIL": 1, "SECRET": 1}


def test_payload_blocks_follow_the_sources_and_empty_text_has_no_lines(tmp_path):
    sources = [
        PayloadSource("@app/a.properties", "k=v", "config", "properties"),
        PayloadSource("@app/empty.txt", "", "doc", None),
        PayloadSource("@app/B.java", "class B {}\n\n", "code", "java"),
    ]
    payload, _ = _build(tmp_path, sources)
    assert payload.text == "=== @app/a.properties ===\n1| k=v\n=== @app/empty.txt ===\n=== @app/B.java ===\n1| class B {}\n2| \n"
    assert payload.sources == ("@app/a.properties", "@app/empty.txt", "@app/B.java")


def test_numbering_is_shared_across_the_sources_of_a_payload(tmp_path):
    sources = [
        PayloadSource("@app/A.java", 'a("x@one.org"); b("y@two.org");\n', "code", "java"),
        PayloadSource("@app/B.java", 'c("y@two.org"); d("z@three.org");\n', "code", "java"),
    ]
    payload, _ = _build(tmp_path, sources)
    assert '1| c("‹EMAIL#2›"); d("‹EMAIL#3›");' in payload.text
    assert payload.redactions == {"EMAIL": 4}
    # a second payload numbers from scratch: the numbering is per payload, not per process
    again, _ = _build(tmp_path, [sources[1]], name="other.jsonl")
    assert '1| c("‹EMAIL#1›"); d("‹EMAIL#2›");' in again.text


def test_sql_sources_lose_their_values_and_are_counted(tmp_path):
    payload, _ = _build(tmp_path, [PayloadSource("@app/db/proc.pkb", SQL, "code", "sql")])
    assert "Mario" not in payload.text and payload.redactions == {"VALUES": 3}
    assert payload.text.count("\n") == SQL.count("\n") + 1  # + the header


def test_payload_sha256_is_the_hash_of_its_text(tmp_path):
    payload, _ = _build(tmp_path, [PayloadSource("@app/A.java", JAVA, "code", "java")])
    assert payload.sha256 == hashlib.sha256(payload.text.encode("utf-8")).hexdigest()
    assert payload.redactions == {"EMAIL": 1, "IBAN": 1, "CF": 1, "CARD": 1}


def test_log_line_has_no_content(tmp_path):
    key = 'String p = "x"; String password = "Segreto123";\n'
    sources = [
        PayloadSource("@app/A.java", JAVA + key, "code", "java"),
        PayloadSource("@app/db/p.sql", SQL, "code", "sql"),
    ]
    payload, log = _build(tmp_path, sources)
    raw = log.read_bytes()
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1 and b"\r" not in raw
    entry = json.loads(raw.decode("utf-8"))
    assert list(entry) == ["at", "prompt", "prompt_version", "payload_sha256", "sources", "redactions", "blocked"]
    assert entry == {
        "at": "2026-12-21T10:30:45Z",
        "prompt": "asis-backend-rules",
        "prompt_version": "1.0",
        "payload_sha256": payload.sha256,
        "sources": ["@app/A.java", "@app/db/p.sql"],
        "redactions": {"EMAIL": 1, "IBAN": 1, "CF": 1, "CARD": 1, "SECRET": 1, "VALUES": 3},  # the email of the SQL is inside a tuple
        "blocked": False,
    }
    text = raw.decode("utf-8")
    leaks = (*_LEAKS_OF_JAVA, "Segreto123", "String a", "SELECT", "INSERT", "customer", "Mario", "‹")
    assert not any(leak in text for leak in leaks)


def test_log_is_appended_in_lf_and_its_parents_are_created(tmp_path):
    log = tmp_path / "deep" / "as-is" / "egress-log.jsonl"
    source = PayloadSource("@app/A.java", "class A {}\n", "code", "java")
    for _ in range(2):
        build_payload([source], prompt="p", prompt_version="2", log_path=log, now=_now)
    lines = log.read_bytes().split(b"\n")
    assert len(lines) == 3 and lines[2] == b"" and b"\r" not in log.read_bytes()
    assert json.loads(lines[0]) == json.loads(lines[1])


def test_the_timestamp_is_utc_to_the_second_with_z(tmp_path):
    source = PayloadSource("@app/A.java", "class A {}\n", "code", "java")
    moments = (
        datetime(2026, 1, 2, 3, 4, 5, 999999, tzinfo=timezone.utc),
        datetime(2026, 1, 2, 5, 4, 5, tzinfo=timezone(timedelta(hours=2))),
        datetime(2026, 1, 2, 3, 4, 5),  # naive: taken as UTC
    )
    for number, moment in enumerate(moments):
        log = tmp_path / f"log-{number}.jsonl"
        build_payload([source], prompt="p", prompt_version="1", log_path=log, now=lambda m=moment: m)
        assert json.loads(log.read_text("utf-8"))["at"] == "2026-01-02T03:04:05Z"


def test_payload_still_matching_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "redact", lambda text, **kwargs: Redaction(text, {}))
    log = tmp_path / "as-is" / "egress-log.jsonl"
    source = PayloadSource("@app/A.java", JAVA, "code", "java")
    with pytest.raises(EgressBlocked) as blocked:
        build_payload([source], prompt="asis-backend-rules", prompt_version="1.0", log_path=log, now=_now)
    assert blocked.value.findings == {"EMAIL": 1, "IBAN": 1, "CF": 1, "CARD": 1}
    assert not any(leak in str(blocked.value) for leak in _LEAKS_OF_JAVA)
    raw = log.read_text("utf-8")
    entry = json.loads(raw)
    assert entry["blocked"] is True and entry["sources"] == ["@app/A.java"] and entry["redactions"] == {}
    assert list(entry) == ["at", "prompt", "prompt_version", "payload_sha256", "sources", "redactions", "blocked"]
    assert not any(leak in raw for leak in (*_LEAKS_OF_JAVA, "String a"))


def test_a_payload_that_cannot_be_logged_does_not_leave(tmp_path):
    log = tmp_path / "egress-log.jsonl"
    log.mkdir()  # a folder where the log file should be: the append fails
    with pytest.raises(OSError):
        build_payload(
            [PayloadSource("@app/A.java", "class A {}\n", "code", "java")],
            prompt="p",
            prompt_version="1",
            log_path=log,
            now=_now,
        )


def test_build_payload_without_sources_is_an_empty_logged_payload(tmp_path):
    payload, log = _build(tmp_path, [])
    assert payload.text == "" and payload.sources == () and payload.redactions == {}
    assert json.loads(log.read_text("utf-8"))["sources"] == []


# ---------------------------------------------------------------------------
# R40: secrets under their usual spellings
# ---------------------------------------------------------------------------

_SPELLINGS = [
    ("java", 'String dbPassword = "Segreto123";', 'String dbPassword = "‹SECRET#1›";'),
    ("shell", "export DB_PASSWORD=Segreto123", "export DB_PASSWORD=‹SECRET#1›"),
    ("properties", "clientSecret=Segreto123", "clientSecret=‹SECRET#1›"),
    ("java", 'String auth_token = "Segreto123";', 'String auth_token = "‹SECRET#1›";'),
    ("json", '{"password": "Segreto123"}', '{"password": "‹SECRET#1›"}'),
    ("java", 'props.setProperty("db.password", "Segreto123");', 'props.setProperty("db.password", "‹SECRET#1›");'),
    ("xml", "<password>Segreto123</password>", "<password>‹SECRET#1›</password>"),
    ("java", r'String j = "{\"password\": \"Segreto123\"}";', r'String j = "{\"password\": \"‹SECRET#1›\"}";'),
    (
        "xml",
        '<property name="hibernate.connection.password" value="Segreto123"/>',
        '<property name="hibernate.connection.password" value="‹SECRET#1›"/>',
    ),
    ("yaml", "spring:\n  datasource:\n    password: Segreto123\n", "spring:\n  datasource:\n    password: ‹SECRET#1›\n"),
    ("javascript", "map.put('api_key', 'Segreto123');", "map.put('api_key', '‹SECRET#1›');"),
    (None, "DB_PASSWORD=Segreto123", "DB_PASSWORD=‹SECRET#1›"),
    ("docker", "ENV DB_PASSWORD=Segreto123", "ENV DB_PASSWORD=‹SECRET#1›"),
    ("make", "DB_PASSWORD := Segreto123", "DB_PASSWORD := ‹SECRET#1›"),
    ("make", "DB_PASSWORD ?= Segreto123", "DB_PASSWORD ?= ‹SECRET#1›"),
    ("make", "API_TOKEN ::= abcd1234", "API_TOKEN ::= ‹SECRET#1›"),
    ("java", 'password += "Segreto123";', 'password += "‹SECRET#1›";'),
]


@pytest.mark.parametrize(("language", "source", "expected"), _SPELLINGS)
def test_secrets_under_their_usual_spellings_are_redacted_and_flagged(language, source, expected):
    r = redact(source, language=language)
    assert r.text == expected and r.counts == {"SECRET": 1}
    assert findings(source, language=language) == {"SECRET": 1}  # the detector and the redactor agree
    assert findings(r.text, language=language) == {}


def test_a_multi_word_quoted_password_is_redacted_whole():
    r = redact('String password = "correct horse battery staple";\npwd=\'my secret phrase\'\n')
    assert r.text == 'String password = "‹SECRET#1›";\npwd=\'‹SECRET#2›\'\n'
    assert not any(word in r.text for word in ("correct", "horse", "staple", "phrase"))


def test_a_java_assignment_that_is_not_a_literal_is_code_not_a_secret(tmp_path):
    code = (
        "String password = System.getenv(n);\nString token = fetch();\npassword = Segreto123;\n"
        "if (token == null) { return; }\n"
    )
    assert redact(code, language="java") == Redaction(code, {})
    assert findings(code, language="java") == {}
    payload, _ = _build(tmp_path, [PayloadSource("@app/A.java", code, "code", "java")])  # and it is not blocked
    assert payload.text.endswith("3| password = Segreto123;\n4| if (token == null) { return; }\n")


@pytest.mark.parametrize(
    "language", ["properties", "yaml", "shell", "crontab", "env", "docker", "make", None, "PROPERTIES"]
)
def test_an_unquoted_value_is_a_secret_in_the_languages_that_write_one(language):
    assert redact("db.password=Segreto123", language=language).text == "db.password=‹SECRET#1›"


@pytest.mark.parametrize("language", ["java", "javascript", "typescript", "sql", "xml", "json", "csharp", "jsp"])
def test_an_unquoted_value_is_code_in_the_other_languages(language):
    text = "db.password=Segreto123"
    assert redact(text, language=language) == Redaction(text, {}) and findings(text, language=language) == {}


_QUOTE_PROBES = [
    # an unbalanced quote earlier on the line must not hide the secret that follows it
    ("java", "char q = '\"'; String password = \"Segreto123\";", "char q = '\"'; String password = \"‹SECRET#1›\";"),
    (
        "javascript",
        "{ label: \"User's name\", password: 'Segreto123' }",
        "{ label: \"User's name\", password: '‹SECRET#1›' }",
    ),
    ("shell", "echo \"don't\"; PASSWORD='Segreto123'", "echo \"don't\"; PASSWORD='‹SECRET#1›'"),
]


@pytest.mark.parametrize(("language", "source", "expected"), _QUOTE_PROBES)
def test_a_stray_quote_earlier_on_the_line_does_not_hide_a_secret(language, source, expected):
    r = redact(source, language=language)
    assert r.text == expected and r.counts == {"SECRET": 1}
    assert findings(source, language=language) == {"SECRET": 1}
    assert findings(r.text, language=language) == {}


def test_a_key_inside_a_string_literal_costs_an_over_redaction():
    text = 'String url = "jdbc:x;password=" + pwd + "suffix";\n'
    r = redact(text, language="java")
    assert r.counts == {"SECRET": 1} and r.text.count("\n") == 1 and findings(r.text, language="java") == {}


def test_a_comma_after_a_bare_keyword_is_prose():
    text = 'the password, "see the manual", is rotated; token, abcd1234 and so on\n'
    assert redact(text).counts == {}
    assert redact('m.put("token", "abcd1234");').text == 'm.put("token", "‹SECRET#1›");'  # a closed key literal is a pair


def test_secret_keywords_in_the_middle_of_an_identifier_are_not_scanned_twice():
    assert redact("db.password.token=Segreto123").text == "db.password.token=‹SECRET#1›"


# ---------------------------------------------------------------------------
# R41: data blocks written in code enter only as shape
# ---------------------------------------------------------------------------


def test_a_tuple_with_data_is_shaped_in_a_java_string():
    text = 'stmt.execute("INSERT INTO c VALUES (\'Mario\', \'Rossi\')");\n'
    r = redact(text, language="java")
    assert r.text == 'stmt.execute("INSERT INTO c VALUES ‹VALUES›");\n' and r.counts == {"VALUES": 1}


@pytest.mark.parametrize(
    "text",
    [
        "\"INSERT INTO ORDINI (ID, STATO) VALUES (?, 'BZ')\"",
        'String q = "INSERT INTO t VALUES (:id, NULL, SYSDATE, CURRENT_TIMESTAMP, SEQ_ORDINI.NEXTVAL, \'Y\', 12, 1234)";',
        'String q = "INSERT INTO t (a) VALUES (" + a + ", " + b + ")";',
        "INSERT INTO t VALUES (CURRENT_DATE, 'abc', 0.5, 7)",
    ],
)
def test_a_tuple_of_markers_short_codes_and_short_numbers_is_kept_verbatim(text):
    assert redact(text, language="java") == Redaction(text, {})
    assert redact(text, language=None) == Redaction(text, {})


@pytest.mark.parametrize(
    "values",
    ["(12345678, ?)", "(?, 'OPEN')", "(100.00, 1)", "('it''s ok', ?)", "(TO_DATE('2020-01-01', 'YYYY-MM-DD'), 1)"],
)
def test_a_string_of_four_characters_or_a_number_of_five_digits_is_data(values):
    r = redact(f'q = "INSERT INTO t VALUES {values}";\n', language="java")
    assert r.text == 'q = "INSERT INTO t VALUES ‹VALUES›";\n' and r.counts == {"VALUES": 1}


def test_the_rows_of_a_concatenated_insert_are_all_shaped_and_the_lines_kept():
    text = (
        'String q = "INSERT INTO c VALUES (\'Mario\', \'Rossi\'), "\n'
        '    + "(\'Anna\', \'Bianchi\'), (?, \'BZ\')";\n'
    )
    r = redact(text, language="java")
    assert r.text == 'String q = "INSERT INTO c VALUES ‹VALUES›, "\n    + "‹VALUES›, (?, \'BZ\')";\n'
    assert r.counts == {"VALUES": 2} and r.text.count("\n") == text.count("\n")


def test_a_multi_line_tuple_in_java_keeps_its_line_count():
    text = 'q = "INSERT INTO c VALUES (\'Mario\',\n  \'Rossi\')";\nint x;\n'
    r = redact(text, language="java")
    assert r.text == 'q = "INSERT INTO c VALUES ‹VALUES›\n";\nint x;\n'


def test_a_backslash_escaped_quote_does_not_end_the_string_of_a_tuple():
    text = "INSERT INTO t VALUES ('a\\'b)', 'c'), ('Mario Rossi', 'Via Roma 1');\n"
    r = redact(text, language="sql")
    assert r.text == "INSERT INTO t VALUES ‹VALUES›, ‹VALUES›;\n" and r.counts == {"VALUES": 2}
    assert not any(leak in r.text for leak in ("Mario", "Rossi", "Via", "Roma", "a\\'b"))
    java = 'q = "INSERT INTO t VALUES (\'it\\\'s\', \'Mario\')";\n'
    assert redact(java, language="java").text == 'q = "INSERT INTO t VALUES ‹VALUES›";\n'


def test_a_string_that_ends_with_a_backslash_does_not_swallow_the_rest_of_the_file():
    text = "INSERT INTO t VALUES ('C:\\dir\\', 'x'); SELECT 'Mario';\n"
    assert redact(text, language="sql").text == "INSERT INTO t VALUES ‹VALUES›; SELECT 'Mario';\n"


def test_an_unclosed_tuple_is_shaped_to_the_end_in_any_language():
    text = 'x = "INSERT INTO t VALUES (\'Mario\', \'Rossi\'\nmore\n'
    r = redact(text, language="java")
    assert r.text == 'x = "INSERT INTO t VALUES ‹VALUES›\n\n' and r.text.count("\n") == text.count("\n")


# ---------------------------------------------------------------------------
# R42: file names, overlaps, placeholders, languages per source
# ---------------------------------------------------------------------------


def test_a_file_name_that_matches_a_detector_blocks_the_payload_and_is_logged_redacted(tmp_path):
    log = tmp_path / "as-is" / "egress-log.jsonl"
    source = PayloadSource("@app/RSSMRA85T10A562S.txt", "fine\n", "doc", None)
    with pytest.raises(EgressBlocked) as blocked:
        build_payload([source], prompt="p", prompt_version="1", log_path=log, now=_now)
    assert blocked.value.findings == {"CF": 1}
    raw = log.read_text("utf-8")
    entry = json.loads(raw)
    assert entry["blocked"] is True and entry["sources"] == ["@app/‹CF#1›.txt"]
    assert "RSSMRA" not in raw


def test_a_file_name_with_an_iban_or_a_phone_is_blocked_but_an_at_sign_is_not(tmp_path):
    for name, kind in (("@app/IT60X0542811101000000123456.csv", "IBAN"), ("@app/export-333-1234567.txt", "PHONE")):
        with pytest.raises(EgressBlocked) as blocked:
            _build(tmp_path, [PayloadSource(name, "fine\n", "doc", None)], name=f"{kind}.jsonl")
        assert blocked.value.findings == {kind: 1}
    payload, _ = _build(tmp_path, [PayloadSource("@app/logo@2x.png", "fine\n", "doc", None)], name="ok.jsonl")
    assert payload.sources == ("@app/logo@2x.png",)


def test_each_source_is_checked_in_its_own_language(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "redact", lambda text, **kwargs: Redaction(text, {}))
    code = "password = Segreto123;\n"
    payload, _ = _build(tmp_path, [PayloadSource("@app/A.java", code, "code", "java")])
    assert payload.text.endswith("1| password = Segreto123;\n")
    with pytest.raises(EgressBlocked) as blocked:
        _build(tmp_path, [PayloadSource("@app/a.properties", code, "config", "properties")], name="p.jsonl")
    assert blocked.value.findings == {"SECRET": 1}


def test_a_match_that_overhangs_a_private_key_block_extends_it_instead_of_leaving_a_tail():
    text = _PEM + "bob@x.org\n"
    r = redact(text)
    assert r.text == "‹SECRET#1›\n\n\n" and r.counts == {"SECRET": 1}
    assert findings(r.text) == {} and "bob" not in r.text


def test_a_phone_number_that_begins_inside_a_secret_does_not_leave_a_tail():
    r = redact("secret=a0039 333 1234567;")
    assert r.text == "secret=‹SECRET#1›;" and r.counts == {"SECRET": 1}
    assert findings(r.text) == {}


def test_a_fake_placeholder_inside_a_private_key_block_does_not_hide_the_block():
    text = "-----BEGIN PRIVATE KEY-----\n‹EMAIL#1›\nAAAA\n-----END PRIVATE KEY-----\n"
    assert findings(text) == {"SECRET": 1}
    r = redact(text)
    assert r.text == "‹SECRET#1›\n\n\n\n" and r.counts == {"SECRET": 1}


def test_a_match_entirely_inside_a_placeholder_is_left_alone():
    assert findings("1| ‹SECRET#1› ‹CARD#12› ‹VALUES›\n") == {}


# ---------------------------------------------------------------------------
# redaction is a fixed point: its output has no finding, and redacting it again changes nothing
# ---------------------------------------------------------------------------


def test_redaction_goes_on_until_nothing_is_left_to_match():
    # the placeholder of the phone number is the word boundary the codice fiscale behind it was missing
    r = redact("+39 333 1234567RSSMRA85T10A562S AKIAIOSFODNN7EXAMPLE")
    assert r.text == "‹PHONE#1›‹CF#1› ‹SECRET#1›" and r.counts == {"CF": 1, "PHONE": 1, "SECRET": 1}
    assert findings(r.text) == {} and redact(r.text).text == r.text


_FRAGMENTS = (
    "password=Segreto123", 'dbPassword = "abc def ghi"', "token: 'tok_live_77'", "INSERT INTO t VALUES (1, 'Mario')",
    "INSERT INTO t (a) VALUES (?, 'BZ')", "(12345678, 'x'), ('Anna Bianchi', 2)", "mario.rossi@example.com",
    "IT60X0542811101000000123456", "RSSMRA85T10A562S", "4111 1111 1111 1111", "+39 333 1234567",
    "-----BEGIN PRIVATE KEY-----\nAAA\n-----END PRIVATE KEY-----", "<password>abcd1234</password>",
    '<property name="password" value="abcd1234"/>', "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc",
    "AKIAIOSFODNN7EXAMPLE", "'it''s'", "'a\'b'", '"', "'", "(", ")", ";", ",", "\n", " ", "-- c", "/* x */",
    "q'[a(b]'", "VALUES", "INSERT", "‹EMAIL#1›", "‹VALUES›", "x", "7", "abc",
)


def test_redaction_of_mixed_fragments_keeps_lines_and_leaves_nothing_to_find():
    generator = random.Random(2026)
    for _ in range(400):
        text = "".join(generator.choice(_FRAGMENTS) + generator.choice(["", " ", "\n"]) for _ in range(generator.randint(1, 12)))
        language = generator.choice([None, "java", "sql", "properties", "xml", "javascript", "shell"])
        r = redact(text, language=language)
        assert r.text.count("\n") == text.count("\n"), text
        assert findings(r.text, language=language) == {}, text
        assert redact(r.text, language=language).text == r.text, text


# ---------------------------------------------------------------------------
# round 2: linear time on hostile input, and a VALUES tuple that stands alone
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("comment", ["-" * 5000, "- " * 2500, "-- " * 2000, "-" * 40])
def test_a_long_comment_after_a_tuple_is_read_in_linear_time(comment):
    text = "INSERT INTO t VALUES (1)\n-- " + comment + "\n;\n"
    started = time.perf_counter()
    r = redact(text, language="sql")
    assert time.perf_counter() - started < 1
    assert r.text == "INSERT INTO t VALUES ‹VALUES›\n-- " + comment + "\n;\n"


def test_a_run_of_block_comments_after_a_tuple_is_read_in_linear_time():
    text = "INSERT INTO t VALUES (1)" + " /**/" * 2000 + " x;\n"  # no comma after the tuple: the gap must fail fast
    started = time.perf_counter()
    r = redact(text, language="sql")
    assert time.perf_counter() - started < 1 and r.text == text.replace("(1)", "‹VALUES›", 1)


def test_comments_between_the_rows_of_an_insert_do_not_end_the_list():
    text = (
        "INSERT INTO t VALUES ('Mario', 1), -- first row\n"
        "  ('Anna', 2) /* second */, /* a */ -- b\n"
        "  ('Bianca', 3);\n"
    )
    r = redact(text, language="sql")
    assert r.text == (
        "INSERT INTO t VALUES ‹VALUES›, -- first row\n"
        "  ‹VALUES› /* second */, /* a */ -- b\n"
        "  ‹VALUES›;\n"
    )
    assert r.counts == {"VALUES": 3}


_HOSTILE = {
    "dashes after a tuple": "INSERT INTO t VALUES (1)\n-- " + "-" * 5000 + "\n;",
    "spaced dashes after a tuple": "INSERT INTO t VALUES (1)\n" + "-- " * 2000 + "\n;",
    "block comments after a tuple": "INSERT INTO t VALUES (1)" + " /**/" * 2000 + " x;",
    "unclosed block comments": "INSERT INTO t VALUES (1) " + "/* " * 3000,
    "concatenation glue after a tuple": "INSERT INTO t VALUES (1)" + '" + ' * 3000,
    "commas after a tuple": "INSERT INTO t VALUES (1)" + ",\n" * 5000,
    "INSERT with no VALUES": "INSERT " * 5000,
    "VALUES chain": "INSERT INTO t VALUES (1), " * 3000,
    "VALUES open parens": "VALUES (" * 3000,
    "password assignments": "password=" * 20000,
    "quoted password assignments": 'password="' * 5000,
    "JWT headers": "eyJ" * 20000,
    "private key headers": "-----BEGIN PRIVATE KEY-----" * 8000,
    "xml elements": "<password>" * 3000,
    "xml attributes": '<a name="password" value="' * 3000,
    "q-quotes": "q'[" * 5000,
    "quotes": "'" * 20000,
    "open parentheses": "(" * 20000,
    "email characters": "a." * 50000,
    "at signs": "a@" * 30000,
}


@pytest.mark.parametrize("name", list(_HOSTILE))
def test_hostile_input_is_scanned_in_well_under_a_second(name):
    text = _HOSTILE[name]
    for language in (None, "sql", "java"):
        started = time.perf_counter()
        redact(text, language=language)
        findings(text, language=language)
        assert time.perf_counter() - started < 2, (name, language)


def test_a_values_tuple_split_from_its_insert_follows_the_data_rule():
    text = 'sb.append("INSERT INTO c (n, s) "); sb.append("VALUES (\'Mario\',\'Rossi\')");\n'
    r = redact(text, language="java")
    assert r.text == 'sb.append("INSERT INTO c (n, s) "); sb.append("VALUES ‹VALUES›");\n' and r.counts == {"VALUES": 1}
    assert findings(r.text, language="java") == {}


@pytest.mark.parametrize(
    "text",
    [
        'sb.append("VALUES (?, \'BZ\')");',
        "VALUES (:id, NULL, SYSDATE, 12)",
        "cache.values('Mario Rossi');",  # a method call, not SQL
        "Object.values(rows).forEach(show);",
        "the values (see below) are rotated",
    ],
)
def test_a_values_tuple_without_data_or_without_sql_is_kept(text):
    assert redact(text, language="java") == Redaction(text, {})
    assert redact(text) == Redaction(text, {})


def test_a_values_list_on_its_own_is_shaped_row_by_row_in_sql_too():
    text = "SELECT * FROM (VALUES ('Mario', 1), ('Anna Bianchi', 22222), ('A', 1)) AS t;\n"
    r = redact(text, language="sql")
    assert r.text == "SELECT * FROM (VALUES ‹VALUES›, ‹VALUES›, ('A', 1)) AS t;\n" and r.counts == {"VALUES": 2}
    assert redact("INSERT INTO t VALUES ('A', 1);\n", language="sql").counts == {"VALUES": 1}  # an INSERT: all rows


# ---------------------------------------------------------------------------
# round 3: glued keys, a value after a concatenation, escaped-quote tuples in linear time
# ---------------------------------------------------------------------------

_GLUED = [
    ("properties", 'password=Segreto123&token="Other9999"', 'password=‹SECRET#1›"‹SECRET#2›"'),
    ("shell", 'password=Segreto123,api_key="Other9999"', 'password=‹SECRET#1›"‹SECRET#2›"'),
    (None, "db.password=Segreto123&secret='Other9999'", "db.password=‹SECRET#1›'‹SECRET#2›'"),
    (None, 'password=Segreto123&token="Other9999"', 'password=‹SECRET#1›"‹SECRET#2›"'),
    ("yaml", 'password:Segreto123&token:"Other9999"', 'password:‹SECRET#1›"‹SECRET#2›"'),
]


@pytest.mark.parametrize(("language", "source", "expected"), _GLUED)
def test_a_key_glued_to_an_unquoted_value_still_has_its_quoted_value_read(language, source, expected):
    r = redact(source, language=language)
    assert r.text == expected and r.counts == {"SECRET": 2}
    assert findings(source, language=language) == {"SECRET": 2}
    assert findings(r.text, language=language) == {}


def test_a_key_glued_to_an_unquoted_value_that_is_unquoted_too_is_one_secret():
    r = redact("password=Segreto123&token=abcd1234")
    assert r.text == "password=‹SECRET#1›" and r.counts == {"SECRET": 1}


_AFTER_PLUS = [
    ("java", 'String s = "password=" + "Segreto123";', 'String s = "password=" + "‹SECRET#1›";'),
    ("java", '"password="+"Segreto123"', '"password="+"‹SECRET#1›"'),
    (
        "java",
        '"jdbc:mysql://h/db?user=app&password=" + "Segreto123"',
        '"jdbc:mysql://h/db?user=app&password=" + "‹SECRET#1›"',
    ),
    ("java", 'String s = "password="\n    + "Segreto123";\n', 'String s = "password="\n    + "‹SECRET#1›";\n'),
    ("javascript", "x = 'password=' + 'Segreto123'", "x = 'password=' + '‹SECRET#1›'"),
    ("javascript", "x = 'token=' + \"Segreto123\"", "x = 'token=' + \"‹SECRET#1›\""),
]


@pytest.mark.parametrize(("language", "source", "expected"), _AFTER_PLUS)
def test_a_literal_joined_by_plus_to_a_key_that_ends_its_own_literal_is_the_value(language, source, expected):
    r = redact(source, language=language)
    assert r.text == expected and r.counts == {"SECRET": 1}
    assert findings(source, language=language) == {"SECRET": 1}
    assert findings(r.text, language=language) == {}


def test_the_second_literal_of_a_chain_is_the_value_of_the_second_key():
    text = 'String s = "password=" + pwd + ";token=" + "Segreto123";\n'
    r = redact(text, language="java")
    assert "Segreto123" not in r.text and r.counts == {"SECRET": 2}  # and ` + pwd + ` is the over-redaction
    assert r.text == 'String s = "password="‹SECRET#1›";token=" + "‹SECRET#2›";\n'


@pytest.mark.xfail(strict=True, reason="known limit: a literal that reaches its key through a variable is not read")
def test_a_literal_behind_a_variable_after_a_key_is_not_read_yet():
    assert "Segreto123" not in redact('s = "password=" + sep + "Segreto123";', language="java").text


def test_a_value_shorter_than_four_characters_after_a_plus_is_not_a_secret():
    text = 's = "password=" + "abc";'
    assert redact(text, language="java") == Redaction(text, {})


_ESCAPED_QUOTE_STORMS = {
    "tuple per statement ending in a backslash": "INSERT INTO t VALUES ('a\\');" * 2000,
    "statement per tuple with a windows path": "INSERT INTO t VALUES ('C:\\dir\\', 'x');" * 4000,
    "one long list of windows paths": "INSERT INTO t VALUES " + "('C:\\dir\\', 'x'), " * 4000 + "('z', 1);",
    "bare tuples ending in a backslash": "x VALUES ('a\\');" * 2000,
}


@pytest.mark.parametrize("name", list(_ESCAPED_QUOTE_STORMS))
def test_tuples_with_a_backslash_before_a_quote_are_read_in_linear_time(name):
    text = _ESCAPED_QUOTE_STORMS[name]
    for language in (None, "sql", "java"):
        started = time.perf_counter()
        r = redact(text, language=language)
        assert time.perf_counter() - started < 1, (name, language)
        assert r.text.count("\n") == text.count("\n")


def test_when_the_escaped_reading_cannot_close_the_tuple_the_statement_is_shaped_to_its_end():
    text = "INSERT INTO t VALUES ('C:\\dir\\', 'x'), ('Mario', 'Rossi'); SELECT 'Anna';\n"
    r = redact(text, language="sql")
    assert r.text == "INSERT INTO t VALUES ‹VALUES›; SELECT 'Anna';\n"


# ---------------------------------------------------------------------------
# round 4 (R47): a tuple read two ways never leaves a character of either reading unshaped
# ---------------------------------------------------------------------------

_PERSONAL = ("Mario", "Rossi", "Anna", "Bianchi", "Via Roma", "Via Dante")
_THREE_ROWS = "INSERT INTO t VALUES ('C:\\dir\\', 'x'), ('Mario; Rossi', 'Via Roma 1'), ('Anna Bianchi', 'Via Dante 2')"
_TWO_ROWS = "INSERT INTO t VALUES ('C:\\dir\\', 'x'), ('Mario; Rossi', 'Via Roma 1')"
_ESCAPED_PAREN = "INSERT INTO t VALUES ('O\\'B)', 'Mario; Rossi')"
_JAVA_CALL = 'stmt.execute("%s");\n'
_AMBIGUOUS_QUOTE_LEAKS = {
    "sql: the ';' of a string of the second row": ("sql", _THREE_ROWS + ";\n"),
    "java: the same SQL text in a string": ("java", _JAVA_CALL % _TWO_ROWS),
    "java: backslashes written as java escapes": ("java", _JAVA_CALL % _TWO_ROWS.replace("\\", "\\\\")),
    "sql: an escaped quote, a ')' and a ';' in a string": ("sql", _ESCAPED_PAREN + ";\n"),
    "none: the same, no language": (None, _ESCAPED_PAREN + ";\n"),
    "java: the same, in a string": ("java", _JAVA_CALL % _ESCAPED_PAREN),
    "sql: a bare VALUES list": ("sql", "x " + _THREE_ROWS[len("INSERT INTO t "):] + ";\n"),
    "sql: neither reading ends the statement": ("sql", _THREE_ROWS + "\n"),
}


@pytest.mark.parametrize("name", list(_AMBIGUOUS_QUOTE_LEAKS))
def test_a_tuple_read_two_ways_is_shaped_through_both_readings(name):
    language, text = _AMBIGUOUS_QUOTE_LEAKS[name]
    r = redact(text, language=language)
    assert not any(leak in r.text for leak in _PERSONAL), r.text
    assert r.text.count("\n") == text.count("\n")
    assert findings(r.text, language=language) == {}
    assert r.counts.get("VALUES", 0) >= 1


def test_the_exact_shape_of_the_leak_repros():
    assert redact(_THREE_ROWS + ";\n", language="sql").text == "INSERT INTO t VALUES ‹VALUES›;\n"
    assert redact(_ESCAPED_PAREN + ";\n", language="sql").text == "INSERT INTO t VALUES ‹VALUES›;\n"


def test_a_tuple_that_no_reading_ends_is_shaped_to_the_end_of_its_string_literal_in_code():
    text = 'a = "INSERT INTO t VALUES (\'C:\\dir\\\', \'x\'), (\'Mario; Rossi\'"; b = "Anna Bianchi";\nc = 1\n'
    r = redact(text, language="java")
    assert r.text == 'a = "INSERT INTO t VALUES ‹VALUES›"; b = "Anna Bianchi";\nc = 1\n'


def test_the_rows_after_a_tuple_one_reading_closes_too_far_are_all_shaped():
    # standard quoting closes the third tuple inside the fourth; the backslash-escaped reading is the right one
    text = "INSERT INTO t VALUES ('O\\'B'), (12, 'O\\'B', 'a\\'b)'), ('Mario Rossi', 'Anna Bianchi');\n"
    r = redact(text, language="sql")
    assert r.text.count("\n") == 1 and r.text.startswith("INSERT INTO t VALUES ‹VALUES›")
    assert not any(leak in r.text for leak in ("Mario", "Rossi", "Anna", "Bianchi"))
    assert findings(r.text, language="sql") == {}


def test_plain_inserts_and_markers_are_untouched_by_the_two_readings():
    assert redact("\"VALUES (?, 'BZ')\"", language="java").text == "\"VALUES (?, 'BZ')\""
    text = "INSERT INTO t VALUES ('Mario', 'Rossi'), ('Anna', 'Bianchi'); SELECT 'Luca';\n"
    assert redact(text, language="sql").text == "INSERT INTO t VALUES ‹VALUES›, ‹VALUES›; SELECT 'Luca';\n"


def test_rows_with_escaped_quotes_in_one_statement_are_read_in_linear_time():
    text = "INSERT INTO t VALUES " + "('a\\'b\\'c', 'x'), " * 160_000 + "('Mario Rossi', 1);\n"
    for language in ("sql", "java"):
        started = time.perf_counter()
        r = redact(text, language=language)
        assert time.perf_counter() - started < 8, language
        assert "Mario" not in r.text and r.text.count("\n") == text.count("\n")


_UNRESOLVED_STORMS = {
    "statements that open a string the escaped reading never closes": "INSERT INTO t VALUES ('a\\'');\n" * 3000,
    "statements with no end, one row each": "INSERT INTO t VALUES ('C:\\dir\\', 'x'), ('Mario', 1)\n" * 3000,
    "one statement, rows that need the statement end": (
        "INSERT INTO t VALUES " + "('C:\\dir\\', 'x'), " * 20_000 + "('z', 1);"
    ),
}


@pytest.mark.parametrize("name", list(_UNRESOLVED_STORMS))
def test_a_statement_end_that_neither_reading_finds_is_not_searched_again_for_every_tuple(name):
    text = _UNRESOLVED_STORMS[name]
    for language in (None, "sql", "java"):
        started = time.perf_counter()
        r = redact(text, language=language)
        assert time.perf_counter() - started < 2, (name, language)
        assert r.text.count("\n") == text.count("\n")


# ---------------------------------------------------------------------------
# round 5 (R51): the extension of a span stops at the next statement; a literal counts in either reading
# ---------------------------------------------------------------------------

_FILES = "INSERT INTO files VALUES (1, 'C:\\temp\\')"
_PEOPLE = "INSERT INTO people VALUES ('Mario Rossi', 'Via Roma 1; int 3'), ('Anna Bianchi', 'Via Dante 2')"
_MORE = "INSERT INTO more VALUES ('Luca Verdi', 'Via Po 9; int 4'), ('Gina Neri', 'Via Arno 5')"
_STANDARD_FILES = {
    "sql: two statements": ("sql", _FILES + ";\n" + _PEOPLE + ";\n"),
    "java: two statements in strings": ("java", _JAVA_CALL % _FILES + _JAVA_CALL % _PEOPLE),
    "sql: three statements": ("sql", _FILES + ";\n" + _PEOPLE + ";\n" + _MORE + ";\n"),
    "none: three statements": (None, _FILES + ";\n" + _PEOPLE + ";\n" + _MORE + ";\n"),
    "java: three statements in strings": ("java", _JAVA_CALL % _FILES + _JAVA_CALL % _PEOPLE + _JAVA_CALL % _MORE),
}
_PERSONAL_5 = ("Mario", "Rossi", "Anna", "Bianchi", "Via ", "Luca", "Verdi", "Gina", "Neri", "int 3", "int 4")


@pytest.mark.parametrize("name", list(_STANDARD_FILES))
def test_a_shaped_span_does_not_swallow_the_next_statement_of_a_standard_sql_file(name):
    language, text = _STANDARD_FILES[name]
    r = redact(text, language=language)
    assert not any(leak in r.text for leak in _PERSONAL_5), r.text
    assert r.text.count("\n") == text.count("\n")
    assert findings(r.text, language=language) == {}


def test_the_exact_shape_of_two_statements_with_a_phase_shifted_escaped_reading():
    text = _FILES + ";\n" + _PEOPLE + ";\n"
    r = redact(text, language="sql")
    # the span of the first statement is extended to the next INSERT (it swallows its `;`), and no further
    assert r.text == "INSERT INTO files VALUES ‹VALUES›\nINSERT INTO people VALUES ‹VALUES›, ‹VALUES›;\n"


@pytest.mark.parametrize("language", [None, "java"])
def test_a_tuple_whose_only_literal_is_a_standard_string_ending_in_a_backslash_is_data(language):
    text = "INSERT INTO t VALUES (94756), (' Mario Rossi\\')"
    r = redact(text, language=language)
    assert "Mario" not in r.text and "Rossi" not in r.text
    assert findings(r.text, language=language) == {}
    assert redact("VALUES ('a\\')", language=language).text == "VALUES ('a\\')"  # under 4 characters: not data


def test_tuples_after_a_span_that_ends_inside_a_statement_are_still_read(monkeypatch):
    # a span that swallows an INSERT keyword and ends before its VALUES: the tuples that follow are shaped (R51b)
    text = "INSERT INTO a VALUES ('Mario Rossi');\nINSERT INTO b (c1, c2) VALUES ('BZ', 1), ('CD', 2);\n"
    real = egress._tuple_end
    first = text.index("('Mario")
    cut = text.index("VALUES ('BZ'")

    def tuple_end(source, start, sql, unresolved):
        return (cut, True, None) if start == first else real(source, start, sql, unresolved)

    monkeypatch.setattr(egress, "_tuple_end", tuple_end)
    # one pass of the shaper (`redact` repeats passes, and the second would find the rest by itself)
    starts = {hit.start for hit in egress._values_hits(text, sql=True)}
    assert {first, text.index("('BZ'"), text.index("('CD'")} <= starts


# ---------------------------------------------------------------------------
# final-review wave (C1): a VALUES that follows a backslash-ending literal
# ---------------------------------------------------------------------------

_BACKSLASH_INSERT = "INSERT INTO a VALUES ('C:\\');\n"
_LATER_ROWS = "VALUES ('a;b long', 1), ('Luigi Bianchi', 2), ('Anna Verdi', 3)"
_AFTER_BACKSLASH = {
    "REPLACE INTO": "REPLACE INTO t " + _LATER_ROWS + ";\n",
    "bare VALUES": _LATER_ROWS + ";\n",
    "append of a bare VALUES": 'sb.append("' + _LATER_ROWS.replace('"', "") + '");\n',
}


@pytest.mark.parametrize("language", ["sql", None, "java"])
@pytest.mark.parametrize("name", list(_AFTER_BACKSLASH))
def test_the_rows_of_a_values_statement_after_a_backslash_ending_literal_are_all_shaped(language, name):
    text = _BACKSLASH_INSERT + _AFTER_BACKSLASH[name]
    r = redact(text, language=language)
    assert not any(leak in r.text for leak in ("Luigi", "Bianchi", "Anna", "Verdi")), r.text
    assert r.text.count("\n") == text.count("\n")
    assert findings(r.text, language=language) == {}


_RESIDUAL_ROWS = "INSERT INTO t VALUES ('Mario Rossi', 1), ('Luigi Bianchi', 2);\n"


@pytest.mark.parametrize(("language", "source_file"), [("sql", "@app/seed.sql"), ("java", "@app/Seed.java"), (None, "@app/x.txt")])
def test_a_payload_that_still_holds_a_data_tuple_after_redaction_is_blocked(tmp_path, monkeypatch, language, source_file):
    # a redactor that missed a tuple (the C1 class of bug): the second layer, a VALUES re-scan, does not let it leave
    monkeypatch.setattr(egress, "redact", lambda text, **kwargs: Redaction(text, {}))
    with pytest.raises(EgressBlocked) as blocked:
        _build(tmp_path, [PayloadSource(source_file, _RESIDUAL_ROWS, "code", language)])
    assert blocked.value.findings == {"VALUES": 2}
    assert "Mario" not in str(blocked.value)
    entry = json.loads((tmp_path / "as-is" / "egress-log.jsonl").read_text("utf-8"))
    assert entry["blocked"] is True


def test_a_redacted_values_payload_and_one_with_only_markers_are_not_blocked(tmp_path):
    keep = "INSERT INTO t (a, b) VALUES (?, ?), ('BZ', 12), (NULL, SYSDATE);\n"
    payload, _ = _build(
        tmp_path,
        [
            PayloadSource("@app/seed.sql", _RESIDUAL_ROWS + keep, "code", "sql"),
            PayloadSource("@app/Seed.java", 'String s = "' + _RESIDUAL_ROWS.strip() + '";\n', "code", "java"),
        ],
    )
    assert "Mario" not in payload.text and "Bianchi" not in payload.text
    assert payload.redactions["VALUES"] >= 4


# I1: a scan of the escaped reading that ends at a `;` (not open) used to be read again from every statement
_BACKSLASH_PATH_INSERT = "INSERT INTO t VALUES ('C:\\pI\\', 1);\n"
_APOSTROPHE_COMMENT = "-- it's done\nSELECT 1;\n"


@pytest.mark.parametrize("language", ["sql", None, "java"])
def test_the_escaped_scan_is_linear_over_many_backslash_path_statements(language):
    small = redact(_BACKSLASH_PATH_INSERT * 40 + _APOSTROPHE_COMMENT, language=language).text
    assert small == "INSERT INTO t VALUES ‹VALUES›\n" * 40 + "\n;\n"
    text = _BACKSLASH_PATH_INSERT * 4000 + _APOSTROPHE_COMMENT
    started = time.perf_counter()
    r = redact(text, language=language)
    assert time.perf_counter() - started < 2
    assert r.text == "INSERT INTO t VALUES ‹VALUES›\n" * 4000 + "\n;\n"
    assert r.text.count("\n") == text.count("\n")


# ---------------------------------------------------------------------------
# final-review wave (I3): a credential passed as a literal to a setter, a builder or a driver call
# ---------------------------------------------------------------------------

_CALL_SECRETS = [
    ('ds.setPassword("Sup3rS3cret");', 'ds.setPassword("‹SECRET#1›");'),
    ("ds.setSECRET('Sup3rS3cret');", "ds.setSECRET('‹SECRET#1›');"),
    ('client.setToken("tok-12345");', 'client.setToken("‹SECRET#1›");'),
    ('client.setApiKey("k-12345");', 'client.setApiKey("‹SECRET#1›");'),
    ('client.setApi_Key("k-12345");', 'client.setApi_Key("‹SECRET#1›");'),
    ('config.setDbPwd("Sup3rS3cret");', 'config.setDbPwd("‹SECRET#1›");'),
    ('Builder.create().user("bob").password("Sup3rS3cret").build();', 'Builder.create().user("bob").password("‹SECRET#1›").build();'),
    ('new PasswordAuthentication("bob", "Sup3rS3cret".toCharArray())', 'new PasswordAuthentication("bob", "‹SECRET#1›".toCharArray())'),
    ('new PasswordAuthentication("alice", "Sup3rS3cret")', 'new PasswordAuthentication("alice", "‹SECRET#1›")'),
    ('DriverManager.getConnection(URL, "scott", "tiger");', 'DriverManager.getConnection(URL, "scott", "‹SECRET#1›");'),
    (
        'DriverManager.getConnection("jdbc:h2:mem:t,x", "scott", "tiger");',
        'DriverManager.getConnection("jdbc:h2:mem:t,x", "scott", "‹SECRET#1›");',
    ),
    (
        'DriverManager.getConnection(base + ":1521", user, "tiger");',
        'DriverManager.getConnection(base + ":1521", user, "‹SECRET#1›");',
    ),
    (
        'String u = "jdbc:oracle:thin:scott/tiger@host:1521:ORCL";',
        'String u = "jdbc:oracle:thin:scott/‹SECRET#1›@host:1521:ORCL";',
    ),
    ('@Value("${db.password:changeme}")', '@Value("${db.password:‹SECRET#1›}")'),
    ('@Value("${service.API_KEY:abcd1234}")', '@Value("${service.API_KEY:‹SECRET#1›}")'),
    ('@Value("${auth.token:Bearer_abc}")', '@Value("${auth.token:‹SECRET#1›}")'),
    # the usual wrapped layout and a call in an earlier argument (final-wave re-review, R62)
    (
        'DriverManager.getConnection(\n    "jdbc:h2:mem:t",\n    "scott",\n    "tiger");',
        'DriverManager.getConnection(\n    "jdbc:h2:mem:t",\n    "scott",\n    "‹SECRET#1›");',
    ),
    ('getConnection(getUrl(), "scott", "tiger");', 'getConnection(getUrl(), "scott", "‹SECRET#1›");'),
    (
        'getConnection(cfg.get("url"), cfg.get("user"), "tiger");',
        'getConnection(cfg.get("url"), cfg.get("user"), "‹SECRET#1›");',
    ),
    (
        'new PasswordAuthentication(\n    "bob",\n    "Sup3rS3cret".toCharArray())',
        'new PasswordAuthentication(\n    "bob",\n    "‹SECRET#1›".toCharArray())',
    ),
    ('new PasswordAuthentication(getUser(), "Sup3rS3cret")', 'new PasswordAuthentication(getUser(), "‹SECRET#1›")'),
]


@pytest.mark.parametrize(("source", "expected"), _CALL_SECRETS)
def test_a_credential_literal_in_a_setter_builder_or_driver_call_is_redacted(source, expected):
    for language in ("java", "javascript"):
        r = redact(source, language=language)
        assert r.text == expected, (language, r.text)
        assert r.counts == {"SECRET": 1}
        assert findings(source, language=language) == {"SECRET": 1}
        assert findings(r.text, language=language) == {}
        assert redact(r.text, language=language).text == r.text  # idempotent


_CALL_NO_SECRETS = [
    "ds.setPasswordPolicy(policy);",
    "ds.setPassword(pwd);",
    'ds.setPassword("ab");',
    'ds.setPassword(prompt("Enter the password"));',
    'String p = props.getProperty("db.password");',
    'String p = System.getenv("DB_PASSWORD");',
    "new PasswordAuthentication(user, pwd.toCharArray())",
    'new PasswordAuthentication(user, "ab".toCharArray())',
    "DriverManager.getConnection(url, user, password);",
    'DriverManager.getConnection(url, "scott", password);',
    'DriverManager.getConnection("jdbc:h2:mem:", "sa", "");',
    'DriverManager.getConnection("jdbc:h2:mem:");',
    'String u = "jdbc:oracle:thin:@//host:1521/ORCL";',
    'String u = "jdbc:oracle:thin:@host:1521:ORCL";',
    'String u = "jdbc:postgresql://host:5432/db";',
    '@Value("${db.password}")',
    '@Value("${db.password:}")',
    '@Value("${db.password:${DB_PASS}}")',
    '@Value("${db.url:jdbc:h2:mem:test}")',
]


@pytest.mark.parametrize("source", _CALL_NO_SECRETS)
def test_a_call_that_holds_no_credential_literal_is_untouched(source):
    for language in ("java", "javascript"):
        assert redact(source, language=language) == Redaction(source, {}), (language, source)
        assert findings(source, language=language) == {}


@pytest.mark.parametrize(
    "text",
    [
        "setPassword(" + " " * 200_000,
        "getConnection(" + "a, " * 60_000,
        "getConnection(" + " " * 200_000 + ",",
        "PasswordAuthentication(" + "x," * 100_000,
        "jdbc:a:b:" + "u" * 200_000,
        "jdbc:a:b:u/" + "p" * 200_000,
        "${" + "password" * 25_000,
        "${" + "a:" * 100_000,
        "getConnection(" + "f(\n" * 60_000,
        "getConnection(" + "\n" * 200_000 + ",",
        "PasswordAuthentication(" + "g()\n" * 60_000,
    ],
    ids=[
        "setter-blanks", "getConnection-commas", "getConnection-blanks", "auth-commas", "jdbc-user", "jdbc-pass",
        "spring-keys", "spring-colons", "getConnection-open-parens", "getConnection-newlines", "auth-calls",
    ],
)
def test_the_call_forms_of_a_secret_are_scanned_in_linear_time(text):
    started = time.perf_counter()
    redact(text, language="java")
    assert time.perf_counter() - started < 2


def test_a_getter_with_a_literal_argument_costs_an_over_redaction():
    # `getToken("userName")` is not a credential, but the name holds a keyword and the argument is a literal:
    # a placeholder is the cheaper mistake (a false negative is a leak)
    r = redact('String t = session.getToken("userName");', language="java")
    assert r.text == 'String t = session.getToken("‹SECRET#1›");' and r.counts == {"SECRET": 1}



# ---------------------------------------------------------------------------
# final-review wave (I6, R60): a file with a data extension never enters a payload body
# ---------------------------------------------------------------------------

_CSV = "name,surname,email\nMario,Rossi,mario.rossi@example.com\nLuigi,Bianchi,luigi@example.org\n"


@pytest.mark.parametrize("name", ["@app/db/seed.csv", "@app/db/SEED.CSV", "@app/x/a.tsv", "@app/x/a.dat", "@app/x/a.dsv"])
@pytest.mark.parametrize("role", ["code", "config", "doc"])
def test_a_file_with_a_data_extension_enters_a_payload_as_a_line_preserving_placeholder(tmp_path, name, role):
    payload, log = _build(tmp_path, [PayloadSource(name, _CSV, role, None)])
    assert payload.text == f"=== {name} ===\n1| ‹VALUES›\n2| \n3| \n"
    assert not any(leak in payload.text for leak in ("Mario", "Rossi", "Bianchi", "example"))
    assert payload.redactions == {"VALUES": 1} and payload.sources == (name,)
    entry = json.loads(log.read_text("utf-8"))
    assert entry["redactions"] == {"VALUES": 1} and entry["blocked"] is False and entry["sources"] == [name]
    assert entry["payload_sha256"] == payload.sha256


def test_a_data_extension_file_keeps_its_line_count_without_a_final_newline_and_when_empty(tmp_path):
    sources = [PayloadSource("@a/x.csv", "a,b\nc,d", "doc", None), PayloadSource("@a/y.csv", "", "doc", None)]
    payload, _ = _build(tmp_path, sources)
    assert payload.text == "=== @a/x.csv ===\n1| ‹VALUES›\n2| \n=== @a/y.csv ===\n"
    assert payload.redactions == {"VALUES": 1}


def test_a_name_that_only_looks_like_a_data_extension_is_read_as_code(tmp_path):
    payload, _ = _build(tmp_path, [PayloadSource("@a/Csv.java", "class Csv {}\n", "code", "java")])
    assert "class Csv" in payload.text


# ---------------------------------------------------------------------------
# `${key:default}` is read in linear time (R04a-105, item 7)
# ---------------------------------------------------------------------------

_DEFAULT_BEFORE = re.compile(r"""\$\{(?P<k>[^}:\s]*):(?!\$\{)(?P<v>[^}\s]+)\}""")  # the regex the reader replaced


def test_the_placeholder_defaults_read_are_those_of_the_regex_they_replaced():
    rng = random.Random(105)
    pieces = ["${", "${", "}", ":", ":", " ", "a", "password", "x", "pw12", "\n", "$", "{", "token", "${db.password:"]
    for _ in range(4000):
        text = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 26)))
        before = [(found.group("k"), *found.span("v")) for found in _DEFAULT_BEFORE.finditer(text)]
        assert list(egress._placeholder_defaults(text)) == before, text


@pytest.mark.parametrize(
    "text",
    ["x = ${db.password:changeme}\n", "a=${a${db.password:pw12}\n", "${:abcd} ${db.token:zzzz} ${x:y}", "${a:${b:c}}"],
)
def test_the_secret_defaults_of_normal_text_are_found_as_before(text):
    assert list(egress._placeholder_defaults(text)) == [
        (found.group("k"), *found.span("v")) for found in _DEFAULT_BEFORE.finditer(text)
    ]
    assert ("changeme" in text or "pw12" in text or "zzzz" in text) == ("SECRET" in redact(text).counts)


_OPENINGS = {
    "backtick and opening": lambda n: "`${" * (n // 3),
    "key and colon": lambda n: "${a:b" * (n // 5),
    "keys only": lambda n: "${a" * (n // 3),
    "colons": lambda n: "${a:" * (n // 4),
}


def test_a_long_run_of_template_openings_is_redacted_in_linear_time():
    text = "`${" * 40_000  # 120 KB, 37 s before
    for language in (None, "javascript", "java"):
        started = time.perf_counter()
        redact(text, language=language)
        assert time.perf_counter() - started < 2, language


@pytest.mark.parametrize("name", list(_OPENINGS))
def test_four_times_the_template_openings_costs_less_than_eight_times(name):
    def best(size: int) -> float:
        text = _OPENINGS[name](size)
        times = []
        for _ in range(3):
            started = time.perf_counter()
            list(egress._call_hits(text))
            times.append(time.perf_counter() - started)
        return min(times)

    assert best(400_000) < 8 * max(best(100_000), 0.01), name
