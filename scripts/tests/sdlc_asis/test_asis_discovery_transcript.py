"""Plan 03, Task 6 - the incremental interview transcript (DP03-7, R03-28 to R03-33, R03-37).

A session file is opened with a fixed front matter, grows only by whole lines appended at the tail (every
line redacted) and is closed by one last line, after which nothing can be appended: the ``L<n>`` locators
that a fact cites never move. The tests read every returned locator back with ``spans.span_text`` and check
that ``slices.scan`` side (``session_contamination``, ``slice_criticality``) reads the file this module wrote.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from sdlc_asis.discovery_transcript import (
    CLOSE_PREFIX,
    INTERVIEWS_DIR,
    Turn,
    TranscriptError,
    append_turn,
    close_session,
    open_session,
    read_front_matter,
    session_id,
)
from sdlc_asis.egress import redact
from sdlc_asis.slices import SliceMetrics, session_contamination, slice_criticality
from sdlc_asis.spans import normalize_text, span_sha256, span_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO_INTERVIEWS = (
    PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "specs" / "as-is" / "discovery" / "interviews"
)

ROLE = "architect"
NAME = "Anna Verdi"
DATE = "2026-12-01"
SESSION = "2026-12-01-architect-verdi"
EMAIL = "anna.verdi@example.it"
IBAN = "IT60X0542811101000000123456"

# What open_session writes for ROLE, NAME, DATE, no contamination: nine lines, the last one blank.
OPENED = (
    "---\n"
    "role: architect\n"
    'name: "Anna Verdi"\n'
    "date: 2026-12-01\n"
    "contaminated: []\n"
    "---\n"
    "\n"
    "# Interview: Anna Verdi (architect)\n"
    "\n"
)
OPENED_LINES = 9


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "project"
    path.mkdir()
    return path


def _open(root: Path, **overrides) -> str:
    arguments = {"role": ROLE, "name": NAME, "date": DATE, **overrides}
    return open_session(root, **arguments)


def _path(root: Path, session: str = SESSION) -> Path:
    return root / INTERVIEWS_DIR / f"{session}.md"


def _text(root: Path, session: str = SESSION) -> str:
    return normalize_text(_path(root, session).read_bytes())


def _tree(root: Path) -> list[str]:
    return sorted(str(item.relative_to(root)) for item in root.rglob("*"))


def _link_dir(link: Path, target: Path) -> None:
    """Make ``link`` a directory link to ``target``: a symbolic link, or a junction on Windows without the right."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if sys.platform == "win32":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False)
        if made.returncode == 0:
            return
    pytest.skip("directory links are not available here")


@pytest.fixture
def opened(root: Path) -> Path:
    """A project root with the session ``SESSION`` open and no turn yet."""
    _open(root)
    return root


# ---------------------------------------------------------------------------
# session_id
# ---------------------------------------------------------------------------


def test_session_id_is_date_role_and_slug_of_the_last_word_of_the_name():
    assert session_id(DATE, ROLE, NAME) == SESSION
    assert session_id("2026-12-01", "tech-lead", "Paolo De Rossi") == "2026-12-01-tech-lead-rossi"


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Verdi Jr.", "jr"),  # the trailing hyphen of 'jr-' is stripped (R03-30)
        ("Anna D'Angelo", "d-angelo"),
        ("Anna Müller", "muller"),  # NFKD, then the accent is dropped
        ("Nicolò Perù", "peru"),
        ("Anna Rossi--Verdi", "rossi-verdi"),  # a run of hyphens collapses to one
        ("Anna ---Verdi", "verdi"),
        ("  Anna   Verdi  ", "verdi"),
        ("ANNA VERDI", "verdi"),
        ("Anna Ｖｅｒｄｉ", "verdi"),  # full-width letters fold with NFKD
    ],
)
def test_session_id_slug_rules(name, slug):
    assert session_id(DATE, ROLE, name) == f"{DATE}-{ROLE}-{slug}"


@pytest.mark.parametrize("name", ["山田 太郎", "!!!", "Anna ---", "—", "Anna ."])
def test_a_name_whose_last_word_has_no_ascii_letter_or_digit_is_refused(name):
    with pytest.raises(TranscriptError, match="slug"):
        session_id(DATE, ROLE, name)


@pytest.mark.parametrize(
    "role", ["", "Architect", "1architect", "-architect", "arch itect", "arch_itect", "architect\n"]
)
def test_a_role_must_match_the_grammar(role):
    with pytest.raises(TranscriptError, match="role"):
        session_id(DATE, role, NAME)


@pytest.mark.parametrize("role", ["yes", "no", "on", "off", "true", "false", "null"])
def test_a_role_that_yaml_reads_as_boolean_or_null_is_refused(role):
    with pytest.raises(TranscriptError, match="role"):
        session_id(DATE, role, NAME)


@pytest.mark.parametrize("date", ["", "2026-1-1", "20261201", "2026-02-30", "2026-13-01", "2026-12-01\n", "01-12-2026"])
def test_a_date_must_be_a_real_calendar_date(date):
    with pytest.raises(TranscriptError, match="date"):
        session_id(date, ROLE, NAME)


@pytest.mark.parametrize(
    "name",
    [
        "", "   ", "Anna\nVerdi", "Anna\tVerdi", "Anna\x00Verdi", "Anna\u2028Verdi", "Anna\u2029Verdi",
        "Anna\x85Verdi", "Anna\x7fVerdi",
    ],
)
def test_a_name_must_not_be_blank_nor_hold_control_characters(name):
    with pytest.raises(TranscriptError, match="name"):
        session_id(DATE, ROLE, name)


def test_a_session_id_always_matches_the_grammar_that_scan_accepts():
    grammar = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
    for name in ("Anna Verdi", "Verdi Jr.", "Anna D'Angelo", "Nicolò Perù", "Anna Rossi--Verdi", "Ｖｅｒｄｉ"):
        assert grammar.fullmatch(session_id(DATE, "tech-lead", name))


# ---------------------------------------------------------------------------
# open_session
# ---------------------------------------------------------------------------


def test_open_session_writes_the_fixed_layout_and_returns_the_session(root):
    assert _open(root) == SESSION
    raw = _path(root).read_bytes()
    assert raw.decode("utf-8") == OPENED
    assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")  # LF only, no BOM
    assert _path(root) == root / "as-is" / "discovery" / "interviews" / f"{SESSION}.md"


def test_open_session_front_matter_reads_back(root):
    _open(root)
    assert read_front_matter(_path(root)) == {"role": ROLE, "name": NAME, "date": DATE, "contaminated": []}


def test_open_session_with_star_reads_back_as_star(root):
    _open(root, contaminated=["*"])
    assert 'contaminated: ["*"]\n' in _text(root)
    assert read_front_matter(_path(root))["contaminated"] == ["*"]


def test_open_session_with_areas_keeps_them_in_order(root):
    _open(root, contaminated=("ordini", "of-legacy"))
    assert 'contaminated: ["ordini", "of-legacy"]\n' in _text(root)
    assert read_front_matter(_path(root))["contaminated"] == ["ordini", "of-legacy"]


@pytest.mark.parametrize(
    "name",
    [
        "Dott.: Anna Verdi",  # a colon (the plan's example)
        'Anna "Nanni" Verdi',  # a double quote
        "Anna Verdi \\ Neri",  # a backslash
        "Anna #1 Verdi",  # a comment mark
        "Anna Verdi: [admin], {x}",  # flow indicators
        "Åsa Müller-Ñandú",  # non-ASCII
        "Anna Verdi 'x'",
        "- Anna Verdi",
        "yes please Verdi",
    ],
)
def test_a_name_with_yaml_punctuation_reads_back_unchanged(root, name):
    _open(root, name=name)
    session = session_id(DATE, ROLE, name)
    assert read_front_matter(_path(root, session))["name"] == name
    assert f"# Interview: {name} ({ROLE})\n" in _text(root, session)


def test_open_session_collapses_the_spaces_of_a_name(root):
    _open(root, name="  Anna   Verdi ")
    assert read_front_matter(_path(root))["name"] == "Anna Verdi"


def test_the_title_is_english_and_no_intro_paragraph_is_written(root):
    _open(root, role="tech-lead", name="Paolo Neri")
    text = _text(root, "2026-12-01-tech-lead-neri")
    assert text.endswith("---\n\n# Interview: Paolo Neri (tech-lead)\n\n")  # R03-33
    assert text.count("\n") == OPENED_LINES


def test_open_session_on_an_existing_session_is_refused_and_leaves_it_intact(opened):
    append_turn(opened, SESSION, question="Domanda?", answer="Risposta.")
    before = _path(opened).read_bytes()
    with pytest.raises(TranscriptError, match="already exists"):
        _open(opened, contaminated=["*"])
    assert _path(opened).read_bytes() == before


@pytest.mark.parametrize("role", ["yes", "no", "on", "off", "true", "false", "null", "Architect", ""])
def test_open_session_refuses_a_role_yaml_would_misread(root, role):
    with pytest.raises(TranscriptError, match="role"):
        _open(root, role=role)
    assert _tree(root) == []


@pytest.mark.parametrize(
    "contaminated",
    ["*", "ordini", [""], ["  "], [1], [None], ["a\nb"], {"*"}, "", b"*"],
)
def test_open_session_refuses_a_malformed_contaminated(root, contaminated):
    with pytest.raises(TranscriptError, match="contaminated"):
        _open(root, contaminated=contaminated)
    assert _tree(root) == []


def test_open_session_refuses_a_bad_name_or_date_without_writing(root):
    with pytest.raises(TranscriptError):
        _open(root, name="Anna\nVerdi")
    with pytest.raises(TranscriptError):
        _open(root, date="2026-02-30")
    assert _tree(root) == []


def test_open_session_never_writes_outside_the_project_root(root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    _link_dir(root / "as-is", outside)
    with pytest.raises(TranscriptError, match="outside"):
        _open(root)
    assert list(outside.rglob("*")) == []


# ---------------------------------------------------------------------------
# append_turn: locators, redaction, whitespace
# ---------------------------------------------------------------------------


def test_append_turn_returns_the_locators_of_the_two_lines_it_wrote(opened):
    turn = append_turn(opened, SESSION, question="Qual è il modulo critico?", answer="Il modulo ordini.")
    assert turn == Turn(question="L10", answer="L11", redactions={})
    text = _text(opened)
    assert text == OPENED + "D: Qual è il modulo critico?\nVerdi: Il modulo ordini.\n\n"
    assert span_text(text, turn.question) == "D: Qual è il modulo critico?"
    assert span_text(text, turn.answer) == "Verdi: Il modulo ordini."
    assert span_text(text, "L12") == ""  # the blank line that keeps the invariant: the file ends with one


def test_the_locators_of_the_following_turns_follow_three_lines_each(opened):
    turns = [append_turn(opened, SESSION, question=f"D{n}?", answer=f"R{n}.") for n in range(1, 4)]
    assert [(turn.question, turn.answer) for turn in turns] == [("L10", "L11"), ("L13", "L14"), ("L16", "L17")]
    text = _text(opened)
    assert text.count("\n") == OPENED_LINES + 9
    for n, turn in enumerate(turns, start=1):
        assert span_text(text, turn.question) == f"D: D{n}?"
        assert span_text(text, turn.answer) == f"Verdi: R{n}."


def test_email_and_iban_are_redacted_in_the_file_and_counted(opened):
    turn = append_turn(
        opened, SESSION, question=f"Scrivo a {EMAIL}, va bene?", answer=f"Sì, il conto è {IBAN}.",
    )
    text = _text(opened)
    assert span_text(text, turn.question) == "D: Scrivo a ‹EMAIL#1›, va bene?"
    assert span_text(text, turn.answer) == "Verdi: Sì, il conto è ‹IBAN#1›."
    assert turn.redactions == {"EMAIL": 1, "IBAN": 1}
    assert EMAIL not in text and IBAN not in text


def test_redact_without_language_redacts_secrets_and_phones_in_prose():
    text = "password = hunter22 e chiamami al +39 333 1234567\nseconda riga\n"

    redacted = redact(text, language=None)

    assert redacted.counts.get("SECRET") == 1 and redacted.counts.get("PHONE") == 1, redacted.counts
    assert "hunter22" not in redacted.text and "333 1234567" not in redacted.text
    assert redacted.text.count("\n") == text.count("\n")


def test_the_answer_is_redacted_too_and_the_counts_add_up_over_the_turn(opened):
    turn = append_turn(opened, SESSION, question=f"E {EMAIL}?", answer=f"Sì, {EMAIL} e {IBAN}.")
    text = _text(opened)
    assert span_text(text, turn.answer) == "Verdi: Sì, ‹EMAIL#1› e ‹IBAN#1›."
    assert turn.redactions == {"EMAIL": 2, "IBAN": 1}


def test_numbering_is_per_turn_and_shared_by_question_and_answer(opened):
    first = append_turn(opened, SESSION, question="Chi? a@example.it", answer="Lei, b@example.it, o a@example.it")
    second = append_turn(opened, SESSION, question="E poi? c@example.it", answer="d@example.it")
    text = _text(opened)
    assert span_text(text, first.question) == "D: Chi? ‹EMAIL#1›"
    assert span_text(text, first.answer) == "Verdi: Lei, ‹EMAIL#2›, o ‹EMAIL#1›"  # same value, same number
    assert span_text(text, second.question) == "D: E poi? ‹EMAIL#1›"  # restarts at every turn (R03-31)
    assert span_text(text, second.answer) == "Verdi: ‹EMAIL#2›"


def test_whitespace_and_line_breaks_collapse_to_single_spaces(opened):
    turn = append_turn(
        opened,
        SESSION,
        question="  Quanti\r\n\tutenti   ha\u2028il\u2029modulo\x85?  ",
        answer="Prima riga.\n\nSeconda   riga.\rTerza\x0briga.\x0c",
    )
    text = _text(opened)
    assert span_text(text, turn.question) == "D: Quanti utenti ha il modulo ?"
    assert span_text(text, turn.answer) == "Verdi: Prima riga. Seconda riga. Terza riga."
    assert text.count("\n") == OPENED_LINES + 3  # a turn is three lines, whatever the text had


@pytest.mark.parametrize("answer", ["", "   ", "\n\t \u2028"])
def test_an_empty_answer_is_refused_and_nothing_is_written(opened, answer):
    before = _path(opened).read_bytes()
    with pytest.raises(TranscriptError, match="answer"):
        append_turn(opened, SESSION, question="Domanda?", answer=answer)
    assert _path(opened).read_bytes() == before


@pytest.mark.parametrize("question", ["", "  \n "])
def test_an_empty_question_is_refused_and_nothing_is_written(opened, question):
    before = _path(opened).read_bytes()
    with pytest.raises(TranscriptError, match="question"):
        append_turn(opened, SESSION, question=question, answer="Risposta.")
    assert _path(opened).read_bytes() == before


def test_a_non_string_turn_is_refused(opened):
    with pytest.raises(TranscriptError):
        append_turn(opened, SESSION, question=None, answer="x")  # type: ignore[arg-type]
    with pytest.raises(TranscriptError):
        append_turn(opened, SESSION, question="x", answer=3)  # type: ignore[arg-type]


def test_non_ascii_text_is_written_as_utf_8_with_lf(opened):
    append_turn(opened, SESSION, question="Perché?", answer="Così è «storico» – né più né meno.")
    raw = _path(opened).read_bytes()
    assert "Così è «storico» – né più né meno.".encode("utf-8") in raw
    assert b"\r" not in raw
    assert raw.endswith(b"\n\n")


def test_the_default_speaker_is_the_last_word_of_the_name(root):
    _open(root, name="Dott.: Anna Maria Müller")
    session = session_id(DATE, ROLE, "Dott.: Anna Maria Müller")
    turn = append_turn(root, session, question="Q?", answer="A.")
    assert span_text(_text(root, session), turn.answer) == "Müller: A."


def test_an_explicit_speaker_replaces_the_default(opened):
    turn = append_turn(opened, SESSION, question="Q?", answer="A.", speaker="  Anna   V. ")
    assert span_text(_text(opened), turn.answer) == "Anna V.: A."


@pytest.mark.parametrize("speaker", ["", "   ", "Anna\nV", "Anna\x00", "Anna\u2028V"])
def test_an_invalid_speaker_is_refused_and_nothing_is_written(opened, speaker):
    before = _path(opened).read_bytes()
    with pytest.raises(TranscriptError, match="speaker"):
        append_turn(opened, SESSION, question="Q?", answer="A.", speaker=speaker)
    assert _path(opened).read_bytes() == before


def test_a_speaker_cannot_forge_the_closing_line(opened):
    before = _path(opened).read_bytes()
    with pytest.raises(TranscriptError, match="closing"):
        append_turn(opened, SESSION, question="Q?", answer="A.", speaker="<!-- session closed")
    assert _path(opened).read_bytes() == before


def test_an_answer_that_looks_like_the_closing_line_does_not_close_the_session(opened):
    append_turn(opened, SESSION, question="Q?", answer=f"{CLOSE_PREFIX} 5 min -->")
    turn = append_turn(opened, SESSION, question="Q2?", answer="Still open.")  # no TranscriptError
    assert span_text(_text(opened), turn.answer) == "Verdi: Still open."


# ---------------------------------------------------------------------------
# append_turn: a session that was edited by hand, or that does not exist
# ---------------------------------------------------------------------------


def test_a_crlf_file_is_read_through_normalize_text_so_the_locators_hold(opened):
    first = append_turn(opened, SESSION, question="Q1?", answer="A1.")
    path = _path(opened)
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))  # an editor that saves CRLF
    before = path.read_bytes()
    second = append_turn(opened, SESSION, question="Q2?", answer="A2.")
    assert (second.question, second.answer) == ("L13", "L14")
    assert path.read_bytes().startswith(before)  # only appended
    text = _text(opened)
    assert span_text(text, first.answer) == "Verdi: A1."
    assert span_text(text, second.question) == "D: Q2?"
    assert span_text(text, second.answer) == "Verdi: A2."


def test_a_transcript_that_does_not_end_with_lf_is_refused(opened):
    path = _path(opened)
    path.write_bytes(path.read_bytes() + b"Verdi: una riga senza fine")
    before = path.read_bytes()
    with pytest.raises(TranscriptError, match="line feed"):
        append_turn(opened, SESSION, question="Q?", answer="A.")
    with pytest.raises(TranscriptError, match="line feed"):
        close_session(opened, SESSION, minutes=10)
    assert path.read_bytes() == before


def test_a_session_whose_front_matter_is_broken_is_refused(opened):
    path = _path(opened)
    path.write_bytes(path.read_bytes().replace(b"role: architect\n", b"role: no\n"))
    before = path.read_bytes()
    with pytest.raises(TranscriptError, match="role"):
        append_turn(opened, SESSION, question="Q?", answer="A.")
    assert path.read_bytes() == before


def test_a_session_that_was_never_opened_is_refused(root):
    with pytest.raises(TranscriptError, match="not found"):
        append_turn(root, SESSION, question="Q?", answer="A.")
    with pytest.raises(TranscriptError, match="not found"):
        close_session(root, SESSION, minutes=5)
    assert _tree(root) == []


@pytest.mark.parametrize(
    "session",
    [
        "../x", "..", ".", "a/b", "a\\b", "", " ", ".hidden", "x.md", "C:evil", "-lead", "_lead", "ok\n", "a b",
        "../../etc/passwd", "/abs", None, 5,
    ],
)
def test_a_session_outside_the_grammar_is_refused_by_append_and_close(root, session):
    _open(root)
    before = _tree(root)
    with pytest.raises(TranscriptError, match="session"):
        append_turn(root, session, question="Q?", answer="A.")  # type: ignore[arg-type]
    with pytest.raises(TranscriptError, match="session"):
        close_session(root, session, minutes=5)  # type: ignore[arg-type]
    assert _tree(root) == before


def test_append_never_follows_a_link_out_of_the_project_root(root, tmp_path):
    outside = tmp_path / "outside"
    (outside / "discovery" / "interviews").mkdir(parents=True)
    foreign = outside / "discovery" / "interviews" / f"{SESSION}.md"
    foreign.write_bytes(OPENED.encode("utf-8"))
    _link_dir(root / "as-is", outside)
    with pytest.raises(TranscriptError, match="outside"):
        append_turn(root, SESSION, question="Q?", answer="A.")
    with pytest.raises(TranscriptError, match="outside"):
        close_session(root, SESSION, minutes=5)
    assert foreign.read_bytes() == OPENED.encode("utf-8")


# ---------------------------------------------------------------------------
# Review Focus 1: the span of a written line never changes; close; nothing after close
# ---------------------------------------------------------------------------


def test_the_hash_of_an_answer_line_does_not_change_when_more_turns_are_appended(opened):
    turn = append_turn(opened, SESSION, question="Q1?", answer=f"Il batch gira di notte, {EMAIL}.")
    question_hash = span_sha256(_path(opened), turn.question)
    answer_hash = span_sha256(_path(opened), turn.answer)
    after_one = _path(opened).read_bytes()
    append_turn(opened, SESSION, question="Q2?", answer="Seconda.")
    append_turn(opened, SESSION, question="Q3?", answer="Terza.")
    assert span_sha256(_path(opened), turn.question) == question_hash
    assert span_sha256(_path(opened), turn.answer) == answer_hash
    assert _path(opened).read_bytes().startswith(after_one)  # append-only, byte for byte


def test_close_session_adds_one_line_at_the_tail(opened):
    turn = append_turn(opened, SESSION, question="Q?", answer="A.")
    answer_hash = span_sha256(_path(opened), turn.answer)
    before = _path(opened).read_bytes()
    close_session(opened, SESSION, minutes=45)
    after = _path(opened).read_bytes()
    assert after == before + b"<!-- session closed: 45 min -->\n"
    text = _text(opened)
    assert text.count("\n") == OPENED_LINES + 3 + 1
    assert span_text(text, f"L{text.count(chr(10))}") == f"{CLOSE_PREFIX} 45 min -->"
    assert span_sha256(_path(opened), turn.answer) == answer_hash


def test_an_append_after_close_is_refused_and_the_file_is_byte_for_byte_the_same(opened):
    append_turn(opened, SESSION, question="Q?", answer="A.")
    close_session(opened, SESSION, minutes=45)
    closed = _path(opened).read_bytes()
    with pytest.raises(TranscriptError, match="closed"):
        append_turn(opened, SESSION, question="Q2?", answer="A2.")
    assert _path(opened).read_bytes() == closed


def test_a_session_cannot_be_closed_twice(opened):
    close_session(opened, SESSION, minutes=45)
    closed = _path(opened).read_bytes()
    with pytest.raises(TranscriptError, match="closed"):
        close_session(opened, SESSION, minutes=50)
    assert _path(opened).read_bytes() == closed


def test_a_session_with_no_turn_can_be_closed_and_then_takes_no_turn(opened):
    close_session(opened, SESSION, minutes=0)
    assert _text(opened) == OPENED + "<!-- session closed: 0 min -->\n"
    with pytest.raises(TranscriptError, match="closed"):
        append_turn(opened, SESSION, question="Q?", answer="A.")


def test_a_closing_line_with_trailing_blank_lines_still_closes_the_session(opened):
    close_session(opened, SESSION, minutes=7)
    path = _path(opened)
    path.write_bytes(path.read_bytes() + b"\n\n   \n")  # an editor leaves blank lines after it
    with pytest.raises(TranscriptError, match="closed"):
        append_turn(opened, SESSION, question="Q?", answer="A.")


def test_a_closing_line_that_is_not_the_last_non_blank_line_does_not_close(opened):
    path = _path(opened)
    path.write_bytes(path.read_bytes() + f"{CLOSE_PREFIX} 3 min -->\nVerdi: a mano\n".encode("utf-8"))
    turn = append_turn(opened, SESSION, question="Q?", answer="A.")  # still open (R03-29, rule 3)
    assert turn.question == "L12"


@pytest.mark.parametrize("minutes", [-1, 1.5, "45", None, True])
def test_close_session_refuses_bad_minutes(opened, minutes):
    before = _path(opened).read_bytes()
    with pytest.raises(TranscriptError, match="minutes"):
        close_session(opened, SESSION, minutes=minutes)  # type: ignore[arg-type]
    assert _path(opened).read_bytes() == before


# ---------------------------------------------------------------------------
# read_front_matter (R03-28, R03-37)
# ---------------------------------------------------------------------------


def _write(path: Path, text: str) -> Path:
    path.write_bytes(text.encode("utf-8"))
    return path


def test_read_front_matter_accepts_the_spec_spelling_of_the_star(tmp_path):
    path = _write(
        tmp_path / "s.md", f"---\nrole: {ROLE}\nname: Anna Verdi\ndate: {DATE}\ncontaminated: [*]\n---\n\n# T\n"
    )
    assert read_front_matter(path) == {"role": ROLE, "name": "Anna Verdi", "date": DATE, "contaminated": ["*"]}


def test_read_front_matter_of_an_answers_style_file(tmp_path):
    path = _write(
        tmp_path / "answers-B01.md",
        "---\nrole: tech-lead\nname: Paolo Neri\ndate: 2026-12-02\nbatch: B01\nsource_sha256: "
        + "0" * 64
        + "\n---\n\n# Answers\n",
    )
    assert read_front_matter(path) == {
        "role": "tech-lead", "name": "Paolo Neri", "date": "2026-12-02", "contaminated": [],
    }


def test_read_front_matter_keeps_a_date_as_a_string_quoted_or_not(tmp_path):
    plain = _write(tmp_path / "a.md", f"---\nrole: {ROLE}\nname: X\ndate: {DATE}\n---\n")
    quoted = _write(tmp_path / "b.md", f'---\nrole: {ROLE}\nname: X\ndate: "{DATE}"\n---\n')
    assert read_front_matter(plain)["date"] == DATE
    assert read_front_matter(quoted)["date"] == DATE


def test_read_front_matter_reads_the_demo_transcripts_unchanged():
    neri = read_front_matter(DEMO_INTERVIEWS / "2026-11-20-architetto-neri.md")
    galli = read_front_matter(DEMO_INTERVIEWS / "2026-11-21-tech-lead-galli.md")
    assert neri == {"role": "solution-architect", "name": "Paolo Neri", "date": "2026-11-20", "contaminated": []}
    assert galli == {"role": "tech-lead", "name": "Sara Galli", "date": "2026-11-21", "contaminated": []}


def test_read_front_matter_reads_a_crlf_file_with_a_bom(tmp_path):
    text = f"---\nrole: {ROLE}\nname: Anna Verdi\ndate: {DATE}\ncontaminated: []\n---\n".replace("\n", "\r\n")
    path = tmp_path / "s.md"
    path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    assert read_front_matter(path)["name"] == "Anna Verdi"


def test_read_front_matter_strips_the_areas_like_scan_does(tmp_path):
    path = _write(
        tmp_path / "s.md", f'---\nrole: {ROLE}\nname: X\ndate: {DATE}\ncontaminated: [" ordini ", "", "  "]\n---\n'
    )
    assert read_front_matter(path)["contaminated"] == ["ordini"]
    empty_key = _write(tmp_path / "e.md", f"---\nrole: {ROLE}\nname: X\ndate: {DATE}\ncontaminated:\n---\n")
    assert read_front_matter(empty_key)["contaminated"] == []


@pytest.mark.parametrize(
    "front_matter",
    [
        "name: X\ndate: 2026-12-01",  # no role
        "role: architect\ndate: 2026-12-01",  # no name
        "role: architect\nname: X",  # no date
        "role: no\nname: X\ndate: 2026-12-01",  # False
        "role: null\nname: X\ndate: 2026-12-01",  # None
        "role:\nname: X\ndate: 2026-12-01",
        "role: architect\nname: yes\ndate: 2026-12-01",
        "role: architect\nname: X\ndate:",
        'role: architect\nname: ""\ndate: 2026-12-01',  # blank
        "role: [architect]\nname: X\ndate: 2026-12-01",
        "role: architect\nname: X\ndate: 2026-12-01\ncontaminated: ordini",
        "role: architect\nname: X\ndate: 2026-12-01\ncontaminated: [true]",
        "role: architect\nname: X\ndate: 2026-12-01\ncontaminated: [ordini, null]",
        "role: architect\nname: X\ndate: 2026-12-01\ncontaminated: {a: b}",
        "role: architect\nname: X\ndate: 2026-12-01\ncontaminated: [a, [b]]",
        "- just\n- a list",
        "role: architect\n  bad: : indent\nname: X",
        "role: !!python/object:os.system x\nname: X\ndate: 2026-12-01",
    ],
)
def test_read_front_matter_refuses_what_is_not_a_valid_session_header(tmp_path, front_matter):
    path = _write(tmp_path / "s.md", f"---\n{front_matter}\n---\n\n# T\n")
    with pytest.raises(TranscriptError):
        read_front_matter(path)


def test_read_front_matter_keeps_a_number_as_a_string(tmp_path):
    path = _write(tmp_path / "s.md", f"---\nrole: {ROLE}\nname: 123\ndate: {DATE}\n---\n")
    assert read_front_matter(path)["name"] == "123"  # _LandscapeLoader resolves only bool and null


@pytest.mark.parametrize(
    "text",
    ["", "# no front matter\n", "---\nrole: architect\nname: X\ndate: 2026-12-01\n", "\n---\nrole: x\n---\n"],
)
def test_read_front_matter_refuses_a_missing_or_unclosed_front_matter(tmp_path, text):
    with pytest.raises(TranscriptError):
        read_front_matter(_write(tmp_path / "s.md", text))


def test_read_front_matter_refuses_a_missing_file_and_invalid_utf8(tmp_path):
    with pytest.raises(TranscriptError):
        read_front_matter(tmp_path / "missing.md")
    broken = tmp_path / "b.md"
    broken.write_bytes(b"---\nrole: architect\nname: \xff\xfe\ndate: 2026-12-01\n---\n")
    with pytest.raises(TranscriptError):
        read_front_matter(broken)


def test_what_open_session_writes_always_reads_back(root):
    cases = [
        ("architect", "Anna Verdi", ["*"]),
        ("tech-lead", "Dott.: Anna Verdi", []),
        ("sme", 'Anna "Nanni" Verdi', ["ordini", "fatturazione"]),
        ("operations", "Åsa Müller-Ñandú", ["of-legacy"]),
        ("a", "Anna \\ Verdi", ["*", "ordini"]),
    ]
    for index, (role, name, areas) in enumerate(cases, start=1):
        date = f"2026-12-{index:02d}"
        session = open_session(root, role=role, name=name, date=date, contaminated=areas)
        assert read_front_matter(_path(root, session)) == {
            "role": role, "name": name, "date": date, "contaminated": areas,
        }


# ---------------------------------------------------------------------------
# scan reads the session (R03-32)
# ---------------------------------------------------------------------------


def _metrics(module: str) -> SliceMetrics:
    return SliceMetrics(
        slice_id=f"of-legacy:{module}", repo="of-legacy", module=module, files=1, loc=10, complexity=1,
        churn_90d=0, fan_in=0, fan_out=0, coupling=0, purchasable=True,
    )


def _criticality_claim(session: str, *, modules: list[str]) -> dict:
    return {
        "id": "AS-ARCH-001", "rev": 1, "statement": f"{modules} is critical", "kind": "declared",
        "status": "declared", "evidence": ["f#00000001"], "scope": {"modules": modules}, "topic": "criticality",
        "declared_by": {"kind": "person", "role": ROLE, "name": NAME, "date": DATE, "session": session},
        "criticality": 3,
    }


def test_scan_reads_a_session_opened_by_this_module_and_the_claim_enters_ranking_b(root):
    session = _open(root)
    claim = _criticality_claim(session, modules=["ordini"])
    assert session_contamination(root / "as-is", claim) == (
        [], f"as-is/discovery/interviews/{session}.md",
    )
    result = slice_criticality([_metrics("ordini"), _metrics("batch")], {claim["id"]: claim}, root / "as-is")
    assert result.status == "ok"
    assert result.by_slice == {"of-legacy:ordini": 3, "of-legacy:batch": 0}
    assert result.excluded == []


def test_scan_excludes_the_claim_of_a_session_opened_with_the_star(root):
    session = _open(root, contaminated=["*"])
    claim = _criticality_claim(session, modules=["ordini"])
    areas, where = session_contamination(root / "as-is", claim)
    assert areas == ["*"] and where.endswith(f"{session}.md")
    result = slice_criticality([_metrics("ordini")], {claim["id"]: claim}, root / "as-is")
    assert result.status == "contaminated"
    assert result.by_slice == {"of-legacy:ordini": 0}
    assert [claim_id for claim_id, _ in result.excluded] == ["AS-ARCH-001"]


def test_scan_excludes_only_the_claims_on_the_contaminated_area(root):
    session = _open(root, contaminated=["ordini"])
    claim = _criticality_claim(session, modules=["ordini"])
    other = {**_criticality_claim(session, modules=["batch"]), "id": "AS-ARCH-002"}
    assert session_contamination(root / "as-is", claim)[0] == ["ordini"]
    result = slice_criticality(
        [_metrics("ordini"), _metrics("batch")], {claim["id"]: claim, other["id"]: other}, root / "as-is"
    )
    assert result.status == "ok"
    assert result.by_slice == {"of-legacy:ordini": 0, "of-legacy:batch": 3}
    assert [claim_id for claim_id, _ in result.excluded] == ["AS-ARCH-001"]


def test_scan_still_reads_the_session_after_turns_and_close(opened):
    append_turn(opened, SESSION, question="Q?", answer=f"A, {EMAIL}.")
    close_session(opened, SESSION, minutes=30)
    claim = _criticality_claim(SESSION, modules=["ordini"])
    result = slice_criticality([_metrics("ordini")], {claim["id"]: claim}, opened / "as-is")
    assert result.status == "ok" and result.by_slice == {"of-legacy:ordini": 3}
