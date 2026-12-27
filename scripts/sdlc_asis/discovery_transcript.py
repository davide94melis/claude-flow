"""The interview transcript of phase 0 (plan 03: DP03-7).

One interview is one file, ``as-is/discovery/interviews/<session>.md``, written by this module and by nothing
else. The ``L<n>`` locators of the evidence are line numbers, and a cited span is immutable (spec 4.1), so
the file can only grow at the tail:

- :func:`open_session` creates it with a front matter of fixed lines, a title and one blank line::

      ---
      role: architect
      name: "Anna Verdi"
      date: 2026-12-01
      contaminated: []
      ---

      # Interview: Anna Verdi (architect)

  ``contaminated`` is a JSON list (``["*"]`` for everything) and is fixed here: it says what the interviewee
  had already been shown of the measured data, and it never changes afterwards (the blind-interview rule
  of DP13). The title is in English and no introduction paragraph is generated.
- :func:`append_turn` appends three whole lines, ``D: <question>``, ``<speaker>: <answer>`` and a blank
  line; the returned :class:`Turn` holds the ``L<n>`` locators of the first two. The file always ends with a
  blank line, so the lines of a turn start at ``text.count("\\n") + 1`` and the invariant holds turn after turn.
- :func:`close_session` appends ``<!-- session closed: <n> min -->``. A session is closed if and only if its
  last non-blank line starts with :data:`CLOSE_PREFIX` (an answer can never lock the file, because an answer
  line starts with the speaker), and nothing is appended to a closed session.

Redaction. Question and answer go through :func:`egress.redact` with ``language=None`` before they are
written. With no language the prose triggers the rules for unquoted secrets and phone numbers too (for example
"La password: cambia ogni 90 giorni" becomes "La password: ‹SECRET#1› ogni 90 giorni"): the false positives
on prose are accepted because they err on the side of caution. The numbers of ``‹TYPE#n›`` restart at every
turn and are shared by its question and its answer: the same e-mail address is ``#1`` in both, another one is
``#2``, but ``‹EMAIL#1›`` of two different turns can be two different addresses. Names of people stay in
clear, because the claim schema asks for them. What no filter covers (a customer's personal data or a secret
dictated aloud) is covered by the warning that the skill gives to the interviewee when the session opens.

Every ``session`` argument comes from the command line (Task 11): it is checked against the grammar that
``scan`` accepts for a session name, and the resolved path must stay inside the project root. Lines are
counted on the LF-normalized text (:func:`spans.normalize_text`), so a file that an editor saved with CRLF
keeps its locators. Nothing here reads the clock: the date is an argument.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .egress import ValueNumbering, redact
from .rules import _LandscapeLoader
from .slices import _quote_literal_star
from .spans import normalize_text
from .writer import append_lines, validate_date

INTERVIEWS_DIR = "as-is/discovery/interviews"
CLOSE_PREFIX = "<!-- session closed:"

_ROLE = re.compile(r"[a-z][a-z0-9-]*")
_SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # the grammar of slices._plain_session, and nothing else
# Words that YAML 1.1 reads as a boolean or null even when ``_LandscapeLoader`` is used, and that ``_ROLE`` allows.
_YAML_WORDS = frozenset({"yes", "no", "on", "off", "true", "false", "null"})
# Control characters, surrogates and the separators that ``str.splitlines`` honours: none of them in a name.
_UNSAFE_CATEGORIES = frozenset({"Cc", "Cs", "Zl", "Zp"})
_REQUIRED_KEYS = ("role", "name", "date")


class TranscriptError(ValueError):
    """The session, its front matter or a turn is not valid, or the session is closed."""


@dataclass(frozen=True)
class Turn:
    """The locators (``L<n>``) of the two lines :func:`append_turn` wrote, and what was redacted in them.

    ``question`` is the locator of the ``D:`` line, ``answer`` that of the answer line; ``redactions`` counts
    the placeholders written, by type, over both lines (a type with none is absent).
    """

    question: str
    answer: str
    redactions: dict[str, int]


# ---------------------------------------------------------------------------
# names: role, date, name, slug, session
# ---------------------------------------------------------------------------


def _unsafe(value: str) -> bool:
    return any(unicodedata.category(char) in _UNSAFE_CATEGORIES for char in value)


def _check_role(role: str) -> str:
    if not isinstance(role, str) or _ROLE.fullmatch(role) is None:
        raise TranscriptError(f"invalid role {role!r}: expected lower-case words joined by '-' (^[a-z][a-z0-9-]*$)")
    if role in _YAML_WORDS:
        raise TranscriptError(f"invalid role {role!r}: YAML would read it as a boolean or null, pick another word")
    return role


def _check_date(date: str) -> str:
    try:
        return validate_date(date)
    except ValueError as exc:
        raise TranscriptError(f"invalid date: {exc}") from exc


def _check_name(name: str) -> str:
    """``name`` with its runs of spaces collapsed; no control character, no blank name."""
    if not isinstance(name, str) or _unsafe(name):
        raise TranscriptError(f"invalid name {name!r}: it must be text without control characters")
    collapsed = " ".join(name.split())
    if not collapsed:
        raise TranscriptError("invalid name: it is blank")
    return collapsed


def _slug(word: str) -> str:
    """NFKD, accents dropped, only ``[a-z0-9]`` kept: every other run of characters is one ``-``, none at the edges."""
    decomposed = unicodedata.normalize("NFKD", word)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char)).lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")


def session_id(date: str, role: str, name: str) -> str:
    """The session id, which is also the file stem and the ``declared_by.session`` of its claims.

    ``<date>-<role>-<slug of the last word of the name>``: ``2026-12-01``, ``architect``, ``Anna Verdi`` give
    ``2026-12-01-architect-verdi``.

    Raises:
        TranscriptError: the date is not a calendar date, the role is not ``^[a-z][a-z0-9-]*$`` or is a word
            YAML reads as boolean or null, the name is blank or holds control characters, or its last word has
            no ASCII letter or digit (the slug would be empty).
    """
    checked_date, checked_role, checked_name = _check_date(date), _check_role(role), _check_name(name)
    slug = _slug(checked_name.split(" ")[-1])
    if not slug:
        raise TranscriptError(
            f"invalid name {checked_name!r}: its last word has no ASCII letter or digit, "
            "so the slug of the session is empty"
        )
    return f"{checked_date}-{checked_role}-{slug}"


def _session_path(root: Path, session: str) -> Path:
    """The file of ``session`` under ``root``, after checking the name and that the path stays inside ``root``."""
    if not isinstance(session, str) or _SESSION.fullmatch(session) is None:
        raise TranscriptError(
            f"invalid session {session!r}: a session is a plain name such as 2026-12-01-architect-verdi"
        )
    base = Path(root).resolve()
    path = (base / INTERVIEWS_DIR / f"{session}.md").resolve()
    if not path.is_relative_to(base):
        raise TranscriptError(f"session {session!r} resolves outside the project root")
    return path


# ---------------------------------------------------------------------------
# front matter
# ---------------------------------------------------------------------------


def _front_matter_lines(role: str, name: str, date: str, contaminated: list[str]) -> list[str]:
    return [
        "---",
        f"role: {role}",
        f"name: {json.dumps(name, ensure_ascii=False)}",
        f"date: {date}",
        f"contaminated: {json.dumps(contaminated, ensure_ascii=False)}",
        "---",
    ]


def _areas(contaminated: Sequence[str]) -> list[str]:
    if isinstance(contaminated, (str, bytes)) or not isinstance(contaminated, Sequence):
        raise TranscriptError("invalid contaminated: expected a list of area names, ['*'] for everything")
    areas: list[str] = []
    for item in contaminated:
        if not isinstance(item, str) or not item.strip() or _unsafe(item):
            raise TranscriptError(f"invalid contaminated: {item!r} is not an area name")
        areas.append(item.strip())
    return areas


def _parse_front_matter(text: str, label: str) -> dict[str, Any]:
    """``role``, ``name``, ``date`` and ``contaminated`` from the front matter of the normalized ``text``."""
    lines = text.split("\n")
    if lines[0].rstrip() != "---":
        raise TranscriptError(f"{label}: no front matter (the first line must be '---')")
    closing = next((index for index, line in enumerate(lines[1:], start=1) if line.rstrip() == "---"), None)
    if closing is None:
        raise TranscriptError(f"{label}: the front matter is not closed by a second '---' line")
    body = "\n".join(_quote_literal_star(line) for line in lines[1:closing])
    try:
        data = yaml.load(body, Loader=_LandscapeLoader)  # SafeLoader subclass: only bool and null resolve implicitly
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        raise TranscriptError(f"{label}: the front matter is not valid YAML: {' '.join(str(exc).split())}") from exc
    if not isinstance(data, dict):
        raise TranscriptError(f"{label}: the front matter must be a mapping")
    for key in _REQUIRED_KEYS:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise TranscriptError(f"{label}: the front matter key '{key}' must be a non-blank string, not {value!r}")
    declared = data.get("contaminated")
    if declared is None:
        declared = []
    if not isinstance(declared, list) or not all(isinstance(item, str) for item in declared):
        raise TranscriptError(f"{label}: the front matter key 'contaminated' must be a list of area names")
    # Same reading as slices._front_matter_areas: blanks dropped, names trimmed.
    areas = [item.strip() for item in declared if item.strip()]
    return {"role": data["role"], "name": data["name"], "date": data["date"], "contaminated": areas}


def _read_text(path: Path, label: str) -> str:
    try:
        return normalize_text(path.read_bytes())
    except OSError as exc:
        raise TranscriptError(f"{label}: cannot be read: {exc.strerror or exc}") from exc
    except ValueError as exc:  # not UTF-8
        raise TranscriptError(f"{label}: cannot be read: {getattr(exc, 'reason', exc)}") from exc


def read_front_matter(path: Path) -> dict[str, Any]:
    """The front matter of a transcript (``<session>.md`` or ``answers-<batch>.md``) as a dict.

    The keys are ``role``, ``name`` and ``date`` (mandatory, non-blank strings: a date stays a string) and
    ``contaminated`` (a list of area names; ``[]`` when the file does not name it, as ``answers-`` files do).
    Any other key (``batch``, ``source_sha256``) is ignored. The star is read in both spellings, ``["*"]`` and
    the spec's ``[*]``, the same way ``scan`` reads it; blank areas are dropped and the others trimmed.

    Raises:
        TranscriptError: the file is missing, is not UTF-8, has no closed front matter, the YAML is invalid, or
            a key does not have the shape above (``role: no`` and ``role: null`` are a boolean and a null).
    """
    target = Path(path)
    label = target.name
    return _parse_front_matter(_read_text(target, label), label)


# ---------------------------------------------------------------------------
# open
# ---------------------------------------------------------------------------


def open_session(
    root: Path, *, role: str, name: str, date: str, contaminated: Sequence[str] = ()
) -> str:
    """Create ``as-is/discovery/interviews/<session>.md`` under ``root`` and return the session id.

    The file holds the front matter, the title ``# Interview: <name> (<role>)`` and one blank line, and nothing
    else. ``contaminated`` lists the areas of the measured data the interviewee had already seen, ``["*"]`` for
    all of it; it is fixed here and cannot change. The spaces of ``name`` are collapsed.

    Raises:
        TranscriptError: an argument is not valid (see :func:`session_id`; ``contaminated`` must be a list of
            non-blank area names), the session file already exists (it is left untouched), the path would fall
            outside ``root`` or the file cannot be created.
    """
    clean_name = _check_name(name)
    areas = _areas(contaminated)
    session = session_id(date, role, clean_name)
    path = _session_path(root, session)
    lines = [*_front_matter_lines(role, clean_name, date, areas), "", f"# Interview: {clean_name} ({role})", ""]
    text = "".join(f"{line}\n" for line in lines)
    expected = {"role": role, "name": clean_name, "date": date, "contaminated": areas}
    if _parse_front_matter(text, session) != expected:  # never write a header this module cannot read back
        raise TranscriptError(f"{session}: the front matter would not read back as written, check role, name and areas")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:  # exclusive: an existing session is never overwritten
            handle.write(text.encode("utf-8"))
    except FileExistsError as exc:
        raise TranscriptError(f"session {session} already exists: it is left untouched") from exc
    except (OSError, UnicodeEncodeError) as exc:
        raise TranscriptError(f"session {session} cannot be created: {getattr(exc, 'strerror', None) or exc}") from exc
    return session


# ---------------------------------------------------------------------------
# turns and close
# ---------------------------------------------------------------------------


def _load(root: Path, session: str) -> tuple[Path, str, dict[str, Any]]:
    """``(path, normalized text, front matter)`` of an open-able session; the text ends with LF."""
    path = _session_path(root, session)
    if not path.is_file():
        raise TranscriptError(f"session {session} not found: open it first")
    text = _read_text(path, session)
    front = _parse_front_matter(text, session)
    if not text.endswith("\n"):
        raise TranscriptError(f"{session}: the transcript must end with a line feed, fix the file by hand first")
    return path, text, front


def _is_closed(text: str) -> bool:
    """Closed iff the last non-blank line starts with :data:`CLOSE_PREFIX`."""
    for line in reversed(text.split("\n")):
        if line.strip():
            return line.startswith(CLOSE_PREFIX)
    return False


def _one_line(value: str, what: str) -> str:
    """``value`` on one line: every run of whitespace, line breaks included, is a single space. Never empty."""
    if not isinstance(value, str):
        raise TranscriptError(f"the {what} must be text, not {type(value).__name__}")
    collapsed = " ".join(value.split())  # also \x85, U+2028 and U+2029, which a plain replace of LF and CR misses
    if not collapsed:
        raise TranscriptError(f"the {what} is empty")
    return collapsed


def _speaker(speaker: str | None, name: str) -> str:
    if speaker is None:
        return name.split(" ")[-1]
    if not isinstance(speaker, str) or _unsafe(speaker):
        raise TranscriptError(f"invalid speaker {speaker!r}: it must be text without control characters")
    collapsed = " ".join(speaker.split())
    if not collapsed:
        raise TranscriptError("invalid speaker: it is blank")
    return collapsed


def append_turn(
    root: Path, session: str, *, question: str, answer: str, speaker: str | None = None
) -> Turn:
    """Append one turn to an open session and return the locators of its two lines.

    The turn is ``D: <question>``, ``<speaker>: <answer>`` and a blank line. Whitespace runs (line breaks
    included) become one space, then question and answer are redacted (see the module docstring: the numbers
    restart at every turn, and prose can trigger the ``SECRET`` and ``PHONE`` rules). ``speaker`` is the
    interlocutor shown before the answer, by default the last word of the ``name`` of the front matter.

    Raises:
        TranscriptError: the session is not a valid name, does not exist, has a front matter that cannot be
            read, does not end with a line feed, or is closed; the question, the answer or the speaker is
            empty or not text; the speaker would forge the closing line. Nothing is written in these cases.
    """
    path, text, front = _load(root, session)
    if _is_closed(text):
        raise TranscriptError(f"session {session} is closed: nothing can be appended after the closing line")
    label = _speaker(speaker, front["name"])
    asked, answered = _one_line(question, "question"), _one_line(answer, "answer")
    numbering = ValueNumbering()  # one for the turn: question and answer number their values together
    redacted_question = redact(asked, language=None, numbering=numbering)
    redacted_answer = redact(answered, language=None, numbering=numbering)
    lines = [f"D: {redacted_question.text}", f"{label}: {redacted_answer.text}", ""]
    if any(line.startswith(CLOSE_PREFIX) for line in lines):
        raise TranscriptError(f"the speaker {label!r} would make the answer line look like the closing line")
    first = text.count("\n") + 1
    try:
        append_lines(path, lines)
    except ValueError as exc:  # a line break that survived, or text that is not UTF-8: nothing was written
        raise TranscriptError(f"session {session}: the turn cannot be written: {exc}") from exc
    redactions = dict(sorted((Counter(redacted_question.counts) + Counter(redacted_answer.counts)).items()))
    return Turn(question=f"L{first}", answer=f"L{first + 1}", redactions=redactions)


def close_session(root: Path, session: str, *, minutes: int) -> None:
    """Append ``<!-- session closed: <minutes> min -->`` to an open session: after it, no append is accepted.

    Raises:
        TranscriptError: ``minutes`` is not a whole number of at least 0, or the session cannot be found, read
            or appended to (see :func:`append_turn`), or it is already closed. Nothing is written then.
    """
    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 0:
        raise TranscriptError(f"invalid minutes {minutes!r}: expected a whole number, 0 or more")
    path, text, _ = _load(root, session)
    if _is_closed(text):
        raise TranscriptError(f"session {session} is already closed")
    append_lines(path, [f"{CLOSE_PREFIX} {minutes} min -->"])
