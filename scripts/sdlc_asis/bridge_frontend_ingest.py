"""Phase 4, the LLM half: ``ingest`` checks the result of the workflow ``sdlc-asis-frontend-rules`` (plan 04b, Task 11).

``bridge_frontend.prepare`` sends the model the pages and the scripts of a purchased slice; the model answers with three
kinds of entries and nothing in them is trusted (invariants 3 and 7). ``ingest`` checks each one against the arguments
that ``prepare`` left (``as-is/.work/frontend/args.json``) and against the code at the pin, and writes
``as-is/.work/frontend/proposals.json``. The ledger is written by ``apply`` only, and one line goes to
``as-is/cost-log.jsonl``. It does not use ``bridge_common.ingest_document``: that has the shape of the rules of phase 3
(contracts, section 5, R91). It uses the primitives under it (``check_citation``, ``CitedSources``) and the rules of the
names and of the verdicts of phase 6 (``bridge_capabilities``). The shape of the claims is DP04b-12.

* ``rules[]``, the validation rules of the client. A rule is a ``design-recovery`` claim with ``status: inferred`` and
  ``behavior = {given, when, then, phase: "frontend"}`` (DP04b-11). Its ``scope`` holds the repo, the module and the
  screens (the ids without ``SC:``, a subset of the ones the slice has). Every citation must name a file of ``sources`` of
  the slice and its quote must be in the redacted lines at the pin (redacted in the language the payload was: an html
  page as ``jsp``, ``bridge_frontend.PAYLOAD_LANGUAGE``): a rule of the client cites the client, and ties the server's
  rules to itself with ``conflicts_with``, never with a citation.
* ``conflicts_with`` and ``conflict_group``. ``conflicts_with`` holds ids of rules of the server that ``prepare`` sent for
  the slice and that are still live rules of the server in the ledger. If one of them is in a group already, the rule of
  the client takes that group (the first one in the order of ``conflicts_with`` when they are in different groups: the
  others are left out and logged). Else the group is ``cg#<slug>`` with the slug of the model, which must be
  ``[a-z0-9][a-z0-9-]*`` (``fullmatch``), at most 40 characters and not used in the ledger or by an earlier rule of the
  run. Every server rule that is not in the group yet gets a ``revise`` that adds it, ONE per rule and per run (a second
  rule of the run that names the same server rule sees it in the group of the first). A member that cannot be taken
  takes out only itself, a bad slug takes out the group: in both cases the rule of the client is born anyway, without
  a group if no member is left (the group is a proposal of the model that the person confirms with ``apply``).
* ``states[]``, the names of the states of the screens: a ``design-recovery`` claim with ``status: inferred``, no
  ``behavior``, one screen in ``scope.screens`` and the statement ``"<name>: <description>"``. The name and the
  description follow the rules of phase 6 (``bridge_capabilities.check_name`` and ``MAX_DESCRIPTION_CHARS``). The name is
  stored as ``" ".join(name.split())``. A state that the ledger has already (same screen and same name, ignoring case)
  or that an earlier entry of the run has is not made twice.
* ``verdicts[]``, the judgements on declared claims, with the verdicts of phase 6: ``refuted`` always wins, a claim judged
  again with nothing new gets no revision. The scope of the claim is not touched (phase 6 adds the capabilities that
  judged; here there is nothing to add: the claim was offered by its screens or its endpoints).

A result may hold rules, states and verdicts of the slices that ``prepare`` sent and of none other. The proposals are in
the order: the claims created (rules, then states, in the order of the result), the ``revise`` of the server rules that
join a group (by id), the ``revise`` of the declared claims (by id).
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .bridge_capabilities import MAX_DESCRIPTION_CHARS, VERDICTS, check_name
from .bridge_common import (
    VERDICT_CONFIDENCE, CitedSources, IngestResult, _confidence, _list_of, _text, _valid_facts, log_cost, read_args,
    read_result, read_rows, split_slice, utc_now,
)
from .bridge_frontend import FRONTEND, JUDGED_STATUSES, PAYLOAD_LANGUAGE, PROMPT_VERSION, SERVER_PHASE
from .capabilities import rule_claims
from .inventory import INVENTORY_PATH
from .scan import ScanEnvironmentError, _claims_last_rev, _settings, _targets
from .writer import Proposal, ledger_sha256, next_claim_id, revise, write_proposals

__all__ = ["IngestRun", "Judged", "STATE_CONFIDENCE", "ingest", "verdict_revision"]

IngestRun = IngestResult  # proposals_path, created, revised, rejected, rules_seen (DP04b-12)
CLIENT_PHASE = "frontend"
STATE_CONFIDENCE = VERDICT_CONFIDENCE  # a state carries no confidence from the model: a fixed, middling one
MAX_SLUG_CHARS = 40
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")
_MARKERS_RE = re.compile(r" \[(?:conflicting verdict: [^\]]*|previously confirmed)\]")
REASON_RULE = "malformed rule: statement, given, when, then and a numeric confidence are required"
REASON_SCREENS = "malformed rule: screens must be a list of the screens of the slice"
REASON_NO_SCREEN = "malformed rule: at least one screen of the slice is required"
REASON_MEMBERS = "malformed conflicts_with: a list of rule ids is required"
REASON_NOT_SENT = "not a rule of the server sent for this slice"
REASON_NOT_LIVE = "not a live rule of the server in the ledger"
REASON_SLUG = (
    f"invalid conflict group slug: lower-case letters, digits and hyphens, starting with a letter or a digit, "
    f"at most {MAX_SLUG_CHARS} characters"
)
REASON_STATE = "malformed state entry: slice, screen, name and description are required"
REASON_STATE_NAME = (
    "malformed state name: at least two words, at most 80 characters, no colon, line break or control character"
)
REASON_DESCRIPTION = f"malformed description: one sentence of at most {MAX_DESCRIPTION_CHARS} characters"
REASON_VERDICT = "malformed verdict: claim_id and verdict (confirmed or refuted) are required"
REASON_NOT_OFFERED = "claim not sent to the model for this slice"


def _shown(value: Any) -> str:
    """A string as it is, anything else as one line of JSON (for a message about an untrusted value)."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=repr)


def _unique(items: Iterable[Any]) -> list[Any]:
    return list(dict.fromkeys(items))


def _by_key(items: Any, key: str) -> dict[str, dict]:
    """The objects of a list of ``args.json`` by their string ``key``; whatever else is in the list is left out."""
    return {
        item[key]: item for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and isinstance(item.get(key), str)
    }


def _name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _is_server_rule(claim: Mapping[str, Any] | None, claim_id: str) -> bool:
    """A live rule of the server: ``capabilities.rule_claims`` (design-recovery with a ``behavior.given``, not refuted)
    that is not the rule of another phase (``behavior.phase`` absent or ``backend``, DP04b-11)."""
    if claim is None or not rule_claims({claim_id: claim}):
        return False
    phase = claim["behavior"].get("phase")
    return not (isinstance(phase, str) and phase != SERVER_PHASE)


def _state_of(claim: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(screen, name key)`` of a claim that names a state of a screen (DP04b-12), else ``None``: a ``design-recovery``
    claim that is not refuted, has no ``behavior`` and one screen in its scope, with the statement ``<name>: <text>``."""
    scope, statement = claim.get("scope"), claim.get("statement")
    screens = scope.get("screens") if isinstance(scope, dict) else None
    if claim.get("kind") != "design-recovery" or claim.get("status") == "refuted" or "behavior" in claim:
        return None
    if not (isinstance(screens, list) and len(screens) == 1 and isinstance(screens[0], str)):
        return None
    return (screens[0], _name_key(statement.partition(":")[0])) if isinstance(statement, str) and ":" in statement else None


# ---------------------------------------------------------------------------
# the verdicts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Judged:
    """One valid verdict of the model on a declared claim, from the slice ``slice``."""

    verdict: str
    slice: str
    rationale: str
    facts: tuple[dict, ...]


def verdict_revision(claim: dict, judged: list[Judged]) -> Proposal | None:
    """One revision of a declared claim from every verdict on it: ``refuted`` always wins (the rules of phase 6).

    ``None`` when the revision would be equal to the last one (same ``status``, ``evidence``, ``refuted_by`` and
    ``refutation``): a claim judged again with nothing new gets no new revision. A rationale is added to the refutation
    only when it is not already one of its parts (the text between ``"; "``), and the conflict note is not repeated for
    the same slices. With opposite verdicts, or a confirmation of a claim already refuted, ``refuted_by`` holds the facts
    of both sides and the refutation says so.
    """
    refuting = [item for item in judged if item.verdict == "refuted"]
    confirming = [item for item in judged if item.verdict == "confirmed"]
    facts = list({fact["fact_id"]: fact for item in refuting + confirming for fact in item.facts}.values())
    slices = sorted({item.slice for item in judged})
    if refuting or claim["status"] == "refuted":
        refuted_by = _unique(list(claim.get("refuted_by") or []) + [fact["fact_id"] for fact in facts])
        old = (claim.get("refutation") or "") if claim["status"] == "refuted" else ""
        parts = _MARKERS_RE.sub("", old).split("; ") if old else []
        reasons = ([old] if old else []) + [r for r in _unique(item.rationale for item in refuting) if r not in parts]
        text = "; ".join(reasons)
        if confirming:
            where = ", ".join(sorted({item.slice for item in confirming}))
            note = f" [conflicting verdict: confirmed on {where}; refuted wins]"
            if note not in old:
                text += note
        if claim["status"] == "confirmed":
            text += " [previously confirmed]"
        revised = revise(claim, status="refuted", refuted_by=refuted_by, refutation=text)
    else:
        evidence = list(claim["evidence"])
        evidence += [fact["fact_id"] for fact in facts if fact["fact_id"] not in evidence]
        revised = revise(claim, status="confirmed", evidence=evidence)
    if all(revised.get(key) == claim.get(key) for key in ("status", "evidence", "refuted_by", "refutation")):
        return None
    summary = f"{claim['id']}: {revised['status']} by the code of {', '.join(slices)}"
    return Proposal(claim["id"], "revise", revised, tuple(facts), summary)


# ---------------------------------------------------------------------------
# the state of one ingest
# ---------------------------------------------------------------------------


class _State:
    """State of one ingest: the slices sent, the ids and the groups in use, the proposals made, what was rejected."""

    def __init__(self, args: dict, claims: dict[str, dict], sources: CitedSources) -> None:
        self.slices = _by_key(args.get("slices"), "slice")
        self.declared = _by_key(args.get("declared"), "id")
        self.claims, self.sources, self.ids = claims, sources, set(claims)
        self.groups = {claim["conflict_group"] for claim in claims.values() if isinstance(claim.get("conflict_group"), str)}
        self.named = {key for key in map(_state_of, claims.values()) if key is not None}
        self.rejected: list[tuple[str, str]] = []
        self.created: list[Proposal] = []
        self.regrouped: dict[str, Proposal] = {}  # server rule id -> the revise that puts it in a group, one per run
        self.judged: dict[str, list[Judged]] = defaultdict(list)

    def reject(self, description: str, reason: str) -> None:
        self.rejected.append((description, reason))

    def slice_of(self, name: Any) -> dict | None:
        """The entry of ``args["slices"]`` named ``name``; ``None`` unless it is a string that was sent (untrusted input)."""
        return self.slices.get(name) if isinstance(name, str) else None

    def facts(self, label: str, citations: Any, sent: set[str], confidence: float) -> list[dict] | None:
        """The valid facts, or ``None`` after rejecting ``label`` (the dropped citations are logged either way)."""
        facts, reasons = _valid_facts(FRONTEND, citations, sent, self.sources, confidence)
        if not facts:
            self.reject(label, "no valid citation" + (f" ({'; '.join(reasons)})" if reasons else ""))
            return None
        for number, reason in enumerate(reasons, start=1):
            self.reject(f"{label} (dropped citation {number})", reason)
        return facts

    def new_id(self, label: str, module: str) -> str | None:
        try:
            claim_id = next_claim_id(self.ids, FRONTEND.area_of(module))
        except ValueError as exc:
            self.reject(label, str(exc))
            return None
        self.ids.add(claim_id)
        return claim_id

    def screens(self, label: str, item: dict, value: Any) -> list[str] | None:
        """The screens of a rule: ids of the slice with or without ``SC:``, sorted, no repeat; ``None`` after rejecting."""
        sent = set(item.get("screens") or [])
        if value is not None and not isinstance(value, list):
            self.reject(label, REASON_SCREENS)
            return None
        found = []
        for entry in value or []:
            screen = entry.removeprefix("SC:") if isinstance(entry, str) else None
            if screen not in sent:
                self.reject(label, f"screen not in this slice: {_shown(entry)}")
                return None
            found.append(screen)
        if sent and not found:
            self.reject(label, REASON_NO_SCREEN)
            return None
        return sorted(set(found))

    # -- the rules and their groups ------------------------------------------------------------------------

    def rule(self, entry: Any) -> None:
        entry = entry if isinstance(entry, dict) else {}
        statement = _text(entry.get("statement"))
        label = statement or "<malformed rule>"
        confidence = _confidence(entry.get("confidence"))
        parts = [_text(entry.get(key)) for key in ("given", "when", "then")]
        if statement is None or confidence is None or None in parts:
            return self.reject(label, REASON_RULE)
        item = self.slice_of(entry.get("slice"))
        if item is None:
            return self.reject(label, f"slice not sent to the model: {_shown(entry.get('slice'))}")
        screens = self.screens(label, item, entry.get("screens"))
        if screens is None:
            return
        facts = self.facts(label, entry.get("citations"), set(item.get("sources") or []), confidence)
        if facts is None:
            return
        repo, module = split_slice(item["slice"])
        claim_id = self.new_id(label, module)
        if claim_id is None:
            return
        group, joining = self.group(label, entry, item)
        scope: dict[str, Any] = {"repos": [repo], "modules": [module]}
        if screens:
            scope["screens"] = screens
        claim: dict[str, Any] = {
            "id": claim_id, "rev": 1, "statement": statement, "kind": "design-recovery", "status": "inferred",
            "evidence": [fact["fact_id"] for fact in facts], "scope": scope,
        }
        if group is not None:
            claim["conflict_group"] = group
        claim["behavior"] = {**dict(zip(("given", "when", "then"), parts)), "phase": CLIENT_PHASE}
        self.created.append(Proposal(claim_id, "create", claim, tuple(facts), f"{claim_id}: client rule of {item['slice']}"))
        for member in joining:
            revised = revise(self.claims[member], conflict_group=group)
            summary = f"{member}: conflict group {group} with {claim_id}"
            self.regrouped[member] = Proposal(member, "revise", revised, (), summary)

    def group(self, label: str, entry: dict, item: dict) -> tuple[str | None, list[str]]:
        """``(group, the server rules that join it)`` for a rule of the client; ``(None, [])`` when it has no group."""
        members = self.members(label, entry.get("conflicts_with"), item)
        if not members:
            return None, []
        held = {member: self.group_of(member) for member in members}
        existing = next((group for group in held.values() if group is not None), None)
        if existing is None:
            group = self.new_group(label, entry.get("conflict_group"))
            return (group, members) if group is not None else (None, [])
        for member, group in held.items():
            if group is not None and group != existing:
                self.reject(f"{label} (conflicts_with {member})", f"already in the group {group}")
        return existing, [member for member, group in held.items() if group is None]

    def members(self, label: str, value: Any, item: dict) -> list[str]:
        """The server rules of ``conflicts_with`` that can be members: sent for the slice and live, once each."""
        if value is None:
            return []
        if not isinstance(value, list):
            self.reject(f"{label} (conflicts_with)", REASON_MEMBERS)
            return []
        sent = set(item.get("server_rules") or [])
        members: list[str] = []
        for member in value:
            what = f"{label} (conflicts_with {_shown(member)})"
            if not isinstance(member, str) or member not in sent:
                self.reject(what, REASON_NOT_SENT)
            elif not _is_server_rule(self.claims.get(member), member):
                self.reject(what, REASON_NOT_LIVE)
            elif member not in members:
                members.append(member)
        return members

    def group_of(self, member: str) -> str | None:
        """The group of a server rule: the one of its last revision, or the one this run has given it."""
        pending = self.regrouped.get(member)
        group = (pending.claim if pending is not None else self.claims[member]).get("conflict_group")
        return group if isinstance(group, str) else None

    def new_group(self, label: str, slug: Any) -> str | None:
        what = f"{label} (conflict group)"
        if not isinstance(slug, str) or len(slug) > MAX_SLUG_CHARS or _SLUG.fullmatch(slug) is None:
            self.reject(what, REASON_SLUG)
            return None
        group = f"cg#{slug}"
        if group in self.groups:
            self.reject(what, f"conflict group already used: {group}")
            return None
        self.groups.add(group)
        return group

    # -- the states ----------------------------------------------------------------------------------------

    def state(self, entry: Any) -> None:
        entry = entry if isinstance(entry, dict) else {}
        screen, name, description = entry.get("screen"), entry.get("name"), entry.get("description")
        if not all(isinstance(value, str) for value in (screen, name, description)):
            return self.reject("<malformed state entry>", REASON_STATE)
        screen = screen.removeprefix("SC:")
        label = f"state {name} of {screen}"
        item = self.slice_of(entry.get("slice"))
        if item is None:
            return self.reject(label, f"slice not sent to the model: {_shown(entry.get('slice'))}")
        if screen not in (item.get("screens") or []):
            return self.reject(label, f"screen not in this slice: {_shown(entry.get('screen'))}")
        if check_name(name):
            return self.reject(label, REASON_STATE_NAME)
        description = " ".join(description.split())
        if not description or len(description) > MAX_DESCRIPTION_CHARS:
            return self.reject(label, REASON_DESCRIPTION)
        name = " ".join(name.split())
        if (screen, _name_key(name)) in self.named:
            return self.reject(label, f"state already named for {screen}: {name}")
        facts = self.facts(label, entry.get("citations"), set(item.get("sources") or []), STATE_CONFIDENCE)
        if facts is None:
            return
        repo, module = split_slice(item["slice"])
        claim_id = self.new_id(label, module)
        if claim_id is None:
            return
        self.named.add((screen, _name_key(name)))
        claim = {
            "id": claim_id, "rev": 1, "statement": f"{name}: {description}", "kind": "design-recovery", "status": "inferred",
            "evidence": [fact["fact_id"] for fact in facts],
            "scope": {"repos": [repo], "modules": [module], "screens": [screen]},
        }
        self.created.append(Proposal(claim_id, "create", claim, tuple(facts), f"{claim_id}: state of {screen}"))

    # -- the verdicts --------------------------------------------------------------------------------------

    def verdict(self, entry: Any) -> None:
        entry = entry if isinstance(entry, dict) else {}
        claim_id, verdict, slice_name = entry.get("claim_id"), entry.get("verdict"), entry.get("slice")
        label = f"verdict {_shown(verdict)} on {_shown(claim_id)} ({_shown(slice_name)})"
        if verdict not in VERDICTS or not isinstance(claim_id, str):
            return self.reject(label, REASON_VERDICT)
        item, offered = self.slice_of(slice_name), self.declared.get(claim_id)
        if item is None or offered is None or slice_name not in (offered.get("slices") or []):
            return self.reject(label, REASON_NOT_OFFERED)
        claim = self.claims.get(claim_id) or {}
        if claim.get("kind") != "declared":
            return self.reject(label, "the claim is not a declared claim")
        if claim.get("status") not in JUDGED_STATUSES:
            return self.reject(label, f"the claim can no longer be judged (status {claim.get('status')})")
        facts = self.facts(label, entry.get("citations"), set(item.get("sources") or []), VERDICT_CONFIDENCE)
        if facts is None:
            return
        rationale = _text(entry.get("rationale")) or "see the cited code"
        self.judged[claim_id].append(Judged(verdict, slice_name, rationale, tuple(facts)))

    def revisions(self) -> list[Proposal]:
        """The ``revise`` of the server rules that joined a group (by id), then of the declared claims judged (by id)."""
        found = (verdict_revision(self.claims[claim_id], judged) for claim_id, judged in sorted(self.judged.items()))
        return [self.regrouped[member] for member in sorted(self.regrouped)] + [item for item in found if item is not None]


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------


def ingest(
    project_root: Path | str,
    result_path: Path | str,
    *,
    sdlc_local: Path | None = None,
    checkouts_dir: Path | None = None,
    now: Callable[[], datetime] | None = None,
) -> IngestRun:
    """Check the result of the workflow ``sdlc-asis-frontend-rules`` against the code at the pin; write the proposals.

    A rule of the client becomes the creation of an ``AS-<AREA>-NNN`` claim with ``behavior.phase = "frontend"``, and a
    ``conflict_group`` when it contradicts a rule of the server (the server rules that join the group are revised); a
    state becomes a claim without ``behavior``; a verdict on a declared claim becomes a revision (DP04b-12). Nothing in
    the result is trusted. The ledger is not touched (``apply`` does that); one line goes to ``as-is/cost-log.jsonl``.
    ``rules_seen`` is the number of rules and states of the result (the entries that make a claim), as phase 6 counts its
    names: a result with some and no proposal is the one the command calls refused.

    Raises:
        ScanRefused: a setting is invalid.
        ScanEnvironmentError: the result or ``args.json`` cannot be read, the inventory is missing, a checkout is missing.
    """
    root = Path(project_root)
    clock = now or utc_now
    document = read_result(result_path)
    args = read_args(root, FRONTEND)
    if not isinstance(args, dict):
        raise ScanEnvironmentError(
            f"{FRONTEND.args_path} is not a document of frontend-prepare: run `frontend-prepare` first"
        )
    cfg = _settings(root, sdlc_local, checkouts_dir)
    targets = {target.id: target for target in _targets(root)[0]}
    languages = {  # the language the payload was redacted in, so the quote of the model is read in the same text
        (row["repo"], row["path"]): PAYLOAD_LANGUAGE.get(row["language"], row["language"])
        for row in read_rows(root, INVENTORY_PATH, "run `scan` first")
    }
    rules, states = _list_of(document, "rules"), _list_of(document, "states")
    with ExitStack() as stack:
        state = _State(args, _claims_last_rev(root), CitedSources(stack, root, cfg, targets, languages))
        for entry in rules:
            state.rule(entry)
        for entry in states:
            state.state(entry)
        for entry in _list_of(document, "verdicts"):
            state.verdict(entry)
    revisions = state.revisions()
    path = root / FRONTEND.proposals_path
    write_proposals(
        path, phase=FRONTEND.phase, proposals=state.created + revisions, claims_sha256=ledger_sha256(root),
        extra={"prompt_version": PROMPT_VERSION, "rejected": [list(item) for item in state.rejected]},
    )
    log_cost(root, FRONTEND, args, document, clock)
    return IngestRun(path, len(state.created), len(revisions), state.rejected, len(rules) + len(states))
