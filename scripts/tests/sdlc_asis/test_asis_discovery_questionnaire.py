"""Plan 03, Task 5 - the questionnaire of the common core: bank, rendering, outcomes and gap items.

The questionnaire is one file per batch (DP03-8): generated with ``pending`` on every row, closed once by
``close_outcomes`` and then immutable. A question that is not ``answered`` becomes a ``gap`` item anchored on
its row (DP03-5). The demo questionnaire B01 is the model of the file format and, for Q-05, the anchor of the
demo gap fact (``L13``); it is frozen, so the tests only read it.
"""
from __future__ import annotations

import dataclasses
import json
import re
import shutil
from pathlib import Path

import pytest

from sdlc_asis import discovery_questionnaire as dq
from sdlc_asis.discovery_questionnaire import (
    GAP_STATEMENTS,
    OUTCOMES,
    PENDING,
    Outcome,
    Question,
    QuestionnaireError,
    QuestionRow,
    close_outcomes,
    gap_items,
    load_bank,
    parse_rows,
    questionnaire_path,
    render_core,
)
from sdlc_asis.schemas import SCHEMAS_DIR, validate_document
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO_QUESTIONNAIRE = (
    PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "specs" / "as-is" / "discovery" / "questionnaire-B01.md"
)
BANK_FILE = SCHEMAS_DIR / "discovery" / "questions.json"
ALL_OUTCOMES = ("answered", "asked-no-answer", "not-asked-no-interlocutor")
ROLES = ("architect", "tech-lead", "sme", "operations")
TO = "Rossi, Bianchi"

# The bank, as the plan pins it (id, it, en, gap_topic): the one place where the 20 questions are written twice.
EXPECTED_CORE = (
    ("Q-01", "Qual è il cuore del sistema, se dovessi indicarne uno?", "If you had to pick one, what is the heart of the system?", "architecture"),
    ("Q-02", "Cosa non toccheresti mai, e perché?", "What would you never touch, and why?", "architecture"),
    ("Q-03", "Cosa è morto?", "What is dead?", "architecture"),
    ("Q-04", "Dove si rompe più spesso?", "Where does it break most often?", "risk"),
    ("Q-05", "Qual è la parte che nessuno capisce più?", "Which part does nobody understand any more?", "architecture"),
    ("Q-06", "Quale regola di business sorprenderebbe un nuovo arrivato?", "Which business rule would surprise a newcomer?", "architecture"),
    ("Q-07", "Cosa è già stato tentato e abbandonato?", "What has already been tried and abandoned?", "history"),
    ("Q-08", "Se dovessi riscriverlo, da cosa partiresti?", "If you had to rewrite it, where would you start?", "architecture"),
)
EXPECTED_APPENDICES = {
    "architect": (
        ("Q-A1", "Come è diviso il sistema in strati, e dove passano i confini?", "How is the system split into layers, and where are the boundaries?", "architecture"),
        ("Q-A2", "Dove si potrebbe tagliare il sistema senza rompere tutto?", "Where could the system be cut without breaking everything?", "architecture"),
        ("Q-A3", "Con quali sistemi esterni parla, in che direzione e con quale protocollo?", "Which external systems does it talk to, in which direction and over which protocol?", "architecture"),
        ("Q-A4", "Quali decisioni del passato pesano ancora oggi?", "Which past decisions still weigh on it today?", "history"),
    ),
    "tech-lead": (
        ("Q-T1", "Dove è sepolto il debito tecnico?", "Where is the technical debt buried?", "risk"),
        ("Q-T2", "Quali moduli conosce una persona sola?", "Which modules does only one person know?", "risk"),
    ),
    "sme": (
        ("Q-S1", "Perché esiste la regola che sorprende di più?", "Why does the most surprising rule exist?", "architecture"),
        ("Q-S2", "Quali casi limite deve gestire, e quasi nessuno li ricorda?", "Which edge cases must it handle that almost nobody remembers?", "risk"),
        ("Q-S3", "Quali vincoli normativi passano dal sistema?", "Which regulatory constraints go through the system?", "architecture"),
    ),
    "operations": (
        ("Q-E1", "Cosa gira di notte, e a che ora?", "What runs at night, and at what time?", "architecture"),
        ("Q-E2", "Cosa si rompe, e come ve ne accorgete?", "What breaks, and how do you notice?", "risk"),
        ("Q-E3", "Quali incident si ripetono?", "Which incidents keep coming back?", "risk"),
    ),
}


def demo_text() -> str:
    """The demo B01 questionnaire, LF-normalized whatever the line ends of the working tree."""
    return normalize_text(DEMO_QUESTIONNAIRE.read_bytes())


@pytest.fixture(scope="module")
def bank() -> tuple[tuple[Question, ...], dict[str, tuple[Question, ...]]]:
    return load_bank(SCHEMAS_DIR)


def rendered(bank, *, roles=(), language="it", batch="B02", date="2026-12-01", to=TO) -> str:
    core, appendices = bank
    return render_core(core, appendices, batch=batch, date=date, to=to, roles=roles, language=language)


def close_all(text: str, outcome: str = "answered", to: str = TO) -> str:
    """Close every pending row of ``text`` with the same outcome."""
    return close_outcomes(text, {row.qid: Outcome(to=to, outcome=outcome) for row in parse_rows(text)})


# ---------------------------------------------------------------- the question bank


def test_core_is_the_spec_text(bank):
    core, _ = bank
    demo_rows = parse_rows(demo_text())
    assert [q.it for q in core] == [row.question for row in demo_rows], "the core must be the 8 questions of the demo B01"
    assert [q.id for q in core] == [row.qid for row in demo_rows]


def test_bank_is_the_pinned_text(bank):
    core, appendices = bank
    assert tuple((q.id, q.it, q.en, q.gap_topic) for q in core) == EXPECTED_CORE
    assert list(appendices) == list(ROLES)
    for role in ROLES:
        assert tuple((q.id, q.it, q.en, q.gap_topic) for q in appendices[role]) == EXPECTED_APPENDICES[role], role


def test_bank_shape_and_types(bank):
    core, appendices = bank
    everything = [*core, *(q for questions in appendices.values() for q in questions)]
    assert len(everything) == 20
    assert len({q.id for q in everything}) == 20
    assert isinstance(core, tuple)
    assert all(isinstance(questions, tuple) for questions in appendices.values())
    assert all(isinstance(q, Question) and q.minutes == 3 for q in everything)
    assert all(q.gap_topic in ("architecture", "risk", "history") for q in everything)
    assert not any(c in text for q in everything for text in (q.it, q.en) for c in "|\r\n")
    for role, prefix in zip(ROLES, ("Q-A", "Q-T", "Q-S", "Q-E")):
        assert all(q.id.startswith(prefix) for q in appendices[role]), role


def test_question_is_frozen(bank):
    core, _ = bank
    with pytest.raises(dataclasses.FrozenInstanceError):
        core[0].it = "changed"  # type: ignore[misc]


def test_bank_file_is_utf8_without_bom():
    """The checkout decides the line ends of a tracked file (autocrlf), so only encoding and BOM are asserted."""
    raw = BANK_FILE.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.endswith(b"\n")
    assert json.loads(raw.decode("utf-8"))["core"][0]["id"] == "Q-01"


def test_load_bank_does_not_depend_on_the_line_ends_of_the_checkout(tmp_path):
    lf = normalize_text(BANK_FILE.read_bytes())
    for name, text in (("lf", lf), ("crlf", lf.replace("\n", "\r\n"))):
        folder = _write_bank(tmp_path / name, text)
        assert load_bank(folder) == load_bank(SCHEMAS_DIR), name


def _write_bank(tmp_path: Path, document) -> Path:
    folder = tmp_path / "asis"
    (folder / "discovery").mkdir(parents=True)
    text = document if isinstance(document, str) else json.dumps(document, ensure_ascii=False)
    (folder / "discovery" / "questions.json").write_bytes(text.encode("utf-8"))
    return folder


def _bank_document() -> dict:
    return json.loads(BANK_FILE.read_bytes().decode("utf-8"))


def test_load_bank_reads_the_given_templates_folder(tmp_path):
    folder = tmp_path / "asis"
    (folder / "discovery").mkdir(parents=True)
    shutil.copyfile(BANK_FILE, folder / "discovery" / "questions.json")
    assert load_bank(folder) == load_bank(SCHEMAS_DIR)


def test_load_bank_accepts_a_string_path():
    assert load_bank(str(SCHEMAS_DIR)) == load_bank(SCHEMAS_DIR)


def _without_role(document: dict) -> dict:
    del document["appendices"]["sme"]
    return document


def _extra_role(document: dict) -> dict:
    document["appendices"]["auditor"] = []
    return document


def _extra_top_key(document: dict) -> dict:
    document["extra"] = 1
    return document


def _duplicate_id(document: dict) -> dict:
    document["appendices"]["sme"][0]["id"] = "Q-01"
    return document


def _bad_topic(document: dict) -> dict:
    document["core"][0]["gap_topic"] = "criticality"
    return document


def _bad_minutes(document: dict) -> dict:
    document["core"][0]["minutes"] = 0
    return document


def _bool_minutes(document: dict) -> dict:
    document["core"][0]["minutes"] = True
    return document


def _pipe_in_question(document: dict) -> dict:
    document["core"][0]["en"] = "heart | of the system"
    return document


def _newline_in_question(document: dict) -> dict:
    document["core"][0]["it"] = "cuore\ndel sistema"
    return document


def _missing_field(document: dict) -> dict:
    del document["core"][0]["en"]
    return document


def _extra_field(document: dict) -> dict:
    document["core"][0]["note"] = "x"
    return document


def _bad_id(document: dict) -> dict:
    document["core"][0]["id"] = "q-01"
    return document


def _empty_core(document: dict) -> dict:
    document["core"] = []
    return document


def _core_not_a_list(document: dict) -> dict:
    document["core"] = {}
    return document


@pytest.mark.parametrize(
    "mutate",
    [
        _without_role,
        _extra_role,
        _extra_top_key,
        _duplicate_id,
        _bad_topic,
        _bad_minutes,
        _bool_minutes,
        _pipe_in_question,
        _newline_in_question,
        _missing_field,
        _extra_field,
        _bad_id,
        _empty_core,
        _core_not_a_list,
    ],
)
def test_load_bank_rejects_a_malformed_bank(tmp_path, mutate):
    folder = _write_bank(tmp_path, mutate(_bank_document()))
    with pytest.raises(QuestionnaireError):
        load_bank(folder)


@pytest.mark.parametrize("content", ["not json", "[]", '{"core": []}', ""])
def test_load_bank_rejects_unreadable_content(tmp_path, content):
    with pytest.raises(QuestionnaireError):
        load_bank(_write_bank(tmp_path, content))


def test_load_bank_names_a_missing_file(tmp_path):
    with pytest.raises(QuestionnaireError, match="questions.json"):
        load_bank(tmp_path)


# ---------------------------------------------------------------- constants


def test_constants():
    assert OUTCOMES == ALL_OUTCOMES
    assert PENDING == "pending"
    assert GAP_STATEMENTS == {
        "asked-no-answer": "questa domanda è stata posta e nessuno ha saputo rispondere",
        "not-asked-no-interlocutor": "questa domanda non è stata posta: nessun interlocutore disponibile",
    }
    assert set(GAP_STATEMENTS) == set(OUTCOMES) - {"answered"}


@pytest.mark.parametrize(
    ("batch", "expected"),
    [("B01", "as-is/discovery/questionnaire-B01.md"), ("P01", "as-is/discovery/questionnaire-P01.md"), ("A", "as-is/discovery/questionnaire-A.md")],
)
def test_questionnaire_path(batch, expected):
    assert questionnaire_path(batch) == expected


@pytest.mark.parametrize("batch", ["", "b01", "B-1", "1B", "B01\n", " B01", "B 01", "B01/..", "../B01", 7])
def test_questionnaire_path_rejects_a_bad_batch(batch):
    with pytest.raises(QuestionnaireError):
        questionnaire_path(batch)


# ---------------------------------------------------------------- render_core


def test_render_core_italian_is_the_demo_layout(bank):
    text = rendered(bank)
    lines = text.split("\n")
    assert lines[:8] == [
        "# Questionario B02: nucleo comune",
        "",
        "Inviato il 2026-12-01 a Rossi, Bianchi. Tempo stimato: 24 minuti.",
        "",
        "Esiti ammessi: answered, asked-no-answer, not-asked-no-interlocutor.",
        "",
        "| id | domanda | a chi | esito |",
        "|---|---|---|---|",
    ]
    assert lines[8] == "| Q-01 | Qual è il cuore del sistema, se dovessi indicarne uno? | Rossi, Bianchi | pending |"
    assert lines[15] == "| Q-08 | Se dovessi riscriverlo, da cosa partiresti? | Rossi, Bianchi | pending |"
    assert lines[16:] == [""], "the file ends with one line feed"
    # the same layout as the demo: the lines that do not depend on the batch are the demo's
    demo_lines = demo_text().split("\n")
    assert lines[4:8] == demo_lines[4:8]


def test_render_core_english_strings_are_pinned(bank):
    text = rendered(bank, language="en")
    lines = text.split("\n")
    assert lines[:8] == [
        "# Questionnaire B02: common core",
        "",
        "Sent on 2026-12-01 to Rossi, Bianchi. Estimated time: 24 minutes.",
        "",
        "Allowed outcomes: answered, asked-no-answer, not-asked-no-interlocutor.",
        "",
        "| id | question | to | outcome |",
        "|---|---|---|---|",
    ]
    assert lines[8] == "| Q-01 | If you had to pick one, what is the heart of the system? | Rossi, Bianchi | pending |"
    assert lines[9] == "| Q-02 | What would you never touch, and why? | Rossi, Bianchi | pending |"


def test_render_core_row_layout_matches_the_demo_row_layout(bank):
    """Q-01 on line 9, so Q-05 is on L13, as in the demo B01 (the anchor of the demo gap fact)."""
    rows = parse_rows(rendered(bank))
    assert [row.line for row in rows] == list(range(9, 17))
    demo_rows = parse_rows(demo_text())
    assert [row.line for row in rows] == [row.line for row in demo_rows]
    assert next(row for row in rows if row.qid == "Q-05").line == 13


def test_render_core_without_roles_has_eight_pending_rows(bank):
    text = rendered(bank)
    rows = parse_rows(text)
    assert [row.qid for row in rows] == [f"Q-0{n}" for n in range(1, 9)]
    assert {row.outcome for row in rows} == {PENDING}
    assert {row.to for row in rows} == {TO}
    assert "Tempo stimato: 24 minuti." in text


def test_render_core_with_one_role_adds_its_appendix(bank):
    text = rendered(bank, roles=("architect",))
    rows = parse_rows(text)
    assert [row.qid for row in rows] == [f"Q-0{n}" for n in range(1, 9)] + ["Q-A1", "Q-A2", "Q-A3", "Q-A4"]
    assert len(rows) == 12
    assert "Tempo stimato: 36 minuti." in text
    assert [row.line for row in rows] == list(range(9, 21))


def test_render_core_roles_keep_the_given_order(bank):
    rows = parse_rows(rendered(bank, roles=("operations", "tech-lead")))
    assert [row.qid for row in rows][8:] == ["Q-E1", "Q-E2", "Q-E3", "Q-T1", "Q-T2"]


def test_render_core_all_roles(bank):
    text = rendered(bank, roles=ROLES, language="en")
    assert len(parse_rows(text)) == 20
    assert "Estimated time: 60 minutes." in text


def test_render_core_is_deterministic_and_lf_only(bank):
    first = rendered(bank, roles=("sme",))
    assert first == rendered(bank, roles=("sme",))
    assert "\r" not in first
    assert not first.startswith("\ufeff")


def test_render_core_rows_validate_in_both_languages(bank):
    for language in ("it", "en"):
        rows = parse_rows(rendered(bank, roles=ROLES, language=language))
        assert [row.qid for row in rows][:3] == ["Q-01", "Q-02", "Q-03"]
        assert {row.outcome for row in rows} == {PENDING}


@pytest.mark.parametrize("language", ["fr", "", "IT", None, "it "])
def test_render_core_rejects_an_unknown_language(bank, language):
    with pytest.raises(QuestionnaireError, match="language"):
        rendered(bank, language=language)


@pytest.mark.parametrize("batch", ["", "b02", "B-02", "B02\n", "../B02"])
def test_render_core_rejects_a_bad_batch(bank, batch):
    with pytest.raises(QuestionnaireError):
        rendered(bank, batch=batch)


@pytest.mark.parametrize("date", ["", "2026-13-01", "2026-12-1", "2026-12-01\n", "01/12/2026", "2026-02-30"])
def test_render_core_rejects_a_bad_date(bank, date):
    with pytest.raises(QuestionnaireError, match="date"):
        rendered(bank, date=date)


@pytest.mark.parametrize("to", ["Rossi | Bianchi", "Rossi\nBianchi", "Rossi\rBianchi", "Rossi\r\nBianchi", "|", "", "   ", " Rossi", "Rossi "])
def test_render_core_rejects_a_destination_that_would_break_the_table(bank, to):
    with pytest.raises(QuestionnaireError):
        rendered(bank, to=to)


def test_render_core_rejects_an_unknown_or_repeated_role(bank):
    with pytest.raises(QuestionnaireError, match="auditor"):
        rendered(bank, roles=("auditor",))
    with pytest.raises(QuestionnaireError, match="architect"):
        rendered(bank, roles=("architect", "architect"))


def test_render_core_rejects_a_question_that_would_break_the_table(bank):
    core, appendices = bank
    broken = (Question("Q-01", "a | b", "a b", "architecture", 3), *core[1:])
    with pytest.raises(QuestionnaireError, match="Q-01"):
        render_core(broken, appendices, batch="B02", date="2026-12-01", to=TO)


def test_render_core_does_not_mutate_its_inputs(bank):
    core, appendices = bank
    before = (core, {role: tuple(questions) for role, questions in appendices.items()})
    render_core(core, appendices, batch="B02", date="2026-12-01", to=TO, roles=ROLES)
    assert (core, appendices) == before


# ---------------------------------------------------------------- parse_rows


def test_parse_rows_of_a_rendered_file(bank):
    rows = parse_rows(rendered(bank, roles=("tech-lead",)))
    assert rows[0] == QuestionRow(line=9, qid="Q-01", question="Qual è il cuore del sistema, se dovessi indicarne uno?", to=TO, outcome=PENDING)
    assert rows[-1] == QuestionRow(line=18, qid="Q-T2", question="Quali moduli conosce una persona sola?", to=TO, outcome=PENDING)
    assert [row.line for row in rows] == list(range(9, 19))


def test_parse_rows_on_the_demo_finds_the_eight_rows_with_the_fixture_outcomes():
    rows = parse_rows(demo_text())
    assert [(row.line, row.qid, row.to, row.outcome) for row in rows] == [
        (9, "Q-01", "Neri, Galli", "answered"),
        (10, "Q-02", "Neri", "answered"),
        (11, "Q-03", "Galli", "answered"),
        (12, "Q-04", "Galli", "answered"),
        (13, "Q-05", "Neri, Galli", "asked-no-answer"),
        (14, "Q-06", "Galli", "answered"),
        (15, "Q-07", "Neri", "answered"),
        (16, "Q-08", "Neri", "answered"),
    ]
    assert rows[4].question == "Qual è la parte che nessuno capisce più?"


def test_parse_rows_normalizes_crlf_and_lone_cr(bank):
    text = rendered(bank)
    assert parse_rows(text.replace("\n", "\r\n")) == parse_rows(text)
    assert parse_rows(text.replace("\n", "\r")) == parse_rows(text)
    assert parse_rows("\ufeff" + text) == parse_rows(text)


def test_parse_rows_does_not_depend_on_the_header_wording(bank):
    italian = rendered(bank, language="it")
    english = rendered(bank, language="en")
    assert [(r.line, r.qid, r.to, r.outcome) for r in parse_rows(italian)] == [(r.line, r.qid, r.to, r.outcome) for r in parse_rows(english)]
    # a file without the header, the title or the sentence still yields its rows, with the line numbers of the file
    bare = "\n".join(line for line in italian.split("\n") if line.startswith("| Q-"))
    assert [r.line for r in parse_rows(bare)] == list(range(1, 9))
    assert parse_rows("# nothing here\n\nno table\n") == []


def test_parse_rows_ignores_the_lines_that_are_not_question_rows(bank):
    text = rendered(bank).replace("| id | domanda |", "| id | Q-domanda |") + "| not a row | x |\n| Qx | y | z | w |\n"
    assert len(parse_rows(text)) == 8


def test_parse_rows_returns_new_rows_each_time(bank):
    text = rendered(bank)
    assert parse_rows(text) is not parse_rows(text)


@pytest.mark.parametrize(
    "row",
    [
        "| Q-01 | question | to |",
        "| Q-01 | question | to | answered | extra |",
        "| Q-01 | ques | tion | to | answered |",
        "| Q-01 | question | to | maybe |",
        "| Q-01 | question | to | ANSWERED |",
        "| Q-01 | question | to | answered",
        "| Q-0 1 | question | to | answered |",
    ],
)
def test_parse_rows_rejects_a_malformed_row(row):
    with pytest.raises(QuestionnaireError, match="line 1"):
        parse_rows(row + "\n")


def test_parse_rows_rejects_a_repeated_id():
    text = "| Q-01 | a | x | pending |\n| Q-01 | b | x | pending |\n"
    with pytest.raises(QuestionnaireError, match="Q-01"):
        parse_rows(text)


# ---------------------------------------------------------------- close_outcomes


def test_close_outcomes_writes_outcomes_and_destinations_and_keeps_the_rows(bank):
    text = rendered(bank, roles=("architect",))
    outcomes = {
        "Q-01": Outcome(to="Neri, Galli", outcome="answered"),
        "Q-02": Outcome(to="Neri", outcome="answered"),
        "Q-03": Outcome(to="Galli", outcome="not-asked-no-interlocutor"),
        "Q-04": Outcome(to="Galli", outcome="answered"),
        "Q-05": Outcome(to="Neri, Galli", outcome="asked-no-answer", session="2026-12-02-architetto-neri"),
        "Q-06": Outcome(to="Galli", outcome="answered"),
        "Q-07": Outcome(to="Neri", outcome="answered"),
        "Q-08": Outcome(to="Neri", outcome="answered"),
        "Q-A1": Outcome(to="Neri", outcome="answered"),
        "Q-A2": Outcome(to="Neri", outcome="answered"),
        "Q-A3": Outcome(to="Neri", outcome="answered"),
        "Q-A4": Outcome(to="Neri", outcome="asked-no-answer", session="2026-12-02-architetto-neri"),
    }
    closed = close_outcomes(text, outcomes)
    before, after = text.split("\n"), closed.split("\n")
    assert len(after) == len(before), "closing a questionnaire must not change the number of lines"
    assert [a for a, b in zip(after, before) if a != b] == [line for line in after if line.startswith("| Q-")]
    assert [line for line in after if not line.startswith("| Q-")] == [line for line in before if not line.startswith("| Q-")]
    rows = parse_rows(closed)
    assert [(r.line, r.qid, r.question, r.to, r.outcome) for r in rows] == [
        (old.line, old.qid, old.question, outcomes[old.qid].to, outcomes[old.qid].outcome) for old in parse_rows(text)
    ]
    assert "| pending |" not in closed


def test_close_outcomes_reproduces_the_demo_row_format(bank):
    """The row written by ``close_outcomes`` is the row of the demo B01, character for character."""
    text = rendered(bank, batch="B01", date="2026-11-19", to="Neri, Galli")
    demo_outcomes = {row.qid: Outcome(to=row.to, outcome=row.outcome, session="s" if row.outcome == "asked-no-answer" else None) for row in parse_rows(demo_text())}
    closed = close_outcomes(text, demo_outcomes)
    assert closed.split("\n")[8:16] == demo_text().split("\n")[8:16]


def test_close_outcomes_returns_lf_for_crlf_input(bank):
    text = rendered(bank).replace("\n", "\r\n")
    closed = close_all(text)
    assert "\r" not in closed
    assert closed == close_all(text.replace("\r\n", "\n"))
    assert closed.endswith("\n")


def test_close_outcomes_does_not_touch_the_input(bank):
    text = rendered(bank)
    outcomes = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    snapshot = dict(outcomes)
    close_outcomes(text, outcomes)
    assert outcomes == snapshot
    assert "pending" in text


def test_close_outcomes_rejects_an_unknown_id(bank):
    text = rendered(bank)
    outcomes = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    outcomes["Q-99"] = Outcome(to=TO, outcome="answered")
    with pytest.raises(QuestionnaireError, match="Q-99"):
        close_outcomes(text, outcomes)
    # an appendix row that the file does not carry is unknown too
    outcomes = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    outcomes["Q-A1"] = Outcome(to=TO, outcome="answered")
    with pytest.raises(QuestionnaireError, match="Q-A1"):
        close_outcomes(text, outcomes)


@pytest.mark.parametrize("outcome", ["pending", "maybe", "Answered", "answered ", "", "not-asked"])
def test_close_outcomes_rejects_an_outcome_outside_the_allowed_ones(bank, outcome):
    text = rendered(bank)
    outcomes = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    outcomes["Q-03"] = Outcome(to=TO, outcome=outcome)
    with pytest.raises(QuestionnaireError, match="Q-03"):
        close_outcomes(text, outcomes)


def test_close_outcomes_rejects_a_question_left_pending(bank):
    text = rendered(bank)
    outcomes = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    del outcomes["Q-04"]
    with pytest.raises(QuestionnaireError, match="Q-04"):
        close_outcomes(text, outcomes)
    with pytest.raises(QuestionnaireError):
        close_outcomes(text, {})


def test_close_outcomes_rejects_a_text_without_pending_rows(bank):
    closed = close_all(rendered(bank))
    with pytest.raises(QuestionnaireError, match="pending"):
        close_outcomes(closed, {"Q-01": Outcome(to=TO, outcome="answered")})
    with pytest.raises(QuestionnaireError, match="pending"):
        close_outcomes(demo_text(), {"Q-01": Outcome(to=TO, outcome="answered")})
    with pytest.raises(QuestionnaireError, match="pending"):
        close_outcomes("# no table at all\n", {})


def test_close_outcomes_never_rewrites_a_row_that_already_has_an_outcome(bank):
    text = rendered(bank).replace("| Q-01 | Qual è il cuore del sistema, se dovessi indicarne uno? | Rossi, Bianchi | pending |", "| Q-01 | Qual è il cuore del sistema, se dovessi indicarne uno? | Rossi | answered |")
    outcomes = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    with pytest.raises(QuestionnaireError, match="Q-01"):
        close_outcomes(text, outcomes)
    del outcomes["Q-01"]
    closed = close_outcomes(text, outcomes)
    assert parse_rows(closed)[0].to == "Rossi", "a row that is not pending and not in the mapping is left as it is"


@pytest.mark.parametrize("to", ["Rossi | Bianchi", "Rossi\nBianchi", "Rossi\rBianchi", "", "  "])
def test_close_outcomes_rejects_a_destination_that_would_break_the_table(bank, to):
    text = rendered(bank)
    outcomes = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    outcomes["Q-02"] = Outcome(to=to, outcome="answered")
    with pytest.raises(QuestionnaireError, match="Q-02"):
        close_outcomes(text, outcomes)


def test_close_outcomes_rejects_something_that_is_not_an_outcome(bank):
    text = rendered(bank)
    outcomes = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    outcomes["Q-02"] = ("Rossi", "answered")  # type: ignore[assignment]
    with pytest.raises(QuestionnaireError, match="Q-02"):
        close_outcomes(text, outcomes)


# ---------------------------------------------------------------- gap_items


DEMO_GAP_OUTCOME = Outcome(
    to="Neri, Galli",
    outcome="asked-no-answer",
    session="2026-11-20-architetto-neri",
    scope={"repos": ["of-legacy"]},
)


def test_gap_items_on_the_demo_anchors_q05_on_the_line_of_the_demo_gap_fact(bank):
    core, appendices = bank
    items = gap_items("B01", demo_text(), {"Q-05": DEMO_GAP_OUTCOME}, core, appendices)
    assert items == [
        {
            "key": "gap-b01-q-05",
            "topic": "architecture",
            "status": "gap",
            "outcome": "asked-no-answer",
            "scope": {"repos": ["of-legacy"]},
            "anchor": {"file": "as-is/discovery/questionnaire-B01.md", "locator": "L13"},
            "session": "2026-11-20-architetto-neri",
        }
    ]
    assert "statement" not in items[0], "the statement of a gap is written by propose, never by the item"
    assert validate_document("discovery-items", {"items": items}) == []


def test_gap_items_anchor_is_the_line_that_carries_the_question(bank):
    core, appendices = bank
    (item,) = gap_items("B01", demo_text(), {"Q-05": DEMO_GAP_OUTCOME}, core, appendices)
    line = int(item["anchor"]["locator"][1:])
    assert demo_text().split("\n")[line - 1].startswith("| Q-05 |")


def _closed_with(bank, outcomes: dict[str, Outcome], *, roles=("architect", "tech-lead", "sme", "operations")) -> str:
    text = rendered(bank, roles=roles)
    full = {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}
    full.update(outcomes)
    return close_outcomes(text, full)


def test_gap_items_one_item_per_question_that_is_not_answered_in_file_order(bank):
    core, appendices = bank
    outcomes = {
        "Q-E3": Outcome(to=TO, outcome="not-asked-no-interlocutor"),
        "Q-07": Outcome(to=TO, outcome="asked-no-answer", session="2026-12-02-tecnico-bianchi"),
        "Q-04": Outcome(to=TO, outcome="not-asked-no-interlocutor"),
        "Q-A4": Outcome(to=TO, outcome="asked-no-answer", session="2026-12-02-tecnico-bianchi", scope={"modules": ["ordini"]}),
    }
    closed = _closed_with(bank, outcomes)
    items = gap_items("B02", closed, outcomes, core, appendices)
    assert [item["key"] for item in items] == ["gap-b02-q-04", "gap-b02-q-07", "gap-b02-q-a4", "gap-b02-q-e3"]
    assert [item["topic"] for item in items] == ["risk", "history", "history", "risk"], "topic is the gap_topic of the question"
    assert [item["outcome"] for item in items] == ["not-asked-no-interlocutor", "asked-no-answer", "asked-no-answer", "not-asked-no-interlocutor"]
    assert [item["scope"] for item in items] == [{}, {}, {"modules": ["ordini"]}, {}]
    assert [item.get("session") for item in items] == [None, "2026-12-02-tecnico-bianchi", "2026-12-02-tecnico-bianchi", None]
    assert [item["anchor"]["locator"] for item in items] == ["L12", "L15", "L20", "L28"]
    assert {item["anchor"]["file"] for item in items} == {"as-is/discovery/questionnaire-B02.md"}
    assert all(item["status"] == "gap" and "statement" not in item and "criticality" not in item for item in items)
    assert validate_document("discovery-items", {"items": items}) == []


def test_gap_items_topic_is_never_criticality_and_keys_are_unique(bank):
    core, appendices = bank
    outcomes = {row.qid: Outcome(to=TO, outcome="not-asked-no-interlocutor") for row in parse_rows(rendered(bank, roles=ROLES))}
    closed = close_outcomes(rendered(bank, roles=ROLES), outcomes)
    items = gap_items("B02", closed, outcomes, core, appendices)
    assert len(items) == 20
    assert len({item["key"] for item in items}) == 20
    assert {item["topic"] for item in items} <= {"architecture", "risk", "history"}
    assert validate_document("discovery-items", {"items": items}) == []


def test_gap_items_nothing_to_report_when_everything_is_answered(bank):
    core, appendices = bank
    closed = close_all(rendered(bank))
    assert gap_items("B02", closed, {}, core, appendices) == []
    assert gap_items("B02", closed, {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(closed)}, core, appendices) == []


def test_gap_items_key_follows_the_item_grammar(bank):
    core, appendices = bank
    outcomes = {"Q-A1": Outcome(to=TO, outcome="not-asked-no-interlocutor")}
    closed = _closed_with(bank, outcomes)
    (item,) = gap_items("B02", closed, outcomes, core, appendices)
    assert item["key"] == "gap-b02-q-a1"
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", item["key"])
    assert validate_document("discovery-items", {"items": [item]}) == []


def test_gap_items_asked_no_answer_needs_a_session(bank):
    core, appendices = bank
    for session in (None, "", "   "):
        outcomes = {"Q-05": Outcome(to=TO, outcome="asked-no-answer", session=session)}
        closed = _closed_with(bank, outcomes)
        with pytest.raises(QuestionnaireError, match="Q-05"):
            gap_items("B02", closed, outcomes, core, appendices)


def test_gap_items_not_asked_has_no_session(bank):
    core, appendices = bank
    outcomes = {"Q-05": Outcome(to=TO, outcome="not-asked-no-interlocutor", session="2026-12-02-architetto-neri")}
    closed = _closed_with(bank, outcomes)
    with pytest.raises(QuestionnaireError, match="Q-05"):
        gap_items("B02", closed, outcomes, core, appendices)


def test_gap_items_rejects_a_question_still_pending(bank):
    core, appendices = bank
    with pytest.raises(QuestionnaireError, match="Q-01"):
        gap_items("B02", rendered(bank), {}, core, appendices)


def test_gap_items_rejects_an_outcome_that_differs_from_the_row(bank):
    core, appendices = bank
    closed = _closed_with(bank, {"Q-05": Outcome(to=TO, outcome="asked-no-answer", session="s1")})
    with pytest.raises(QuestionnaireError, match="Q-05"):
        gap_items("B02", closed, {"Q-05": Outcome(to=TO, outcome="not-asked-no-interlocutor")}, core, appendices)
    with pytest.raises(QuestionnaireError, match="Q-05"):
        gap_items("B02", closed, {"Q-05": Outcome(to=TO, outcome="answered")}, core, appendices)
    # an answered row that the mapping calls a gap
    with pytest.raises(QuestionnaireError, match="Q-02"):
        gap_items("B02", closed, {"Q-02": Outcome(to=TO, outcome="asked-no-answer", session="s1")}, core, appendices)


def test_gap_items_rejects_a_gap_row_without_an_outcome_record(bank):
    core, appendices = bank
    closed = _closed_with(bank, {"Q-05": Outcome(to=TO, outcome="asked-no-answer", session="s1")})
    with pytest.raises(QuestionnaireError, match="Q-05"):
        gap_items("B02", closed, {}, core, appendices)


def test_gap_items_rejects_an_unknown_id(bank):
    core, appendices = bank
    closed = close_all(rendered(bank))
    with pytest.raises(QuestionnaireError, match="Q-77"):
        gap_items("B02", closed, {"Q-77": Outcome(to=TO, outcome="answered")}, core, appendices)


def test_gap_items_rejects_a_gap_question_that_is_not_in_the_bank(bank):
    core, appendices = bank
    text = rendered(bank)
    closed = close_outcomes(text, {row.qid: Outcome(to=TO, outcome="answered") for row in parse_rows(text)}).replace(
        "| Q-02 | Cosa non toccheresti mai, e perché? | Rossi, Bianchi | answered |",
        "| Q-02 | Cosa non toccheresti mai, e perché? | Rossi, Bianchi | not-asked-no-interlocutor |",
    )
    without_q02 = tuple(q for q in core if q.id != "Q-02")
    with pytest.raises(QuestionnaireError, match="Q-02"):
        gap_items("B02", closed, {"Q-02": Outcome(to=TO, outcome="not-asked-no-interlocutor")}, without_q02, appendices)


def test_gap_items_validates_the_scope_against_the_schema(bank):
    core, appendices = bank
    outcomes = {"Q-05": Outcome(to=TO, outcome="asked-no-answer", session="s1", scope={"planets": ["mars"]})}
    closed = _closed_with(bank, outcomes)
    with pytest.raises(QuestionnaireError, match="scope"):
        gap_items("B02", closed, outcomes, core, appendices)


@pytest.mark.parametrize("batch", ["", "b02", "B 02", "B02\n"])
def test_gap_items_rejects_a_bad_batch(bank, batch):
    core, appendices = bank
    with pytest.raises(QuestionnaireError):
        gap_items(batch, close_all(rendered(bank)), {}, core, appendices)


def test_gap_items_does_not_share_the_scope_with_the_outcome(bank):
    core, appendices = bank
    scope = {"repos": ["of-legacy"]}
    outcomes = {"Q-05": Outcome(to=TO, outcome="asked-no-answer", session="s1", scope=scope)}
    closed = _closed_with(bank, outcomes)
    (item,) = gap_items("B02", closed, outcomes, core, appendices)
    item["scope"]["repos"].append("changed")
    assert scope == {"repos": ["of-legacy"]}


def test_gap_items_reads_crlf_text(bank):
    core, appendices = bank
    outcomes = {"Q-05": Outcome(to=TO, outcome="asked-no-answer", session="s1")}
    closed = _closed_with(bank, outcomes)
    assert gap_items("B02", closed.replace("\n", "\r\n"), outcomes, core, appendices) == gap_items("B02", closed, outcomes, core, appendices)


def test_outcome_defaults_and_is_frozen():
    outcome = Outcome(to="Neri", outcome="answered")
    assert outcome.session is None and outcome.scope is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        outcome.to = "Galli"  # type: ignore[misc]


def test_question_row_is_a_frozen_value():
    row = QuestionRow(line=9, qid="Q-01", question="q", to="t", outcome="pending")
    assert dataclasses.is_dataclass(row)
    with pytest.raises(dataclasses.FrozenInstanceError):
        row.line = 1  # type: ignore[misc]


def test_module_exposes_what_the_later_tasks_import():
    for name in ("OUTCOMES", "PENDING", "GAP_STATEMENTS", "QuestionnaireError", "Question", "load_bank", "questionnaire_path", "render_core", "QuestionRow", "parse_rows", "Outcome", "close_outcomes", "gap_items"):
        assert hasattr(dq, name), name
    assert issubclass(QuestionnaireError, ValueError)
