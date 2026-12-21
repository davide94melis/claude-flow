"""Task 9 - ``egress_guard``: the deterministic filter every LLM payload goes through.

Invariant 3 / decision D12 of the as-is spec: no personal data or secret of the client's code
reaches the model, data files never do, every payload leaves one content-free line in the log,
and a payload that still matches after redaction does not leave. Pure unit tests: no git.
"""
from __future__ import annotations

import json
import re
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
    redact("1 " * 40_000 + "\n" + "x" * 200_000 + "\n" + "IT60 " * 20_000)
    many = "INSERT INTO t (a) VALUES\n" + ",\n".join(f"  ({n}, 'v{n}')" for n in range(20_000)) + ";\n"
    r = redact(many, language="sql")
    assert r.counts == {"VALUES": 20_000} and r.text.count("\n") == many.count("\n")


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


def test_sql_values_are_only_redacted_for_the_sql_language():
    r = redact(SQL, language="java")
    assert "Mario Rossi" in r.text and "‹EMAIL#1›" in r.text and "VALUES" in r.text.replace("‹VALUES›", "")
    assert "VALUES" not in r.counts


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


def test_sql_ddl_and_commented_inserts_are_left_alone():
    text = "CREATE TABLE t (a INT) PARTITION BY RANGE (a) (PARTITION p VALUES LESS THAN (10));\n-- INSERT INTO t VALUES (1);\n"
    r = redact(text, language="sql")
    assert r.text == text and r.counts == {}


# ---------------------------------------------------------------------------
# findings
# ---------------------------------------------------------------------------


def test_findings_counts_what_redact_would_redact():
    assert findings(JAVA) == {"EMAIL": 1, "IBAN": 1, "CF": 1, "CARD": 1}
    assert findings("a@b.org c@d.org\n") == {"EMAIL": 2}
    assert findings("nothing here\n") == {}


def test_paths_and_annotations_are_not_emails():
    text = "=== @of-legacy/x.java ===\n1| @Override\n2| public void a() {}\n=== @app/img@2x.png ===\n"
    assert findings(text) == {}
    assert findings("@Override\n") == {} and redact("@Override\n").counts == {}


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
    import hashlib

    payload, _ = _build(tmp_path, [PayloadSource("@app/A.java", JAVA, "code", "java")])
    assert payload.sha256 == hashlib.sha256(payload.text.encode("utf-8")).hexdigest()
    assert payload.redactions == {"EMAIL": 1, "IBAN": 1, "CF": 1, "CARD": 1}


def test_log_line_has_no_content(tmp_path):
    key = "p.password=Segreto123\n"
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
