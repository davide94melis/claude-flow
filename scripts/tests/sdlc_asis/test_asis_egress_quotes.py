"""Plan 04a, Task 3 - the quoting limit of the ``VALUES`` shaper (R62) is closed.

The shaper reads a tuple under two conventions (``''`` only, and backslash-escaped quotes) because the text
does not say which one it was written in. When the two readings disagree, a tuple of one statement can end
inside the NEXT statement, past that statement's own ``VALUES (``, and the INSERT loop used to skip that
opening: the rest of the statement stayed in clear and the residual check, which shares the shaper, did not
see it either. The fuzz below is deterministic (``random.Random(seed)``) and asserts ZERO leaks.
"""
from __future__ import annotations

import random
import re
import time
from datetime import datetime, timezone

import pytest

from sdlc_asis.egress import PayloadSource, build_payload, findings, redact

_MARKER = re.compile(r"Zq[0-9]+x")
_TEXTS = 2000
_PAYLOAD_EVERY = 40  # build_payload appends a line to a log file per call: 50 calls per case, 600 in all
_NOW = datetime(2026, 12, 28, 9, 0, 0, tzinfo=timezone.utc)
_PIECES = ("marker", "a", "(", ")", ";", ",", " ", "q", "-- ", "/*", "backslash", "quote")
_PREFIXES = ("INSERT INTO t VALUES ", "INSERT INTO t (a, b) VALUES ", "insert into t values ")


class _Generator:
    """Texts of INSERT statements whose strings are written in one of two quoting dialects.

    ``esc``: an inner apostrophe is ``\\'`` and a backslash ``\\\\``. Standard: an apostrophe is ``''`` and a
    backslash is bare, the last character of a string included. Every marker ``Zq<n>x`` is a unique datum
    inside a string; a hostile string also holds an apostrophe and a parenthesis or a semicolon.
    """

    def __init__(self, seed: int) -> None:
        self._random = random.Random(seed)
        self._count = 0
        self.markers: list[str] = []

    def _piece(self, piece: str, esc: bool) -> str:
        if piece == "marker":
            self._count += 1
            self.markers.append(f"Zq{self._count}x")
            return self.markers[-1]
        if piece == "backslash":
            return "\\\\" if esc else "\\"
        if piece == "quote":
            return "\\'" if esc else "''"
        return piece

    def _string(self, esc: bool, hostile: bool) -> str:
        pieces = [self._random.choice(_PIECES) for _ in range(self._random.randint(1, 5))]
        if hostile:
            pieces += ["quote", self._random.choice("();")]
            self._random.shuffle(pieces)
        return "'" + "".join(self._piece(piece, esc) for piece in pieces) + "'"

    def _value(self, esc: bool, hostile: bool) -> str:
        kind = self._random.randrange(6)
        if kind < 3:
            return self._string(esc, hostile)
        return (str(self._random.randint(1, 99999999)), "NULL", "?")[kind - 3]

    def _statement(self, esc: bool, hostile: bool) -> str:
        tuples = [
            "(" + ", ".join(self._value(esc, hostile) for _ in range(self._random.randint(1, 3))) + ")"
            for _ in range(self._random.randint(1, 3))
        ]
        return self._random.choice(_PREFIXES) + ", ".join(tuples) + ";"

    def text(self, hostile: bool) -> str:
        """One text of 1-4 statements; the markers of this text are ``self.markers`` since the last call."""
        self.markers = []
        esc = self._random.random() < 0.5
        statements = [self._statement(esc, hostile) for _ in range(self._random.randint(1, 4))]
        return "".join(statement + self._random.choice(["\n", " "]) for statement in statements)


@pytest.mark.parametrize("language", ["sql", None, "java"])
@pytest.mark.parametrize("seed", [1, 2, 3, 7])
def test_no_marker_survives_the_quote_fuzz(seed, language, tmp_path):
    generator = _Generator(seed)
    log = tmp_path / "egress-log.jsonl"
    leaks, lost_lines, left, changed = [], [], [], []
    for index in range(_TEXTS):
        text = generator.text(hostile=index % 2 == 1)  # plain and hostile texts alternate
        markers = generator.markers
        out = redact(text, language=language).text
        if any(marker in out for marker in markers):
            leaks.append(index)
        if out.count("\n") != text.count("\n"):
            lost_lines.append(index)
        if findings(out, language=language):
            left.append(index)
        if redact(out, language=language).text != out:
            changed.append(index)
        if index % _PAYLOAD_EVERY == 0:  # a smoke test: its residual layer shares the shaper and never blocks these
            build_payload(
                [PayloadSource("@t/seed.sql", out, "code", language)],
                prompt="p", prompt_version="1", log_path=log, now=lambda: _NOW,
            )

    assert (leaks, lost_lines, left, changed) == ([], [], [], []), (
        f"of {_TEXTS} texts: {len(leaks)} leak a marker (first: {leaks[:5]}), {len(lost_lines)} change the line count, "
        f"{len(left)} still have a finding, {len(changed)} are not stable under a second redaction"
    )


def test_the_r62_repro_is_closed():
    # the standard reading of the first tuple closes inside the second statement, the escaped one at its own `)`
    text = "INSERT INTO t VALUES ('(\\'a');\nINSERT INTO t VALUES (1), ('a)Luigi Bianchi');"
    for language in ("sql", None, "java"):
        out = redact(text, language=language).text
        assert "Luigi" not in out and "Bianchi" not in out, language
        assert out.count("\n") == 1 and findings(out, language=language) == {}


def _leaks(text: str) -> dict[str | None, list[str]]:
    """The markers of ``text`` that are still in its redaction, by language."""
    return {
        language: _MARKER.findall(redact(text, language=language).text) for language in ("sql", None, "java")
    }


def test_a_tuple_that_ends_inside_the_next_statement_is_read_from_its_own_opening():
    # Written with `\'` inside a string. The standard reading closes the first tuple early, and the list goes on with
    # `,(');\ninsert into t values (')`: a tuple on which both readings agree, that ends inside the SECOND statement
    # past its `VALUES (`. Queueing only the openings of the stretch the two readings disagree on (`other_end` to
    # `end`) leaves `, ('Zq1x');` in clear; the rule on the whole span of every closed tuple does not.
    text = "insert into t values ('\\'),(');\ninsert into t values (')'), ('Zq1x');\n"
    assert _leaks(text) == {"sql": [], None: [], "java": []}



def _hostile_texts(seed: int, count: int) -> str:
    generator = _Generator(seed)
    return "".join(generator.text(hostile=True) for _ in range(count))


# R04a-2: a closed tuple queues the openings inside its span, and spans overlap (two readings, and a start that is
# itself inside a span), so each opening must be queued once, not once per span that covers it.
_DISCORDANT_LIST = "INSERT INTO t VALUES " + "('a\\'b\\'c', 'x'), " * 20_000 + "('z', 1);\n"
_STORMS = {
    "many discordant tuples before many inserts": lambda: _DISCORDANT_LIST + _hostile_texts(6, 4000),
    "many inserts before many discordant tuples": lambda: _hostile_texts(6, 4000) + _DISCORDANT_LIST,
    "hostile statements, one after the other": lambda: _hostile_texts(5, 8000),
    "openings inside one long string": lambda: "INSERT INTO t VALUES ('\\') " + "VALUES ('\\'), " * 4000 + "('a');",
}


@pytest.mark.parametrize("name", list(_STORMS))
def test_overlapping_tuple_spans_are_read_in_linear_time(name):
    text = _STORMS[name]()
    for language in ("sql", None, "java"):
        started = time.perf_counter()
        out = redact(text, language=language).text
        assert time.perf_counter() - started < 8, (name, language)
        assert out.count("\n") == text.count("\n")


# Fix round 1: a closed tuple that holds many `VALUES (` (inside its string), and statements that each open a string
# the standard reading never closes, start scans that differ in depth, so the memo of `_Unresolved` cannot share
# them. The budget of fresh scan steps ends such a text in the safe direction: the rest is shaped, in linear time.
_NESTED = {
    "VALUES openings inside one string": "INSERT INTO t VALUES ('" + "VALUES (" * 4000 + "');",
    "VALUES openings with arguments inside one string": "INSERT INTO t VALUES ('" + "VALUES (a, " * 4000 + "x)');",
    "a string with a VALUES opening in every statement": "INSERT INTO t VALUES ('VALUES (');\n" * 4000,
    "the R62 repro repeated": "INSERT INTO t VALUES ('(\\'a');\n" * 4000,
}


@pytest.mark.parametrize("name", list(_NESTED))
def test_nested_openings_and_unclosed_scans_are_read_in_linear_time(name):
    text = _NESTED[name]
    for language in ("sql", None, "java"):
        started = time.perf_counter()
        out = redact(text, language=language).text
        assert time.perf_counter() - started < 2, (name, language)
        assert out.count("\n") == text.count("\n")
        if language == "sql":  # every tuple of an INSERT is shaped in sql
            assert "VALUES (" not in out, (name, language)
