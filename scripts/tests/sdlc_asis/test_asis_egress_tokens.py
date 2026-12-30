"""Plan 04a, Task 3 - two ``SECRET`` shapes the filter did not know: vendor tokens and the ``IDENTIFIED BY`` password.

A token with the prefix of a vendor (GitHub, GitLab, Slack) is a secret wherever it is written, not only as the value
of a key that holds the word ``token``. The password of ``IDENTIFIED BY`` (Oracle and MySQL) is one only where a
credential is set: a ``CREATE`` or ``ALTER`` of a user, a role or a database link, or a ``CONNECT TO``. The prose
``a customer identified by code`` is not (R04a-3).
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest

from sdlc_asis.discovery_screen import personal_data
from sdlc_asis.egress import PayloadSource, Redaction, build_payload, findings, redact

_LANGUAGES = ["java", None, "properties"]
_BODY = "abcdefghijklmnopqrstuvwxyz0123456789"  # 36 characters
_TOKENS = {
    "ghp": "ghp_" + _BODY,
    "gho": "gho_" + _BODY,
    "github_pat": "github_pat_" + "11ABCDE0abcdefghijklmn",  # 22 characters after the prefix
    "glpat": "glpat-" + "abcdefghij1234567890",  # 20 characters after the prefix
    "xoxb": "xoxb-1234567890-abcdefghij",
}
_PROSE = "Each invoice is identified by invoiceNumber and the customer is identified by customer code."


@pytest.mark.parametrize("language", _LANGUAGES)
@pytest.mark.parametrize("name", list(_TOKENS))
def test_a_vendor_token_becomes_a_secret_placeholder(name, language):
    text = f"header: {_TOKENS[name]} end\n"

    assert findings(text, language=language) == {"SECRET": 1}
    redacted = redact(text, language=language)

    assert redacted == Redaction("header: ‹SECRET#1› end\n", {"SECRET": 1})
    assert findings(redacted.text, language=language) == {}
    assert redact(redacted.text, language=language) == Redaction(redacted.text, {})


def test_the_same_token_twice_is_the_same_placeholder():
    text = f"a {_TOKENS['ghp']} b {_TOKENS['glpat']} c {_TOKENS['ghp']}\n"

    assert redact(text, language="java").text == "a ‹SECRET#1› b ‹SECRET#2› c ‹SECRET#1›\n"


@pytest.mark.parametrize("language", _LANGUAGES)
@pytest.mark.parametrize(
    "text",
    [
        "my_" + "ghp_" + _BODY,  # glued to a longer identifier
        "xghp_" + _BODY,
        "ghp_short",
        "glpat-abc",
        "xoxb-123",
        "github_pat_short",
    ],
)
def test_a_lookalike_of_a_vendor_token_is_left_alone(text, language):
    assert redact(text + "\n", language=language) == Redaction(text + "\n", {})
    assert findings(text + "\n", language=language) == {}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "CREATE DATABASE LINK l CONNECT TO u IDENTIFIED BY s3cr3tpw USING 'tns'",
            "CREATE DATABASE LINK l CONNECT TO u IDENTIFIED BY ‹SECRET#1› USING 'tns'",
        ),
        ('CREATE USER u IDENTIFIED BY "pw quoted";', 'CREATE USER u IDENTIFIED BY "‹SECRET#1›";'),
        (
            "ALTER USER scott IDENTIFIED BY VALUES 'S:8FF1AB0C9D;T:55AA3E71'",
            "ALTER USER scott IDENTIFIED BY VALUES '‹SECRET#1›'",
        ),
        ("CREATE ROLE r IDENTIFIED BY 'my pass phrase';", "CREATE ROLE r IDENTIFIED BY '‹SECRET#1›';"),
        ("create user u identified by Secr3tPw;", "create user u identified by ‹SECRET#1›;"),
        ("CREATE USER u IDENTIFIED BY VALUES s3cr3tpw;", "CREATE USER u IDENTIFIED BY VALUES ‹SECRET#1›;"),
        ("CREATE USER u IDENTIFIED BY 'it''s ok';", "CREATE USER u IDENTIFIED BY '‹SECRET#1›';"),
        (
            "CREATE PUBLIC DATABASE LINK l CONNECT TO u\n  IDENTIFIED BY s3cr3tpw USING 'tns';",
            "CREATE PUBLIC DATABASE LINK l CONNECT TO u\n  IDENTIFIED BY ‹SECRET#1› USING 'tns';",
        ),
    ],
)
@pytest.mark.parametrize("language", ["sql", None])
def test_the_password_of_identified_by_is_a_secret_in_a_credential_statement(text, expected, language):
    assert findings(text, language=language) == {"SECRET": 1}

    redacted = redact(text, language=language)

    assert redacted == Redaction(expected, {"SECRET": 1})
    assert findings(redacted.text, language=language) == {}
    assert redact(redacted.text, language=language) == Redaction(redacted.text, {})


@pytest.mark.parametrize("language", ["sql", None])
@pytest.mark.parametrize(
    "text",
    [
        "ALTER USER u IDENTIFIED EXTERNALLY;",
        _PROSE,
        "CREATE USER a IDENTIFIED EXTERNALLY; The customer is identified by customer code.",  # another statement
        "The customer is identified by customer code and a user is created.",
        "CREATE USER u IDENTIFIED BY xyz;",  # shorter than 4 characters, unquoted
    ],
)
def test_identified_by_outside_a_credential_statement_is_prose(text, language):
    assert redact(text, language=language) == Redaction(text, {})
    assert findings(text, language=language) == {}


def test_prose_with_identified_by_is_not_personal_data_for_the_discovery_screen():
    assert personal_data(_PROSE) == {}


def test_a_payload_carries_neither_a_token_nor_a_password(tmp_path):
    source = PayloadSource(
        "@app/Deploy.java", f'String t = "{_TOKENS["ghp"]}";\n// CREATE USER u IDENTIFIED BY s3cr3tpw;\n', "code", "java"
    )

    payload = build_payload(
        [source], prompt="p", prompt_version="1", log_path=tmp_path / "log.jsonl",
        now=lambda: datetime(2026, 12, 28, 9, 0, 0, tzinfo=timezone.utc),
    )

    assert "ghp_" not in payload.text and "s3cr3tpw" not in payload.text
    assert payload.redactions == {"SECRET": 2}


_STORMS = {
    "identified by, no value": "IDENTIFIED BY " * 50_000,
    "identified by in a credential statement": "CREATE USER u IDENTIFIED BY x " * 30_000,
    "identified by with an unclosed quote": "CREATE USER u IDENTIFIED BY '" + "a" * 200_000,
    "identified by with many unclosed quotes": ("CREATE USER u IDENTIFIED BY \"a\n" * 30_000),
    "identified by quotes on one line": "CREATE USER u IDENTIFIED BY '" * 30_000,
    "glpat prefixes": "glpat-" * 50_000,
    "slack prefixes": "xoxb-" * 50_000,
    "a long run after a github prefix": "ghp_" + "a" * 300_000,
    "github prefixes": "ghp_" * 50_000,
}


@pytest.mark.parametrize("name", list(_STORMS))
def test_the_new_secret_shapes_are_scanned_in_linear_time(name):
    text = _STORMS[name]
    for language in (None, "sql", "java"):
        started = time.perf_counter()
        redact(text, language=language)
        findings(text, language=language)
        assert time.perf_counter() - started < 2, (name, language)
