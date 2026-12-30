"""``egress_guard``: the deterministic filter every LLM payload of the as-is phases goes through.

Invariant 3 and decision D12 of the as-is spec, plan decision DP16 and rulings R40-R42. Only code and
metadata derived from it may reach the model, and never a personal datum or a secret written in that code:

* :func:`redact` replaces every personal literal and secret of a text with a typed placeholder
  ``‹TYPE#n›`` (U+2039 and U+203A). ``n`` numbers the DISTINCT values of a type in order of first
  appearance, so the same email twice is the same placeholder and the model can still reason about
  "the same IBAN". A :class:`ValueNumbering` carries the numbering across the sources of one payload.
* Redaction PRESERVES THE NUMBER OF LINES and never puts a line break inside a placeholder: a match
  that spans lines (a private key block, an ``INSERT`` tuple) becomes its placeholder on its first
  line and as many empty lines as it had breaks, so a citation ``L<a>-L<b>`` of the model maps back
  onto the original source by line number. Redaction goes on until a pass finds nothing (a placeholder
  can be the word boundary a neighbouring literal was missing), so its output has no finding and
  redacting it again changes nothing.
* :func:`build_payload` admits only files of role ``code``, ``config``, ``build`` and ``doc`` (any other
  role, ``data`` first, is refused), renders the redacted sources with the original line numbers, checks
  every redacted source AND every file name with the detectors, and appends ONE line per payload to the
  egress log: the hash, the source names and the redaction counts, never any content. A payload that
  still matches after redaction is logged with ``"blocked": true`` and raises :class:`EgressBlocked`: it
  does not leave. A payload that cannot be logged does not leave either.

Detectors (DP16, a closed set): ``EMAIL``, ``IBAN`` (shape, no checksum), ``CF`` (codice fiscale, any
case), ``CARD`` (13-19 digits, single spaces or hyphens between groups, passing Luhn), ``PHONE``,
``SECRET`` and ``VALUES``. The shapes are deliberately loose: a false positive costs a placeholder, a
false negative costs a leak. The regexes of the plan are verbatim, except for the left anchor of
``EMAIL`` (it only makes it linear) and for the assignment of a secret (R40, below).

``SECRET`` (R40) is: an AWS access key, a private key block, a JWT, and the VALUE (only the value) of

* ``<key> <:|=|:=|+=> <value>``, where the key is an identifier (letters, digits, ``_``, ``.``, ``-``) that
  CONTAINS ``password``, ``passwd``, ``pwd``, ``secret``, ``token`` or ``api_key`` in any case
  (``dbPassword``, ``DB_PASSWORD``, ``auth_token``), optionally closed by a quote (JSON keys). The value
  is a quoted literal taken to its closing quote, spaces included, of at least 4 characters; or, only
  for the languages ``properties``, ``yaml``, ``shell``, ``crontab``, ``env``, ``docker``, ``make`` and
  an unknown one, an unquoted token of at least 4 characters. In Java, ``String password = System.getenv(n);`` is code,
  not a secret;
  A key glued to an unquoted value (``password=abc&token="xyz"``) is read too: a keyword inside a value
  already taken is not skipped;
* a vendor token (``ghp_``, ``gho_``, ``ghu_``, ``ghs_``, ``ghr_``, ``github_pat_``, ``glpat-``, ``xoxb-`` and the other
  Slack prefixes) of the length of the real thing, never one glued to a longer identifier (``my_ghp_...``);
* the value of ``IDENTIFIED BY`` (``VALUES '<hash>'``, a quoted password with spaces and an unquoted one), only in a
  statement that is a ``CREATE`` or ``ALTER`` of a ``USER``, ``ROLE`` or ``DATABASE LINK`` or that holds a ``CONNECT TO``:
  the prose ``a customer identified by code`` is not a secret;
* ``"<key>", "<value>"`` and ``"<key>": "<value>"``: ``setProperty("db.password", "x")``, JSON;
* ``"<key>=" + "<value>"``: the key ends its own literal and the next literal is the value;
* ``<tag-with-keyword>value</tag-with-keyword>`` and ``<... name="<key>" value="<value>"/>`` (XML);
* the call forms (final review, I3): a quoted literal of at least 4 characters as the first argument of a call
  whose name holds a keyword (``ds.setPassword("x")``, ``.password("x")``, ``setApiKey("x")``: a getter with a
  literal, ``getToken("name")``, costs an over-redaction), the second argument of ``new PasswordAuthentication(u,
  "x")``, the third of ``getConnection(url, "u", "x")``, the ``x`` of ``jdbc:oracle:thin:u/x@host`` and the default
  of a Spring ``${key:default}`` whose key holds a keyword.

``VALUES`` (R41, invariant 3 point c): a data block written in code enters only as shape. An ``INSERT ...
VALUES (...)`` tuple, in ANY language, becomes ``‹VALUES›`` when it holds a quoted string of at least 4
characters or a number of at least 5 digits; bind markers, ``NULL``, ``SYSDATE``, ``<seq>.NEXTVAL``,
short codes (``'BZ'``) and short numbers are kept. In ``sql`` every tuple of an INSERT is shaped. A
``VALUES (`` with no INSERT in its statement (``sb.append("VALUES ('Mario', 'Rossi')")``) follows the
data rule. The tuple is read under both quoting conventions (``''`` only, and also backslash-escaped
quotes) and no character that lies inside a tuple of the list under EITHER reading is left (R47): when
they close it in different places the list is followed from both ends and the longer closing is shaped;
when the escaped reading cannot close it, the list of the standard reading is shaped to its end, or up to
the first ``;`` outside a string under the escaped reading if that is later; when no reading gives an end,
the shaping runs to the end of the text (``sql``) or to the end of the enclosing string literal (the next
``"`` not preceded by a backslash, any other language). A reading that cannot close the tuple while the
other can is discarded (so the statements after a string that ends with a backslash are kept). A closed tuple
may end inside the NEXT statement, past that statement's own ``VALUES (``: every ``VALUES (`` that opens inside the
span of a closed tuple is read as a tuple start too (R62). Over-shaping is the accepted cost; the scans that find
no end are never repeated from the next tuple.
Data written in code that is not an ``INSERT`` enters as shape too (limit (a), ``egress_embedded``, in ``java``, ``jsp``,
``javascript``, ``typescript``, ``csharp`` and ``json``), each as one ``VALUES`` span: a table of 3 rows of literals or more,
nested or of different lengths (``new String[][]{{"Mario","Rossi"},...}``, an array of JSON records); a list of 5 strings or
more, or an object of 5 ``key: string`` pairs, 3 of them with a space and not code; a CSV of 3 rows in a literal or a text block.

When two detectors match overlapping text, the match is ONE span, the union, of the type that comes first
in ``VALUES, SECRET, EMAIL, IBAN, CF, CARD, PHONE`` (the digits of a card inside an IBAN are an IBAN, the
email in a password is a secret, and a phone number that begins inside a secret does not leave a tail).
A match is left alone only when it lies entirely inside a placeholder already in the text, so
:func:`redact` is idempotent and a fake placeholder cannot hide a real match around it.

Timestamps of the log: ISO 8601 UTC to the second with a ``Z`` suffix (``2026-12-21T10:30:45Z``);
a naive ``datetime`` from ``now`` is taken as UTC. Standard library only; it reads no git.

A data file (extension ``.csv``, ``.tsv``, ``.dat`` or ``.dsv``, R60) never enters a payload body, whatever its
role: it becomes ``‹VALUES›`` on its first line and empty lines after it (same line count), counted as one
``VALUES`` redaction. Behind the shaper there is a second layer: :func:`build_payload` reads every redacted source again
with the data rule of ``VALUES`` and blocks the payload if a tuple or an embedded block still holds a data literal.

Known limits, on purpose: a flat list of single words (``{"Mario","Rossi",...}``, an ``@CsvSource`` of single-word rows), a
list of fewer than 5 items, a table of two rows and a table whose rows are calls (``List.of("Mario","Rossi")``,
``new String[]{...}``: an ``enum`` with arguments looks the same) are not shaped; nor is a CSV built from concatenated literals
(one row each) or from one ``sb.append`` per row, nor a source in a language that is not read (Python, Kotlin, Go, PHP):
only the PII and secret detectors apply to them. A string that looks like code (an identifier, a path, kebab-case, a version)
is no datum; a CSV rule (C) also reduces 3 lines of prose or SQL with one comma each, an accepted cost. The names in a payload
header (``=== <source_file> ===``) are not redacted (the citations map back through them) but are checked,
``EMAIL`` excluded since a path may hold ``@``
(``img@2x.png``); in the log a name that matches is written redacted. A ``-----BEGIN ... PRIVATE KEY-----``
with no closing line is not a match. An unquoted secret of a language outside the list above
(markdown, text) is not a match.
A quote after ``=`` that closes the literal the key sits in is read as the opening of a value, because no
rule for telling the two apart is safe: ``"jdbc:x;password=" + pwd + "x"`` loses `` + pwd + `` (an
over-redaction). A key that ends its literal and is joined by ONE ``+`` to the next literal
(``"password=" + "x"``) has that literal as its value. What still leaks: a literal that reaches such a key
through anything else, such as a variable (``"password=" + sep + "x"``, where the variable is the part
redacted), a value split over several literals, ``String.format("password=%s", "x")``, and adjacent
literals with no ``+``.
"""
from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from heapq import heappop, heappush
from pathlib import Path

from .egress_embedded import (
    MIN_DATA_DIGITS as _MIN_DATA_DIGITS,
    MIN_DATA_STRING as _MIN_DATA_STRING,
    NUMBER as _NUMBER,
    embedded_spans,
)

TYPES = ("EMAIL", "IBAN", "CF", "CARD", "PHONE", "SECRET", "VALUES")
EGRESS_LOG = "as-is/egress-log.jsonl"

_PRIORITY = ("VALUES", "SECRET", "EMAIL", "IBAN", "CF", "CARD", "PHONE")
_ALLOWED_ROLES = frozenset({"code", "config", "build", "doc"})
_DATA_EXTENSIONS = (".csv", ".tsv", ".dat", ".dsv")  # R60: a data file never enters a payload body
_UNQUOTED_SECRET_LANGUAGES = frozenset({"properties", "yaml", "shell", "crontab", "env", "docker", "make"})
_NAME_SKIPPED_KINDS = frozenset({"EMAIL"})  # a path may hold an `@` (`img@2x.png`)
_VALUES_PLACEHOLDER = "‹VALUES›"
_MIN_CARD_DIGITS = 13
_MAX_CARD_DIGITS = 19
_MIN_SECRET_LENGTH = 4
_MAX_PASSES = 5

# `EMAIL` is the DP16 regex behind a lookbehind: a match then always starts where its run of local-part
# characters starts (it could not start anywhere else and still reach the `@`), so a long run of such
# characters with no `@` is tried once and not once per character.
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IBAN = re.compile(r"\b[A-Z]{2}[0-9]{2}(?:[ ]?[A-Z0-9]){11,30}\b")
_CF = re.compile(
    r"\b[A-Z]{6}[0-9LMNPQRSTUV]{2}[A-EHLMPRST][0-9LMNPQRSTUV]{2}[A-Z][0-9LMNPQRSTUV]{3}[A-Z]\b", re.IGNORECASE
)
_PHONE = re.compile(r"(?:\+|00)[1-9][0-9 ]{7,14}[0-9]|\b(?:3[0-9]{2}|0[0-9]{1,3})[ ./-]?[0-9]{6,8}\b")
# The three secret shapes of DP16 that are not an assignment. A private key block and a JWT are read in
# code (`_token_hits`), with the same matches as the DP16 regexes, because as one regex each would be
# tried again from every `-----BEGIN` or `eyJ` and take quadratic time on a text that has many and no end.
_AWS_KEY = re.compile(r"AKIA[0-9A-Z]{16}")
_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_PEM_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")
_JWT_START = re.compile(r"eyJ")
_JWT = re.compile(r"eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+")
# The lookbehind keeps `my_ghp_...` out; the lengths are those of the real tokens.
_VENDOR_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{22,255}"
    r"|glpat-[A-Za-z0-9_-]{20,}|xox[abprs]-[A-Za-z0-9-]{10,})"
)
# `IDENTIFIED BY <password>` is a secret only where a credential is set (R04a-3): a user, a role or a database link is
# created or altered, or a link connects. The value is the inside of a quoted literal, or a run of 4+ characters.
_IDENTIFIED_BY = re.compile(
    r"""\bIDENTIFIED\s+BY\s+(?:VALUES\s+)?(?:(?P<q>["'])(?P<v>(?:(?P=q){2}|(?!(?P=q))[^\n])+)(?P=q)|(?P<u>[^\s;]{4,}))""",
    re.IGNORECASE,
)
_CREDENTIAL_CONTEXT = re.compile(
    r"\b(?:CREATE|ALTER)\s+(?:(?:SHARED|PUBLIC)\s+)*(?:USER|ROLE|DATABASE\s+LINK)\b|\bCONNECT\s+TO\b", re.IGNORECASE
)
_CREDENTIAL_WINDOW = 300
_WORD_RUN = re.compile(r"[\w-]*")
_KEYWORDS = r"password|passwd|pwd|secret|token|api[_-]?key"
_SECRET_KEYWORD = re.compile(_KEYWORDS, re.IGNORECASE)
_KEY_TAIL = re.compile(r"[\w.-]*")
# `:=` and `::=` are Makefile assignments; `?=` and `+=` too, and `+=` is also Java and JavaScript.
_KEY_SEPARATOR = re.compile(r"""(?P<closing>(?:\\?["'])?)\s*(?P<separator>::?=|[?+]=|[:=,(])\s*""")
# The call forms of a credential, where the key is a method name or a type and the value an argument:
# `x.setPassword("v")` and `.password("v")` are read through `_KEY_SEPARATOR` (the separator `(`); these are the
# ones that name the position of the argument. An argument is any run with no comma, paren or quote (line
# breaks included: the wrapped one-argument-per-line layout is the usual one), a quoted literal, or one level
# of parenthesised call such as `getUrl()` or `cfg.get("url")`. Each alternative starts on a character the
# others exclude, so the pattern has one way to match and no backtracking beyond the run itself.
_CALL_GROUP = r"""\((?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|[^()"'])*\)"""
_CALL_ARGUMENT = rf"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|{_CALL_GROUP}|[^,()"'])*"""
_CALL_LITERAL = r"""(?P<q>["'])(?P<v>(?:\\.|(?!(?P=q))[^\\\n])*)(?P=q)"""
_PASSWORD_AUTHENTICATION = re.compile(rf"PasswordAuthentication\s*\({_CALL_ARGUMENT},\s*{_CALL_LITERAL}", re.IGNORECASE)
_GET_CONNECTION = re.compile(rf"getConnection\s*\({_CALL_ARGUMENT},{_CALL_ARGUMENT},\s*{_CALL_LITERAL}", re.IGNORECASE)
# `jdbc:oracle:thin:scott/tiger@host`: the part between `/` and `@` is the password.
_JDBC_CREDENTIAL = re.compile(r"""jdbc:\w+:\w+:[^/@\s"'\\:]+/(?P<v>[^@\s"'\\]+)@""", re.IGNORECASE)
# `${db.password:changeme}`: a Spring placeholder with a default; the key is checked for a keyword in code.
_KEY_END = re.compile(r"[}:\s]")
_VALUE_END = re.compile(r"[}\s]")
_PASSWORD_AUTHENTICATION_NAME = "passwordauthentication"
_QUOTED_VALUE = re.compile(r"""(?P<q>["'])(?P<v>(?:\\.|(?!(?P=q))[^\\\n])*)(?P=q)""")
_ESCAPED_VALUE = re.compile(r"""\\(?P<q>["'])(?P<v>(?:(?!\\(?P=q))[^\n])*)\\(?P=q)""")
# `"password=" + "x"`: the quote right after the key closes the literal the key sits in, and the literal
# joined to it by a `+` is the value.
_CONCATENATED_VALUE = re.compile(r"""["']\s*\+\s*(?P<q>["'])(?P<v>(?:\\.|(?!(?P=q))[^\\\n])*)(?P=q)""")
# The run of characters an unquoted value can be made of. Every offset in a run has the same end.
_UNQUOTED_RUN = re.compile(r"""[^"'\s;]*""")
_XML_ELEMENT = re.compile(
    rf"<(?P<tag>[\w:.-]*(?:{_KEYWORDS})[\w:.-]*)(?:\s[^<>]*)?>(?P<v>[^<]{{{_MIN_SECRET_LENGTH},}})</(?P=tag)\s*>",
    re.IGNORECASE,
)
_XML_ATTRIBUTE = re.compile(
    rf"""\b(?:name|key)\s*=\s*(?P<k>["'])[^"'<>\n]*?(?:{_KEYWORDS})[^"'<>\n]*(?P=k)"""
    rf"""\s+value\s*=\s*(?P<q>["'])(?P<v>[^"'<>\n]{{{_MIN_SECRET_LENGTH},}})(?P=q)""",
    re.IGNORECASE,
)
# A run of digits with at most one space or hyphen between two digits: the candidates of CARD.
_DIGIT_RUN = re.compile(r"(?<![0-9])[0-9](?:[ -]?[0-9])*(?![0-9])")
_DIGIT_GROUP = re.compile(r"[0-9]+")

_PLACEHOLDER = re.compile(
    "‹(?:(?:" + "|".join(kind for kind in TYPES if kind != "VALUES") + ")#[0-9]+|VALUES)›"
)

_INSERT = re.compile(r"\bINSERT\b", re.IGNORECASE)
# Not `.values(`: that is a method call (`Object.values(row)`), SQL never has a dot before VALUES.
_VALUES_OPEN = re.compile(r"(?<!\.)\bVALUES\b\s*\(", re.IGNORECASE)
_STATEMENT_KEYWORD = re.compile(r"\bINSERT\b|(?<!\.)\bVALUES\b\s*\(", re.IGNORECASE)
# Between two tuples: a comma, with blanks, SQL comments and the `" + "` of a concatenation around it. A pattern would
# read a comment to its end from every tuple (a `/*` with a far `*/`, a `--` on a long line: quadratic): `_gap_end` jumps.
_GAP_STEP = re.compile(r'\s+|"\s*\+\s*"|(?P<line>--)|(?P<block>/\*)')
_COMMENT_ENDS = {"line": (re.compile(r"\n|\Z"), 0, 0), "block": (re.compile(r"\*/"), 2, 2)}  # its end, skip, width
_SQL_STRING = r"'(?:''|[^'])*(?:'|\Z)"
_SQL_STRING_ESCAPED = r"'(?:''|\\.|[^'\\])*(?:'|\Z)"
_SQL_TOKENS = tuple(
    re.compile(
        rf"--[^\n]*|/\*.*?(?:\*/|\Z)|(?<![\w$#])[nN]?[qQ]'(?P<delimiter>[^\s'])|{string}|(?P<paren>[()])|(?P<semi>;)",
        re.DOTALL,
    )
    for string in (_SQL_STRING, _SQL_STRING_ESCAPED)
)
_Q_CLOSERS = {"[": "]", "(": ")", "{": "}", "<": ">"}
_UNESCAPED_DQUOTE = re.compile(r'(?<!\\)"')
_STRING_LITERAL = re.compile(r"'((?:''|\\.|[^'\\])*)'", re.DOTALL)
_STRING_LITERAL_STANDARD = re.compile(r"'((?:''|[^'])*)'", re.DOTALL)


class EgressBlocked(Exception):
    """The payload still matches a detector after redaction; ``findings`` holds the counts by type.

    The message carries the counts only, never a matched value.
    """

    def __init__(self, findings: dict[str, int]) -> None:
        self.findings = dict(findings)
        listed = ", ".join(f"{kind}={count}" for kind, count in self.findings.items())
        super().__init__(f"payload blocked: it still matches after redaction ({listed})")


class EgressRefused(Exception):
    """A source may not enter any payload (its role is not code, config, build or doc); names the file."""

    def __init__(self, source_file: str, role: str) -> None:
        self.source_file = source_file
        self.role = role
        super().__init__(
            f"refused: {source_file} has role {role!r}; only code, config, build and doc files reach the model"
        )


@dataclass(frozen=True)
class Redaction:
    """A redacted text and the number of redactions by type (occurrences; types with none are absent)."""

    text: str
    counts: dict[str, int]


@dataclass(frozen=True)
class PayloadSource:
    """One source of a payload: ``text`` is LF-normalized, ``role`` and ``language`` come from the inventory."""

    source_file: str
    text: str
    role: str
    language: str | None


@dataclass(frozen=True)
class Payload:
    """The text that may leave, its sha256, its source files in order, and the redaction counts by type."""

    text: str
    sha256: str
    sources: tuple[str, ...]
    redactions: dict[str, int]


class ValueNumbering:
    """The ``n`` of ``‹TYPE#n›``: one counter per type, one number per distinct value, shared by a payload.

    Pass the same object to :func:`redact` for every source of a payload and the same value gets the same
    placeholder in all of them. A call without one numbers by itself.
    """

    def __init__(self) -> None:
        self._numbers: dict[str, dict[str, int]] = {}

    def number(self, kind: str, key: str) -> int:
        """The number of ``key`` among the values of ``kind``: the next free one the first time."""
        table = self._numbers.setdefault(kind, {})
        return table.setdefault(key, len(table) + 1)


@dataclass(frozen=True)
class _Hit:
    start: int
    end: int
    kind: str
    key: str


# ---------------------------------------------------------------------------
# detection
# ---------------------------------------------------------------------------


def _key(kind: str, value: str) -> str:
    """What makes two matches of ``kind`` the same value: case, spacing and separators do not."""
    if kind in ("EMAIL", "CF"):
        return value.casefold()
    if kind == "IBAN":
        return re.sub(r"\s", "", value).upper()
    if kind in ("CARD", "PHONE"):
        return re.sub(r"[ ./-]", "", value)
    return value


def _luhn(digits: str) -> bool:
    total = 0
    for position, char in enumerate(reversed(digits)):
        digit = int(char)
        if position % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _card_hits(text: str) -> Iterable[_Hit]:
    """Runs of 13-19 digits that pass Luhn, also when a run holds more than a card ("12 4111 1111 1111 1111").

    Inside a run the candidates are the windows of whole digit groups with 13 to 19 digits; from each
    start the longest valid window wins and the scan goes on after it.
    """
    for run in _DIGIT_RUN.finditer(text):
        groups = list(_DIGIT_GROUP.finditer(run.group()))
        index = 0
        while index < len(groups):
            digits = ""
            best = None
            for last in range(index, len(groups)):
                digits += groups[last].group()
                if len(digits) > _MAX_CARD_DIGITS:
                    break
                if len(digits) >= _MIN_CARD_DIGITS and _luhn(digits):
                    best = last
            if best is None:
                index += 1
                continue
            start = run.start() + groups[index].start()
            end = run.start() + groups[best].end()
            yield _Hit(start, end, "CARD", _key("CARD", text[start:end]))
            index = best + 1


def _secret_value_span(
    text: str, after_key: re.Match[str], unquoted_allowed: bool, run: list[int]
) -> tuple[int, int] | None:
    """The span of the value that follows a key containing a secret keyword, or ``None`` if there is none.

    No attempt is made to tell a quote that opens a value from one that closes the literal the key sits in
    (``"jdbc:x;password=" + pwd + "suffix"``): any rule for it hides a real secret somewhere (a ``'"'``
    earlier on the line, an apostrophe in a label). Two things follow. The quote after the key is read as
    the opening of a value, so the text up to the next quote is redacted: an over-redaction (that example
    loses `` + pwd + ``). And a literal that is joined to such a key by one ``+`` is the value
    (``"password=" + "x"``, :data:`_CONCATENATED_VALUE`), but one that reaches it any other way is NOT read and
    LEAKS: ``"password=" + sep + "x"`` loses ``sep`` and leaves ``x`` (pinned by a strict xfail test), and so
    do a value split over several literals, ``String.format("password=%s", "x")`` and adjacent literals.
    """
    closing = after_key.group("closing")
    comma = after_key.group("separator") == ","
    call = after_key.group("separator") == "("  # `x.setPassword("v")`: only a quoted literal argument is a value
    if comma and not closing:
        return None  # `password, x` is prose; `"password", "x"` is a call or a JSON pair
    if call and closing:
        return None  # `"password"(` is not a call to a method of that name
    at = after_key.end()
    concatenated = None if call else _CONCATENATED_VALUE.match(text, at)
    if concatenated is not None and len(concatenated.group("v")) >= _MIN_SECRET_LENGTH:
        return concatenated.span("v")
    for pattern in (_QUOTED_VALUE, _ESCAPED_VALUE):
        value = pattern.match(text, at)
        if value is None:
            continue
        return value.span("v") if len(value.group("v")) >= _MIN_SECRET_LENGTH else None
    if unquoted_allowed and not comma and not call:
        if run[0] <= at < run[1]:
            return None  # inside an unquoted run already read: the same end, so already part of its hit
        run[0], run[1] = at, _UNQUOTED_RUN.match(text, at).end()
        if run[1] - at >= _MIN_SECRET_LENGTH:
            return at, run[1]
    return None


def _token_hits(text: str) -> Iterator[_Hit]:
    """AWS keys, vendor tokens, private key blocks, JWTs and the ``IDENTIFIED BY`` password, in linear time."""
    for found in _AWS_KEY.finditer(text):
        yield _Hit(found.start(), found.end(), "SECRET", found.group())
    for found in _VENDOR_TOKEN.finditer(text):
        yield _Hit(found.start(), found.end(), "SECRET", found.group())
    for found in _IDENTIFIED_BY.finditer(text):
        window = max(0, found.start() - _CREDENTIAL_WINDOW)  # the statement, or the part of it inside the window
        statement = max(window, text.rfind(";", window, found.start()) + 1)
        if _CREDENTIAL_CONTEXT.search(text, statement, found.start()):
            begin, end = found.span("v" if found.group("q") else "u")
            yield _Hit(begin, end, "SECRET", text[begin:end])
    position = 0
    for begin in _PEM_BEGIN.finditer(text):
        if begin.start() < position:
            continue
        end = _PEM_END.search(text, begin.end())
        if end is None:
            break  # no closing line after this one, so none after a later one either
        position = end.end()
        yield _Hit(begin.start(), position, "SECRET", text[begin.start():position])
    position = 0
    for header in _JWT_START.finditer(text):
        if header.start() < position:
            continue
        jwt = _JWT.match(text, header.start())
        # If this `eyJ` is not a JWT, no other `eyJ` of the same run of word characters is.
        position = jwt.end() if jwt else _WORD_RUN.match(text, header.start()).end()
        if jwt:
            yield _Hit(jwt.start(), jwt.end(), "SECRET", jwt.group())


def _is_password_authentication(text: str, start: int, end: int) -> bool:
    return text[start:end].lower() == _PASSWORD_AUTHENTICATION_NAME


def _next_match(pattern: re.Pattern[str], text: str) -> Callable[[int], int]:
    """A function: where ``pattern`` first matches from a position (``len(text)``: nowhere); an answer holds up to itself."""
    memo = [0, -1]  # [asked from, found at]

    def first(position: int) -> int:
        if not memo[0] <= position <= memo[1]:
            found = pattern.search(text, position)
            memo[:] = position, found.start() if found else len(text)
        return memo[1]

    return first


def _placeholder_defaults(text: str) -> Iterator[tuple[str, int, int]]:
    r"""``(key, start, end)`` of the default of each ``${key:default}``, in linear time.

    It finds what ``\$\{(?P<k>[^}:\s]*):(?!\$\{)(?P<v>[^}\s]+)\}`` finds, but that regex reads the key of every ``${`` of a
    run of them to its end. The key ends at the first ``}``, ``:`` or space, and so does that of every ``${`` before it.
    """
    key_end, value_end = _next_match(_KEY_END, text), _next_match(_VALUE_END, text)
    position = 0
    while (start := text.find("${", position)) >= 0:
        stop = key_end(start + 2)
        if stop < len(text) and text[stop] == ":" and not text.startswith("${", stop + 1):
            end = value_end(stop + 1)
            if stop + 1 < end < len(text) and text[end] == "}":
                yield text[start + 2:stop], stop + 1, end
                position = end + 1
                continue
        position = stop  # the other `${` before `stop` end their key there too, so they match as little


def _call_hits(text: str) -> Iterator[_Hit]:
    """The credentials that sit at a known argument position of a call, or inside a JDBC URL or a ``${key:default}``.

    ``new PasswordAuthentication("user", "pw")`` (the second argument), ``getConnection(url, "user", "pw")`` (the
    third), ``jdbc:oracle:thin:user/pw@host`` and the default of ``${db.password:pw}`` when the key names a
    secret. A value shorter than 4 characters is not a hit, except in a JDBC URL where the shape settles it.
    """
    for pattern in (_PASSWORD_AUTHENTICATION, _GET_CONNECTION):
        for found in pattern.finditer(text):
            if len(found.group("v")) >= _MIN_SECRET_LENGTH:
                yield _Hit(found.start("v"), found.end("v"), "SECRET", found.group("v"))
    for found in _JDBC_CREDENTIAL.finditer(text):
        yield _Hit(found.start("v"), found.end("v"), "SECRET", found.group("v"))
    for key, begin, end in _placeholder_defaults(text):
        if end - begin >= _MIN_SECRET_LENGTH and _SECRET_KEYWORD.search(key):
            yield _Hit(begin, end, "SECRET", text[begin:end])


def _secret_hits(text: str, unquoted_allowed: bool) -> Iterator[_Hit]:
    yield from _token_hits(text)
    resume = 0
    run = [0, 0]  # the unquoted run last read, as [start, end)
    for keyword in _SECRET_KEYWORD.finditer(text):
        if keyword.start() < resume:
            continue  # a second keyword of the identifier already examined
        # A keyword inside a value already taken is NOT skipped: `password=Segreto123&token="Other9999"` has an
        # unquoted value that ends at a quote, and the key glued to it has a quoted one.
        key_end = _KEY_TAIL.match(text, keyword.end()).end()
        resume = key_end
        after_key = _KEY_SEPARATOR.match(text, key_end)
        if after_key is not None and after_key.group("separator") == "(" and _is_password_authentication(
            text, keyword.start(), key_end
        ):
            continue  # the password is its SECOND argument, read below: the first one is the user name
        span = _secret_value_span(text, after_key, unquoted_allowed, run) if after_key else None
        if span is not None:
            yield _Hit(span[0], span[1], "SECRET", text[span[0]:span[1]])
    yield from _call_hits(text)
    for pattern in (_XML_ELEMENT, _XML_ATTRIBUTE):
        for found in pattern.finditer(text):
            yield _Hit(found.start("v"), found.end("v"), "SECRET", found.group("v"))


def _regex_hits(text: str, unquoted_allowed: bool, skip: frozenset[str]) -> Iterator[_Hit]:
    yield from _secret_hits(text, unquoted_allowed)
    for kind, pattern in (("EMAIL", _EMAIL), ("IBAN", _IBAN), ("CF", _CF), ("PHONE", _PHONE)):
        if kind in skip:
            continue
        for found in pattern.finditer(text):
            yield _Hit(found.start(), found.end(), kind, _key(kind, found.group()))
    if "CARD" not in skip:
        yield from _card_hits(text)


@dataclass
class _Unresolved:
    """The outcome of every scan so far, by the points the scan went through (one table per quoting convention).

    Two scans that reach the same point in the same state read the same from there, so a scan that
    arrives at a point of an earlier one has that scan's outcome, without reading on, whether the earlier
    scan closed, stopped at a ``;`` or ran to the end of the text: this is what keeps a text full of tuples
    that nobody can end, and a text of many statements that all end at the same far ``;``, linear.
    A point is ``position << 10 | depth``. A depth beyond 1023 shares the last number, so such a point only
    carries (and only accepts) an open outcome: a wrong match can then only turn a reading into an
    unresolved one, which is shaped to the end, the safe direction.

    Scans that differ only in depth (the openings inside a string, a statement that opens a string per row, a
    balanced nesting that closes every scan and records nothing) share nothing, so the reads have a budget:
    ``spent`` counts the characters they read, and past ``limit`` no scan starts (see :func:`_tuple_end`).
    """

    standard: dict[int, tuple[str, int]]
    escaped: dict[int, tuple[str, int]]
    limit: int
    spent: int = 0
    gaps: dict[int, int] = field(default_factory=dict)  # where the gap that starts at a point ends (`_gap_end`)
    closers: dict[str, list[int]] = field(default_factory=dict)  # every `*/` and every newline of the text, once found

    @classmethod
    def empty(cls, text: str) -> _Unresolved:
        """The tables for ``text``: four readings of every character is far above any real text."""
        return cls({}, {}, 4 * len(text) + _MIN_SCAN_BUDGET)


def _step_end(text: str, position: int, unresolved: _Unresolved) -> int | None:
    """The end of the blank, comment or ``" + "`` that starts at ``position``; None when none does (a ``/*`` with no ``*/``)."""
    step = _GAP_STEP.match(text, position)
    if step is None or step.lastgroup is None:
        return None if step is None else step.end()
    pattern, skip, width = _COMMENT_ENDS[step.lastgroup]
    ends = unresolved.closers.get(step.lastgroup)
    if ends is None:
        ends = unresolved.closers[step.lastgroup] = [found.start() for found in pattern.finditer(text)]
    index = bisect_left(ends, position + skip)
    return ends[index] + width if index < len(ends) else None


def _gap_end(text: str, position: int, unresolved: _Unresolved) -> int:
    """Where the gap of blanks, comments and ``" + "`` from ``position`` ends: linear in the text in all, whatever its shape.

    A comment is jumped over (the positions of every ``*/`` and newline are found once) and every point walked is remembered.
    """
    walked: list[int] = []
    while (end := unresolved.gaps.get(position)) is None:
        walked.append(position)
        if (after := _step_end(text, position, unresolved)) is None:
            end = position
            break
        position = after
    unresolved.gaps.update(dict.fromkeys(walked, end))
    return end


def _next_tuple(text: str, end: int, unresolved: _Unresolved) -> int | None:
    """Where the next tuple of the list that goes on after ``end`` opens (its `(`): a comma, with a gap on each side."""
    if not text.startswith(",", comma := _gap_end(text, end, unresolved)):
        return None
    opening = _gap_end(text, comma + 1, unresolved)
    return opening if text.startswith("(", opening) else None


_MAX_DEPTH = 1023
_MIN_SCAN_BUDGET = 10_000


def _scan_tuple(
    text: str, start: int, tokens: re.Pattern[str], unresolved: _Unresolved, stop_at_semicolon: bool
) -> tuple[str, int]:
    """Read the tuple that opens at ``start`` with one quoting convention: ``(kind, offset)``.

    ``("closed", end)``: the tuple closes at ``end``. ``("semicolon", at)``: a ``;`` outside any string or
    comment comes first (only looked for when ``stop_at_semicolon``). ``("open", len(text))``: neither.
    The outcome is recorded in ``outcomes`` for every point the scan went through; a closed or semicolon
    outcome only when ``stop_at_semicolon`` (the escaped reading, whose scans run on to a far ``;``): the
    standard reading closes each tuple where it is read, so those outcomes are never asked for again.
    The characters read are added to ``unresolved.spent``.
    """
    outcomes = unresolved.escaped if stop_at_semicolon else unresolved.standard
    depth = 0
    position = start
    trail: list[tuple[int, bool]] = []
    result: tuple[str, int] | None = None
    while (token := tokens.search(text, position)) is not None:
        position = token.end()
        group = token.lastgroup
        if group == "paren":
            depth += 1 if token.group() == "(" else -1
            if depth == 0:
                result = "closed", position
                break
        elif group == "delimiter":
            delimiter = token.group("delimiter")
            found = text.find(_Q_CLOSERS.get(delimiter, delimiter) + "'", position)
            position = len(text) if found < 0 else found + 2
        elif group == "semi" and stop_at_semicolon:
            result = "semicolon", token.start()
            break
        deep = depth > _MAX_DEPTH
        point = position << 10 | min(depth, _MAX_DEPTH)
        known = outcomes.get(point)
        if known is not None and (known[0] == "open" or not deep):
            result = known
            break
        trail.append((point, deep))
    unresolved.spent += (len(text) if token is None else position) - start
    if result is None:
        result = "open", len(text)
    if result[0] == "open" or stop_at_semicolon:
        for point, deep in trail:
            if result[0] == "open" or not deep:
                outcomes[point] = result
    return result


def _literal_end(text: str, start: int, unresolved: _Unresolved) -> int:
    """The end of the string literal of the code that holds ``start``: the next ``"`` not preceded by a backslash."""
    found = _UNESCAPED_DQUOTE.search(text, start)
    end = len(text) if found is None else found.start()
    unresolved.spent += end - start
    return end


def _standard_chain_end(text: str, start: int, sql: bool, unresolved: _Unresolved) -> tuple[int, bool]:
    """``(end, closed)`` of the list of tuples that begins at ``start``, read with standard ``''`` quoting.

    A tuple that never closes runs to the end of the text in ``sql`` and to the end of its string literal
    in any other language.
    """
    position = start
    while True:
        kind, end = _scan_tuple(text, position, _SQL_TOKENS[0], unresolved, False)
        if kind != "closed":
            return (len(text) if sql else _literal_end(text, position, unresolved)), False
        following = _next_tuple(text, end, unresolved)
        if following is None:
            return end, True
        position = following


def _tuple_end(text: str, start: int, sql: bool, unresolved: _Unresolved) -> tuple[int, bool, int | None]:
    """``(end, closed, other_end)`` of the tuple that opens at ``start``.

    ``other_end`` is the shorter closing when both readings close the tuple and disagree, else ``None``:
    the list of tuples goes on after BOTH ends (see :func:`_tuples`).

    A backslash may or may not escape a quote (MySQL, PostgreSQL ``E''`` against standard SQL), and the
    text does not say which. The readings differ only where a backslash is followed by a quote, so when
    the standard one closes the tuple with no such pair inside, it is the answer. Otherwise the tuple is
    read both ways, and what is shaped must cover every character that lies inside a tuple of the chain
    under EITHER reading, so a wrong guess can only shape more:

    * both readings close it: the longer closing (the chain goes on after it); only one: that closing;
    * the escaped one does not: the standard chain of tuples, to its end, or to the first ``;`` outside a
      string under the escaped reading if that is later (the later of the two statement ends); when the
      standard chain never closes, to the end of the text in ``sql`` and to the end of the enclosing
      string literal (the next ``"`` not preceded by a backslash) in any other language, and the chain stops.

    A scan that finds no end is not repeated from the next tuple (see :class:`_Unresolved`), and one that
    finds it is consumed, because the whole statement is shaped: the work stays linear. Once the budget of
    characters read is spent, every tuple that is still to be read is shaped to the end of the text, in every
    language: a literal that ends at the next ``"`` would leave the tail of a value that holds one in clear.
    """
    if unresolved.spent > unresolved.limit:
        return len(text), False, None  # budget spent: shaped to the end of the text, in every language
    kind, standard = _scan_tuple(text, start, _SQL_TOKENS[0], unresolved, False)
    if kind == "closed" and "\\'" not in text[start:standard]:
        return standard, True, None
    escaped_kind, escaped = _scan_tuple(text, start, _SQL_TOKENS[1], unresolved, True)
    if escaped_kind == "closed":
        if kind != "closed":
            return escaped, True, None
        return max(standard, escaped), True, (min(standard, escaped) if standard != escaped else None)
    chain_end, closed = _standard_chain_end(text, start, sql, unresolved)
    if escaped_kind == "semicolon" and escaped > chain_end:
        # The escaped reading may be phase-shifted (the text is standard SQL), and then its `;` lies in a LATER
        # statement: the extension stops where the next statement begins.
        chain_end = max(chain_end, _extension_bound(text, chain_end, escaped))
    return chain_end, closed, None


def _extension_bound(text: str, start: int, limit: int) -> int:
    """``limit``, or the first ``INSERT`` or ``VALUES (`` that lies outside a string (standard quoting) in ``[start, limit)``."""
    tokens = _SQL_TOKENS[0]
    position = start
    while position < limit:
        token = tokens.search(text, position, limit)
        gap_end = limit if token is None else token.start()
        # `gap_end` is where the next token starts, and for `VALUES (` that token IS the `(`: the window must
        # include it or `VALUES\s*\(` can never match and only an `INSERT` stops the extension.
        keyword = _STATEMENT_KEYWORD.search(text, position, min(limit, gap_end + 1))
        if keyword is not None:
            return keyword.start()
        if token is None:
            break
        position = token.end()
        if token.lastgroup == "delimiter":
            delimiter = token.group("delimiter")
            found = text.find(_Q_CLOSERS.get(delimiter, delimiter) + "'", position)
            position = limit if found < 0 else found + 2
    return limit


def _has_data(tuple_text: str) -> bool:
    """Whether a tuple holds a data literal: a quoted string of 4+ characters or a number of 5+ digits.

    Read under both quoting conventions: it is data if EITHER finds such a literal.
    """
    for literals in (_STRING_LITERAL, _STRING_LITERAL_STANDARD):
        if any(len(literal.group(1)) >= _MIN_DATA_STRING for literal in literals.finditer(tuple_text)):
            return True
        bare = literals.sub(" ", tuple_text)
        if any(len(re.sub(r"[^0-9]", "", number.group())) >= _MIN_DATA_DIGITS for number in _NUMBER.finditer(bare)):
            return True
    return False


def _tuples(
    text: str, start: int, shape_all: bool, sql: bool, unresolved: _Unresolved, openings: list[int]
) -> Iterator[_Hit]:
    """The tuples to shape of the list that opens at ``start``; returns the offset where the list ends.

    When the two quoting readings close a tuple in different places the list is followed from both ends
    (each start is read once), so the rows of the reading that is right are all found, and the stretch
    the other one reads is shaped too. A closed tuple can end inside the NEXT statement, past its ``VALUES (``
    (R04a-1): every ``(`` of ``openings`` (that of each ``VALUES (`` of the text, in order) inside the span of a
    closed tuple is a start to read. Starts are taken in order of position, so the openings an earlier span
    queued are exactly those before the furthest end seen: each opening is queued once (R04a-2).
    """
    pending = [start]
    read: set[int] = set()
    furthest = start
    queued_to = 0
    while pending:
        start = heappop(pending)
        if start in read:
            continue
        read.add(start)
        end, closed, other_end = _tuple_end(text, start, sql, unresolved)
        furthest = max(furthest, end)
        if shape_all or not closed or _has_data(text[start:end]):
            yield _Hit(start, end, "VALUES", "")
        if not closed:
            continue
        for list_end in (end, other_end):
            following = None if list_end is None else _next_tuple(text, list_end, unresolved)
            if following is not None:
                heappush(pending, following)
        for opening in openings[bisect_left(openings, max(start + 1, queued_to)):bisect_left(openings, end)]:
            heappush(pending, opening)
        queued_to = max(queued_to, end)
    return furthest


def _values_hits(text: str, sql: bool, shape_all: bool | None = None) -> Iterator[_Hit]:
    """Every tuple of every ``INSERT ... VALUES (...), (...)`` that holds data (all of them in ``sql``).

    ``shape_all`` (default: ``sql``) says whether the tuples of an ``INSERT`` are all yielded or only those
    that hold data or never close; the residual check of :func:`build_payload` passes ``False``.

    Works on the raw text, so it finds the statement in an SQL file and in a string literal of any other
    language alike; a statement runs to the next ``;``. A ``VALUES (`` with no ``INSERT`` in its statement
    (``sb.append("INSERT INTO c (n, s) "); sb.append("VALUES ('Mario', 'Rossi')");``) is a tuple too, and
    only the data rule applies to it.
    """
    opens = list(_VALUES_OPEN.finditer(text))  # found once: a search from every INSERT would be quadratic
    open_starts = [found.start() for found in opens]
    open_parens = [found.end() - 1 for found in opens]
    semicolon = -1  # the next `;` at or after the position being read, len(text) when there is none
    unresolved = _Unresolved.empty(text)
    read: list[tuple[int, int]] = []  # the INSERT statements already read, as disjoint spans in order
    resume = 0
    insert_all = sql if shape_all is None else shape_all
    for insert in _INSERT.finditer(text):
        # An INSERT inside a span already shaped is not skipped: its VALUES may come after the span end (a span
        # can end in the middle of a statement), and the tuples that follow the span end must still be read.
        position = max(insert.end(), resume)
        while True:
            if semicolon < position and semicolon != len(text):
                semicolon = text.find(";", position)
                semicolon = len(text) if semicolon < 0 else semicolon
            index = bisect_left(open_starts, position)
            if index == len(opens) or opens[index].end() > semicolon:
                break
            position = yield from _tuples(text, open_parens[index], insert_all, sql, unresolved, open_parens)
        resume = position
        read.append((insert.start(), position))
    starts = [start for start, _ in read]
    resume = 0
    for values in opens:
        index = bisect_right(starts, values.start()) - 1
        inside_insert = index >= 0 and read[index][1] > values.start()
        if values.start() >= resume and not inside_insert:
            resume = yield from _tuples(text, values.end() - 1, False, sql, unresolved, open_parens)


def _resolve(hits: list[_Hit], placeholders: list[tuple[int, int]]) -> list[_Hit]:
    """Disjoint hits sorted by position: overlapping ones are merged into one span of the first type in priority.

    A hit lying entirely inside a placeholder that is already in the text is not a hit.
    """
    starts = [start for start, _ in placeholders]

    def in_placeholder(hit: _Hit) -> bool:
        index = bisect_right(starts, hit.start) - 1
        return index >= 0 and placeholders[index][1] >= hit.end

    kept: list[_Hit] = []
    kept_starts: list[int] = []
    for hit in sorted(hits, key=lambda h: (_PRIORITY.index(h.kind), h.start, h.start - h.end)):
        if in_placeholder(hit):
            continue
        first = bisect_right(kept_starts, hit.start)
        if first and kept[first - 1].end > hit.start:
            first -= 1
        last = first
        while last < len(kept) and kept[last].start < hit.end:
            last += 1
        overlapped = kept[first:last]
        if overlapped:
            lead = min(overlapped, key=lambda h: _PRIORITY.index(h.kind))
            hit = _Hit(min(hit.start, overlapped[0].start), max(hit.end, overlapped[-1].end), lead.kind, lead.key)
        kept[first:last] = [hit]
        kept_starts[first:last] = [hit.start]
    return kept


def _detect(text: str, language: str | None, *, values: bool, skip: frozenset[str] = frozenset()) -> list[_Hit]:
    """The hits to redact, sorted by position and disjoint. Placeholders already in ``text`` stay as they are."""
    name = language.lower() if language is not None else None
    unquoted_allowed = name is None or name in _UNQUOTED_SECRET_LANGUAGES
    hits = list(_regex_hits(text, unquoted_allowed, skip))
    if values:
        hits.extend(_values_hits(text, sql=name == "sql"))
        hits.extend(_Hit(start, end, "VALUES", "") for start, end in embedded_spans(text, name))
    placeholders = [(found.start(), found.end()) for found in _PLACEHOLDER.finditer(text)]
    return _resolve(hits, placeholders)


def _residual_values(text: str, language: str | None) -> int:
    """The tuples of ``text`` (already redacted) that still hold a data literal: the second layer behind the shaper.

    Every other detector has a residual check (:func:`findings`); this is the one of ``VALUES``, read with the
    data rule in every language (``sql`` included) and with the placeholders taken out of each tuple, so a
    ``‹EMAIL#1›`` is not a number. It counts what the shaper should have left no trace of.
    """
    name = language.lower() if language is not None else None
    return sum(
        1
        for hit in _values_hits(text, sql=name == "sql", shape_all=False)
        if _has_data(_PLACEHOLDER.sub(" ", text[hit.start:hit.end]))
    )


def _counts(kinds: Iterable[str]) -> dict[str, int]:
    tally = Counter(kinds)
    return {kind: tally[kind] for kind in TYPES if tally[kind]}


def _substitute(text: str, hits: list[_Hit], numbering: ValueNumbering) -> Redaction:
    pieces: list[str] = []
    position = 0
    for hit in hits:
        pieces.append(text[position:hit.start])
        if hit.kind == "VALUES":
            pieces.append(_VALUES_PLACEHOLDER)
        else:
            pieces.append(f"‹{hit.kind}#{numbering.number(hit.kind, hit.key)}›")
        pieces.append("\n" * text.count("\n", hit.start, hit.end))
        position = hit.end
    pieces.append(text[position:])
    return Redaction("".join(pieces), _counts(hit.kind for hit in hits))


def redact(text: str, *, language: str | None = None, numbering: ValueNumbering | None = None) -> Redaction:
    """``text`` with every personal literal and secret replaced by ``‹TYPE#n›``, line count preserved.

    ``VALUES`` tuples of an ``INSERT`` become ``‹VALUES›`` (first line of the tuple; its other lines
    become empty): all of them for ``language == "sql"``, those that hold data for any other language.
    ``numbering`` carries the numbers of the values across the sources of one payload; without it the
    numbers are those of this text alone.
    """
    numbering = numbering if numbering is not None else ValueNumbering()
    counts: Counter[str] = Counter()
    # A placeholder is a word boundary the text did not have: `…1234567RSSMRA85T10A562S` has no CF until the
    # phone number in front of it is gone. So go on until a pass finds nothing (each pass shrinks the text
    # that is not a placeholder, and in practice the second one is empty).
    for _ in range(_MAX_PASSES):
        hits = _detect(text, language, values=True)
        if not hits:
            break
        done = _substitute(text, hits, numbering)
        text = done.text
        counts.update(done.counts)
    return Redaction(text, _counts(counts.elements()))


def findings(text: str, *, language: str | None = None) -> dict[str, int]:
    """The number of matches of each detector in ``text``, placeholders excluded.

    ``language`` is the one of the source, as for :func:`redact`: it decides whether an unquoted value
    after ``password=`` is a secret, so the detector and the redactor agree. ``VALUES`` is never
    reported: an ``INSERT`` tuple is a structure of SQL, not a detector.
    """
    return _counts(hit.kind for hit in _detect(text, language, values=False))


# ---------------------------------------------------------------------------
# payload
# ---------------------------------------------------------------------------


def _lines(text: str) -> list[str]:
    """The lines of ``text`` as DP2 defines them: one trailing LF dropped, an empty text has none."""
    if text == "":
        return []
    return (text[:-1] if text.endswith("\n") else text).split("\n")


def _render(source_file: str, text: str) -> str:
    numbered = "".join(f"{number}| {line}\n" for number, line in enumerate(_lines(text), start=1))
    return f"=== {source_file} ===\n{numbered}"


def _utc_stamp(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _append_log(log_path: Path, entry: dict[str, object]) -> None:
    """Append ``entry`` as one LF-terminated JSON line (bytes, so Windows does not turn LF into CRLF)."""
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab") as handle:
        handle.write(line.encode("utf-8"))


def _is_data_file(source_file: str) -> bool:
    """Whether the file name has a data extension (``.csv``, ``.tsv``, ``.dat``, ``.dsv``), in any case."""
    return source_file.lower().endswith(_DATA_EXTENSIONS)


def _data_file_placeholder(text: str) -> Redaction:
    """The body of a data file as ``‹VALUES›`` on its first line and empty lines after it: same line count, no content.

    A data file is one data block, so it counts as one ``VALUES`` redaction (an empty file has nothing to hide).
    """
    lines = _lines(text)
    if not lines:
        return Redaction("", {})
    return Redaction("\n".join([_VALUES_PLACEHOLDER, *[""] * (len(lines) - 1)]) + "\n", {"VALUES": 1})


def _name_hits(source_file: str) -> list[_Hit]:
    return _detect(source_file, None, values=False, skip=_NAME_SKIPPED_KINDS)


def build_payload(
    sources: list[PayloadSource],
    *,
    prompt: str,
    prompt_version: str,
    log_path: Path,
    now: Callable[[], datetime],
) -> Payload:
    """The payload of ``sources``: redacted, rendered as ``=== <file> ===`` blocks of ``<n>| <line>``, logged.

    ``<n>`` is the line number in the source, which redaction preserves. The log line (see the module
    docstring) is appended BEFORE the payload is returned and never holds content: a file name that
    matches a detector is written redacted.

    Raises:
        EgressRefused: a source has a role other than ``code``, ``config``, ``build``, ``doc``; nothing is
            built or logged.
        ValueError: a ``source_file`` holds a line break (it would forge a block header).
        EgressBlocked: a redacted source, or a file name (``EMAIL`` aside), still matches a detector; the
            log line has ``blocked: true``.
        OSError: the log cannot be written.
    """
    for source in sources:
        if source.role not in _ALLOWED_ROLES:
            raise EgressRefused(source.source_file, source.role)
        if "\n" in source.source_file or "\r" in source.source_file:
            raise ValueError(f"source_file must not contain a line break: {source.source_file!r}")
    numbering = ValueNumbering()
    blocks: list[str] = []
    redacted: Counter[str] = Counter()
    left: Counter[str] = Counter()
    for source in sources:
        redaction = (
            _data_file_placeholder(source.text)
            if _is_data_file(source.source_file)
            else redact(source.text, language=source.language, numbering=numbering)
        )
        blocks.append(_render(source.source_file, redaction.text))
        redacted.update(redaction.counts)
        left.update(findings(redaction.text, language=source.language))
        left["VALUES"] += _residual_values(redaction.text, source.language)
        left["VALUES"] += len(embedded_spans(redaction.text, source.language))
        left.update(hit.kind for hit in _name_hits(source.source_file))
    text = "".join(blocks)
    sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    names = tuple(source.source_file for source in sources)
    logged_names = [_substitute(name, _name_hits(name), ValueNumbering()).text for name in names]
    blocked = _counts(left.elements())
    _append_log(
        log_path,
        {
            "at": _utc_stamp(now()),
            "prompt": prompt,
            "prompt_version": prompt_version,
            "payload_sha256": sha256,
            "sources": logged_names,
            "redactions": _counts(redacted.elements()),
            "blocked": bool(blocked),
        },
    )
    if blocked:
        raise EgressBlocked(blocked)
    return Payload(text, sha256, names, _counts(redacted.elements()))
