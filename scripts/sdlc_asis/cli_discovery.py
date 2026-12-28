"""The commands of phase 0 (discovery): twelve ``discovery-*`` commands, in the order of the phase.

    python plugins/sdlc-suite/scripts/sdlc-asis.py <command> <project_root> ...

Every command takes the ``project_root`` first. Only ``discovery-questionnaire`` and ``discovery-gate`` read a
``.sdlc-local.json`` (``--sdlc-local``); none reads the checkouts. Exit status: 0 done; 1 refused, with
``error: <reason>`` on stderr and no file written (``discovery-propose`` is the one command that deletes a file, see
below); 2 wrong arguments or a ``project_root`` that is not a directory. The text on stdout is read line by line
(``splitlines``): on Windows a pipe carries CRLF.

* ``discovery-questionnaire --batch B --block {core,perimeter} --date D --to TEXT [--roles R,R] [--language {it,en}]``
  writes ``as-is/discovery/questionnaire-<B>.md`` (never over a file that exists). The language defaults to
  ``interaction_language``; anything but ``it`` or ``en`` is refused naming that key. A perimeter form needs a batch
  that starts with ``P``.
* ``discovery-session-open --role R --name N --date D [--contaminated A,A|*]`` prints the session id.
* ``discovery-session-append --session S (--question TEXT | --question-file PATH) (--answer TEXT | --answer-file PATH)
  [--speaker X]`` appends one turn and prints ``{"question": "L<n>", "answer": "L<m>", "redactions": {...}}``. A
  ``PATH`` is a file, or ``-`` for stdin (not for both texts): the text of an interviewee never goes through the
  command line of a shell, so the skill writes it to a file; ``--question``/``--answer`` are for short texts, in the
  ``--question=TEXT`` spelling.
* ``discovery-session-close --session S --minutes N`` closes the session: nothing can be appended after it.
* ``discovery-outcomes --batch B --outcomes FILE.json`` closes the questionnaire of a core batch with the outcome of
  each pending question and writes the gap items to ``as-is/.work/discovery/items-gaps-<B>.json``. FILE is
  ``{"Q-01": {"to": "Neri", "outcome": "answered"}, "Q-05": {"to": "Neri", "outcome": "asked-no-answer",
  "session": "<session>", "scope": {...}}}``. It refuses a perimeter form and a questionnaire that a fact already
  cites, and checks everything before the first write.
* ``discovery-answers --batch P.. (--docx FILE | --md FILE) --role R --name N --date D`` reads the filled perimeter form
  and writes ``as-is/discovery/answers-<B>.md`` (never over a file that exists) and
  ``as-is/.work/discovery/items-answers-<B>.json``. ``source_sha256`` is the digest of the UTF-8 bytes of the form
  after the line ends are normalized (``--md``) or of the raw bytes of the file (``--docx``).
* ``discovery-source --kind {legacy,authorization} --slug S --title T --date D --file FILE`` stores the redacted text
  of a document under ``as-is/discovery/``; it prints the redactions made and, for a legacy document, the absolute
  path of the payload the model reads. The file must be UTF-8: no other encoding is guessed.
* ``discovery-census --source S --export FILE --date D`` stores the census of the repos of the client (the output of
  ``gh api``, a list, pages one after the other or one object per line) as ``sources/census-<S>.md`` and writes the
  perimeter items to ``as-is/.work/discovery/items-census-<S>.json``; names that are not valid asset ids are skipped
  and listed on stderr as ``skipped <name>: not a valid asset id``.
* ``discovery-conflicts [--items FILE]...`` prints, as JSON, the pairs of claims or items that may contradict each
  other (new items by their key, claims of the ledger by their id).
* ``discovery-propose [--items FILE]...`` writes ``as-is/.work/discovery/proposals.json`` from the items and prints a
  line per proposal and per item skipped. ``--items`` is repeated, one file per flag, and the order of the flags is
  the order of the items; without it the files ``as-is/.work/discovery/items-*.json`` are read in name order. When the
  plan is empty or the items are wrong, a proposals file left by an earlier run is deleted (it would no longer match
  them) and the command says so.
* ``discovery-render`` writes the landscape, the assessments and the risks of the claims (what ``apply`` does after a
  proposals file of this phase).
* ``discovery-gate [--sdlc-local PATH]`` is the gate of the phase: ``OK`` and 0, or the violations and 1. It needs a
  landscape that is not stale and an ``asis_repos`` that names its repos; when that key is missing or diverges it
  prints the line to add to ``.sdlc-local.json``. The violations and that line are on stdout; a closed gate also
  writes ``error: the perimeter gate is closed: <N> violation(s)`` on stderr, like every command that exits 1.

``RENDERERS`` registers ``render_discovery`` for the phase ``discovery``: ``apply`` runs it after the proposals file of
this phase, whatever was accepted.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from .cli_registry import Handler, Renderer
from .cliutil import EXIT_OK, EXIT_REFUSED, date_arg, not_a_directory, one_line
from .config import SDLC_LOCAL_NAME, interaction_language, read_sdlc_local
from .discovery_answers import (
    AnswersError, answer_items, answers_path, form_from_docx, parse_form, render_answers, render_form,
)
from .discovery_conflicts import conflict_candidates
from .discovery_propose import PROPOSALS_PATH, ProposeError, build_proposals, propose
from .discovery_questionnaire import (
    OUTCOMES, Outcome, QuestionnaireError, close_outcomes, gap_items, load_bank, questionnaire_path, render_core,
)
from .discovery_render import render_discovery
from .discovery_sources import (
    WORK_DIR, SourceError, census_items, load_census_export, normalize_census, render_census, store_census,
    store_document,
)
from .discovery_transcript import TranscriptError, append_turn, close_session, open_session
from .docx_text import DocxError
from .ledger import project_last_rev, read_jsonl
from .rules import (
    CLAIMS_PATH, EVIDENCE_PATH, LANDSCAPE_PATH, REPO_SET_DIVERGENCE, Violation, check_project_report,
)
from .scan import ScanRefused
from .schemas import SCHEMAS_DIR
from .spans import normalize_text
from .writer import _read_landscape

LANGUAGES = ("it", "en")
PERIMETER_PREFIX = "P"
STDIN = "-"
_ASIS_REPOS_MISSING = "ASIS_REPOS_MISSING"
_OUTCOME_KEYS = frozenset({"to", "outcome", "session", "scope"})
_ASKED_NO_ANSWER = OUTCOMES[1]
_RECORD_FIELDS = ("kind", "status", "scope", "declared_by", "conflict_group")  # what a candidate pair is made of


class CliRefused(Exception):
    """The command line itself refuses: an input file, an option, an unsupported setting."""


# What a command turns into ``error: <reason>`` and exit 1. A ``ValueError`` of ``read_sdlc_local`` is converted where
# it is read; an error that is none of these is a bug and shows its traceback.
_REFUSALS = (
    CliRefused, QuestionnaireError, AnswersError, TranscriptError, SourceError, ProposeError, DocxError, ScanRefused,
    OSError, UnicodeError,
)

_Body = Callable[[argparse.Namespace, Path], int]


def _command(body: _Body) -> Handler:
    """The handler of a command: it checks the project root and turns a refusal into ``error:`` and exit 1."""

    @functools.wraps(body)
    def run(args: argparse.Namespace) -> int:
        root = Path(args.project_root)
        if not root.is_dir():
            return not_a_directory(args.project_root)
        try:
            return body(args, root)
        except _REFUSALS as exc:
            print(f"error: {one_line(str(exc)) or type(exc).__name__}", file=sys.stderr)
            return EXIT_REFUSED

    return run


# ------------------------------------------------------------------------------------------------ small helpers


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _csv(value: str | None) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()] if value else []


def _decode(data: bytes, what: str) -> str:
    """UTF-8 text without a BOM; any other encoding is refused, never guessed (R03-59)."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CliRefused(f"{what} is not valid UTF-8: re-save the file as UTF-8") from None


def _read_json(data: bytes, what: str) -> object:
    try:
        return json.loads(_decode(data, what))
    except (ValueError, RecursionError) as exc:  # a JSON syntax error; the decode refusal is a CliRefused
        raise CliRefused(f"{what} is not valid JSON: {exc}") from exc


def _json_text(document: object) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def _write_new(root: Path, rel: str, text: str, why: str) -> None:
    """Create ``rel`` with ``text`` (UTF-8, LF); a file that exists is refused with ``why``."""
    data = text.encode("utf-8")  # first: a lone surrogate must not leave an empty file behind
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise CliRefused(f"{rel} already exists: {why}") from None


def _write_replace(root: Path, rel: str, text: str) -> None:
    data = text.encode("utf-8")
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _items_rel(name: str) -> str:
    return f"{WORK_DIR}/items-{name}.json"


def _is_perimeter_batch(batch: str) -> bool:
    return batch.startswith(PERIMETER_PREFIX)


def _perimeter_batch(batch: str) -> str:
    if not _is_perimeter_batch(batch):
        raise CliRefused(f"the batch of a perimeter form starts with {PERIMETER_PREFIX} (for example P01), not {batch!r}")
    return batch


def _locate(root: Path, value: str) -> Path:
    """An absolute path as it is; a relative one under the project root if the file is there, else as given."""
    path = Path(value)
    if path.is_absolute():
        return path
    inside = root / path
    return inside if inside.is_file() else path


def _item_paths(root: Path, values: list[str] | None) -> list[Path] | None:
    return None if not values else [_locate(root, value) for value in values]


def _redactions(counts: dict[str, int]) -> str:
    return "redacted: " + (", ".join(f"{kind}={count}" for kind, count in sorted(counts.items())) or "none")


def _local_settings(path: str | None, root: Path) -> dict[str, str]:
    try:
        return read_sdlc_local(root, Path(path) if path else None)
    except ValueError as exc:
        raise CliRefused(str(exc)) from exc


# ------------------------------------------------------------------------------------- questionnaire and sessions


def _language(args: argparse.Namespace, root: Path) -> str:
    settings = _local_settings(args.sdlc_local, root)
    try:
        configured = interaction_language(settings)
    except ValueError as exc:
        raise CliRefused(str(exc)) from exc
    language = configured if args.language is None else args.language
    if language not in LANGUAGES:
        raise CliRefused(
            f"language {language!r} is not supported: expected one of {', '.join(LANGUAGES)} "
            "(the default comes from interaction_language in .sdlc-local.json)"
        )
    return language


@_command
def _questionnaire(args: argparse.Namespace, root: Path) -> int:
    language = _language(args, root)
    rel = questionnaire_path(args.batch)
    if args.block == "perimeter":
        if args.roles:
            raise CliRefused("--roles belongs to the core block: the perimeter form has no role appendices")
        text = render_form(batch=_perimeter_batch(args.batch), date=args.date, to=args.to, language=language)
    else:
        core, appendices = load_bank(SCHEMAS_DIR)
        text = render_core(
            core, appendices, batch=args.batch, date=args.date, to=args.to, roles=_csv(args.roles), language=language,
        )
    _write_new(root, rel, text, "a questionnaire that was sent is never overwritten: a new round is a new batch")
    print(f"wrote {rel}")
    return EXIT_OK


@_command
def _session_open(args: argparse.Namespace, root: Path) -> int:
    session = open_session(root, role=args.role, name=args.name, date=args.date, contaminated=_csv(args.contaminated))
    print(session)
    return EXIT_OK


def _turn_text(inline: str | None, file: str | None, what: str) -> str:
    if file is None:
        return inline or ""
    data = sys.stdin.buffer.read() if file == STDIN else Path(file).read_bytes()
    return _decode(data, f"the {what}")


@_command
def _session_append(args: argparse.Namespace, root: Path) -> int:
    if args.question_file == STDIN and args.answer_file == STDIN:
        raise CliRefused("--question-file and --answer-file cannot both read stdin: give one of them a file")
    question = _turn_text(args.question, args.question_file, "question")
    answer = _turn_text(args.answer, args.answer_file, "answer")
    turn = append_turn(root, args.session, question=question, answer=answer, speaker=args.speaker)
    print(json.dumps(
        {"question": turn.question, "answer": turn.answer, "redactions": turn.redactions}, ensure_ascii=False,
    ))
    return EXIT_OK


@_command
def _session_close(args: argparse.Namespace, root: Path) -> int:
    close_session(root, args.session, minutes=args.minutes)
    print(f"closed {args.session}: {args.minutes} min")
    return EXIT_OK


# ------------------------------------------------------------------------------------------------------ outcomes


def _outcome(qid: str, entry: object) -> Outcome:
    if not isinstance(entry, dict):
        raise CliRefused(f"{qid}: the entry must be an object with 'to' and 'outcome', not {type(entry).__name__}")
    unknown = sorted(set(entry) - _OUTCOME_KEYS)
    if unknown:
        raise CliRefused(f"{qid}: unknown key {', '.join(unknown)}: expected to, outcome, session, scope")
    to, outcome = entry.get("to"), entry.get("outcome")
    if not isinstance(to, str) or not isinstance(outcome, str):
        raise CliRefused(f"{qid}: 'to' and 'outcome' must be strings")
    if outcome not in OUTCOMES:
        raise CliRefused(f"{qid}: outcome {outcome!r} is not one of {', '.join(OUTCOMES)}")
    session, scope = entry.get("session"), entry.get("scope")
    if session is not None and (not isinstance(session, str) or not session.strip()):
        raise CliRefused(f"{qid}: session must be the name of an interview")
    if outcome == _ASKED_NO_ANSWER and session is None:
        raise CliRefused(f"{qid}: {outcome} needs the session of the interview where the question was put")
    if outcome != _ASKED_NO_ANSWER and session is not None:
        raise CliRefused(f"{qid}: only {_ASKED_NO_ANSWER} has a session, not {outcome}")
    if scope is not None and not isinstance(scope, dict):
        raise CliRefused(f"{qid}: scope must be an object, not {type(scope).__name__}")
    return Outcome(to=to, outcome=outcome, session=session, scope=scope)


def _outcomes_from(data: bytes, what: str) -> dict[str, Outcome]:
    document = _read_json(data, what)
    if not isinstance(document, dict) or not document:
        raise CliRefused(f"{what} must be a JSON object with one entry per pending question")
    return {qid: _outcome(qid, entry) for qid, entry in document.items()}


def _perimeter_titles(batch: str) -> set[str]:
    """The first line of the perimeter form of ``batch`` in each language: how a form is told from a core file."""
    return {
        render_form(batch=batch, date="2000-01-01", to="x", language=language).split("\n", 1)[0]
        for language in LANGUAGES
    }


def _cited_by(root: Path, rel: str) -> str | None:
    """The id of a fact of the ledger whose source is ``rel``, if there is one."""
    path = root / EVIDENCE_PATH
    if not path.is_file():
        return None
    try:
        rows, _errors = read_jsonl(path)
    except UnicodeDecodeError:
        raise CliRefused(f"{EVIDENCE_PATH} is not valid UTF-8") from None
    return next((row.data.get("fact_id") for row in rows if row.data.get("source_file") == rel), None)


def _read_questionnaire(root: Path, batch: str) -> tuple[str, str]:
    rel = questionnaire_path(batch)
    path = root / rel
    if not path.is_file():
        raise CliRefused(f"{rel} does not exist: write the questionnaire of the batch first")
    try:
        text = normalize_text(path.read_bytes())
    except UnicodeDecodeError:
        raise CliRefused(f"{rel} is not valid UTF-8") from None
    first = next((line.strip() for line in text.split("\n") if line.strip()), "")
    if first in _perimeter_titles(batch):
        raise CliRefused(f"{rel} is a perimeter form, not a core questionnaire: its answers go through discovery-answers")
    fact = _cited_by(root, rel)
    if fact is not None:
        raise CliRefused(f"{rel} is already cited by the fact {fact}: a cited batch is immutable, open a new batch")
    return rel, text


@_command
def _outcomes(args: argparse.Namespace, root: Path) -> int:
    rel, text = _read_questionnaire(root, args.batch)
    outcomes_file = Path(args.outcomes)
    outcomes = _outcomes_from(outcomes_file.read_bytes(), outcomes_file.name)
    closed = close_outcomes(text, outcomes)
    core, appendices = load_bank(SCHEMAS_DIR)
    items = gap_items(args.batch, closed, outcomes, core, appendices)  # before the first write: no half state
    items_rel = _items_rel(f"gaps-{args.batch}")
    items_existed = (root / items_rel).exists()
    _write_replace(root, items_rel, _json_text({"items": items}))
    try:
        _write_replace(root, rel, closed)
    except OSError:
        if not items_existed:
            (root / items_rel).unlink(missing_ok=True)
        raise
    print(f"wrote {rel}")
    print(f"wrote {items_rel}")
    print(f"{len(items)} gap item(s)")
    return EXIT_OK


# ------------------------------------------------------------------------------- answers, sources and the census


def _form(args: argparse.Namespace) -> tuple[str, str]:
    """``(text of the form, source_sha256)`` of the ``--md`` or ``--docx`` file (R03-50)."""
    if args.md is not None:
        path = Path(args.md)
        try:
            text = normalize_text(path.read_bytes())
        except UnicodeDecodeError:
            raise CliRefused(f"{path.name} is not valid UTF-8: re-save the file as UTF-8") from None
        return text, hashlib.sha256(text.encode("utf-8")).hexdigest()
    path = Path(args.docx)
    text = form_from_docx(path)
    return text, hashlib.sha256(path.read_bytes()).hexdigest()


@_command
def _answers(args: argparse.Namespace, root: Path) -> int:
    _perimeter_batch(args.batch)
    rel = answers_path(args.batch)
    if (root / rel).exists():
        raise CliRefused(f"{rel} already exists: the answers of a batch are never overwritten, a new round is a new batch")
    text, digest = _form(args)
    rows = parse_form(text)
    if not rows:
        raise CliRefused("the form has no row: fill in at least one row of a table and send it again")
    canonical = render_answers(
        rows, batch=args.batch, role=args.role, name=args.name, date=args.date, source_sha256=digest,
    )
    items = answer_items(canonical, args.batch)
    items_rel = _items_rel(f"answers-{args.batch}")
    items_existed = (root / items_rel).exists()
    _write_replace(root, items_rel, _json_text({"items": items}))
    try:
        _write_new(root, rel, canonical, "the answers of a batch are never overwritten")
    except (CliRefused, OSError):
        if not items_existed:
            (root / items_rel).unlink(missing_ok=True)
        raise
    print(f"wrote {rel}")
    print(f"wrote {items_rel}")
    print(f"{len(items)} perimeter item(s)")
    return EXIT_OK


@_command
def _source(args: argparse.Namespace, root: Path) -> int:
    path = Path(args.file)
    text = _decode(path.read_bytes(), path.name)
    stored = store_document(
        root, kind=args.kind, slug=args.slug, title=args.title, doc_date=args.date, text=text, now=_utc_now,
    )
    print(f"wrote {stored.path}")
    print(_redactions(stored.redactions))
    if stored.payload_path is not None:
        print(f"payload: {(root / stored.payload_path).resolve().as_posix()}")
    return EXIT_OK


@_command
def _census(args: argparse.Namespace, root: Path) -> int:
    export = Path(args.export)
    rows, skipped = normalize_census(load_census_export(_decode(export.read_bytes(), export.name)))
    for name, reason in skipped:
        print(f"skipped {name}: {reason}", file=sys.stderr)
    items = census_items(render_census(rows, source=args.source, date=args.date), args.source)
    stored = store_census(root, source=args.source, date=args.date, rows=rows)  # refuses a census that exists
    items_rel = _items_rel(f"census-{args.source}")
    _write_replace(root, items_rel, _json_text({"items": items}))
    print(f"wrote {stored.path}")
    print(f"wrote {items_rel}")
    print(f"{len(rows)} repo(s), {len(skipped)} skipped")
    return EXIT_OK


# ------------------------------------------------------------------------------------- conflicts and proposals


def _ledger_records(root: Path) -> dict[str, dict]:
    """The last revision of every claim of the ledger, by id and in id order."""
    path = root / CLAIMS_PATH
    if not path.is_file():
        return {}
    try:
        rows, _errors = read_jsonl(path)
    except UnicodeDecodeError:
        raise CliRefused(f"{CLAIMS_PATH} is not valid UTF-8") from None
    return {claim["id"]: claim for claim in sorted(project_last_rev(rows).values(), key=lambda claim: claim["id"])}


@_command
def _conflicts(args: argparse.Namespace, root: Path) -> int:
    plan = build_proposals(root, _item_paths(root, args.items))
    records = _ledger_records(root)
    for proposal in plan.proposals:
        claim = proposal.claim
        if proposal.action == "create":  # a new claim has no name yet: the person knows it by the key of its item
            records[claim["id"]] = {"key": proposal.id, **{name: claim[name] for name in _RECORD_FIELDS if name in claim}}
        else:
            records[claim["id"]] = claim
    pairs = [
        {"a": pair.a, "b": pair.b, "shared": list(pair.shared)} for pair in conflict_candidates(list(records.values()))
    ]
    print(json.dumps(pairs, ensure_ascii=False, indent=2))
    return EXIT_OK


def _drop_stale_proposals(root: Path) -> list[str]:
    """Delete a proposals file that an earlier run left: it no longer matches the items (the lines to print)."""
    path = root / PROPOSALS_PATH
    if not path.is_file():
        return []
    path.unlink()
    return [f"removed {PROPOSALS_PATH}"]


@_command
def _propose(args: argparse.Namespace, root: Path) -> int:
    try:
        plan = propose(root, _item_paths(root, args.items))
    except _REFUSALS:  # whatever the reason, the file of an earlier run no longer matches the items
        try:
            for line in _drop_stale_proposals(root):
                print(line)
        except OSError as exc:  # the refusal below is the news; this only adds that the old file is still there
            print(f"warning: cannot remove {PROPOSALS_PATH}: {exc.strerror or exc}", file=sys.stderr)
        raise
    if plan.proposals:
        print(f"wrote {PROPOSALS_PATH}")
    else:
        for line in _drop_stale_proposals(root):
            print(line)
    for proposal in plan.proposals:
        print(f"proposal {proposal.id}: {one_line(proposal.summary)}")
    for key, reason in plan.skipped:
        print(f"skipped {key}: {one_line(reason)}")
    print(f"{len(plan.proposals)} proposal(s), {len(plan.skipped)} skipped")
    return EXIT_OK


# ------------------------------------------------------------------------------------------- render and the gate


@_command
def _render(args: argparse.Namespace, root: Path) -> int:
    for path in render_discovery(root):
        print(f"wrote {path}")
    return EXIT_OK


def _landscape_repo_ids(root: Path) -> list[str] | None:
    """The ids of the repos of the landscape, sorted; ``None`` when it cannot be read (the violations say why)."""
    try:
        repos = _read_landscape(root).get("repos")
    except ValueError:
        return None
    if not isinstance(repos, list):
        return []
    return sorted({item["id"] for item in repos if isinstance(item, dict) and isinstance(item.get("id"), str)})


def _blocks_the_phase(violation: Violation) -> bool:
    """The criterion of ``scan``: a broken landscape or ``.sdlc-local.json``; a diverging repo set in any file."""
    return (
        violation.where == LANDSCAPE_PATH
        or violation.where.endswith(SDLC_LOCAL_NAME)
        or violation.code == REPO_SET_DIVERGENCE
    )


@_command
def _gate(args: argparse.Namespace, root: Path) -> int:
    if not (root / LANDSCAPE_PATH).is_file():
        raise CliRefused(f"{LANDSCAPE_PATH} does not exist: apply the perimeter and run discovery-render first")
    explicit = Path(args.sdlc_local) if args.sdlc_local else None
    settings = _local_settings(args.sdlc_local, root)
    blocking = [v for v in check_project_report(root, explicit).violations if _blocks_the_phase(v)]
    for violation in blocking:
        print(f"{violation.code} {violation.where}: {one_line(violation.message)}")
    diverges = any(v.code == REPO_SET_DIVERGENCE for v in blocking)
    # a key that is there but is not a string (read_sdlc_local drops it) is already a divergence: not a missing key too
    missing = "asis_repos" not in settings and not diverges
    if missing:
        print(f"{_ASIS_REPOS_MISSING} {SDLC_LOCAL_NAME}: asis_repos is not set: the repo set of the perimeter is not confirmed")
    repos = _landscape_repo_ids(root)
    if repos is not None and (missing or diverges):
        # a key that is there is replaced in place, never repeated: only a missing key is "added" (C2)
        print(f"set asis_repos in {SDLC_LOCAL_NAME} to:" if diverges else f"add this line to {SDLC_LOCAL_NAME}:")
        print(f'"asis_repos": {json.dumps(",".join(repos))}')
    total = len(blocking) + int(missing)
    if total:
        print(f"{total} violation(s)")
        print(f"error: the perimeter gate is closed: {total} violation(s)", file=sys.stderr)  # as every rc 1
        return EXIT_REFUSED
    print("OK")
    return EXIT_OK


RENDERERS: dict[str, Renderer] = {"discovery": render_discovery}


# ------------------------------------------------------------------------------------------------ the parsers


def _project(parser: argparse.ArgumentParser, *, sdlc_local: bool = False) -> None:
    parser.add_argument("project_root", help="folder that contains as-is/")
    if sdlc_local:
        parser.add_argument(
            "--sdlc-local", metavar="PATH",
            help="the .sdlc-local.json to read (default: <project_root>/.sdlc-local.json)",
        )


def _date(parser: argparse.ArgumentParser, help_text: str) -> None:
    parser.add_argument("--date", required=True, type=date_arg, metavar="YYYY-MM-DD", help=help_text)


def _either(parser: argparse.ArgumentParser, name: str, help_text: str) -> None:
    """``--<name> TEXT`` or ``--<name>-file PATH`` (``-`` is stdin), one of the two."""
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(f"--{name}", metavar="TEXT", help=f"the {name}, for a short text (use --{name}=TEXT)")
    group.add_argument(f"--{name}-file", metavar="PATH", help=f"a file with the {name}, or - for stdin")


def _add_session_commands(commands: argparse._SubParsersAction) -> None:
    opened = commands.add_parser("discovery-session-open", help="phase 0: open an interview session and print its id")
    _project(opened)
    opened.add_argument("--role", required=True, metavar="R", help="role of the interviewee, for example architect")
    opened.add_argument("--name", required=True, metavar="N", help="name of the interviewee")
    _date(opened, "date of the interview")
    opened.add_argument(
        "--contaminated", metavar="A,A|*", help="areas of the measured data the interviewee has seen; * for all of it",
    )
    appended = commands.add_parser("discovery-session-append", help="phase 0: append a redacted turn to a session")
    _project(appended)
    appended.add_argument("--session", required=True, metavar="S", help="the session id that open printed")
    _either(appended, "question", "the question")
    _either(appended, "answer", "the answer")
    appended.add_argument("--speaker", metavar="X", help="who answers (default: the last word of the name)")
    closed = commands.add_parser("discovery-session-close", help="phase 0: close a session: nothing is appended after")
    _project(closed)
    closed.add_argument("--session", required=True, metavar="S", help="the session id")
    closed.add_argument("--minutes", required=True, type=int, metavar="N", help="how long the interview lasted")


def _add_questionnaire_commands(commands: argparse._SubParsersAction) -> None:
    questionnaire = commands.add_parser(
        "discovery-questionnaire", help="phase 0: write the questionnaire of a batch (common core or perimeter form)",
    )
    _project(questionnaire, sdlc_local=True)
    questionnaire.add_argument("--batch", required=True, metavar="B", help="the batch, for example B01; P01 for a form")
    questionnaire.add_argument("--block", required=True, choices=("core", "perimeter"), help="what to write")
    _date(questionnaire, "date the questionnaire is sent")
    questionnaire.add_argument("--to", required=True, metavar="TEXT", help="who it is sent to")
    questionnaire.add_argument("--roles", metavar="R,R", help="the role appendices to add (core block only)")
    questionnaire.add_argument(
        "--language", metavar="{it,en}", help="language of the file (default: interaction_language of .sdlc-local.json)",
    )


def _add_outcomes_command(commands: argparse._SubParsersAction) -> None:
    outcomes = commands.add_parser(
        "discovery-outcomes", help="phase 0: close a questionnaire with its outcomes and write the gap items",
    )
    _project(outcomes)
    outcomes.add_argument("--batch", required=True, metavar="B", help="the batch of the questionnaire")
    outcomes.add_argument("--outcomes", required=True, metavar="FILE.json", help="the outcome of each pending question")


def _add_source_commands(commands: argparse._SubParsersAction) -> None:
    answers = commands.add_parser(
        "discovery-answers", help="phase 0: read the filled perimeter form and write the answers and their items",
    )
    _project(answers)
    answers.add_argument("--batch", required=True, metavar="B", help="the batch of the form, which starts with P")
    form = answers.add_mutually_exclusive_group(required=True)
    form.add_argument("--docx", metavar="FILE", help="the form filled in Word")
    form.add_argument("--md", metavar="FILE", help="the form filled in as Markdown")
    answers.add_argument("--role", required=True, metavar="R", help="role of the person who filled it in")
    answers.add_argument("--name", required=True, metavar="N", help="name of the person who filled it in")
    _date(answers, "date of the answers")
    source = commands.add_parser("discovery-source", help="phase 0: store a redacted legacy document or authorization")
    _project(source)
    source.add_argument("--kind", required=True, choices=("legacy", "authorization"), help="what the document is")
    source.add_argument("--slug", required=True, metavar="S", help="the name of the stored file")
    source.add_argument("--title", required=True, metavar="T", help="title of the document")
    _date(source, "date of the document")
    source.add_argument("--file", required=True, metavar="FILE", help="the document, as UTF-8 text")
    census = commands.add_parser("discovery-census", help="phase 0: store the census of the repos and write its items")
    _project(census)
    census.add_argument("--source", required=True, metavar="S", help="the name of the census, for example the org")
    census.add_argument("--export", required=True, metavar="FILE", help="the JSON that gh api printed")
    _date(census, "date of the census")


def _add_proposal_commands(commands: argparse._SubParsersAction) -> None:
    for name, summary in (
        ("discovery-conflicts", "phase 0: print the pairs of claims that may contradict each other"),
        ("discovery-propose", "phase 0: write the proposals of the item files"),
    ):
        parser = commands.add_parser(name, help=summary)
        _project(parser)
        parser.add_argument(
            "--items", action="append", metavar="FILE",
            help="an item file; repeat it for more, in the order of the items (default: every items-*.json of the work folder)",
        )
    render = commands.add_parser("discovery-render", help="phase 0: write the landscape, the assessments and the risks")
    _project(render)
    gate = commands.add_parser("discovery-gate", help="phase 0: the gate of the perimeter: landscape and asis_repos")
    _project(gate, sdlc_local=True)


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    _add_questionnaire_commands(commands)
    _add_session_commands(commands)
    _add_outcomes_command(commands)
    _add_source_commands(commands)
    _add_proposal_commands(commands)
    return {
        "discovery-questionnaire": _questionnaire,
        "discovery-session-open": _session_open,
        "discovery-session-append": _session_append,
        "discovery-session-close": _session_close,
        "discovery-outcomes": _outcomes,
        "discovery-answers": _answers,
        "discovery-source": _source,
        "discovery-census": _census,
        "discovery-conflicts": _conflicts,
        "discovery-propose": _propose,
        "discovery-render": _render,
        "discovery-gate": _gate,
    }
