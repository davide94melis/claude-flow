"""``egress_guard``: the deterministic filter every LLM payload of the as-is phases goes through.

Invariant 3 and decision D12 of the as-is spec, plan decision DP16. Only code and metadata derived
from it may reach the model, and never a personal datum or a secret written in that code:

* :func:`redact` replaces every personal literal and secret of a text with a typed placeholder
  ``‹TYPE#n›`` (U+2039 and U+203A). ``n`` numbers the DISTINCT values of a type in order of first
  appearance, so the same email twice is the same placeholder and the model can still reason about
  "the same IBAN". A :class:`ValueNumbering` carries the numbering across the sources of one payload.
* Redaction PRESERVES THE NUMBER OF LINES and never puts a line break inside a placeholder: a match
  that spans lines (a private key block, an ``INSERT`` tuple) becomes its placeholder on its first
  line and as many empty lines as it had breaks, so a citation ``L<a>-L<b>`` of the model maps back
  onto the original source by line number.
* :func:`build_payload` refuses files of role ``data``, renders the redacted sources with the
  original line numbers, runs :func:`findings` on the result, and appends ONE line per payload to
  the egress log: the hash, the source names and the redaction counts, never any content. A payload
  that still matches after redaction is logged with ``"blocked": true`` and raises
  :class:`EgressBlocked`: it does not leave. A payload that cannot be logged does not leave either.

Detectors (DP16, a closed set; the regexes are the plan's, verbatim, except for the left anchor of
``EMAIL`` that only makes it linear): ``EMAIL``, ``IBAN`` (shape, no checksum), ``CF`` (codice
fiscale, any case), ``CARD`` (13-19 digits, single spaces or hyphens between groups, passing Luhn),
``PHONE``, ``SECRET`` (AWS access keys, private key blocks, JWTs, and the VALUE of an assignment to
``password|passwd|pwd|secret|token|api_key``). The shapes are deliberately loose: a false positive
costs a placeholder, a false negative costs a leak.

When two detectors match overlapping text, the first of ``VALUES, SECRET, EMAIL, IBAN, CF, CARD,
PHONE`` keeps it (the digits of a card inside an IBAN are an IBAN, the email in a password is a
secret). With ``language="sql"`` every tuple of an ``INSERT ... VALUES`` list becomes ``‹VALUES›``,
whatever it holds (so counts of the other types do not include what was inside a tuple).

Timestamps of the log: ISO 8601 UTC to the second with a ``Z`` suffix (``2026-12-21T10:30:45Z``);
a naive ``datetime`` from ``now`` is taken as UTC. Standard library only; it reads no git.

Known limits, on purpose: the names in a payload header (``=== <source_file> ===``) are metadata and
are not redacted, since the citations map back through them; a ``-----BEGIN ... PRIVATE KEY-----``
with no closing line is not a match of the DP16 regex.
"""
from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .lexing import mask

TYPES = ("EMAIL", "IBAN", "CF", "CARD", "PHONE", "SECRET", "VALUES")
EGRESS_LOG = "as-is/egress-log.jsonl"

_PRIORITY = ("VALUES", "SECRET", "EMAIL", "IBAN", "CF", "CARD", "PHONE")
_DATA_ROLE = "data"
_HEADER_PREFIX = "=== "
_VALUES_PLACEHOLDER = "‹VALUES›"
_MIN_CARD_DIGITS = 13
_MAX_CARD_DIGITS = 19

# `EMAIL` is the DP16 regex behind a lookbehind: a match then always starts where its run of local-part
# characters starts (it could not start anywhere else and still reach the `@`), so a long run of such
# characters with no `@` is tried once and not once per character.
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IBAN = re.compile(r"\b[A-Z]{2}[0-9]{2}(?:[ ]?[A-Z0-9]){11,30}\b")
_CF = re.compile(
    r"\b[A-Z]{6}[0-9LMNPQRSTUV]{2}[A-EHLMPRST][0-9LMNPQRSTUV]{2}[A-Z][0-9LMNPQRSTUV]{3}[A-Z]\b", re.IGNORECASE
)
_PHONE = re.compile(r"(?:\+|00)[1-9][0-9 ]{7,14}[0-9]|\b(?:3[0-9]{2}|0[0-9]{1,3})[ ./-]?[0-9]{6,8}\b")
_SECRET_TOKEN = re.compile(
    r"AKIA[0-9A-Z]{16}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
    r"|eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"
)
_SECRET_ASSIGNMENT = re.compile(
    r"""\b(password|passwd|pwd|secret|token|api[_-]?key)\s*[:=]\s*["']?([^"'\s;]{4,})""", re.IGNORECASE
)
# A run of digits with at most one space or hyphen between two digits: the candidates of CARD.
_DIGIT_RUN = re.compile(r"(?<![0-9])[0-9](?:[ -]?[0-9])*(?![0-9])")
_DIGIT_GROUP = re.compile(r"[0-9]+")

_PLACEHOLDER = re.compile(
    "‹(?:(?:" + "|".join(kind for kind in TYPES if kind != "VALUES") + ")#[0-9]+|VALUES)›"
)

_INSERT = re.compile(r"\bINSERT\b", re.IGNORECASE)
_VALUES_KEYWORD = re.compile(r"\bVALUES\b\s*(?=\()", re.IGNORECASE)
_NEXT_TUPLE = re.compile(r"\s*,\s*(?=\()")
_PAREN = re.compile(r"[()]")


class EgressBlocked(Exception):
    """The payload still matches a detector after redaction; ``findings`` holds the counts by type.

    The message carries the counts only, never a matched value.
    """

    def __init__(self, findings: dict[str, int]) -> None:
        self.findings = dict(findings)
        listed = ", ".join(f"{kind}={count}" for kind, count in self.findings.items())
        super().__init__(f"payload blocked: it still matches after redaction ({listed})")


class EgressRefused(Exception):
    """A source may not enter any payload (role ``data``); ``source_file`` names it."""

    def __init__(self, source_file: str) -> None:
        self.source_file = source_file
        super().__init__(f"refused: {source_file} is a data file and data files never reach the model")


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


class _Intervals:
    """Disjoint half-open intervals kept sorted by start, with an overlap test in O(log n)."""

    def __init__(self) -> None:
        self._starts: list[int] = []
        self._ends: list[int] = []

    def overlaps(self, start: int, end: int) -> bool:
        index = bisect_right(self._starts, start)
        if index and self._ends[index - 1] > start:
            return True
        return index < len(self._starts) and self._starts[index] < end

    def add(self, start: int, end: int) -> None:
        index = bisect_right(self._starts, start)
        self._starts.insert(index, start)
        self._ends.insert(index, end)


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


def _closing_paren(masked: str, start: int) -> int:
    """End offset (exclusive) of the parenthesis group opening at ``start``; the end of the text if unclosed."""
    depth = 0
    for found in _PAREN.finditer(masked, start):
        depth += 1 if found.group() == "(" else -1
        if depth == 0:
            return found.end()
    return len(masked)


def _values_hits(text: str) -> Iterable[_Hit]:
    """Every tuple of every ``INSERT ... VALUES (...), (...)`` of an SQL text, however many lines it spans.

    The structure is read on the text with comments and literals blanked (same offsets), so a parenthesis
    or a semicolon inside a string ends nothing. An unclosed tuple runs to the end of the text.
    """
    masked = mask(text, "sql")
    resume = 0
    for insert in _INSERT.finditer(masked):
        if insert.start() < resume:
            continue
        statement_end = masked.find(";", insert.end())
        if statement_end < 0:
            statement_end = len(masked)
        scan = insert.end()
        resume = statement_end
        while (values := _VALUES_KEYWORD.search(masked, scan, statement_end)) is not None:
            start = values.end()
            while True:
                end = _closing_paren(masked, start)
                yield _Hit(start, end, "VALUES", "")
                following = _NEXT_TUPLE.match(masked, end)
                if following is None:
                    break
                start = following.end()
            scan = end
            resume = max(resume, end)


def _regex_hits(text: str) -> Iterable[_Hit]:
    for found in _SECRET_TOKEN.finditer(text):
        yield _Hit(found.start(), found.end(), "SECRET", found.group())
    for found in _SECRET_ASSIGNMENT.finditer(text):
        yield _Hit(found.start(2), found.end(2), "SECRET", found.group(2))
    for kind, pattern in (("EMAIL", _EMAIL), ("IBAN", _IBAN), ("CF", _CF), ("PHONE", _PHONE)):
        for found in pattern.finditer(text):
            yield _Hit(found.start(), found.end(), kind, _key(kind, found.group()))


def _detect(text: str, language: str | None) -> list[_Hit]:
    """The hits to redact, sorted by position and disjoint. Placeholders already in ``text`` are not matched again."""
    hits = list(_regex_hits(text))
    hits.extend(_card_hits(text))
    if language is not None and language.lower() == "sql":
        hits.extend(_values_hits(text))
    taken = _Intervals()
    for placeholder in _PLACEHOLDER.finditer(text):
        taken.add(placeholder.start(), placeholder.end())
    kept: list[_Hit] = []
    for hit in sorted(hits, key=lambda h: (_PRIORITY.index(h.kind), h.start, h.start - h.end)):
        if not taken.overlaps(hit.start, hit.end):
            taken.add(hit.start, hit.end)
            kept.append(hit)
    # `taken` also holds the placeholders of the text, which are not hits: `kept` has only the new ones.
    return sorted(kept, key=lambda h: h.start)


def _counts(kinds: Iterable[str]) -> dict[str, int]:
    tally = Counter(kinds)
    return {kind: tally[kind] for kind in TYPES if tally[kind]}


def redact(text: str, *, language: str | None = None, numbering: ValueNumbering | None = None) -> Redaction:
    """``text`` with every personal literal and secret replaced by ``‹TYPE#n›``, line count preserved.

    ``language == "sql"`` also replaces every tuple of an ``INSERT ... VALUES`` by ``‹VALUES›`` (first
    line of the tuple; its other lines become empty). ``numbering`` carries the numbers of the values
    across the sources of one payload; without it the numbers are those of this text alone.
    """
    numbering = numbering if numbering is not None else ValueNumbering()
    hits = _detect(text, language)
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


def findings(text: str) -> dict[str, int]:
    """The number of matches of each detector in ``text``, placeholders and payload block headers excluded.

    A block header is a line that starts with ``=== `` (``=== <source_file> ===``): paths carry ``@`` and
    ``.`` and would look like emails. In a payload no content line can pass for one, since every content
    line starts with ``<n>| ``; do not use this on raw source text and count on those lines being checked.
    ``VALUES`` is never reported: an ``INSERT`` tuple is a structure of SQL, not a detector.
    """
    scanned = "\n".join("" if line.startswith(_HEADER_PREFIX) else line for line in text.split("\n"))
    return _counts(hit.kind for hit in _detect(scanned, None))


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
    return f"{_HEADER_PREFIX}{source_file} ===\n{numbered}"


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
    docstring) is appended BEFORE the payload is returned and never holds content.

    Raises:
        EgressRefused: a source has role ``data``; nothing is built or logged.
        ValueError: a ``source_file`` holds a line break (it would forge a block header).
        EgressBlocked: the redacted payload still matches a detector; the log line has ``blocked: true``.
        OSError: the log cannot be written.
    """
    for source in sources:
        if source.role.strip().lower() == _DATA_ROLE:
            raise EgressRefused(source.source_file)
        if "\n" in source.source_file or "\r" in source.source_file:
            raise ValueError(f"source_file must not contain a line break: {source.source_file!r}")
    numbering = ValueNumbering()
    blocks: list[str] = []
    redacted: Counter[str] = Counter()
    for source in sources:
        redaction = redact(source.text, language=source.language, numbering=numbering)
        blocks.append(_render(source.source_file, redaction.text))
        redacted.update(redaction.counts)
    text = "".join(blocks)
    sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    names = tuple(source.source_file for source in sources)
    redactions = {kind: redacted[kind] for kind in TYPES if redacted[kind]}
    left = findings(text)
    _append_log(
        log_path,
        {
            "at": _utc_stamp(now()),
            "prompt": prompt,
            "prompt_version": prompt_version,
            "payload_sha256": sha256,
            "sources": list(names),
            "redactions": redactions,
            "blocked": bool(left),
        },
    )
    if left:
        raise EgressBlocked(left)
    return Payload(text, sha256, names, redactions)
