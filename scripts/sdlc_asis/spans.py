"""Evidence anchors: LF-normalized text, span hashing and fact ids.

A fact anchors a span of a file as ``source_file`` + ``locator`` + ``span_sha256``.
Every hash is computed on the file text decoded as UTF-8, without BOM and with line
endings normalized to LF, so that a Windows checkout (CRLF) and a Linux one (LF) give
identical hashes.

Span delimitation (plan decision DP2): the lines of a file are its normalized text with
ONE trailing ``"\\n"`` removed (if present), split on ``"\\n"``; an empty file has no
lines. A locator is ``L<n>`` or ``L<a>-L<b>`` with ``1 <= a <= b <= number of lines``,
and the span is ``"\\n".join(lines[a-1:b])`` (no trailing newline).

Fact ids (plan decision DP1) derive from the anchor, so they are stable across refreshes
and the validator can recompute them.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

# Same grammar as the evidence schema's `locator` pattern. `[0-9]` and `fullmatch` on
# purpose: `\d` would accept other Unicode digits and `$` would accept a trailing newline.
_LOCATOR_RE = re.compile(r"L([1-9][0-9]*)(?:-L([1-9][0-9]*))?")
_BOM = "\ufeff"


def normalize_text(raw: bytes) -> str:
    """Decode UTF-8 bytes, drop one leading BOM and turn CRLF and lone CR into LF.

    Raises:
        UnicodeDecodeError: ``raw`` is not valid UTF-8.
    """
    text = raw.decode("utf-8")
    if text.startswith(_BOM):
        text = text[len(_BOM):]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_locator(locator: str) -> tuple[int, int]:
    """Parse ``L<n>`` or ``L<a>-L<b>`` into the inclusive 1-based range ``(a, b)``.

    ``L<n>`` is ``(n, n)``. The grammar is exactly the evidence schema's, so a trailing
    newline is rejected too. The upper bound against a file is checked by ``span_text``.

    Raises:
        ValueError: the format is wrong, or ``a > b``.
    """
    match = _LOCATOR_RE.fullmatch(locator) if isinstance(locator, str) else None
    if match is None:
        raise ValueError(f"invalid locator {locator!r}: expected 'L<n>' or 'L<a>-L<b>' with 1-based numbers")
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) is not None else start
    if start > end:
        raise ValueError(f"invalid locator {locator!r}: start line {start} is after end line {end}")
    return start, end


def _lines(text: str) -> list[str]:
    """Lines of normalized ``text``: one trailing LF removed, then split on LF."""
    if not text:
        return []
    if text.endswith("\n"):
        text = text[:-1]
    return text.split("\n")


def span_text(text: str, locator: str) -> str:
    """Return the span of ``text`` addressed by ``locator`` (lines joined by LF, no trailing LF).

    ``text`` must already be normalized (see ``normalize_text``).

    Raises:
        ValueError: the locator is malformed or its range falls outside the text.
    """
    start, end = parse_locator(locator)
    lines = _lines(text)
    if end > len(lines):
        raise ValueError(f"locator {locator!r} is out of range: the text has {len(lines)} line(s)")
    return "\n".join(lines[start - 1:end])


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def span_sha256(path: Path, locator: str) -> str:
    """SHA-256 (hex) of the span of the file at ``path`` addressed by ``locator``.

    Raises:
        UnicodeDecodeError: the file is not valid UTF-8.
        ValueError: the locator is malformed or out of range for the file.
    """
    return _sha256_hex(span_text(normalize_text(Path(path).read_bytes()), locator))


def file_sha256(path: Path) -> str:
    """SHA-256 (hex) of the whole normalized text of the file (``landscape_sha`` uses it).

    The normalized text keeps its trailing newline, if any.

    Raises:
        UnicodeDecodeError: the file is not valid UTF-8.
    """
    return _sha256_hex(normalize_text(Path(path).read_bytes()))


def fact_id_for(source_file: str, locator: str, span_sha: str) -> str:
    """Derive a fact id from its anchor: ``"f#"`` + the first 8 hex digits of
    ``sha256("<source_file>\\n<locator>\\n<span_sha>")``.
    """
    digest = _sha256_hex(f"{source_file}\n{locator}\n{span_sha}")
    return f"f#{digest[:8]}"
