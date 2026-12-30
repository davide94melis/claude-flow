"""Plan 03, Task 8 - block 1 of phase 0: the perimeter form, the canonical answers and the perimeter items.

The form is one Markdown table per landscape section (DP03-9). A form filled by hand, or filled in Word and read
back with ``form_from_docx``, becomes the canonical ``answers-<batch>.md`` (R03-46), and each row of an asset
becomes one ``discovery-items`` item anchored on its line of that file. The four assets of the demo landscape
are the model: the items they give must carry exactly the fields of the hand-written landscape (R03-84).
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
import yaml

from sdlc_asis import discovery_answers as da
from sdlc_asis.discovery_answers import (
    FORM_COLUMNS,
    AnswersError,
    FormRow,
    answer_items,
    answers_path,
    form_from_docx,
    item_key,
    parse_form,
    render_answers,
    render_form,
)
from sdlc_asis.discovery_landscape import PERIMETER_SECTIONS
from sdlc_asis.discovery_questionnaire import QuestionnaireError, close_outcomes, parse_rows
from sdlc_asis.discovery_transcript import read_front_matter
from sdlc_asis.docx_text import DocxError
from sdlc_asis.schemas import load_schema, validate_document
from sdlc_asis.spans import normalize_text, span_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO_LANDSCAPE = (
    PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "specs" / "as-is" / "discovery" / "landscape.yaml"
)
BATCH, DATE, TO = "P01", "2026-12-01", "Paolo Neri"
SHA = hashlib.sha256(b"the filled form").hexdigest()
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

# The four assets of the demo landscape, as a person fills them in (the values are those of landscape.yaml).
DEMO_ROWS: dict[str, list[dict[str, str]]] = {
    "repos": [{
        "id": "of-legacy", "url": "../of-legacy", "commit_pin": "11c42e5c51b73770ab26d39bc08ffcb94642c618",
        "language": "java", "owner": "team-ordini-fatturazione", "access": "granted", "probe_allowed": "false",
        "authorization": "accesso-repo-of-legacy#L6", "said": "written",
    }],
    "databases": [{
        "id": "OF_ORA", "engine": "oracle", "env": "produzione", "owner": "team-dba", "access": "pending",
        "blocker": "L'utenza di sola lettura sul catalogo Oracle non è ancora stata rilasciata: la richiesta è aperta presso il DBA.",
        "said": "told",
    }],
    "interfaces": [{
        "id": "IF_FATT_OUT", "kind": "file-exchange", "protocol": "sftp-fixed-width", "direction": "outbound",
        "counterparty": "STUDIO-CONTABILE", "env": "produzione", "owner": "team-ordini-fatturazione",
        "access": "pending", "blocker": "Nessun contatto ancora con lo studio contabile: il tracciato è noto solo dal codice.",
    }],
    "batch": [{
        "id": "JOB_EXPORT_FATTURE", "scheduler": "cron", "declared_cadence": "02:00 ogni notte (dal runbook del 2017)",
        "owner": "team-ordini-fatturazione", "access": "pending", "probe_allowed": "false",
        "blocker": "Il crontab di produzione non è stato ancora letto: la cadenza viene solo dal runbook.",
    }],
}
OUT_OF_SCOPE = [{
    "id": "MAGAZZINO_AS400", "said": "told",
    "reason": "Gestito da un altro fornitore: il cliente ha chiesto di non leggerlo né toccarlo.",
}]
DOMANDE = [
    {
        "id": "Q-P1", "domanda": "Quali vincoli valgono (on-prem, finestre di rilascio, change control)?",
        "risposta": "Solo on-prem; finestre di rilascio il primo sabato del mese.", "said": "told",
    },
    {
        "id": "Q-P2", "domanda": "Chi firma le autorizzazioni di accesso, e per quali asset?",
        "risposta": "Sara Galli firma per i repository, il DBA per i database.", "said": "told",
    },
]


# ---------------------------------------------------------------------------------------------- helpers


def md_row(values: list[str]) -> str:
    return "| " + " | ".join(value.replace("|", "\\|") for value in values) + " |"


def fill(form: str, rows: dict[str, list[dict[str, str]]]) -> str:
    """``form`` (the output of render_form) with the table of each section of ``rows`` replaced by those rows."""
    out: list[str] = []
    section = ""
    skipping = False
    for line in form.split("\n"):
        if skipping and line.startswith("|"):
            continue
        skipping = False
        out.append(line)
        if line.startswith("## "):
            section = line[3:].strip()
        elif line.startswith("|---") and section in rows:
            columns = [cell.strip() for cell in out[-2].strip("|").split("|")]
            out.extend(md_row([row.get(column, "") for column in columns]) for row in rows[section])
            skipping = True
    return "\n".join(out)


def empty_form() -> str:
    return render_form(batch=BATCH, date=DATE, to=TO)


def full_rows() -> dict[str, list[dict[str, str]]]:
    return {**DEMO_ROWS, "out_of_scope": OUT_OF_SCOPE, "domande": DOMANDE}


def filled_form(rows: dict[str, list[dict[str, str]]] | None = None) -> str:
    return fill(empty_form(), full_rows() if rows is None else rows)


def canonical(rows: dict[str, list[dict[str, str]]] | None = None) -> str:
    parsed = parse_form(filled_form(rows))
    return render_answers(parsed, batch=BATCH, role="solution-architect", name="Paolo Neri", date=DATE, source_sha256=SHA)


def full_cells(section: str, values: dict[str, str]) -> dict[str, str]:
    return {**{column: "" for column in FORM_COLUMNS[section]}, **values}


def machine_lines(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith(("## ", "| id", "|---"))]


def line_of(text: str, starts: str) -> int:
    return next(number for number, line in enumerate(text.split("\n"), start=1) if line.startswith(starts))


# ---------------------------------------------------------------------------------------------- the columns


def test_form_columns_are_the_columns_of_the_plan():
    assert FORM_COLUMNS == {
        "repos": ("id", "url", "commit_pin", "language", "owner", "access", "probe_allowed", "blocker", "authorization", "said"),
        "databases": ("id", "engine", "env", "owner", "access", "probe_allowed", "blocker", "authorization", "said"),
        "interfaces": (
            "id", "kind", "protocol", "direction", "counterparty", "env", "owner", "access", "probe_allowed",
            "blocker", "authorization", "said",
        ),
        "batch": ("id", "scheduler", "declared_cadence", "owner", "access", "probe_allowed", "blocker", "authorization", "said"),
        "out_of_scope": ("id", "reason", "said"),
        "domande": ("id", "domanda", "risposta", "said"),
    }
    assert tuple(FORM_COLUMNS) == (*PERIMETER_SECTIONS, "domande")
    assert issubclass(AnswersError, ValueError)


def test_the_asset_columns_are_the_fields_of_the_landscape_schema():
    properties = load_schema("landscape")["properties"]["perimeter"]["properties"]
    for section in ("repos", "databases", "interfaces", "batch"):
        landscape_fields = set(properties[section]["items"]["properties"]) - {"access_evidence"}
        assert set(FORM_COLUMNS[section]) - {"authorization", "said"} == landscape_fields, section
    assert set(FORM_COLUMNS["out_of_scope"]) - {"said"} == set(properties["out_of_scope"]["items"]["properties"]) - {"evidence"}


# ---------------------------------------------------------------------------------------------- render_form


def test_render_form_in_italian_has_the_title_the_sent_line_the_instructions_and_a_table_per_section():
    form = empty_form()
    lines = form.split("\n")

    assert lines[0] == "# Questionario P01: perimetro e accessi"
    assert lines[1] == ""
    assert lines[2] == "Inviato il 2026-12-01 a Paolo Neri."
    assert form.endswith("|\n") and "\r" not in form
    for allowed in ("granted, pending, denied, unknown", "inbound, outbound, bidirectional", "written, read, told, believe", "true, false"):
        assert allowed in form
    assert [line for line in lines if line.startswith("## ")] == [f"## {section}" for section in FORM_COLUMNS]
    for section, columns in FORM_COLUMNS.items():
        at = lines.index(f"## {section}")
        assert lines[at + 1] == "| " + " | ".join(columns) + " |"
        assert lines[at + 2] == "|" + "---|" * len(columns)
    domande = lines.index("## domande")
    assert lines[domande + 3:domande + 5] == [
        "| Q-P1 | Quali vincoli valgono (on-prem, finestre di rilascio, change control)? |  |  |",
        "| Q-P2 | Chi firma le autorizzazioni di accesso, e per quali asset? |  |  |",
    ]


def test_render_form_in_english_pins_the_texts_and_keeps_the_machine_names():
    form = render_form(batch=BATCH, date=DATE, to=TO, language="en")
    lines = form.split("\n")

    assert lines[0] == "# Questionnaire P01: perimeter and access"
    assert lines[2] == "Sent on 2026-12-01 to Paolo Neri."
    domande = lines.index("## domande")
    assert lines[domande + 3:domande + 5] == [
        "| Q-P1 | Which constraints apply (on-prem, release windows, change control)? |  |  |",
        "| Q-P2 | Who signs the access authorizations, and for which assets? |  |  |",
    ]
    assert machine_lines(lines) == machine_lines(empty_form().split("\n"))


def test_render_form_is_stable():
    assert empty_form() == empty_form()
    assert render_form(batch="P02", date=DATE, to=TO, language="en") == render_form(batch="P02", date=DATE, to=TO, language="en")


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"batch": "p01"}, "batch"),
        ({"batch": "P01\n"}, "batch"),
        ({"batch": ""}, "batch"),
        ({"date": "2026-13-01"}, "date"),
        ({"date": "01/12/2026"}, "date"),
        ({"language": "fr"}, "language"),
        ({"to": ""}, "recipients"),
        ({"to": "Neri\nGalli"}, "recipients"),
    ],
)
def test_render_form_refuses_what_would_break_the_file(kwargs, fragment):
    arguments = {"batch": BATCH, "date": DATE, "to": TO, **kwargs}

    with pytest.raises(AnswersError, match=fragment):
        render_form(**arguments)


def test_a_perimeter_form_is_not_a_core_questionnaire():
    """R03-51: a perimeter form has the same file name as a core questionnaire and must be refused as one."""
    form = empty_form()

    with pytest.raises(QuestionnaireError):
        parse_rows(form)
    with pytest.raises(QuestionnaireError):
        close_outcomes(form, {})
    assert form.startswith("# Questionario P01: perimetro e accessi")  # the title is what tells the two apart


def test_the_empty_form_parses_to_its_two_questions():
    rows = parse_form(empty_form())

    assert [(row.section, row.cells["id"], row.cells["risposta"]) for row in rows] == [
        ("domande", "Q-P1", ""),
        ("domande", "Q-P2", ""),
    ]


# ---------------------------------------------------------------------------------------------- parse_form


def test_the_four_demo_assets_of_a_filled_form_are_four_rows_with_their_values():
    text = fill(empty_form(), DEMO_ROWS)

    rows = [row for row in parse_form(text) if row.section != "domande"]

    assert [row.section for row in rows] == ["repos", "databases", "interfaces", "batch"]
    for row in rows:
        (expected,) = DEMO_ROWS[row.section]
        assert row.cells == full_cells(row.section, expected)
        assert tuple(row.cells) == FORM_COLUMNS[row.section]
        assert text.split("\n")[row.line - 1].startswith("| " + expected["id"] + " |")


def test_every_section_is_read_and_each_row_knows_its_line():
    text = filled_form()
    rows = parse_form(text)

    assert [row.section for row in rows] == ["repos", "databases", "interfaces", "batch", "out_of_scope", "domande", "domande"]
    assert rows[4].cells == full_cells("out_of_scope", OUT_OF_SCOPE[0])
    assert rows[5].cells["risposta"].startswith("Solo on-prem") and rows[5].cells["domanda"].startswith("Quali vincoli")
    assert all(isinstance(row, FormRow) for row in rows)


def test_the_order_of_the_columns_is_free_and_the_cells_are_read_by_name():
    text = "\n".join([
        "## repos",
        "| said | access | url | id |",
        "|---|---|---|---|",
        "| told | pending | ../x | x-repo |",
    ])

    (row,) = parse_form(text)

    assert row.cells == full_cells("repos", {"id": "x-repo", "url": "../x", "access": "pending", "said": "told"})


def test_a_header_may_leave_out_the_columns_that_are_not_needed():
    text = "## databases\n| id | access |\n|---|---|\n| D1 | unknown |\n"

    (row,) = parse_form(text)

    assert row.cells == full_cells("databases", {"id": "D1", "access": "unknown"})


def test_a_completely_empty_row_is_ignored():
    text = fill(empty_form(), {"repos": [{}, DEMO_ROWS["repos"][0], {}]})

    assert [row.cells["id"] for row in parse_form(text) if row.section == "repos"] == ["of-legacy"]


def test_a_filled_form_with_windows_line_ends_and_a_byte_order_mark_gives_the_same_rows():
    text = filled_form()
    crlf = "\ufeff" + text.replace("\n", "\r\n")
    lone_cr = text.replace("\n", "\r")

    expected = [(row.section, row.line, row.cells) for row in parse_form(text)]
    assert [(row.section, row.line, row.cells) for row in parse_form(crlf)] == expected
    assert [(row.section, row.line, row.cells) for row in parse_form(lone_cr)] == expected
    assert normalize_text(crlf.encode("utf-8")) == text


def test_front_matter_title_and_prose_before_the_first_section_are_skipped():
    text = "---\nbatch: P01\nrole: architect\n---\n\n# Risposte P01\n\nSome prose | with a pipe.\n\n" + filled_form().split("\n\n", 3)[3]

    assert [row.section for row in parse_form(text)][:2] == ["repos", "databases"]


def test_the_case_of_a_closed_vocabulary_is_ignored_because_word_capitalises_the_first_letter_of_a_cell():
    rows = {"repos": [{**DEMO_ROWS["repos"][0], "access": "Granted", "probe_allowed": "False", "said": "Written"}]}

    (row,) = [row for row in parse_form(fill(empty_form(), rows)) if row.section == "repos"]

    assert (row.cells["access"], row.cells["probe_allowed"], row.cells["said"]) == ("granted", "false", "written")


def test_a_pipe_in_a_cell_is_written_escaped_and_read_back():
    value = "reads A | B, then C"
    text = fill(empty_form(), {"databases": [{"id": "D1", "access": "unknown", "blocker": value}]})

    assert "reads A \\| B, then C" in text
    (row,) = [row for row in parse_form(text) if row.section == "databases"]
    assert row.cells["blocker"] == value


def test_a_row_without_the_closing_pipe_and_a_separator_with_colons_are_read():
    text = "## databases\n| id | access |\n|:--|--:|\n| D1 | pending\n"

    assert parse_form(text)[0].cells["access"] == "pending"


def test_a_granted_asset_with_its_authorization_is_read_in_every_asset_section():
    granted = {"access": "granted", "authorization": "accesso-repo-of-legacy#L6"}
    rows = {
        "repos": [{**DEMO_ROWS["repos"][0]}],
        "databases": [{"id": "D1", **granted}],
        "interfaces": [{"id": "I1", **granted}],
        "batch": [{"id": "B1", **granted}],
    }

    parsed = [row for row in parse_form(fill(empty_form(), rows)) if row.section != "domande"]

    assert [(row.section, row.cells["access"]) for row in parsed] == [(section, "granted") for section in rows]


def test_prose_in_a_section_that_has_no_pipe_is_still_prose():
    text = "## databases\nFill in one row each.\n| id | access |\n|---|---|\n| D1 | pending |\nA note: a \\| b is not a row.\n\nBye\n"

    assert [row.cells["id"] for row in parse_form(text)] == ["D1"]


# ---------------------------------------------------------------------------------------------- parse_form refuses (R03-47)


def repo_with(**changes: str) -> dict[str, list[dict[str, str]]]:
    return {"repos": [{**DEMO_ROWS["repos"][0], **changes}]}


REFUSALS = [
    ("repos", repo_with(access="forse"), "access", "forse"),
    ("repos", repo_with(access=""), "access", "empty"),
    ("repos", repo_with(probe_allowed="maybe"), "probe_allowed", "maybe"),
    ("repos", repo_with(said="rumour"), "said", "rumour"),
    # E3: a cell outside the closed vocabularies is never repeated, so the fragment is the rule that it broke
    ("repos", repo_with(authorization="accesso-repo-of-legacy"), "authorization", "<slug>#L<n>"),
    ("repos", repo_with(authorization="accesso#L0"), "authorization", "<slug>#L<n>"),
    ("repos", repo_with(authorization="../x#L1"), "authorization", "<slug>#L<n>"),
    ("repos", repo_with(authorization="Accesso#L1"), "authorization", "<slug>#L<n>"),
    ("repos", repo_with(authorization="a#L1 b"), "authorization", "<slug>#L<n>"),
    ("repos", repo_with(id=""), "id", "empty"),
    ("repos", repo_with(id="-bad"), "id", "is not an id"),
    ("repos", repo_with(id="two words"), "id", "is not an id"),
    ("repos", repo_with(url=""), "url", "empty"),
    ("repos", repo_with(commit_pin=""), "commit_pin", "granted"),
    ("repos", repo_with(commit_pin="xyz"), "commit_pin", "is not a commit"),
    ("repos", repo_with(commit_pin="ABCDEF1"), "commit_pin", "is not a commit"),
    ("repos", repo_with(access="pending", commit_pin="12345"), "commit_pin", "is not a commit"),
    # F1: a granted asset needs the line that authorizes the access, in every asset section, whatever the case
    ("repos", repo_with(authorization=""), "authorization", "granted asset"),
    ("databases", {"databases": [{"id": "D1", "access": "granted"}]}, "authorization", "granted asset"),
    ("interfaces", {"interfaces": [{"id": "I1", "access": "Granted", "direction": "inbound"}]}, "authorization", "granted asset"),
    ("batch", {"batch": [{"id": "B1", "access": "GRANTED"}]}, "authorization", "granted asset"),
    ("databases", {"databases": [{"id": "D1", "access": ""}]}, "access", "empty"),
    ("interfaces", {"interfaces": [{"id": "I1", "access": "pending", "direction": "in"}]}, "direction", "'in'"),
    ("out_of_scope", {"out_of_scope": [{"id": "X", "reason": ""}]}, "reason", "empty"),
    ("domande", {"domande": [{"id": "", "risposta": "x"}]}, "id", "empty"),
]


@pytest.mark.parametrize(("section", "rows", "column", "fragment"), REFUSALS)
def test_a_row_the_landscape_could_not_take_is_refused_with_section_row_and_column(section, rows, column, fragment):
    text = fill(empty_form(), rows)
    first_row = text.split("\n").index(f"## {section}") + 4  # heading, header and separator, then the row (1-based)

    with pytest.raises(AnswersError) as caught:
        parse_form(text)

    message = str(caught.value)
    assert f"'{section}'" in message and f"line {first_row}" in message and "row 1" in message
    assert f"'{column}'" in message and fragment in message


@pytest.mark.parametrize(
    ("changes", "column", "value"),
    [
        ({"authorization": "mario.rossi@example.org#L1"}, "authorization", "mario.rossi"),
        ({"id": "ghp_abcdefghijklmnopqrstuvwxyz0123456789 x"}, "id", "ghp_abcdef"),
        ({"commit_pin": "ghp_abcdefghijklmnopqrstuvwxyz0123456789"}, "commit_pin", "ghp_abcdef"),
        ({"commit_pin": "Sup3rS3cretValue"}, "commit_pin", "Sup3rS3cret"),
    ],
)
def test_a_refusal_never_repeats_a_cell_that_is_not_of_a_closed_vocabulary(changes, column, value):
    with pytest.raises(AnswersError) as caught:
        parse_form(fill(empty_form(), repo_with(**changes)))

    message = str(caught.value)
    assert f"'{column}'" in message and "'repos'" in message and "row 1" in message
    assert value not in message, message


@pytest.mark.parametrize(("column", "value"), [("access", "forse"), ("probe_allowed", "maybe"), ("said", "rumour")])
def test_a_refusal_repeats_a_cell_of_a_closed_vocabulary_as_ascii(column, value):
    with pytest.raises(AnswersError) as caught:
        parse_form(fill(empty_form(), repo_with(**{column: value})))

    assert f"'{value}' is not one of" in str(caught.value)


def test_a_refusal_truncates_and_escapes_what_it_repeats_of_a_closed_vocabulary():
    pasted = "granted\u202e" + "x" * 200  # a long cell with a bidirectional control character

    with pytest.raises(AnswersError) as caught:
        parse_form(fill(empty_form(), repo_with(access=pasted)))

    message = str(caught.value)
    assert "\u202e" not in message and "x" * 40 not in message  # escaped, and cut at 40 characters of ascii()
    assert "'granted\\u202exxx" in message and "..." in message


@pytest.mark.parametrize(
    ("section", "rows", "column", "detector", "leak"),
    [
        ("repos", repo_with(owner="mario.rossi@example.org"), "owner", "EMAIL", "mario.rossi"),
        ("repos", repo_with(blocker="serve password=Sup3rS3cret!x per entrare"), "blocker", "SECRET", "Sup3rS3cret"),
        ("repos", repo_with(language="IT60X0542811101000000123456"), "language", "IBAN", "IT60X05428"),
        ("databases", {"databases": [{"id": "D1", "access": "pending", "owner": "RSSMRA85T10A562S"}]}, "owner", "CF", "RSSMRA85"),
        ("databases", {"databases": [{"id": "D1", "access": "pending", "env": "4111 1111 1111 1111"}]}, "env", "CARD", "4111"),
        (
            "databases",
            {"databases": [{"id": "D1", "access": "pending", "engine": "token=ghp_abcdefghijklmnopqrstuvwxyz0123456789"}]},
            "engine", "SECRET", "ghp_abcdef",
        ),
        (
            "interfaces",
            {"interfaces": [{"id": "I1", "access": "pending", "direction": "inbound", "counterparty": "a.b@example.org"}]},
            "counterparty", "EMAIL", "a.b@",
        ),
        (
            "interfaces",
            {"interfaces": [{"id": "I1", "access": "pending", "direction": "inbound", "protocol": "api_key=abcdef123456ghij"}]},
            "protocol", "SECRET", "abcdef123456",
        ),
        (
            "batch",
            {"batch": [{"id": "B1", "access": "pending", "declared_cadence": "avvisare mario.rossi@example.org"}]},
            "declared_cadence", "EMAIL", "mario.rossi",
        ),
        (
            "out_of_scope",
            {"out_of_scope": [{"id": "X", "reason": "contatto: mario.rossi@example.org"}]},
            "reason", "EMAIL", "mario.rossi",
        ),
        (
            "domande",
            {"domande": [{"id": "Q-P1", "domanda": "Quali vincoli?", "risposta": "scrivere a IT60X0542811101000000123456"}]},
            "risposta", "IBAN", "IT60X05428",
        ),
    ],
)
def test_a_free_cell_with_personal_data_or_a_secret_is_refused_naming_the_place_and_the_detector(
    section, rows, column, detector, leak
):
    text = fill(empty_form(), rows)
    line = line_of(text, "| " + rows[section][0]["id"])

    with pytest.raises(AnswersError) as caught:
        parse_form(text)

    message = str(caught.value)
    assert f"'{section}'" in message and "row 1" in message and f"line {line}" in message
    assert f"'{column}'" in message and f"{detector}=1" in message and "not repeated" in message
    assert leak not in message, message


@pytest.mark.parametrize(
    ("url", "needle"),
    [
        ("https://mario:tok3n@git.example.org/acme/x.git", "credentials"),
        ("https://tok3n@git.example.org/acme/x.git", "credentials"),
        ("deploy:hunter2@host.example:org/repo.git", "credentials"),  # the scp form with a password (L45)
        ("https://git.example.org/acme/x.git?private_token=abcdef123456", "query string"),
        ("https://git.example.org/acme/x.git#access_token=abcdef123456", "fragment"),
        ("https://git.example.org/token=abcdef123456/x.git", "SECRET=1"),
    ],
)
def test_a_repo_url_is_checked_like_a_census_url_and_never_repeated(url, needle):
    with pytest.raises(AnswersError) as caught:
        parse_form(fill(empty_form(), repo_with(url=url)))

    message = str(caught.value)
    assert "'repos'" in message and "'url'" in message and needle in message
    assert "tok3n" not in message and "hunter2" not in message and "abcdef123456" not in message
    assert "git.example" not in message


@pytest.mark.parametrize("url", ["https://git.example.org/acme/x.git", "../of-legacy", "git@github.com:org/repo.git"])
def test_a_clone_url_a_relative_path_and_the_scp_form_without_a_password_are_accepted_in_the_form(url):
    (row,) = [r for r in parse_form(fill(empty_form(), repo_with(url=url))) if r.section == "repos"]

    assert row.cells["url"] == url


def test_a_phone_like_number_in_a_free_cell_is_accepted():
    # PHONE is not a refusal: a ticket number or a cadence reads like a phone number far more often than not
    text = fill(empty_form(), repo_with(blocker="ticket 02 1234 5678, o il 339 123 4567; riunione il 2026-12-01"))

    (row,) = [r for r in parse_form(text) if r.section == "repos"]

    assert "02 1234 5678" in row.cells["blocker"]


def test_the_instructions_of_the_form_say_that_no_free_column_may_hold_personal_data_or_secrets():
    for language, needles in (
        ("it", ("dati personali", "segreti", "url", "owner", "blocker", "reason", "risposta", "rifiut")),
        ("en", ("personal data", "secrets", "url", "owner", "blocker", "reason", "risposta", "refus")),
    ):
        text = render_form(batch=BATCH, date=DATE, to=TO, language=language)
        instructions = text.split("\n## ")[0]
        for needle in needles:
            assert needle in instructions, (language, needle)


@pytest.mark.parametrize(
    ("text", "fragments"),
    [
        ("## servers\n| id | access |\n|---|---|\n", ("line 1", "unknown section", "servers")),
        ("## repos\n| id | url | colour | access |\n|---|---|---|---|\n", ("'repos'", "line 2", "'colour'", "unknown column")),
        ("## repos\n| url | access |\n|---|---|\n", ("'repos'", "line 2", "'id'", "missing")),
        ("## repos\n| id | url |\n|---|---|\n", ("'repos'", "line 2", "'access'", "missing")),
        ("## out_of_scope\n| id | said |\n|---|---|\n", ("'out_of_scope'", "line 2", "'reason'", "missing")),
        ("## repos\n| id | id | access |\n|---|---|---|\n", ("'repos'", "line 2", "'id'", "twice")),
        ("## databases\n| id | access |\n|---|---|\n| D1 | pending |\n| D1 | pending |\n", ("'databases'", "row 2", "line 5", "'id'", "line 4")),
        ("## databases\n| id | access |\n|---|---|\n| D1 | pending | extra |\n", ("'databases'", "row 1", "line 4", "3 cells", "2 columns")),
        ("## databases\n| id | access |\n|---|---|\n| D1 |\n", ("'databases'", "row 1", "line 4", "1 cell", "2 columns")),
        ("| id | access |\n|---|---|\n| D1 | pending |\n", ("line 1", "'| id | access |'", "before any '## ' section")),
        ("## databases\n| id | access |\n|---|---|\n| D1 | pending |\n\n| id | access |\n| D2 | pending |\n", ("'databases'", "line 6", "second table")),
        # F3: a row typed without its leading pipe is not prose, and is not dropped
        ("## databases\n| id | access |\n|---|---|\n| D1 | pending |\nD2 | pending |\n", ("'databases'", "line 5", "'D2 | pending |'", "without its leading pipe")),
        ("## databases\n| id | access |\n|---|---|\nD1 | pending |\n", ("'databases'", "line 4", "without its leading pipe")),
        ("## databases\nid | access\n--- | ---\nD1 | pending\n", ("'databases'", "line 2", "'id | access'", "without its leading pipe")),
        ("## databases\n| id | access |\n|---|---|\n| D1 | pending |\n  D2 | pending\n", ("'databases'", "line 5", "without its leading pipe")),
        ("## databases\n| id | access |\n|---|---|\n\n## databases\n| id | access |\n", ("'databases'", "line 5", "twice", "line 1")),
        ("---\nbatch: P01\n\n## repos\n", ("front matter", "not closed")),
    ],
)
def test_a_form_with_a_wrong_structure_is_refused_with_the_line(text, fragments):
    with pytest.raises(AnswersError) as caught:
        parse_form(text)

    for fragment in fragments:
        assert fragment in str(caught.value), (fragment, str(caught.value))


_MALFORMED_PERSONAL = [
    # a row before any section, a row without its leading pipe, a section name and a header cell: none is quoted
    ("| mario.rossi@example.org | x |\n## databases\n", ("line 1", "before any '## ' section", "EMAIL=1")),
    (
        "## databases\n| id | access |\n|---|---|\nmario.rossi@example.org | pending |\n",
        ("'databases'", "line 4", "without its leading pipe", "EMAIL=1"),
    ),
    ("## mario.rossi@example.org\n| id | access |\n|---|---|\n", ("line 1", "unknown section", "EMAIL=1")),
    (
        "## databases\n| id | mario.rossi@example.org | access |\n|---|---|---|\n",
        ("'databases'", "header", "line 2", "unknown column", "EMAIL=1"),
    ),
]


@pytest.mark.parametrize(("text", "fragments"), _MALFORMED_PERSONAL)
def test_a_malformed_row_with_personal_data_is_not_quoted(text, fragments):
    with pytest.raises(AnswersError) as caught:
        parse_form(text)

    message = str(caught.value)
    for fragment in fragments:
        assert fragment in message, (fragment, message)
    assert "mario.rossi" not in message and "not repeated" in message, message


def test_a_malformed_row_without_personal_data_keeps_its_excerpt_of_60_characters():
    long_row = "| " + "x" * 80 + " | y |"

    with pytest.raises(AnswersError) as caught:
        parse_form(long_row + "\n")

    message = str(caught.value)
    assert repr(long_row[:60]) in message and "x" * 61 not in message and "not repeated" not in message, message


@pytest.mark.parametrize(
    ("column", "value", "detector", "leak"),
    [
        ("access", "mario.rossi@example.org", "EMAIL", "mario.rossi"),
        ("said", "IT60X0542811101000000123456", "IBAN", "IT60X05428"),
    ],
)
def test_a_vocabulary_cell_with_personal_data_is_not_echoed(column, value, detector, leak):
    text = fill(empty_form(), repo_with(**{column: value}))
    line = line_of(text, "| " + DEMO_ROWS["repos"][0]["id"])

    with pytest.raises(AnswersError) as caught:
        parse_form(text)

    message = str(caught.value)
    assert "'repos'" in message and "row 1" in message and f"line {line}" in message
    assert f"'{column}'" in message and f"{detector}=1" in message and "not repeated" in message
    assert leak not in message, message


@pytest.mark.parametrize(
    ("changes", "column", "detector", "leak"),
    [
        ({"id": "IT60X0542811101000000123456"}, "id", "IBAN", "IT60X05428"),
        ({"id": "RSSMRA85T10A562S"}, "id", "CF", "RSSMRA85"),
        ({"id": "password=Sup3rS3cretx"}, "id", "SECRET", "Sup3rS3cret"),
        ({"authorization": "rssmra85t10a562s"}, "authorization", "CF", "rssmra85"),
        # the refusal is the data, not the other wrong cell, and it does not repeat the id
        ({"id": "RSSMRA85T10A562S", "access": "forse"}, "id", "CF", "RSSMRA85"),
    ],
)
def test_identifier_columns_pass_the_detectors(changes, column, detector, leak):
    with pytest.raises(AnswersError) as caught:
        parse_form(fill(empty_form(), repo_with(**changes)))

    message = str(caught.value)
    assert "'repos'" in message and "row 1" in message and "line " in message
    assert f"'{column}'" in message and f"{detector}=1" in message and "not repeated" in message
    assert leak not in message and ", id " not in message, message


def test_a_commit_pin_in_hexadecimal_is_still_accepted_by_the_identifier_check():
    pin = "0123456789abcdef0123456789abcdef01234567"

    rows = parse_form(fill(empty_form(), repo_with(commit_pin=pin)))

    assert [row.cells["commit_pin"] for row in rows if row.section == "repos"] == [pin]


# ---------------------------------------------------------------------------------------------- render_answers (R03-46)


def test_render_answers_writes_the_fixed_front_matter_and_the_sections_that_have_rows():
    rows = parse_form(fill(empty_form(), {"repos": DEMO_ROWS["repos"], "domande": DOMANDE[:1]}))

    text = render_answers(rows, batch=BATCH, role="solution-architect", name='Paolo "Pino" Neri', date=DATE, source_sha256=SHA)

    pin = DEMO_ROWS["repos"][0]["commit_pin"]
    assert text == (
        "---\n"
        "batch: P01\n"
        "role: solution-architect\n"
        'name: "Paolo \\"Pino\\" Neri"\n'
        "date: 2026-12-01\n"
        "contaminated: []\n"
        f"source_sha256: {SHA}\n"
        "---\n"
        "\n"
        "# Risposte P01: perimetro e accessi\n"
        "\n"
        "## repos\n"
        "| id | url | commit_pin | language | owner | access | probe_allowed | blocker | authorization | said |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
        f"| of-legacy | ../of-legacy | {pin} | java | team-ordini-fatturazione | granted | false |  | accesso-repo-of-legacy#L6 | written |\n"
        "\n"
        "## domande\n"
        "| id | domanda | risposta | said |\n"
        "|---|---|---|---|\n"
        "| Q-P1 | Quali vincoli valgono (on-prem, finestre di rilascio, change control)? | "
        "Solo on-prem; finestre di rilascio il primo sabato del mese. | told |\n"
    )


def test_render_answers_is_stable_and_follows_the_canonical_order_whatever_the_order_of_the_form():
    scrambled = "## repos\n| said | access | url | id |\n|---|---|---|---|\n| told | pending | ../x | x-repo |\n"
    straight = "## repos\n| id | url | access | said |\n|---|---|---|---|\n| x-repo | ../x | pending | told |\n"

    def render(text: str) -> str:
        return render_answers(parse_form(text), batch=BATCH, role="architect", name="Anna Verdi", date=DATE, source_sha256=SHA)

    assert render(scrambled) == render(straight)
    assert render(scrambled) == render(scrambled)
    assert canonical() == canonical()
    assert "\r" not in canonical() and canonical().endswith("|\n")


def test_render_answers_orders_the_sections_and_keeps_the_order_of_the_rows():
    form = "\n".join([
        "## batch", "| id | access |", "|---|---|", "| B2 | pending |", "| B1 | pending |",
        "## repos", "| id | url | access |", "|---|---|---|", "| r1 | u | pending |",
    ])

    text = render_answers(parse_form(form), batch=BATCH, role="architect", name="Anna Verdi", date=DATE, source_sha256=SHA)

    headings = [line for line in text.split("\n") if line.startswith("## ")]
    assert headings == ["## repos", "## batch"]
    assert text.index("| B2 |") < text.index("| B1 |")


def test_the_front_matter_of_the_answers_is_read_by_the_transcript_reader(tmp_path):
    path = tmp_path / "answers-P01.md"
    path.write_bytes(canonical().encode("utf-8"))

    assert read_front_matter(path) == {
        "role": "solution-architect",
        "name": "Paolo Neri",
        "date": "2026-12-01",
        "contaminated": [],
    }


def test_render_answers_without_rows_is_the_front_matter_and_the_title():
    text = render_answers([], batch=BATCH, role="architect", name="Anna Verdi", date=DATE, source_sha256=SHA)

    assert text.split("\n")[-3:] == ["", "# Risposte P01: perimetro e accessi", ""]
    assert answer_items(text, BATCH) == []


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"batch": "p01"}, "batch"),
        ({"role": "Architect"}, "role"),
        ({"role": "no"}, "role"),
        ({"name": "Anna\nVerdi"}, "name"),
        ({"name": "  "}, "name"),
        ({"date": "2026-02-30"}, "date"),
        ({"source_sha256": "abc"}, "source_sha256"),
        ({"source_sha256": SHA.upper()}, "source_sha256"),
    ],
)
def test_render_answers_refuses_a_value_that_would_break_the_front_matter(kwargs, fragment):
    arguments = {"batch": BATCH, "role": "architect", "name": "Anna Verdi", "date": DATE, "source_sha256": SHA, **kwargs}

    with pytest.raises(AnswersError, match=fragment):
        render_answers([], **arguments)


def test_render_answers_refuses_a_row_that_cannot_be_written():
    def one(row: FormRow) -> None:
        render_answers([row], batch=BATCH, role="architect", name="Anna Verdi", date=DATE, source_sha256=SHA)

    with pytest.raises(AnswersError, match="section 'servers'"):
        one(FormRow("servers", 1, {"id": "x"}))
    with pytest.raises(AnswersError, match="'colour'"):
        one(FormRow("repos", 1, {"id": "x", "colour": "red"}))
    with pytest.raises(AnswersError, match=r"'blocker'.*line break"):
        one(FormRow("databases", 7, {"id": "x", "blocker": "two\nlines"}))


# ---------------------------------------------------------------------------------------------- answer_items


def test_four_assets_give_four_valid_perimeter_items_anchored_on_the_canonical_file():
    text = canonical(DEMO_ROWS)

    items = answer_items(text, BATCH)

    assert validate_document("discovery-items", {"items": items}) == []
    assert [item["key"] for item in items] == [
        "p-p01-repos-of-legacy",
        "p-p01-databases-of-ora",
        "p-p01-interfaces-if-fatt-out",
        "p-p01-batch-job-export-fatture",
    ]
    for item in items:
        assert item["topic"] == "perimeter" and "statement" not in item
        assert item["anchor"]["file"] == "as-is/discovery/answers-P01.md"
        quoted = span_text(text, item["anchor"]["locator"])
        assert quoted.startswith("| " + item["asset"]["id"] + " |"), (item["key"], quoted)


def test_the_locators_are_lines_of_the_canonical_file_not_of_the_filled_form():
    filled = filled_form()
    parsed = parse_form(filled)
    text = canonical()

    items = answer_items(text, BATCH)

    assert [item["anchor"]["locator"] for item in items][0] == "L15"  # 8 of front matter, blank, title, blank, ##, header, separator
    assert {row.line for row in parsed} != {int(item["anchor"]["locator"][1:]) for item in items}


def test_an_item_carries_the_fields_that_have_a_value_and_nothing_else():
    items = {item["asset"]["id"]: item for item in answer_items(canonical(), BATCH)}

    repo = items["of-legacy"]
    assert repo["asset"] == {
        "section": "repos", "id": "of-legacy", "url": "../of-legacy",
        "commit_pin": "11c42e5c51b73770ab26d39bc08ffcb94642c618", "language": "java",
        "owner": "team-ordini-fatturazione", "access": "granted", "probe_allowed": False,
    }
    assert repo["said"] == "written"
    assert repo["authorization"] == {"file": "as-is/discovery/authorizations/accesso-repo-of-legacy.md", "locator": "L6"}
    database = items["OF_ORA"]
    assert "authorization" not in database and "authorization" not in database["asset"]
    assert "commit_pin" not in database["asset"] and database["asset"]["probe_allowed"] is False
    assert items["IF_FATT_OUT"]["asset"]["probe_allowed"] is False  # absent in the form: false
    assert "said" not in items["IF_FATT_OUT"]


def test_an_out_of_scope_row_is_an_item_without_access_or_probe_allowed():
    items = {item["asset"]["id"]: item for item in answer_items(canonical(), BATCH)}

    scoped = items["MAGAZZINO_AS400"]

    assert scoped["key"] == "p-p01-out-of-scope-magazzino-as400"
    assert scoped["asset"] == {"section": "out_of_scope", "id": "MAGAZZINO_AS400", "reason": OUT_OF_SCOPE[0]["reason"]}
    assert scoped["said"] == "told"


def test_probe_allowed_true_is_kept():
    rows = {"databases": [{"id": "D1", "access": "pending", "probe_allowed": "true"}]}

    (item,) = answer_items(canonical(rows), BATCH)

    assert item["asset"]["probe_allowed"] is True


def test_the_questions_of_the_form_are_not_items():
    items = answer_items(canonical({"domande": DOMANDE}), BATCH)

    assert items == []


def test_the_items_of_the_demo_assets_carry_the_fields_of_the_hand_written_landscape():
    """R03-84: the form is a projection of the landscape: same fields, no empty string, probe_allowed always there."""
    landscape = yaml.safe_load(DEMO_LANDSCAPE.read_text(encoding="utf-8"))["perimeter"]
    items = answer_items(canonical(), BATCH)

    for item in items:
        section, asset_id = item["asset"]["section"], item["asset"]["id"]
        (written,) = [entry for entry in landscape[section] if entry["id"] == asset_id]
        derived = {"access_evidence", "evidence"}
        assert {key: value for key, value in written.items() if key not in derived} == {
            key: value for key, value in item["asset"].items() if key != "section"
        }, asset_id
    assert {item["asset"]["section"] for item in items} == set(PERIMETER_SECTIONS)


def test_two_rows_with_the_same_key_after_normalisation_are_refused_naming_both():
    rows = {"databases": [{"id": "OF_ORA", "access": "pending"}, {"id": "OF-ORA", "access": "pending"}]}
    text = canonical(rows)

    with pytest.raises(AnswersError) as caught:
        answer_items(text, BATCH)

    message = str(caught.value)
    assert "OF_ORA" in message and "OF-ORA" in message and "p-p01-databases-of-ora" in message
    assert f"line {line_of(text, '| OF_ORA |')}" in message and f"line {line_of(text, '| OF-ORA |')}" in message


def test_answer_items_refuses_text_that_is_not_a_valid_form_and_a_bad_batch():
    with pytest.raises(AnswersError, match="'forse'"):
        answer_items(fill(empty_form(), repo_with(access="forse")), BATCH)
    with pytest.raises(AnswersError, match="batch"):
        answer_items(canonical(), "p01")


def test_the_section_that_has_no_table_gives_no_item_and_no_error():
    rows = {section: rows for section, rows in DEMO_ROWS.items() if section != "repos"}

    items = answer_items(canonical(rows), BATCH)

    assert [item["asset"]["section"] for item in items] == ["databases", "interfaces", "batch"]


# ---------------------------------------------------------------------------------------------- keys and paths


@pytest.mark.parametrize(
    ("parts", "key"),
    [
        (("p", "P01", "repos", "of-legacy"), "p-p01-repos-of-legacy"),
        (("p", "P01", "out_of_scope", "MAGAZZINO_AS400"), "p-p01-out-of-scope-magazzino-as400"),
        (("c", "export", "a.b_c"), "c-export-a-b-c"),
        (("p", "X", "È"), "p-x--"),
        (("p",), "p"),
    ],
)
def test_item_key_lowers_and_replaces_every_character_outside_the_slug_alphabet(parts, key):
    assert item_key(*parts) == key


def test_item_key_refuses_a_key_the_schema_would_refuse():
    with pytest.raises(AnswersError, match="key"):
        item_key("_", "x")
    with pytest.raises(AnswersError, match="key"):
        item_key("", "x")


def test_answers_path_is_the_file_the_anchors_name():
    assert answers_path("P01") == "as-is/discovery/answers-P01.md"
    for bad in ("p01", "P01\n", "", "P 1", "../P01"):
        with pytest.raises(AnswersError, match="batch"):
            answers_path(bad)


# ---------------------------------------------------------------------------------------------- DOCX (Review Focus 4)


def p(text: str = "", style: str | None = None) -> str:
    ppr = '<w:pPr><w:pStyle w:val="' + style + '"/></w:pPr>' if style else ""
    return "<w:p>" + ppr + ("<w:r><w:t>" + escape(text) + "</w:t></w:r>" if text else "") + "</w:p>"


def tc(*paragraphs: str) -> str:
    return "<w:tc>" + "".join(paragraphs) + "</w:tc>"


def tr(*cells: str) -> str:
    return "<w:tr>" + "".join(cells) + "</w:tr>"


def tbl(*rows: str) -> str:
    return "<w:tbl><w:tblPr/><w:tblGrid/>" + "".join(rows) + "</w:tbl>"


def text_row(*values: str) -> str:
    return tr(*(tc(p(value)) for value in values))


def docx_file(tmp_path: Path, body: str, *, styles: str | None = None, name: str = "form.docx") -> Path:
    path = tmp_path / name
    document = '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="' + W_NS + '"><w:body>' + body + "</w:body></w:document>"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document.encode("utf-8"))
        if styles is not None:
            archive.writestr("word/styles.xml", ('<w:styles xmlns:w="' + W_NS + '">' + styles + "</w:styles>").encode("utf-8"))
    return path


def split_cells(line: str) -> list[str]:
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip()[1:-1])]


def body_of(markdown: str) -> str:
    """A DOCX body for a Markdown form: headings, paragraphs and pipe tables (what pandoc would make of it)."""
    out: list[str] = []
    table_rows: list[str] = []

    def close_table() -> None:
        if table_rows:
            out.append(tbl(*table_rows))
            table_rows.clear()

    for line in markdown.split("\n"):
        if line.startswith("|"):
            if not set(line) <= set("|-:"):
                table_rows.append(text_row(*split_cells(line)))
            continue
        close_table()
        if line.startswith("# "):
            out.append(p(line[2:], "Heading1"))
        elif line.startswith("## "):
            out.append(p(line[3:], "Heading2"))
        elif line.strip():
            out.append(p(line))
    close_table()
    return "".join(out)


def semantic(rows: list[FormRow]) -> list[tuple[str, dict[str, str]]]:
    return [(row.section, row.cells) for row in rows]


def test_a_form_filled_in_word_reads_back_to_the_same_rows(tmp_path):
    text = filled_form()
    path = docx_file(tmp_path, body_of(text))

    from_docx = form_from_docx(path)

    assert semantic(parse_form(from_docx)) == semantic(parse_form(text))
    assert from_docx.startswith("# Questionario P01: perimetro e accessi\n\n")  # level 1 stays a title, not a section
    assert "\r" not in from_docx and from_docx.endswith("\n")


def test_a_cell_with_two_paragraphs_is_one_value_with_the_words_joined_by_a_space(tmp_path):
    cell = tc(p("Read-only account on the"), p(""), p("Oracle catalogue"))
    body = (
        p("databases", "Heading2")
        + tbl(text_row("id", "access", "blocker"), tr(tc(p("OF_ORA")), tc(p("pending")), cell))
    )

    (row,) = parse_form(form_from_docx(docx_file(tmp_path, body)))

    assert row.cells["blocker"] == "Read-only account on the Oracle catalogue"


def test_a_tracked_deletion_is_not_in_the_value_and_a_tracked_insertion_is(tmp_path):
    deleted = '<w:del w:id="1" w:author="x" w:date="2026-12-01T00:00:00Z"><w:r><w:delText>granted</w:delText></w:r></w:del>'
    inserted = '<w:ins w:id="2" w:author="x" w:date="2026-12-01T00:00:00Z"><w:r><w:t>pending</w:t></w:r></w:ins>'
    access = tc("<w:p>" + deleted + inserted + "</w:p>")
    body = p("databases", "Heading2") + tbl(text_row("id", "access"), tr(tc(p("OF_ORA")), access))

    (row,) = parse_form(form_from_docx(docx_file(tmp_path, body)))

    assert row.cells["access"] == "pending"
    assert "granted" not in form_from_docx(docx_file(tmp_path, body, name="again.docx"))


def test_a_value_outside_the_enum_names_section_row_and_column(tmp_path):
    body = p("repos", "Heading2") + tbl(
        text_row("id", "url", "access"),
        text_row("of-legacy", "../of-legacy", "pending"),
        text_row("of-other", "../of-other", "forse"),
    )
    text = form_from_docx(docx_file(tmp_path, body))

    with pytest.raises(AnswersError) as caught:
        parse_form(text)

    message = str(caught.value)
    assert "'repos'" in message and "row 2" in message and f"line {line_of(text, '| of-other |')}" in message
    assert "'access'" in message and "'forse'" in message and "of-other" in message


def test_a_missing_repos_table_is_no_row_and_no_error(tmp_path):
    body = p("repos", "Heading2") + p("(none yet)") + p("databases", "Heading2") + tbl(
        text_row("id", "access"), text_row("OF_ORA", "pending")
    )
    rows = parse_form(form_from_docx(docx_file(tmp_path, body)))

    assert [row.section for row in rows] == ["databases"]
    canonical_text = render_answers(rows, batch=BATCH, role="architect", name="Anna Verdi", date=DATE, source_sha256=SHA)
    assert [item["asset"]["section"] for item in answer_items(canonical_text, BATCH)] == ["databases"]
    assert parse_form(form_from_docx(docx_file(tmp_path, p("nothing here"), name="empty.docx"))) == []


def test_a_row_deleted_with_a_tracked_change_is_not_a_row(tmp_path):
    deleted_runs = '<w:del w:id="1" w:author="x" w:date="2026-12-01T00:00:00Z"><w:r><w:delText>ghost</w:delText></w:r></w:del>'
    gone = '<w:tr><w:trPr><w:del w:id="3" w:author="x" w:date="2026-12-01T00:00:00Z"/></w:trPr>' + tc("<w:p>" + deleted_runs + "</w:p>") + tc(p("pending")) + "</w:tr>"
    body = p("databases", "Heading2") + tbl(text_row("id", "access"), gone, text_row("real", "pending"))

    assert [row.cells["id"] for row in parse_form(form_from_docx(docx_file(tmp_path, body)))] == ["real"]


def test_a_heading_with_a_localised_style_is_still_a_section(tmp_path):
    """R03-48(a): Word in Italian writes a style id such as Titolo2; its name in styles.xml is still 'heading 2'."""
    styles = '<w:style w:type="paragraph" w:styleId="Titolo2"><w:name w:val="heading 2"/></w:style>'
    body = p("databases", "Titolo2") + tbl(text_row("id", "access"), text_row("OF_ORA", "pending"))

    (row,) = parse_form(form_from_docx(docx_file(tmp_path, body, styles=styles)))

    assert (row.section, row.cells["id"]) == ("databases", "OF_ORA")


def test_the_level_of_a_heading_tells_a_title_from_a_section(tmp_path):
    table = tbl(text_row("id", "access"), text_row("OF_ORA", "pending"))
    as_heading_1 = p("Questionario P01", "Heading1") + p("databases", "Heading1") + table  # the section named in Heading 1
    as_heading_3 = p("databases", "Heading2") + p("Notes", "Heading3") + table

    text = form_from_docx(docx_file(tmp_path, as_heading_1))
    assert text.startswith("# Questionario P01\n\n## databases\n\n| id | access |")
    assert [row.cells["id"] for row in parse_form(text)] == ["OF_ORA"]
    assert [row.cells["id"] for row in parse_form(form_from_docx(docx_file(tmp_path, as_heading_3, name="h3.docx")))] == ["OF_ORA"]
    with pytest.raises(AnswersError, match="unknown section 'Notes'"):
        parse_form(form_from_docx(docx_file(tmp_path, p("Notes", "Heading2") + table, name="notes.docx")))


def test_a_row_typed_as_a_paragraph_under_the_table_is_refused_not_dropped(tmp_path):
    """F3: a row pasted or typed outside the table is text with a pipe in it; it must not vanish as prose."""
    body = p("databases", "Heading2") + tbl(text_row("id", "access"), text_row("D1", "pending")) + p("D2 | pending")
    text = form_from_docx(docx_file(tmp_path, body))

    with pytest.raises(AnswersError) as caught:
        parse_form(text)

    message = str(caught.value)
    assert "'databases'" in message and f"line {line_of(text, 'D2 | pending')}" in message and "without its leading pipe" in message


def test_a_table_that_no_heading_introduces_is_refused_not_dropped(tmp_path):
    """R03-48(b): the section heading lost its style; the rows must not vanish in silence."""
    body = p("databases") + tbl(text_row("id", "access"), text_row("OF_ORA", "pending"))
    text = form_from_docx(docx_file(tmp_path, body))

    with pytest.raises(AnswersError, match=r"line \d+.*before any '## ' section"):
        parse_form(text)


def test_the_walker_reads_a_form_inside_content_controls_and_hyperlinks(tmp_path):
    """R03-48(c): a Word form built with content controls keeps its sections, tables and values."""
    heading = "<w:sdt><w:sdtContent>" + p("databases", "Heading2") + "</w:sdtContent></w:sdt>"
    link = '<w:p><w:hyperlink><w:r><w:t>pending</w:t></w:r></w:hyperlink></w:p>'
    wrapped = "<w:sdt><w:sdtContent>" + tbl(text_row("id", "access"), tr(tc(p("OF_ORA")), tc(link))) + "</w:sdtContent></w:sdt>"

    (row,) = parse_form(form_from_docx(docx_file(tmp_path, heading + wrapped)))

    assert (row.cells["id"], row.cells["access"]) == ("OF_ORA", "pending")


def test_text_the_reader_cannot_place_is_refused_not_skipped(tmp_path):
    body = p("databases", "Heading2") + "<w:textFrame><w:r><w:t>repos: of-legacy is granted</w:t></w:r></w:textFrame>"

    with pytest.raises(DocxError, match=r"form\.docx.*textFrame"):
        form_from_docx(docx_file(tmp_path, body))


def test_a_pipe_in_a_docx_cell_is_escaped_in_the_text_and_read_back(tmp_path):
    body = p("databases", "Heading2") + tbl(text_row("id", "access", "blocker"), text_row("D1", "pending", "A | B"))

    text = form_from_docx(docx_file(tmp_path, body))

    assert "A \\| B" in text
    assert parse_form(text)[0].cells["blocker"] == "A | B"


def test_an_oversized_archive_a_doctype_and_a_missing_document_are_refused(tmp_path, monkeypatch):
    path = docx_file(tmp_path, p("databases", "Heading2"))
    monkeypatch.setattr("sdlc_asis.docx_text.MAX_ARCHIVE_BYTES", path.stat().st_size - 1)
    with pytest.raises(DocxError, match=r"form\.docx"):
        form_from_docx(path)
    monkeypatch.undo()

    doctype = tmp_path / "doctype.docx"
    with zipfile.ZipFile(doctype, "w") as archive:
        archive.writestr("word/document.xml", b'<!DOCTYPE x [<!ENTITY e "boom">]><w:document xmlns:w="' + W_NS.encode() + b'"/>')
    with pytest.raises(DocxError, match=r"doctype\.docx"):
        form_from_docx(doctype)

    missing = tmp_path / "missing.docx"
    with zipfile.ZipFile(missing, "w") as archive:
        archive.writestr("word/other.xml", b"<x/>")
    with pytest.raises(DocxError, match=r"missing\.docx"):
        form_from_docx(missing)


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc is not installed")
def test_pandoc_turns_the_filled_form_into_a_docx_that_reads_back_to_the_same_rows(tmp_path):
    text = filled_form()
    source = tmp_path / "form.md"
    source.write_bytes(text.encode("utf-8"))
    target = tmp_path / "form.docx"

    subprocess.run(["pandoc", "-f", "gfm", "-t", "docx", "-o", str(target), str(source)], check=True, cwd=tmp_path)

    assert semantic(parse_form(form_from_docx(target))) == semantic(parse_form(text))


# ---------------------------------------------------------------------------------------------- the module itself


def test_the_modules_stay_under_the_size_limit_and_the_helper_is_not_duplicated():
    source = Path(da.__file__).read_text(encoding="utf-8")

    assert len(source.splitlines()) < 800
    assert len(re.findall(r"^def item_key\(", source, flags=re.MULTILINE)) == 1


def test_a_vendor_token_typed_as_an_id_is_refused_without_repeating_it():
    token = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"  # no space: by grammar it is a valid id

    with pytest.raises(AnswersError) as caught:
        parse_form(fill(empty_form(), repo_with(id=token)))

    message = str(caught.value)
    assert "'id'" in message and "SECRET=1" in message and "not repeated" in message
    assert "ghp_" not in message and ", id " not in message, message
