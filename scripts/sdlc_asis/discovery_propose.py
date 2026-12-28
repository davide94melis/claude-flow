"""The proposals of phase 0, from validated item files (plan 03: DP03-4, DP03-5, DP03-6, DP03-10, DP03-11).

The only input of ``discovery-propose`` is a set of item files, ``as-is/.work/discovery/items-<name>.json``
(schema ``discovery-items``). An item is one thing a person said, or one gap, together with the anchor of the
line that says it; the code, never the file, decides who declared it (``declared_by``), with which extractor and
method, and with what confidence:

====================================  ===============================  ================================
anchor of the item                    ``declared_by``                  fact (extractor / method / conf.)
====================================  ===============================  ================================
``interviews/<s>.md``                 person of the front matter       interview / stakeholder-declared / ``said``
``answers-<b>.md``                    same, ``session: answers-<b>``   same
``questionnaire-<b>.md`` (a gap)      person of the session, or none   interview / stakeholder-declared / 0.3, or
                                                                       census / static-read / 1.0 (never asked)
``sources/census-<f>.md``             the census document              census / static-read / 0.3
``sources/<slug>.md``                 the legacy document              legacy-doc / legacy-doc / 0.3
====================================  ===============================  ================================

A perimeter item also cites an authorization line (an extra fact, 0.9), and its statement is generated here.
:func:`build_proposals` reads the items and the ledger and returns the proposals plus the items it skipped
because their claim is already in the ledger (the same statement and the same first fact in **any** revision of
a claim, so an item applied once never comes back); :func:`propose` also writes the proposals file. Every error
is a :class:`ProposeError` that names the file and the key, and nothing is written when one is raised: the
anchors are resolved inside the project root, the claims are validated against their schema, and the perimeter
claims must still project into a valid landscape once applied (R03-14). A census item never revises an asset the
ledger already has, a criticality is anchored to an interview only, and what the model writes (``statement``,
``quote``, the free fields of an asset) is screened by ``discovery_screen``: it is refused, never repeated.

The ids of the claims are assigned here, in item order, from the ids of the ledger and the ones given earlier in
the run, so the ledger of the demo can be rebuilt byte for byte. An area holds 999 claims: past that the run is
refused naming the area, and an item may carry its own ``area`` to spread a long census (R03-41). Conflict
candidates live in ``discovery_conflicts`` (R03-44) and are re-exported here. Nothing reads the clock: every date
comes from a front matter, a header or an argument.
"""
from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from .discovery_conflicts import SCOPE_KEYS, Candidate, conflict_candidates  # noqa: F401 - re-exported
from .discovery_landscape import AUTHORIZATIONS_PREFIX, SECTION_KEYS, LandscapeError, project_landscape
from .discovery_questionnaire import GAP_STATEMENTS, QuestionnaireError, parse_rows
from .discovery_screen import item_text_problem
from .discovery_transcript import INTERVIEWS_DIR, TranscriptError, read_front_matter
from .ledger import Row, project_last_rev, read_jsonl
from .rules import CLAIMS_PATH, EVIDENCE_PATH
from .schemas import validate_document
from .spans import normalize_text, parse_locator, span_sha256_of_text, span_text
from .writer import Proposal, ledger_sha256, make_fact, next_claim_id, revise, validate_date, write_proposals

PHASE = "discovery"
PROPOSALS_PATH = "as-is/.work/discovery/proposals.json"
ITEMS_GLOB = "as-is/.work/discovery/items-*.json"
EXTRACTOR_VERSION = "1"
SAID_CONFIDENCE: dict[str, float] = {"written": 0.9, "read": 0.7, "told": 0.5, "believe": 0.3}
TOPIC_AREA: dict[str, str] = {
    "criticality": "ARCH", "architecture": "ARCH", "risk": "RISK", "history": "HIST", "perimeter": "PERIM",
}

UNQUALIFIED_NOTE = "unqualified answer"
_FIXED_CONFIDENCE = 0.3  # an unqualified answer, a legacy document, a census line, a gap that was asked
_AUTHORIZATION_CONFIDENCE = 0.9
_NEVER_ASKED_CONFIDENCE = 1.0
_PERSON_KINDS = ("interview", "answers")
_SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # what ``scan`` accepts as the name of a session
_GROUP = re.compile(r"cg#[a-z0-9][a-z0-9-]*")
_HEADING = re.compile(r"# (\S.*)")
_HEADER_FIELD = re.compile(r"([^:]+):[ \t]*(.*)")
# The kinds of file an item can be anchored to, from the path: census before the generic document.
_ANCHOR_KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("census", re.compile(r"as-is/discovery/sources/(census-[^/]+)\.md")),
    ("legacy", re.compile(r"as-is/discovery/sources/([^/]+)\.md")),
    ("interview", re.compile(r"as-is/discovery/interviews/([^/]+)\.md")),
    ("answers", re.compile(r"as-is/discovery/(answers-[A-Z][A-Z0-9]*)\.md")),
    ("questionnaire", re.compile(r"as-is/discovery/(questionnaire-[A-Z][A-Z0-9]*)\.md")),
)
_SECTION_LABELS = {"repos": "Repo", "databases": "Database", "interfaces": "Interface", "batch": "Batch"}


class ProposeError(ValueError):
    """An items file, an anchor, a group or the claims they make is not valid; nothing was written."""



@dataclass
class ProposalPlan:
    """What :func:`build_proposals` found: the proposals, and the ``(key, reason)`` of each item it skipped."""

    proposals: list[Proposal]
    skipped: list[tuple[str, str]]


class _FactSpec(NamedTuple):
    extractor: str
    method: str
    confidence: float
    note: str | None = None


@dataclass(frozen=True)
class _Source:
    """An anchor file: its kind, its name without the extension (the session or the slug), path and text."""

    kind: str
    stem: str
    rel: str
    path: Path
    text: str


@dataclass(frozen=True)
class _Loaded:
    items: list[dict]
    groups: list[dict]
    origin: dict[str, str]  # item key -> label of its file
    group_origin: dict[str, str]  # group slug -> label of its file


@dataclass(frozen=True)
class _Ledger:
    ids: frozenset[str]
    last: dict[str, dict]
    seen: dict[tuple[str, str], str]  # (statement, first fact) of any revision -> claim id
    facts: dict[str, dict]
    assets: dict[tuple[str, str], str]  # (section, id) of a live perimeter claim -> claim id


@dataclass
class _Pending:
    key: str
    action: str
    claim: dict
    facts: tuple[dict, ...]
    summary: str


@dataclass(frozen=True)
class _Member:
    name: str
    claim_id: str
    claim: dict
    pending: _Pending | None


# ---------------------------------------------------------------------------
# reading the item files
# ---------------------------------------------------------------------------


def _label(root: Path, path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return Path(path).name


def _no_constant(name: str) -> None:
    raise ValueError(f"non-standard constant {name}")


def _read_items_file(root: Path, path: Path) -> tuple[str, list[dict], list[dict]]:
    label = _label(root, path)
    try:
        document = json.loads(Path(path).read_bytes().decode("utf-8-sig"), parse_constant=_no_constant)
    except OSError as exc:
        raise ProposeError(f"{label}: cannot be read: {exc.strerror or exc}") from exc
    except (ValueError, RecursionError) as exc:  # not UTF-8, not JSON, NaN
        raise ProposeError(f"{label}: not a JSON document in UTF-8: {exc}") from exc
    errors = validate_document("discovery-items", document)
    if errors:
        raise ProposeError(f"{label}: not a valid items file: " + "; ".join(errors))
    return label, document["items"], document.get("groups", [])


def _item_files(root: Path, paths: Sequence[Path] | None) -> list[Path]:
    if paths is not None:
        return [Path(path) for path in paths]
    return sorted(root.glob(ITEMS_GLOB), key=lambda path: path.name)


def _load(root: Path, paths: Sequence[Path] | None) -> _Loaded:
    items: list[dict] = []
    groups: list[dict] = []
    origin: dict[str, str] = {}
    group_origin: dict[str, str] = {}
    for path in _item_files(root, paths):
        label, file_items, file_groups = _read_items_file(root, path)
        for item in file_items:
            if item["key"] in origin:
                raise ProposeError(
                    f"{label}: item {item['key']!r} is also in {origin[item['key']]}: a key is unique among all files"
                )
            origin[item["key"]] = label
        for group in file_groups:
            if group["group"] in group_origin:
                raise ProposeError(
                    f"{label}: group {group['group']!r} is also in {group_origin[group['group']]}: list it once"
                )
            group_origin[group["group"]] = label
        items.extend(file_items)
        groups.extend(file_groups)
    return _Loaded(items, groups, origin, group_origin)


def load_items(root: Path, paths: Sequence[Path] | None = None) -> tuple[list[dict], list[dict]]:
    """The items and the groups of the item files, in the order of the files given.

    Without ``paths`` they are the files of :data:`ITEMS_GLOB` in name order. Each file is validated against the
    ``discovery-items`` schema and a ``key`` is unique among all of them.

    Raises:
        ProposeError: a file cannot be read, is not JSON, breaks the schema, or repeats a key or a group.
    """
    loaded = _load(Path(root), paths)
    return loaded.items, loaded.groups


# ---------------------------------------------------------------------------
# reading the ledger
# ---------------------------------------------------------------------------


def _read_rows(root: Path, rel: str) -> list[Row]:
    path = root / rel
    if not path.exists():
        return []
    try:
        rows, errors = read_jsonl(path)
    except (OSError, ValueError) as exc:  # ValueError: not UTF-8
        raise ProposeError(f"{rel}: cannot be read: {exc}") from exc
    if errors:
        raise ProposeError(f"{rel}: line {errors[0][0]}: {errors[0][1]}")
    return rows


def _content_key(data: dict) -> tuple[str, str] | None:
    evidence = data.get("evidence")
    statement = data.get("statement")
    if isinstance(statement, str) and isinstance(evidence, list) and evidence and isinstance(evidence[0], str):
        return statement, evidence[0]
    return None


def _live_asset(data: dict) -> tuple[str, str] | None:
    asset = data.get("asset")
    if data.get("topic") != "perimeter" or data.get("status") == "refuted" or not isinstance(asset, dict):
        return None
    section, asset_id = asset.get("section"), asset.get("id")
    return (section, asset_id) if isinstance(section, str) and isinstance(asset_id, str) else None


def _read_ledger(root: Path) -> _Ledger:
    rows = _read_rows(root, CLAIMS_PATH)
    last = project_last_rev(rows)
    seen: dict[tuple[str, str], str] = {}
    for row in rows:
        key = _content_key(row.data)
        if key is not None and isinstance(row.data.get("id"), str):
            seen.setdefault(key, row.data["id"])
    assets: dict[tuple[str, str], str] = {}
    for claim_id, data in last.items():
        asset = _live_asset(data)
        if asset is not None:
            assets.setdefault(asset, claim_id)
    facts = {
        row.data["fact_id"]: row.data
        for row in _read_rows(root, EVIDENCE_PATH)
        if isinstance(row.data.get("fact_id"), str)
    }
    ids = frozenset(row.data["id"] for row in rows if isinstance(row.data.get("id"), str))
    return _Ledger(ids, last, seen, facts, assets)


# ---------------------------------------------------------------------------
# anchors: kind, header of a document, front matter
# ---------------------------------------------------------------------------


def _anchor_kind(rel: str) -> tuple[str, str]:
    for kind, pattern in _ANCHOR_KINDS:
        match = pattern.fullmatch(rel)
        if match is not None:
            return kind, match.group(1)
    raise ProposeError(
        f"{rel} cannot be an anchor: expected a file of interviews/, an answers-<batch>.md, a "
        "questionnaire-<batch>.md or a document of sources/ under as-is/discovery/"
    )


def _header_fields(lines: Sequence[str]) -> dict[str, str]:
    """The ``Key: value`` lines of the first block of metadata (before a blank line that follows them, or a ``## ``)."""
    fields: dict[str, str] = {}
    for line in lines:
        if line.startswith("## "):
            break
        if not line.strip():
            if fields:
                break
            continue
        found = _HEADER_FIELD.fullmatch(line.rstrip())
        if found is None:
            break
        fields.setdefault(found.group(1).strip(), found.group(2).strip())
    return fields


def _source_header(text: str, stem: str) -> tuple[str, str]:
    """``(title, doc_date)`` of a document under ``sources/``; the other ``Key: value`` lines are ignored (R03-39)."""
    lines = text.split("\n")
    heading = _HEADING.fullmatch(lines[0].rstrip())
    if heading is None:
        raise ProposeError("the first line of a document under sources/ must be '# <title>'")
    fields = _header_fields(lines[1:])
    if "Data" not in fields:
        raise ProposeError("the header of the document has no 'Data: YYYY-MM-DD' line before its first heading")
    try:
        doc_date = validate_date(fields["Data"])
    except ValueError as exc:
        raise ProposeError(f"the header of the document: {exc}") from exc
    named = fields.get("Documento")
    if named is not None and named != stem:
        raise ProposeError(f"the header says 'Documento: {named}' but the file is named {stem}.md")
    return heading.group(1).strip(), doc_date


def _front_matter(source: _Source) -> dict[str, Any]:
    try:
        return read_front_matter(source.path)
    except TranscriptError as exc:
        raise ProposeError(str(exc)) from exc


def _person(front: Mapping[str, Any], session: str) -> dict:
    """``declared_by`` of a person, built key by key in the order of the ledger (R03-38)."""
    return {"kind": "person", "role": front["role"], "name": front["name"], "date": front["date"], "session": session}


def _collapsed(text: str) -> str:
    return " ".join(text.split())


# ---------------------------------------------------------------------------
# the perimeter statement
# ---------------------------------------------------------------------------


def _ordered_asset(asset: Mapping[str, Any]) -> dict:
    """The asset with ``section`` and ``id`` first and the other fields in the order of its landscape section."""
    section = asset["section"]
    order = [key for key in SECTION_KEYS[section] if key != "id" and key in asset]
    rest = sorted(key for key in asset if key not in ("section", "id", *order))
    return {key: asset[key] for key in ("section", "id", *order, *rest)}


def _perimeter_statement(asset: Mapping[str, Any]) -> str:
    section, asset_id = asset["section"], asset["id"]
    if section == "out_of_scope":
        if not asset.get("reason"):
            raise ProposeError(f"out_of_scope/{asset_id} needs a reason")
        return f"{asset_id} is out of scope: {asset['reason']}"
    if not asset.get("access"):
        raise ProposeError(f"{section}/{asset_id} needs an access")
    return f"{_SECTION_LABELS[section]} {asset_id} is in the perimeter (access: {asset['access']})."


# ---------------------------------------------------------------------------
# the builder
# ---------------------------------------------------------------------------


class _Builder:
    """The state of one run: the ledger as it is, the claims given so far and the proposals they make."""

    def __init__(self, root: Path, loaded: _Loaded, ledger: _Ledger) -> None:
        self.root = root.resolve()
        self.loaded = loaded
        self.ledger = ledger
        self.ids = set(ledger.ids)
        self.facts: dict[str, dict] = {}
        self.fact_keys: dict[str, str] = {}  # fact id -> key of the item that gave it
        self.pendings: list[_Pending] = []
        self.pending_by_claim: dict[str, _Pending] = {}
        self.claim_of: dict[str, str] = {}  # item key -> id of its claim (new, revised or already in the ledger)
        self.content: dict[tuple[str, str], str] = {}
        self.assets: dict[tuple[str, str], str] = {}
        self.skipped: list[tuple[str, str]] = []
        self._texts: dict[str, tuple[Path, str]] = {}  # an anchor file is read once, however many items cite it

    # -- files -------------------------------------------------------------

    def _read(self, rel: str) -> tuple[Path, str]:
        if rel not in self._texts:
            self._texts[rel] = self._read_file(rel)
        return self._texts[rel]

    def _read_file(self, rel: str) -> tuple[Path, str]:
        path = (self.root / rel).resolve()
        if not path.is_relative_to(self.root):
            raise ProposeError(f"{rel} resolves outside the project")
        if not path.is_file():
            raise ProposeError(f"{rel} does not exist")
        try:
            return path, normalize_text(path.read_bytes())
        except OSError as exc:
            raise ProposeError(f"{rel} cannot be read: {exc.strerror or exc}") from exc
        except UnicodeDecodeError as exc:
            raise ProposeError(f"{rel} is not valid UTF-8 ({exc.reason})") from exc

    def _source(self, rel: str) -> _Source:
        kind, stem = _anchor_kind(rel)
        if kind == "interview" and _SESSION.fullmatch(stem) is None:
            raise ProposeError(f"{rel}: the name of a session is letters, digits, '_' and '-' (as scan reads it)")
        path, text = self._read(rel)
        return _Source(kind, stem, rel, path, text)

    def _fact(self, rel: str, locator: str, text: str, spec: _FactSpec) -> dict:
        try:
            sha = span_sha256_of_text(text, locator)
            return make_fact(
                rel, locator, sha, extractor=spec.extractor, extractor_version=EXTRACTOR_VERSION,
                method=spec.method, confidence=spec.confidence, note=spec.note,
            )
        except ValueError as exc:
            raise ProposeError(f"{rel} {locator}: {exc}") from exc

    def _register(self, key: str, facts: Sequence[dict]) -> None:
        """Remember the new facts; one line cited with two different readings is refused (apply keeps the first)."""
        for fact in facts:
            fact_id = fact["fact_id"]
            known = self.ledger.facts.get(fact_id) or self.facts.get(fact_id)
            if known is not None and known != fact:
                by = f"item {self.fact_keys[fact_id]!r}" if fact_id in self.fact_keys else "the ledger"
                raise ProposeError(
                    f"{fact['source_file']} {fact['locator']} is already cited by {by} with another reading "
                    f"({fact_id}): the same line cannot carry two confidences"
                )
            self.facts[fact_id] = fact
            self.fact_keys.setdefault(fact_id, key)

    # -- attribution -------------------------------------------------------

    def _from_person(self, item: dict, source: _Source) -> tuple[dict, _FactSpec]:
        said = item.get("said")
        if said is None:
            spec = _FactSpec("interview", "stakeholder-declared", _FIXED_CONFIDENCE, UNQUALIFIED_NOTE)
        else:
            spec = _FactSpec("interview", "stakeholder-declared", SAID_CONFIDENCE[said])
        return _person(_front_matter(source), source.stem), spec

    def _from_document(self, item: dict, source: _Source) -> tuple[dict, _FactSpec]:
        title, doc_date = _source_header(source.text, source.stem)
        if source.kind == "census":
            title = f"Census: {source.stem.removeprefix('census-')}"
            spec = _FactSpec("census", "static-read", _FIXED_CONFIDENCE)
        else:
            self._check_quote(item, source)
            spec = _FactSpec("legacy-doc", "legacy-doc", _FIXED_CONFIDENCE)
        return {"kind": "document", "title": title, "doc_date": doc_date, "slug": source.stem}, spec

    def _check_quote(self, item: dict, source: _Source) -> None:
        quote = item.get("quote")
        if quote is None:
            raise ProposeError("an item anchored to a legacy document needs a 'quote' that is in the cited lines")
        span = self._span(source, item["anchor"]["locator"])
        if _collapsed(quote) not in _collapsed(span):
            raise ProposeError(f"the quote is not in {source.rel} {item['anchor']['locator']}")

    def _span(self, source: _Source, locator: str) -> str:
        try:
            return span_text(source.text, locator)
        except ValueError as exc:
            raise ProposeError(f"{source.rel} {locator}: {exc}") from exc

    def _from_gap(self, item: dict, source: _Source) -> tuple[dict, _FactSpec]:
        self._check_gap_row(item, source)
        if item["outcome"] == "not-asked-no-interlocutor":
            if "session" in item:
                raise ProposeError("a question that was never asked has no session")
            return {"kind": "none", "reason": "no-interlocutor"}, _FactSpec(
                "census", "static-read", _NEVER_ASKED_CONFIDENCE)
        session = item.get("session")
        if not isinstance(session, str) or _SESSION.fullmatch(session) is None:
            raise ProposeError(f"asked-no-answer needs the 'session' of the interview, found {session!r}")
        transcript = self._source(f"{INTERVIEWS_DIR}/{session}.md")
        spec = _FactSpec("interview", "stakeholder-declared", _FIXED_CONFIDENCE)
        return _person(_front_matter(transcript), session), spec

    def _check_gap_row(self, item: dict, source: _Source) -> None:
        locator = item["anchor"]["locator"]
        try:
            start, end = parse_locator(locator)
            rows = parse_rows(source.text)
        except (ValueError, QuestionnaireError) as exc:
            raise ProposeError(f"{source.rel} {locator}: {exc}") from exc
        if start != end:
            raise ProposeError(f"a gap is anchored to one question row, not to the range {locator}")
        row = next((candidate for candidate in rows if candidate.line == start), None)
        if row is None:
            raise ProposeError(f"{source.rel} {locator} is not a question row")
        if row.outcome != item["outcome"]:
            raise ProposeError(
                f"{source.rel} says {row.outcome!r} for {row.qid} but the item says outcome {item['outcome']!r}"
            )

    def _attribute(self, item: dict, source: _Source) -> tuple[dict, _FactSpec]:
        if source.kind in _PERSON_KINDS:
            return self._from_person(item, source)
        if source.kind == "questionnaire":
            return self._from_gap(item, source)
        return self._from_document(item, source)

    def _check_item(self, item: dict, source: _Source) -> None:
        """What the shape of the item must say about the file it is anchored to."""
        is_gap = item.get("status") == "gap"
        if is_gap != (source.kind == "questionnaire"):
            raise ProposeError("a gap is anchored to a questionnaire row, and only a gap is")
        if item["topic"] == "criticality" and source.kind != "interview":
            raise ProposeError(
                f"a criticality is an answer the interviewee confirmed: anchor it to an interview transcript "
                f"({INTERVIEWS_DIR}/), not to a {source.kind} file"
            )
        if "said" in item and source.kind not in _PERSON_KINDS:
            raise ProposeError(f"'said' means nothing for an anchor in a {source.kind} file")
        if "session" in item and not is_gap and item["session"] != source.stem:
            raise ProposeError(f"'session' is {item['session']!r} but the anchor file says {source.stem!r}")
        if "authorization" in item and item["topic"] != "perimeter":
            raise ProposeError("an authorization only belongs to a perimeter item")
        if item["topic"] == "perimeter" and item.get("scope"):
            raise ProposeError("a perimeter claim has an empty scope: it belongs to no slice")
        problem = item_text_problem(item)  # what the model wrote goes into the committed ledger as it is
        if problem is not None:
            raise ProposeError(problem)

    def _authorization_fact(self, item: dict) -> list[dict]:
        authorization = item.get("authorization")
        if authorization is None:
            if item["topic"] == "perimeter" and item["asset"].get("access") == "granted":
                asset = item["asset"]
                raise ProposeError(
                    f"{asset['section']}/{asset['id']} is granted: it needs an 'authorization' (a line of a "
                    f"file under {AUTHORIZATIONS_PREFIX})"
                )
            return []
        _, text = self._read(authorization["file"])
        spec = _FactSpec("interview", "stakeholder-declared", _AUTHORIZATION_CONFIDENCE)
        return [self._fact(authorization["file"], authorization["locator"], text, spec)]

    # -- one item ----------------------------------------------------------

    def add_item(self, item: dict) -> None:
        key = item["key"]
        try:
            self._add(item)
        except ProposeError as exc:
            raise ProposeError(f"{self.loaded.origin[key]}: item {key!r}: {exc}") from exc

    def _add(self, item: dict) -> None:
        source = self._source(item["anchor"]["file"])
        self._check_item(item, source)
        declared_by, spec = self._attribute(item, source)
        facts = [self._fact(source.rel, item["anchor"]["locator"], source.text, spec)]
        facts += self._authorization_fact(item)
        statement = self._statement(item)
        if self._held_against_census(item, source):
            return
        first = facts[0]["fact_id"]
        existing = self.ledger.seen.get((statement, first))
        if existing is not None:
            self.skipped.append((item["key"], f"already in the ledger as {existing}"))
            self.claim_of[item["key"]] = existing
            return
        twin = self.content.get((statement, first))
        if twin is not None:
            raise ProposeError(f"it says the same as item {twin!r}, from the same line")
        self.content[(statement, first)] = item["key"]
        self._register(item["key"], facts)
        self._queue(item, statement, declared_by, facts)

    def _held_against_census(self, item: dict, source: _Source) -> bool:
        """A census item for an asset the ledger already has is skipped: the weakest source never revises a claim."""
        if source.kind != "census" or item["topic"] != "perimeter":
            return False
        held = self.ledger.assets.get((item["asset"]["section"], item["asset"]["id"]))
        if held is None:
            return False
        self.skipped.append((item["key"], f"already in the ledger as {held}: a census does not revise a declared asset"))
        self.claim_of[item["key"]] = held
        return True

    def _statement(self, item: dict) -> str:
        if item["topic"] == "perimeter":
            return _perimeter_statement(item["asset"])
        if item.get("status") == "gap":
            return GAP_STATEMENTS[item["outcome"]]
        return item["statement"]

    def _queue(self, item: dict, statement: str, declared_by: dict, facts: list[dict]) -> None:
        key = item["key"]
        evidence = [fact["fact_id"] for fact in facts]
        existing_id = None
        if item["topic"] == "perimeter":
            asset = _ordered_asset(item["asset"])
            existing_id = self._claim_of_asset(key, asset)
        if existing_id is None:
            claim = self._new_claim(item, statement, declared_by, evidence)
            action = "create"
        else:
            changes = {"statement": statement, "asset": asset, "evidence": evidence, "declared_by": declared_by}
            claim = revise(self.ledger.last[existing_id], **changes)
            action = "revise"
        errors = validate_document("claim", claim)
        if errors:
            raise ProposeError(f"the claim {claim['id']} is not valid: " + "; ".join(errors))
        summary = f"{action} {claim['id']} [{item['topic']}] {_collapsed(statement)}"
        pending = _Pending(key, action, claim, tuple(facts), summary)
        self.pendings.append(pending)
        self.pending_by_claim[claim["id"]] = pending
        self.claim_of[key] = claim["id"]

    def _claim_of_asset(self, key: str, asset: Mapping[str, Any]) -> str | None:
        identity = (asset["section"], asset["id"])
        other = self.assets.get(identity)
        if other is not None:
            raise ProposeError(f"{identity[0]}/{identity[1]} is already described by item {other!r} in this run")
        self.assets[identity] = key
        return self.ledger.assets.get(identity)

    def _new_claim(self, item: dict, statement: str, declared_by: dict, evidence: list[str]) -> dict:
        area = item.get("area") or TOPIC_AREA[item["topic"]]
        try:
            claim_id = next_claim_id(self.ids, area)
        except ValueError as exc:
            raise ProposeError(f"area {area}: {exc}") from exc
        self.ids.add(claim_id)
        is_gap = item.get("status") == "gap"
        claim: dict[str, Any] = {
            "id": claim_id, "rev": 1, "statement": statement, "kind": "declared",
            "status": "gap" if is_gap else "declared", "evidence": evidence,
            "scope": {} if item["topic"] == "perimeter" else copy.deepcopy(item.get("scope", {})),
            "topic": item["topic"], "declared_by": declared_by,
        }
        if item["topic"] == "criticality":
            claim["criticality"] = item["criticality"]
        if item["topic"] == "perimeter":
            claim["asset"] = _ordered_asset(item["asset"])
        return claim

    # -- groups ------------------------------------------------------------

    def add_groups(self) -> None:
        member_of: dict[str, str] = {}
        for group in self.loaded.groups:
            name = group["group"]
            try:
                self._add_group(name, group["members"], member_of)
            except ProposeError as exc:
                raise ProposeError(f"{self.loaded.group_origin[name]}: group {name!r}: {exc}") from exc

    def _add_group(self, name: str, names: Sequence[str], member_of: dict[str, str]) -> None:
        if _GROUP.fullmatch(name) is None:
            raise ProposeError("the slug must be 'cg#' followed by lower-case letters, digits and '-'")
        repeated = sorted({member for member in names if names.count(member) > 1})
        if repeated:
            raise ProposeError(f"{', '.join(map(repr, repeated))} is listed twice")
        if len(names) < 2:
            raise ProposeError("a group has at least two members")
        members = [self._member(member) for member in names]
        for member in members:
            if member.claim_id in member_of:
                raise ProposeError(f"{member.name!r} is already a member of {member_of[member.claim_id]!r}")
            member_of[member.claim_id] = name
        joining = [member for member in members if self._needs(member, name)]
        if not joining:  # every member is in the group already: the items were applied (R03-36)
            return
        self._check_candidates(members, joining)
        for member in joining:
            self._assign(member, name)

    def _member(self, name: str) -> _Member:
        claim_id = self.claim_of.get(name)
        if claim_id is None:
            if name not in self.ledger.last:
                raise ProposeError(f"{name!r} is neither an item of the run nor a claim of the ledger")
            claim_id = name
        pending = self.pending_by_claim.get(claim_id)
        claim = pending.claim if pending is not None else self.ledger.last[claim_id]
        return _Member(name, claim_id, claim, pending)

    @staticmethod
    def _needs(member: _Member, group: str) -> bool:
        current = member.claim.get("conflict_group")
        if current is None:
            return True
        if current != group:
            raise ProposeError(f"{member.name!r} ({member.claim_id}) is already in the group {current!r}")
        return False

    @staticmethod
    def _check_candidates(members: list[_Member], joining: list[_Member]) -> None:
        records = [{k: v for k, v in member.claim.items() if k != "conflict_group"} for member in members]
        linked = {name for pair in conflict_candidates(records) for name in (pair.a, pair.b)}
        alone = [f"{member.name!r} ({member.claim_id})" for member in joining if member.claim_id not in linked]
        if alone:
            raise ProposeError(
                f"{', '.join(alone)}: not a candidate for a conflict with another member (candidates share a "
                "scope value, are declared by different people or documents, and are not gaps)"
            )

    def _assign(self, member: _Member, group: str) -> None:
        if member.pending is not None:
            member.pending.claim = {**member.pending.claim, "conflict_group": group}
            return
        claim = revise(member.claim, conflict_group=group)
        pending = _Pending(member.name, "revise", claim, (), f"revise {claim['id']} [{claim.get('topic')}] {group}")
        self.pendings.append(pending)
        self.pending_by_claim[claim["id"]] = pending

    # -- the result --------------------------------------------------------

    def check_landscape(self) -> None:
        """The perimeter claims, as they will be after the apply, must still make a valid landscape (R03-14)."""
        if not any(pending.claim.get("topic") == "perimeter" for pending in self.pendings):
            return
        after = {**self.ledger.last, **{pending.claim["id"]: pending.claim for pending in self.pendings}}
        try:
            project_landscape(after.values(), {**self.ledger.facts, **self.facts})
        except LandscapeError as exc:
            where = [
                f"{self.loaded.origin[pending.key]}: item {pending.key!r}"
                for pending in self.pendings
                if pending.claim["id"] in str(exc) and pending.key in self.loaded.origin
            ]
            raise ProposeError(f"{'; '.join(where) or 'the ledger'}: after the apply {exc}") from exc

    def plan(self) -> ProposalPlan:
        proposals = [
            Proposal(pending.key, pending.action, pending.claim, pending.facts, pending.summary)
            for pending in self.pendings
        ]
        proposed = {proposal.id for proposal in proposals}
        return ProposalPlan(proposals, [entry for entry in self.skipped if entry[0] not in proposed])


# ---------------------------------------------------------------------------
# public entry points
# ---------------------------------------------------------------------------


def build_proposals(root: Path, paths: Sequence[Path] | None = None) -> ProposalPlan:
    """The proposals of the item files (all of :data:`ITEMS_GLOB`, or ``paths``) against the ledger of ``root``.

    Nothing is written. An item whose claim is already in the ledger is skipped (see the module docstring); an
    item of the perimeter whose asset has a live claim becomes a ``revise`` of it; a group puts its
    ``conflict_group`` on new claims and revises the existing ones, and a group whose members are all in it
    already is dropped without a word. The anchors are resolved inside the project and checked (they exist, the
    line is in range, an interview or an answers file has a valid front matter, a document has its header, a gap
    sits on a questionnaire row with the same outcome, a legacy quote is in its lines); the claims are validated
    and the perimeter must still project into a landscape.

    Raises:
        ProposeError: anything above is wrong. The message names the file and the key.
    """
    base = Path(root)
    loaded = _load(base, paths)
    builder = _Builder(base, loaded, _read_ledger(base))
    for item in loaded.items:
        builder.add_item(item)
    builder.add_groups()
    builder.check_landscape()
    return builder.plan()


def propose(root: Path, paths: Sequence[Path] | None = None) -> ProposalPlan:
    """:func:`build_proposals`, then ``as-is/.work/discovery/proposals.json`` (phase ``discovery``).

    The file carries the hash of the ledger it was computed on; none is written when there is nothing to
    propose, and none when an error is raised.

    Raises:
        ProposeError: see :func:`build_proposals`, or the proposals file cannot be written.
    """
    base = Path(root)
    plan = build_proposals(base, paths)
    if plan.proposals:
        try:
            write_proposals(
                base / PROPOSALS_PATH, phase=PHASE, proposals=plan.proposals, claims_sha256=ledger_sha256(base),
            )
        except (OSError, ValueError) as exc:
            raise ProposeError(f"{PROPOSALS_PATH} cannot be written: {exc}") from exc
    return plan
