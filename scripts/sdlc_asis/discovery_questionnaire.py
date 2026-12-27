"""The questionnaire of the common core of phase 0 (plan 03: DP03-5, DP03-8).

A questionnaire is one Markdown file per batch, ``as-is/discovery/questionnaire-<batch>.md``. It is generated
with the outcome ``pending`` on every row and committed before the session; :func:`close_outcomes` writes the
outcomes and the recipients in place of ``pending``, once, without changing the number of lines; a closed
batch is immutable (a new round is a new batch). A question that is not ``answered`` becomes an item of
``status: gap`` anchored on its row (:func:`gap_items`); the statement of a gap is never written here: the
code that turns the item into a claim takes it from :data:`GAP_STATEMENTS`.

The bank of questions is ``templates/asis/discovery/questions.json``: the core, and one appendix per role.
The text of the file is in the interaction language (``it`` or ``en``); the outcome tokens stay in English in
both languages, and the rows are found by their ``| Q-`` prefix, never by the wording of the header, so the
parsers do not depend on the language.

Line numbers are those of the LF-normalized file (CRLF and lone CR turn into LF), the same as the ``L<n>``
locators of the evidence: row ``Q-01`` of a generated file is on line 9, so ``Q-05`` is on ``L13``.
"""
from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date as _date
from pathlib import Path

from .schemas import validate_document

OUTCOMES: tuple[str, ...] = ("answered", "asked-no-answer", "not-asked-no-interlocutor")
PENDING = "pending"
ANSWERED = OUTCOMES[0]
ROLES: tuple[str, ...] = ("architect", "tech-lead", "sme", "operations")
GAP_TOPICS: tuple[str, ...] = ("architecture", "risk", "history")

# The statements of the gap claims, word for word (DP03-5): the spec's sentence for each outcome.
GAP_STATEMENTS: dict[str, str] = {
    "asked-no-answer": "questa domanda è stata posta e nessuno ha saputo rispondere",
    "not-asked-no-interlocutor": "questa domanda non è stata posta: nessun interlocutore disponibile",
}

BANK_PATH = ("discovery", "questions.json")
QUESTIONNAIRE_PREFIX = "as-is/discovery/questionnaire-"
_BATCH = re.compile(r"[A-Z][A-Z0-9]*")
_QID = re.compile(r"Q-[A-Z0-9]+")
_ROW_PREFIX = "| Q-"
_CELLS = 4
_BANK_KEYS = {"core", "appendices"}
_QUESTION_KEYS = {"id", "it", "en", "gap_topic", "minutes"}

# The fixed lines of the file, per language. ``{minutes}``, ``{date}``, ``{to}`` and ``{batch}`` are filled in;
# the outcome tokens are the same in every language.
_ALLOWED = ", ".join(OUTCOMES)
_LAYOUT: dict[str, dict[str, str]] = {
    "it": {
        "title": "# Questionario {batch}: nucleo comune",
        "sent": "Inviato il {date} a {to}. Tempo stimato: {minutes} minuti.",
        "allowed": f"Esiti ammessi: {_ALLOWED}.",
        "header": "| id | domanda | a chi | esito |",
    },
    "en": {
        "title": "# Questionnaire {batch}: common core",
        "sent": "Sent on {date} to {to}. Estimated time: {minutes} minutes.",
        "allowed": f"Allowed outcomes: {_ALLOWED}.",
        "header": "| id | question | to | outcome |",
    },
}
_SEPARATOR = "|---|---|---|---|"


class QuestionnaireError(ValueError):
    """The bank, a questionnaire file or an outcome is not valid."""


@dataclass(frozen=True)
class Question:
    """One question of the bank: its id, the text in each language, the topic of its gap and its minutes."""

    id: str
    it: str
    en: str
    gap_topic: str
    minutes: int


@dataclass(frozen=True)
class QuestionRow:
    """One row of a questionnaire file: its 1-based line, the id, the question, the recipients and the outcome."""

    line: int
    qid: str
    question: str
    to: str
    outcome: str


@dataclass(frozen=True)
class Outcome:
    """What happened to a question: who it was sent to, the outcome, and what a gap item needs.

    ``session`` is the slug of the interview in which the question was put without answer (required for
    ``asked-no-answer``, forbidden otherwise); ``scope`` is the scope of the gap item.
    """

    to: str
    outcome: str
    session: str | None = None
    scope: dict | None = None


# ---------------------------------------------------------------------------------------------- the bank


def _check_question(raw: object, where: str) -> Question:
    if not isinstance(raw, dict):
        raise QuestionnaireError(f"{where}: a question must be an object")
    if set(raw) != _QUESTION_KEYS:
        raise QuestionnaireError(f"{where}: a question has exactly the keys {', '.join(sorted(_QUESTION_KEYS))}")
    qid = raw["id"]
    if not isinstance(qid, str) or _QID.fullmatch(qid) is None:
        raise QuestionnaireError(f"{where}: invalid question id {qid!r}: expected Q- and capital letters or digits")
    for language in ("it", "en"):
        _check_cell(raw[language], f"the {language} text of {qid}")
    if raw["gap_topic"] not in GAP_TOPICS:
        raise QuestionnaireError(f"{qid}: gap_topic must be one of {', '.join(GAP_TOPICS)}")
    minutes = raw["minutes"]
    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1:
        raise QuestionnaireError(f"{qid}: minutes must be a positive integer")
    return Question(id=qid, it=raw["it"], en=raw["en"], gap_topic=raw["gap_topic"], minutes=minutes)


def _questions(raw: object, where: str, seen: set[str], *, may_be_empty: bool) -> tuple[Question, ...]:
    if not isinstance(raw, list) or (not raw and not may_be_empty):
        raise QuestionnaireError(f"{where}: expected a non-empty list of questions")
    questions = tuple(_check_question(item, f"{where}[{index}]") for index, item in enumerate(raw))
    for question in questions:
        if question.id in seen:
            raise QuestionnaireError(f"{where}: the question id {question.id} is repeated")
        seen.add(question.id)
    return questions


def load_bank(templates_dir: Path | str) -> tuple[tuple[Question, ...], dict[str, tuple[Question, ...]]]:
    """Read ``<templates_dir>/discovery/questions.json``: the core and the appendix of each role.

    ``templates_dir`` is the ``templates/asis`` folder (callers pass ``schemas.SCHEMAS_DIR``).

    Raises:
        QuestionnaireError: the file is missing, is not JSON, or does not have the shape of the bank.
    """
    path = Path(templates_dir).joinpath(*BANK_PATH)
    try:
        document = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise QuestionnaireError(f"cannot read the question bank {path.name} in {path.parent}: {exc}") from exc
    if not isinstance(document, dict) or set(document) != _BANK_KEYS:
        raise QuestionnaireError(f"{path.name}: expected an object with the keys {', '.join(sorted(_BANK_KEYS))}")
    appendices_raw = document["appendices"]
    if not isinstance(appendices_raw, dict) or list(appendices_raw) != list(ROLES):
        raise QuestionnaireError(f"{path.name}: appendices must have exactly the roles {', '.join(ROLES)}, in this order")
    seen: set[str] = set()
    core = _questions(document["core"], "core", seen, may_be_empty=False)
    appendices = {role: _questions(appendices_raw[role], role, seen, may_be_empty=True) for role in ROLES}
    return core, appendices


# ------------------------------------------------------------------------------------------------ the file


def questionnaire_path(batch: str) -> str:
    """The path of the questionnaire of ``batch``, relative to the folder that holds ``as-is/`` (the form of an anchor).

    Raises:
        QuestionnaireError: ``batch`` is not a capital letter followed by capital letters or digits.
    """
    if not isinstance(batch, str) or _BATCH.fullmatch(batch) is None:
        raise QuestionnaireError(f"invalid batch {batch!r}: expected a capital letter followed by capital letters or digits")
    return f"{QUESTIONNAIRE_PREFIX}{batch}.md"


def _check_cell(value: object, what: str) -> str:
    """``value`` if it can sit in a cell of the table: one line, no pipe, no space around it, not empty."""
    if not isinstance(value, str):
        raise QuestionnaireError(f"{what} must be a string")
    if any(char in value for char in "|\r\n"):
        raise QuestionnaireError(f"{what} must not contain a pipe or a line break: {value!r}")
    if not value or value != value.strip():
        raise QuestionnaireError(f"{what} must not be empty or have spaces around it: {value!r}")
    return value


def _check_date(value: str) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise QuestionnaireError(f"invalid date {value!r}: expected YYYY-MM-DD")
    try:
        _date.fromisoformat(value)
    except ValueError as exc:
        raise QuestionnaireError(f"invalid date {value!r}: {exc}") from exc
    return value


def _row_line(qid: str, question: str, to: str, outcome: str) -> str:
    return f"| {qid} | {question} | {to} | {outcome} |"


def render_core(
    core: Sequence[Question],
    appendices: Mapping[str, Sequence[Question]],
    *,
    batch: str,
    date: str,
    to: str,
    roles: Sequence[str] = (),
    language: str = "it",
) -> str:
    """The questionnaire of ``batch``: the core, then the appendix of each role in ``roles``, every row ``pending``.

    The estimated time is the sum of the minutes of the questions in the file. The text ends with one line feed.

    Raises:
        QuestionnaireError: unknown ``language``, bad ``batch`` or ``date``, a ``to`` that would break the table
            (empty, with a pipe or a line break), an unknown or repeated role, or a question with a pipe or a
            line break in its text.
    """
    layout = _LAYOUT.get(language) if isinstance(language, str) else None
    if layout is None:
        raise QuestionnaireError(f"unknown language {language!r}: expected one of {', '.join(_LAYOUT)}")
    questionnaire_path(batch)
    _check_date(date)
    _check_cell(to, "the recipients ('to')")
    chosen: list[Question] = list(core)
    seen_roles: set[str] = set()
    for role in roles:
        if role in seen_roles:
            raise QuestionnaireError(f"the role {role} is given twice")
        if role not in appendices:
            raise QuestionnaireError(f"unknown role {role!r}: expected one of {', '.join(appendices)}")
        seen_roles.add(role)
        chosen.extend(appendices[role])
    lines = [
        layout["title"].format(batch=batch),
        "",
        layout["sent"].format(date=date, to=to, minutes=sum(question.minutes for question in chosen)),
        "",
        layout["allowed"],
        "",
        layout["header"],
        _SEPARATOR,
    ]
    for question in chosen:
        text = _check_cell(getattr(question, language), f"the {language} text of {question.id}")
        lines.append(_row_line(question.id, text, to, PENDING))
    return "\n".join(lines) + "\n"


def _normalize(text: str) -> str:
    """LF line ends and no BOM: the text the locators of the evidence count lines in."""
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_rows(text: str) -> list[QuestionRow]:
    """The question rows of a questionnaire: the lines that start with ``| Q-``, nothing else.

    The title, the sentences and the header are not read, so the result does not depend on the language of
    the file. ``QuestionRow.line`` is the 1-based line of the LF-normalized text.

    Raises:
        QuestionnaireError: a row does not have four cells, has an invalid id or an outcome that is neither
            ``pending`` nor one of :data:`OUTCOMES`, or an id appears twice.
    """
    rows: list[QuestionRow] = []
    seen: set[str] = set()
    for number, line in enumerate(_normalize(text).split("\n"), start=1):
        if not line.startswith(_ROW_PREFIX):
            continue
        cells = [cell.strip() for cell in line.rstrip().removeprefix("|").removesuffix("|").split("|")]
        if not line.rstrip().endswith("|") or len(cells) != _CELLS:
            raise QuestionnaireError(f"line {number}: a question row has four cells between pipes: {line!r}")
        qid, question, to, outcome = cells
        if _QID.fullmatch(qid) is None:
            raise QuestionnaireError(f"line {number}: invalid question id {qid!r}")
        if outcome != PENDING and outcome not in OUTCOMES:
            raise QuestionnaireError(f"line {number}: unknown outcome {outcome!r} for {qid}")
        if qid in seen:
            raise QuestionnaireError(f"line {number}: the question {qid} appears twice")
        seen.add(qid)
        rows.append(QuestionRow(line=number, qid=qid, question=question, to=to, outcome=outcome))
    return rows


def close_outcomes(text: str, outcomes: Mapping[str, Outcome]) -> str:
    """The questionnaire with the outcome and the recipients of each question in place of ``pending``.

    Only the question rows change, in place: the number of lines is the same, and the result has LF line
    ends whatever the input had. A row that is already closed is never rewritten (a closed batch is
    immutable).

    Raises:
        QuestionnaireError: the text has no ``pending`` row, an id is not in the file or already has an
            outcome, an outcome is not one of :data:`OUTCOMES`, a ``to`` would break the table, or a ``pending``
            row is left without an outcome.
    """
    normalized = _normalize(text)
    rows = {row.qid: row for row in parse_rows(normalized)}
    pending = {qid for qid, row in rows.items() if row.outcome == PENDING}
    if not pending:
        raise QuestionnaireError("the questionnaire has no pending row: a closed batch is immutable, open a new batch")
    for qid, outcome in outcomes.items():
        if qid not in rows:
            raise QuestionnaireError(f"unknown question {qid!r}: it is not a row of this questionnaire")
        if rows[qid].outcome != PENDING:
            raise QuestionnaireError(f"{qid} already has the outcome {rows[qid].outcome}: a closed row is immutable")
        if not isinstance(outcome, Outcome):
            raise QuestionnaireError(f"{qid}: expected an Outcome, got {type(outcome).__name__}")
        if outcome.outcome not in OUTCOMES:
            raise QuestionnaireError(f"{qid}: outcome {outcome.outcome!r} is not one of {', '.join(OUTCOMES)}")
        _check_cell(outcome.to, f"the recipients ('to') of {qid}")
    left = sorted(pending - set(outcomes))
    if left:
        raise QuestionnaireError(f"no outcome for: {', '.join(left)}; every pending question needs one")
    lines = normalized.split("\n")
    for qid, outcome in outcomes.items():
        row = rows[qid]
        lines[row.line - 1] = _row_line(qid, row.question, outcome.to, outcome.outcome)
    return "\n".join(lines)


def _bank_by_id(core: Sequence[Question], appendices: Mapping[str, Sequence[Question]]) -> dict[str, Question]:
    bank = {question.id: question for question in core}
    for questions in appendices.values():
        bank.update((question.id, question) for question in questions)
    return bank


def _check_recorded(row: QuestionRow, recorded: Outcome | None) -> None:
    """A row that is a gap needs its record; a record, when given, must say what the row says."""
    if recorded is not None and recorded.outcome != row.outcome:
        raise QuestionnaireError(f"{row.qid}: the file says {row.outcome} but the outcome record says {recorded.outcome!r}")
    if row.outcome != ANSWERED and recorded is None:
        raise QuestionnaireError(f"{row.qid}: the outcome is {row.outcome} and there is no outcome record for it")


def _gap_item(batch: str, row: QuestionRow, recorded: Outcome, question: Question) -> dict:
    session = recorded.session
    if row.outcome == "asked-no-answer":
        if not isinstance(session, str) or not session.strip():
            raise QuestionnaireError(f"{row.qid}: asked-no-answer needs the session of the interview where it was asked")
    elif session is not None:
        raise QuestionnaireError(f"{row.qid}: {row.outcome} was not asked in any session, so it has no session")
    item: dict = {
        "key": f"gap-{batch}-{row.qid}".lower(),
        "topic": question.gap_topic,
        "status": "gap",
        "outcome": row.outcome,
        "scope": copy.deepcopy(dict(recorded.scope)) if recorded.scope else {},
        "anchor": {"file": questionnaire_path(batch), "locator": f"L{row.line}"},
    }
    if session is not None:
        item["session"] = session
    return item


def gap_items(
    batch: str,
    closed_text: str,
    outcomes: Mapping[str, Outcome],
    core: Sequence[Question],
    appendices: Mapping[str, Sequence[Question]],
) -> list[dict]:
    """One ``gap`` item for each question of the closed questionnaire that is not ``answered``, in file order.

    The key is ``gap-<batch>-<question id>`` in lower case; the topic is the ``gap_topic`` of the question
    (never ``criticality``); the anchor is the line of the question in ``closed_text``; the scope is the one of
    the :class:`Outcome`, or empty; ``asked-no-answer`` carries the ``session``. There is no statement: it is
    written from :data:`GAP_STATEMENTS` by the code that turns the item into a claim. ``outcomes`` may leave
    out the answered questions; for the others it must say what the file says. The items are checked against
    the ``discovery-items`` schema.

    Raises:
        QuestionnaireError: the batch is invalid, a row is still ``pending``, an id of ``outcomes`` is not a
            row of the file, a record contradicts its row or is missing, ``asked-no-answer`` has no session,
            another gap has one, a gap question is not in the bank, or the items are not valid.
    """
    questionnaire_path(batch)
    rows = parse_rows(closed_text)
    by_id = {row.qid: row for row in rows}
    for qid in outcomes:
        if qid not in by_id:
            raise QuestionnaireError(f"unknown question {qid!r}: it is not a row of the questionnaire of batch {batch}")
    bank = _bank_by_id(core, appendices)
    items: list[dict] = []
    for row in rows:
        if row.outcome == PENDING:
            raise QuestionnaireError(f"{row.qid} is still pending: close the questionnaire before listing its gaps")
        recorded = outcomes.get(row.qid)
        _check_recorded(row, recorded)
        if row.outcome == ANSWERED:
            continue
        question = bank.get(row.qid)
        if question is None:
            raise QuestionnaireError(f"{row.qid} is not a question of the bank: its gap has no topic")
        items.append(_gap_item(batch, row, recorded, question))
    errors = validate_document("discovery-items", {"items": items})
    if errors:
        raise QuestionnaireError("the gap items are not valid: " + "; ".join(errors))
    return items
