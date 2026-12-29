"""The only writer of the as-is ledger (plan decision DP19).

Nothing else appends to ``as-is/claims.jsonl`` or ``as-is/evidence.ndjson``. A phase computes
*proposals* (new claims, new revisions of claims, and the facts they cite), saves them in a
proposals file together with the hash of ``claims.jsonl`` they were computed on, and a person
decides with :func:`apply_proposals` (``sdlc-asis.py apply``):

- the apply refuses a ledger that changed after the proposals were generated, because the ``rev``
  numbers and ids they carry are only valid on the same ledger;
- it is atomic: when the written ledger would show a violation that the project did not show before,
  every file is restored byte for byte and the apply fails with the list (the codes of
  :data:`RENDERED_AFTER_APPLY`, the staleness rules of the files that a renderer rewrites after the apply,
  do not count);
- it leaves one line per proposal, accepted or rejected, in ``as-is/decisions.md``.

The same module holds the small pieces a phase needs to build a proposal: :func:`make_fact`,
:func:`next_claim_id`, :func:`revise`, the serialization of a line (:func:`dumps_line`,
:func:`append_lines`), :func:`refresh_manifest` and :func:`card_hash`.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date as _date
from pathlib import Path
from typing import Any

import yaml

from .ledger import Row, project_last_rev, read_jsonl
from .rules import (
    CLAIMS_PATH,
    EVIDENCE_PATH,
    LANDSCAPE_PATH,
    LANDSCAPE_STALE,
    MANIFEST_PATH,
    RELATIONS_STALE,
    Violation,
    _LandscapeLoader,
    check_project_report,
)
from .schemas import validate_document
from .spans import fact_id_for, file_sha256, normalize_text

DECISIONS_PATH = "as-is/decisions.md"

CLAIM_KEY_ORDER = (
    "id", "rev", "statement", "kind", "status", "evidence", "refuted_by", "refutation", "scope", "topic",
    "declared_by", "criticality", "asset", "relation", "table_class", "conflict_group", "liveness", "behavior",
    "verification", "review",
)  # ruling R23: declared_by before criticality, as in the demo ledger; DP03-1: asset right after criticality;
# DP04a-8: relation and table_class right after asset
FACT_KEY_ORDER = (
    "fact_id", "source_file", "locator", "span_sha256", "extractor", "extractor_version", "method",
    "confidence", "human_verified", "note",
)

# Violation codes that an apply does not count as new. A renderer rewrites the file that each of these two rules
# compares right after the apply: ``LANDSCAPE_STALE`` (landscape.yaml, phase 0, plan decision DP03-3) and
# ``RELATIONS_STALE`` (as-is/db/relations.accepted.yaml, phase 2, DP04a-9). The apply cannot satisfy them, and
# counting them would undo every apply that adds a perimeter claim or a relation claim.
RENDERED_AFTER_APPLY: frozenset[str] = frozenset({LANDSCAPE_STALE, RELATIONS_STALE})

ACTIONS = ("create", "revise")
_AREA_RE = re.compile(r"[A-Z][A-Z0-9]*")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_DECISION_SEPARATOR = " · "  # space, middle dot, space
_MAX_CLAIM_NUMBER = 999


# ---------------------------------------------------------------------------
# serialization of a ledger line
# ---------------------------------------------------------------------------


def dumps_line(record: dict, order: tuple[str, ...]) -> str:
    """One JSON line (no line break): the keys of ``order`` first, in that order, then the others alphabetically.

    Only the top-level keys are reordered; nested objects keep their order. The default separators and
    ``ensure_ascii=False`` reproduce the bytes of the hand-written demo ledger.
    """
    known = {key: record[key] for key in order if key in record}
    rest = {key: record[key] for key in sorted(key for key in record if key not in order)}
    return json.dumps({**known, **rest}, ensure_ascii=False)


def append_lines(path: Path, lines: Sequence[str]) -> None:
    """Append ``lines`` to the file at ``path``, each ended by LF; create the file and its folders if missing.

    If the file does not end with LF, one is added first, so the new lines never join the last old one.
    Nothing is written for an empty list.

    Raises:
        ValueError: a line contains a line break; nothing is written.
    """
    for line in lines:
        if "\n" in line or "\r" in line:
            raise ValueError(f"a ledger line must not contain a line break: {line[:60]!r}")
    if not lines:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    prefix = b"\n" if _lacks_final_newline(target) else b""
    with target.open("ab") as handle:
        handle.write(prefix + "".join(f"{line}\n" for line in lines).encode("utf-8"))


def _lacks_final_newline(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    with path.open("rb") as handle:
        handle.seek(-1, 2)
        return handle.read(1) != b"\n"


# ---------------------------------------------------------------------------
# building blocks of a proposal
# ---------------------------------------------------------------------------


def make_fact(
    source_file: str,
    locator: str,
    span_sha: str,
    *,
    extractor: str,
    extractor_version: str,
    method: str,
    confidence: float,
    human_verified: bool = False,
    note: str | None = None,
) -> dict:
    """An evidence fact with its id derived from the anchor (``fact_id_for``), keys in ``FACT_KEY_ORDER``.

    A whole-number ``confidence`` is stored as a float, so ``1`` and ``1.0`` give the same bytes.

    Raises:
        ValueError: the fact does not satisfy the evidence schema; the message lists the errors.
    """
    if isinstance(confidence, int) and not isinstance(confidence, bool):
        confidence = float(confidence)
    fact: dict[str, Any] = {
        "fact_id": fact_id_for(source_file, locator, span_sha),
        "source_file": source_file,
        "locator": locator,
        "span_sha256": span_sha,
        "extractor": extractor,
        "extractor_version": extractor_version,
        "method": method,
        "confidence": confidence,
        "human_verified": human_verified,
    }
    if note is not None:
        fact["note"] = note
    errors = validate_document("evidence", fact)
    if errors:
        raise ValueError("invalid fact: " + "; ".join(errors))
    return fact


def next_claim_id(existing_ids: Iterable[str], area: str) -> str:
    """The next free claim id of ``area``: ``AS-<AREA>-NNN``, one past the highest in use, starting at ``001``.

    Raises:
        ValueError: ``area`` is not ``[A-Z][A-Z0-9]*``, or the area already holds ``AS-<AREA>-999``.
    """
    if not isinstance(area, str) or _AREA_RE.fullmatch(area) is None:
        raise ValueError(f"invalid claim area {area!r}: expected upper-case letters and digits, starting with a letter")
    pattern = re.compile(rf"AS-{area}-([0-9]{{3}})")
    numbers = [
        int(match.group(1))
        for claim_id in existing_ids
        if isinstance(claim_id, str) and (match := pattern.fullmatch(claim_id)) is not None
    ]
    number = max(numbers, default=0) + 1
    if number > _MAX_CLAIM_NUMBER:
        raise ValueError(f"area {area} is full: there is no claim id after AS-{area}-{_MAX_CLAIM_NUMBER}")
    return f"AS-{area}-{number:03d}"


def revise(last: dict, **changes: Any) -> dict:
    """A copy of the claim ``last`` with ``changes`` applied and ``rev`` one higher; ``last`` is not touched.

    Raises:
        ValueError: ``changes`` alters ``id`` or ``kind`` (they never change across revisions), sets ``rev``
            (it is assigned here), or ``last`` has no integer ``rev``.
    """
    for key in ("id", "kind"):
        if key in changes and changes[key] != last.get(key):
            raise ValueError(f"a revision cannot change {key!r}: {last.get(key)!r} -> {changes[key]!r}")
    if "rev" in changes:
        raise ValueError("rev is assigned by revise(): do not pass it")
    rev = last.get("rev")
    if not isinstance(rev, int) or isinstance(rev, bool):
        raise ValueError(f"cannot revise a claim whose rev is not an integer: {rev!r}")
    revised = copy.deepcopy(last)
    revised.update(copy.deepcopy(changes))
    revised["rev"] = rev + 1
    return revised


def card_hash(claims: list[dict], prompt_version: str) -> str:
    """The hash recorded in ``manifest.card_hashes`` for a render: its input claims (last revisions) and its prompt.

    A render is stale when the hash computed today differs from the recorded one. The claims are taken in
    ``id`` order, so the order of the argument does not matter.
    """
    ordered = sorted(claims, key=lambda claim: claim["id"])
    payload = json.dumps(
        {"claims": ordered, "prompt_version": prompt_version},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# proposals files
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Proposal:
    """One decision the person is asked to take: add a claim (``create``) or a revision of one (``revise``).

    ``facts`` are the evidence facts the claim cites that may not be in the ledger yet.
    """

    id: str
    action: str
    claim: dict
    facts: tuple[dict, ...]
    summary: str

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError(f"invalid proposal action {self.action!r}: expected one of {', '.join(ACTIONS)}")
        object.__setattr__(self, "facts", tuple(self.facts))


@dataclass(frozen=True)
class ProposalSet:
    """What a phase proposes, and the hash of ``claims.jsonl`` it was computed on (``claims_sha256``).

    ``extra`` carries data of the phase that ``apply`` does not read.
    """

    phase: str
    claims_sha256: str
    proposals: tuple[Proposal, ...]
    extra: dict

    def __post_init__(self) -> None:
        object.__setattr__(self, "proposals", tuple(self.proposals))


def _check_set(proposals: ProposalSet) -> None:
    if not isinstance(proposals.phase, str) or not proposals.phase.strip():
        raise ValueError("phase must be a non-empty string")
    if not isinstance(proposals.claims_sha256, str) or _SHA256_RE.fullmatch(proposals.claims_sha256) is None:
        raise ValueError("claims_sha256 must be 64 lowercase hex digits")
    if not isinstance(proposals.extra, dict):
        raise ValueError("extra must be an object")
    seen: set[str] = set()
    for proposal in proposals.proposals:
        if not isinstance(proposal.id, str) or not proposal.id.strip():
            raise ValueError(f"proposal id must be a non-empty string, found {proposal.id!r}")
        if proposal.id in seen:
            raise ValueError(f"duplicate proposal id {proposal.id!r}")
        seen.add(proposal.id)


def write_proposals(
    path: Path,
    *,
    phase: str,
    proposals: Iterable[Proposal],
    claims_sha256: str,
    extra: dict | None = None,
) -> None:
    """Write a proposals file (JSON, ``indent=2``, LF); create the folders that miss.

    Raises:
        ValueError: ``phase``, ``claims_sha256`` or a proposal id is invalid, or two proposals share an id.
    """
    proposal_set = ProposalSet(phase, claims_sha256, tuple(proposals), dict(extra or {}))
    _check_set(proposal_set)
    document = {
        "phase": proposal_set.phase,
        "claims_sha256": proposal_set.claims_sha256,
        "extra": proposal_set.extra,
        "proposals": [
            {
                "id": proposal.id,
                "action": proposal.action,
                "claim": proposal.claim,
                "facts": list(proposal.facts),
                "summary": proposal.summary,
            }
            for proposal in proposal_set.proposals
        ],
    }
    text = json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))


def _reject_constant(name: str) -> None:
    raise ValueError(f"non-standard constant {name}")


def _proposal_from_json(item: Any, index: int) -> Proposal:
    where = f"proposals[{index}]"
    if not isinstance(item, dict):
        raise ValueError(f"{where} must be an object")
    for key, kind, kind_name in (
        ("id", str, "string"), ("action", str, "string"), ("claim", dict, "object"),
        ("facts", list, "list"), ("summary", str, "string"),
    ):
        if not isinstance(item.get(key), kind):
            raise ValueError(f"{where}.{key} must be a {kind_name}")
    if any(not isinstance(fact, dict) for fact in item["facts"]):
        raise ValueError(f"{where}.facts must be a list of objects")
    return Proposal(item["id"], item["action"], item["claim"], tuple(item["facts"]), item["summary"])


def load_proposals(path: Path) -> ProposalSet:
    """Read a proposals file.

    Raises:
        OSError: the file cannot be read.
        ValueError: it is not UTF-8, not valid JSON, or does not have the shape ``write_proposals`` gives.
    """
    try:
        text = Path(path).read_bytes().decode("utf-8")
        document = json.loads(text, parse_constant=_reject_constant)
    except UnicodeDecodeError as exc:
        raise ValueError(f"not valid UTF-8 ({exc.reason} at byte {exc.start})") from exc
    except (ValueError, RecursionError) as exc:  # JSONDecodeError and the rejected constants are ValueErrors
        raise ValueError(f"invalid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError("a proposals file must be a JSON object")
    items = document.get("proposals")
    if not isinstance(items, list):
        raise ValueError("proposals must be a list")
    proposal_set = ProposalSet(
        document.get("phase"),  # type: ignore[arg-type]  # checked by _check_set
        document.get("claims_sha256"),  # type: ignore[arg-type]
        tuple(_proposal_from_json(item, index) for index, item in enumerate(items)),
        document.get("extra", {}),
    )
    _check_set(proposal_set)
    return proposal_set


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------


def _read_manifest(path: Path) -> tuple[dict | None, bytes | None]:
    """``(document, bytes)`` of the manifest; ``(None, None)`` when the file does not exist."""
    if not path.exists():
        return None, None
    try:
        raw = path.read_bytes()
        document = json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (OSError, ValueError, RecursionError) as exc:  # ValueError: not UTF-8, not JSON, NaN
        raise ValueError(f"{MANIFEST_PATH} cannot be read: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError(f"{MANIFEST_PATH} must be a JSON object")
    return document, raw


def _read_landscape(root: Path) -> dict:
    """``perimeter`` of ``landscape.yaml``, read with the loader of the validator (ruling R15)."""
    path = root / LANDSCAPE_PATH
    if not path.is_file():
        raise ValueError(f"{LANDSCAPE_PATH} is missing: the discovery block of the manifest cannot be computed")
    try:
        document = yaml.load(normalize_text(path.read_bytes()), Loader=_LandscapeLoader)  # noqa: S506 - SafeLoader
    except (OSError, yaml.YAMLError, ValueError, RecursionError) as exc:  # ValueError: not UTF-8
        raise ValueError(f"{LANDSCAPE_PATH} cannot be read: {exc}") from exc
    perimeter = document.get("perimeter") if isinstance(document, dict) else None
    if not isinstance(perimeter, dict):
        raise ValueError(f"{LANDSCAPE_PATH} has no perimeter object")
    return perimeter


def _claim_rows(root: Path) -> list[Row]:
    path = root / CLAIMS_PATH
    if not path.exists():
        return []
    try:
        return read_jsonl(path)[0]
    except (OSError, ValueError) as exc:  # ValueError: not UTF-8
        raise ValueError(f"{CLAIMS_PATH} cannot be read: {exc}") from exc


def _repo_entries(repos: Any, label: str) -> list[dict]:
    """Repo entries ``{"id", "commit_pin"}`` from a list of objects or from a mapping ``id -> commit_pin``."""
    if isinstance(repos, Mapping):
        return [{"id": repo_id, "commit_pin": pin} for repo_id, pin in repos.items()]
    if isinstance(repos, (str, bytes)) or not isinstance(repos, Iterable):
        raise ValueError(f"{label}: expected a list of repos or a mapping id -> commit_pin, found {repos!r}")
    entries = []
    for item in repos:
        if not isinstance(item, Mapping) or "id" not in item:
            raise ValueError(f"{label}: every repo must be an object with an id, found {item!r}")
        entries.append(dict(item))
    return entries


def _landscape_repos(perimeter: dict) -> list[dict]:
    items = perimeter.get("repos")
    return [
        {"id": item["id"], "commit_pin": item["commit_pin"]}
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("commit_pin"), str)
    ]


def _merge_repos(current: list[dict], given: list[dict], dropped: frozenset[str] = frozenset()) -> list[dict]:
    merged = {entry["id"]: entry for entry in current}  # a replaced entry keeps its position
    merged.update({entry["id"]: entry for entry in given})
    return [entry for entry in merged.values() if entry["id"] not in dropped]


def _dropped_ids(drop_repos: Iterable[str] | None, given: list[dict]) -> frozenset[str]:
    """The ids of ``drop_repos``, which must be a collection of strings that shares no id with ``given``."""
    if drop_repos is None:
        return frozenset()
    if isinstance(drop_repos, (str, bytes)) or not isinstance(drop_repos, Iterable):
        raise ValueError(f"drop_repos: expected a list of repo ids, found {drop_repos!r}")
    dropped = frozenset(drop_repos)
    if not all(isinstance(repo_id, str) for repo_id in dropped):
        raise ValueError(f"drop_repos: every repo id must be a string, found {sorted(map(repr, dropped))}")
    clash = sorted(dropped & {entry["id"] for entry in given})
    if clash:
        raise ValueError(f"repos and drop_repos both name {', '.join(clash)}: a repo is merged or dropped, not both")
    return dropped


def _merge_map(current: Any, given: Mapping[str, str] | None, key: str) -> Any:
    """``current`` united with ``given`` (``given`` wins), keys sorted; ``current`` untouched when nothing is given."""
    if given is None:
        return current
    if current is not None and not isinstance(current, dict):
        raise ValueError(f"{MANIFEST_PATH}: {key} must be an object")
    return dict(sorted({**(current or {}), **given}.items()))


def _discovery_block(root: Path, perimeter: dict) -> dict:
    """The ``discovery`` block of the manifest for a landscape that exists."""
    mode = perimeter.get("discovery_mode")
    if not isinstance(mode, str):
        raise ValueError(f"{LANDSCAPE_PATH}: perimeter.discovery_mode is missing or not a string")
    declared = [data for data in project_last_rev(_claim_rows(root)).values() if data.get("kind") == "declared"]
    return {
        "landscape": LANDSCAPE_PATH,
        "landscape_sha": file_sha256(root / LANDSCAPE_PATH),
        "discovery_mode": mode,
        "declared_claims": len(declared),
        "unverified_declared": sum(1 for data in declared if data.get("status") == "declared"),
    }


def refresh_manifest(
    project_root: Path | str,
    *,
    repos: Mapping[str, str] | Iterable[Mapping[str, str]] | None = None,
    drop_repos: Iterable[str] | None = None,
    inventory_sha256: str | None = None,
    extractor_versions: Mapping[str, str] | None = None,
    prompt_versions: Mapping[str, str] | None = None,
    card_hashes: Mapping[str, str] | None = None,
) -> dict:
    """Update ``as-is/manifest.json`` and return the new document; create it when it does not exist.

    The ``discovery`` block is recomputed from ``landscape.yaml`` (read as the validator reads it) and from
    the last revision of each claim: ``landscape_sha``, ``discovery_mode``, ``declared_claims`` and
    ``unverified_declared``. A landscape that does not exist yet is not an error (plan decision DP03-2: it is
    the render of claims that may not be in the ledger yet): the manifest is written without a ``discovery``
    block, and the block of an older manifest is not carried over. The maps ``extractor_versions``,
    ``prompt_versions`` and ``card_hashes`` are united with the ones already in the manifest (the new value
    wins on a shared key). ``repos`` is a mapping ``id -> commit_pin`` or a list of ``{"id", "commit_pin"}``;
    it is merged by id into the repos of the manifest, and a manifest that does not exist yet takes the repos
    of the landscape, or none when there is no landscape. ``drop_repos`` lists the ids to remove from the repos
    of the manifest (a pin cannot be erased by a merge, and an entry has no pin-less form): the render of phase 0
    names the repos of the landscape that have no ``commit_pin``, so that a later round that takes a pin away
    does not leave the old one behind. An id that is not in the manifest is ignored; one that ``repos`` also
    names is an error. The document is validated against the manifest
    schema before it is written (``indent=2``, LF, final newline, the file is not rewritten when nothing
    changed).

    Raises:
        ValueError: the manifest, the ledger or an existing landscape cannot be read (a MISSING landscape is
            not one), or the result violates the schema; in every case the manifest file is left as it was.
    """
    root = Path(project_root)
    path = root / MANIFEST_PATH
    existing, existing_bytes = _read_manifest(path)
    perimeter = _read_landscape(root) if (root / LANDSCAPE_PATH).exists() else None
    discovery = None if perimeter is None else _discovery_block(root, perimeter)
    base = existing or {}
    current_repos = base.get("repos")
    repo_list = (
        _repo_entries(current_repos, MANIFEST_PATH) if current_repos is not None else _landscape_repos(perimeter or {})
    )
    given = _repo_entries(repos, "repos") if repos is not None else []
    dropped = _dropped_ids(drop_repos, given)
    if repos is not None or dropped:
        repo_list = _merge_repos(repo_list, given, dropped)
    known: dict[str, Any] = {"schema_version": base.get("schema_version", 1), "repos": repo_list}
    for key, value in (
        ("extractor_versions", _merge_map(base.get("extractor_versions"), extractor_versions, "extractor_versions")),
        ("prompt_versions", _merge_map(base.get("prompt_versions"), prompt_versions, "prompt_versions")),
        ("card_hashes", _merge_map(base.get("card_hashes"), card_hashes, "card_hashes")),
        ("inventory_sha256", inventory_sha256 if inventory_sha256 is not None else base.get("inventory_sha256")),
    ):
        if value is not None:
            known[key] = value
    if discovery is not None:
        known["discovery"] = discovery
    # Keys the schema does not know are kept, so that the validation below refuses them instead of losing them.
    # The old ``discovery`` block is not one of them: it goes when the landscape is gone (ruling R03-18).
    manifest = {**known, **{key: value for key, value in base.items() if key not in known and key != "discovery"}}
    errors = validate_document("manifest", manifest)
    if errors:
        raise ValueError(f"the refreshed {MANIFEST_PATH} would be invalid: " + "; ".join(errors))
    data = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if data != existing_bytes:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return manifest


# ---------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------


class ApplyError(Exception):
    """An apply that was refused or undone; the ledger is exactly as it was.

    ``violations`` are the new violations that made the apply undo itself (empty for other causes).
    """

    def __init__(self, message: str, violations: Sequence[Violation] = ()) -> None:
        super().__init__(message)
        self.violations = tuple(violations)


@dataclass
class ApplyResult:
    """The ids of the proposals that were applied and of those that were rejected, in file order."""

    applied: list[str]
    rejected: list[str]


def validate_date(value: str) -> str:
    """``value`` if it is a real calendar date written ``YYYY-MM-DD``.

    Raises:
        ValueError: it is not.
    """
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError(f"invalid date {value!r}: expected YYYY-MM-DD")
    try:
        _date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid date {value!r}: {exc}") from exc
    return value


def ledger_sha256(project_root: Path | str) -> str:
    """The ``claims_sha256`` of a proposals file (ruling R24): the hash of the normalized text of ``claims.jsonl``.

    A project without a ``claims.jsonl`` gives the hash of the empty text.

    Raises:
        UnicodeDecodeError: the ledger is not valid UTF-8.
    """
    path = Path(project_root) / CLAIMS_PATH
    return file_sha256(path) if path.exists() else hashlib.sha256(b"").hexdigest()


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def _decision_line(date: str, phase: str, proposal: Proposal, verdict: str, decided_by: str) -> str:
    fields = (date, phase, proposal.id, verdict, decided_by, proposal.summary)
    return "- " + _DECISION_SEPARATOR.join(_one_line(field) for field in fields)


def _is_rev(value: Any, expected: int | float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == expected


def _check_revisions(proposals: Sequence[Proposal], rows: list[Row]) -> None:
    """Refuse a proposal that cannot be appended as it is: a clashing id, or a ``rev`` that does not follow."""
    current = {claim_id: (data.get("rev"), data.get("kind")) for claim_id, data in project_last_rev(rows).items()}
    for proposal in proposals:
        claim = proposal.claim
        claim_id, rev, kind = claim.get("id"), claim.get("rev"), claim.get("kind")
        if not isinstance(claim_id, str):
            raise ApplyError(f"proposal {proposal.id}: the claim has no id")
        if proposal.action == "create":
            if claim_id in current:
                raise ApplyError(f"proposal {proposal.id} creates {claim_id}, which is already in {CLAIMS_PATH}")
            if not _is_rev(rev, 1):
                raise ApplyError(f"proposal {proposal.id}: a new claim starts at rev 1, found rev {rev!r}")
        else:
            if claim_id not in current:
                raise ApplyError(f"proposal {proposal.id} revises {claim_id}, which is not in {CLAIMS_PATH}")
            last_rev, last_kind = current[claim_id]
            if not _is_rev(rev, last_rev + 1):
                raise ApplyError(
                    f"proposal {proposal.id}: {claim_id} must be revised to rev {last_rev + 1}, found {rev!r}"
                )
            if kind != last_kind:
                raise ApplyError(
                    f"proposal {proposal.id}: the kind of {claim_id} cannot change ({last_kind!r} -> {kind!r})"
                )
        current[claim_id] = (rev, kind)


def _fact_lines(root: Path, proposals: Sequence[Proposal]) -> list[str]:
    """The lines of the facts that the ledger does not hold yet (deduplicated by ``fact_id``)."""
    path = root / EVIDENCE_PATH
    known = {
        row.data["fact_id"] for row in (read_jsonl(path)[0] if path.exists() else [])
        if isinstance(row.data.get("fact_id"), str)
    }
    lines = []
    for proposal in proposals:
        for fact in proposal.facts:
            fact_id = fact.get("fact_id")
            if isinstance(fact_id, str):
                if fact_id in known:
                    continue
                known.add(fact_id)
            lines.append(dumps_line(fact, FACT_KEY_ORDER))
    return lines


def _violation_list(violations: Sequence[Violation]) -> str:
    return "\n".join(f"  {item.code} {item.where}: {_one_line(item.message)}" for item in violations)


def _restore(originals: Mapping[Path, bytes | None]) -> None:
    """Put every file back as it was: the original bytes, or no file at all.

    A file that is already right is not touched.
    """
    for path, content in originals.items():
        if content is None:
            path.unlink(missing_ok=True)
        elif not path.is_file() or path.read_bytes() != content:
            path.write_bytes(content)


def _load_for_apply(proposals_path: Path) -> ProposalSet:
    try:
        return load_proposals(proposals_path)
    except OSError as exc:
        raise ApplyError(f"cannot read the proposals file {proposals_path}: {exc.strerror or exc}") from exc
    except ValueError as exc:
        raise ApplyError(f"invalid proposals file {proposals_path}: {exc}") from exc


def _write_accepted(
    root: Path, chosen: Sequence[Proposal], checkouts_dir: Path | str | None
) -> None:
    """Append facts then claims, refresh the manifest, and raise ``ApplyError`` if a violation is new."""
    _check_revisions(chosen, _claim_rows(root))
    before = set(check_project_report(root, checkouts_dir=checkouts_dir).violations)
    append_lines(root / EVIDENCE_PATH, _fact_lines(root, chosen))
    append_lines(root / CLAIMS_PATH, [dumps_line(proposal.claim, CLAIM_KEY_ORDER) for proposal in chosen])
    try:
        refresh_manifest(root)
    except ValueError as exc:
        raise ApplyError(f"cannot refresh {MANIFEST_PATH}: {exc}") from exc
    after = check_project_report(root, checkouts_dir=checkouts_dir).violations
    added = sorted(set(after) - before, key=lambda item: (item.where, item.code, item.message))
    added = [violation for violation in added if violation.code not in RENDERED_AFTER_APPLY]
    if added:
        raise ApplyError(
            f"applying the proposals would add {len(added)} violation(s), so nothing was written:\n"
            + _violation_list(added),
            added,
        )


def apply_proposals(
    project_root: Path | str,
    proposals_path: Path | str,
    *,
    accept: set[str] | None,
    decided_by: str,
    date: str,
    checkouts_dir: Path | str | None = None,
) -> ApplyResult:
    """Append the accepted proposals to the ledger, refresh the manifest and log every decision.

    ``accept`` is the set of proposal ids to apply; ``None`` means all of them. The proposals that are not
    accepted are rejected: they only leave a line in ``as-is/decisions.md``. The apply is all or nothing:
    claims, evidence, manifest and decisions are restored byte for byte (a file that did not exist is
    deleted) if anything fails, and also when the written project shows a violation that it did not show
    before (a violation is "the same" when code, place and message are equal), except the violations whose
    code is in ``RENDERED_AFTER_APPLY`` (``LANDSCAPE_STALE``, ``RELATIONS_STALE``): the renderer of the phase fixes
    those right after.

    Raises:
        ApplyError: ``claims.jsonl`` changed since the proposals were generated, the proposals file cannot
            be read, ``accept`` names an unknown proposal, a proposal does not fit the ledger, the manifest
            cannot be refreshed, or the result would add violations other than those of ``RENDERED_AFTER_APPLY``.
    """
    root = Path(project_root)
    try:
        validate_date(date)
    except ValueError as exc:
        raise ApplyError(str(exc)) from exc
    if not isinstance(decided_by, str) or not decided_by.strip():
        raise ApplyError("decided_by must not be blank")
    proposal_set = _load_for_apply(Path(proposals_path))
    try:
        current_sha = ledger_sha256(root)
    except (OSError, UnicodeDecodeError) as exc:
        raise ApplyError(f"{CLAIMS_PATH} cannot be read: {exc}") from exc
    if current_sha != proposal_set.claims_sha256:
        raise ApplyError("the ledger changed since the proposals were generated; re-run the phase")
    unknown = sorted(set(accept or ()) - {proposal.id for proposal in proposal_set.proposals})
    if unknown:
        raise ApplyError(f"accept names proposals that are not in the file: {', '.join(unknown)}")
    chosen = [proposal for proposal in proposal_set.proposals if accept is None or proposal.id in accept]
    chosen_ids = {proposal.id for proposal in chosen}
    rejected = [proposal for proposal in proposal_set.proposals if proposal.id not in chosen_ids]

    paths = [root / rel for rel in (CLAIMS_PATH, EVIDENCE_PATH, MANIFEST_PATH, DECISIONS_PATH)]
    originals = {path: path.read_bytes() if path.exists() else None for path in paths}
    try:
        if chosen:
            _write_accepted(root, chosen, checkouts_dir)
        append_lines(
            root / DECISIONS_PATH,
            [
                _decision_line(
                    date,
                    proposal_set.phase,
                    proposal,
                    "accepted" if proposal.id in chosen_ids else "rejected",
                    decided_by,
                )
                for proposal in proposal_set.proposals
            ],
        )
    except BaseException as exc:
        _restore(originals)
        if isinstance(exc, (OSError, ValueError)):  # UnicodeDecodeError is a ValueError
            raise ApplyError(f"cannot apply the proposals: {exc}") from exc
        raise
    return ApplyResult(applied=[proposal.id for proposal in chosen], rejected=[proposal.id for proposal in rejected])
