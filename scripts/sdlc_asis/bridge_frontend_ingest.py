"""Phase 4, the LLM half: ``ingest`` checks the result of the workflow ``sdlc-asis-frontend-rules`` (plan 04b, Task 11).

``bridge_frontend.prepare`` sends the model the pages and the scripts of a purchased slice; the model answers with three
kinds of entries and nothing in them is trusted (invariants 3 and 7). ``ingest`` checks each one against the arguments
that ``prepare`` left (``as-is/.work/frontend/args.json``) and against the code at the pin, and writes
``as-is/.work/frontend/proposals.json``. The ledger is written by ``apply`` only, and one line goes to
``as-is/cost-log.jsonl``. It does not use ``bridge_common.ingest_document``: that has the shape of the rules of phase 3
(contracts, section 5, R91). It uses the primitives under it (``check_citation``, ``CitedSources``) and the code of
phase 6 (``bridge_capabilities``): ``check_name``, ``checked_facts`` (the citations of an entry and the lines of the
report), ``verdict_revision``, ``_encodable`` and ``_clean`` are called, not copied, so that the two phases write the same
text in the ledger. The shape of the claims is DP04b-12. A string of the result that cannot be written as UTF-8 (a lone
surrogate) rejects its entry (``not valid UTF-8 text``) and the lines of the report carry it with a ``?``: one entry
never costs the proposals of the others.

* ``rules[]``, the validation rules of the client. A rule is a ``design-recovery`` claim with ``status: inferred`` and
  ``behavior = {given, when, then, phase: "frontend"}`` (DP04b-11). Its ``scope`` holds the repo, the module and the
  screens (the ids without ``SC:``, a subset of the screens the slice reaches: its pages and the pages that include its
  scripts, ``bridge_frontend``). Every citation must name a file of ``sources`` of
  the slice and its quote must be in the redacted lines at the pin (redacted in the language the payload was: an html
  page as ``jsp``, ``bridge_frontend.PAYLOAD_LANGUAGE``): a rule of the client cites the client, and ties the server's
  rules to itself with ``conflicts_with``, never with a citation.
* ``conflicts_with`` and ``conflict_group``. ``conflicts_with`` holds ids of rules of the server that ``prepare`` sent for
  the slice and that are still live rules of the server in the ledger (``bridge_frontend.is_server_rule``, the predicate
  that ``prepare`` sends by). If one of them is in a group already, the rule of
  the client takes that group (the first one in the order of ``conflicts_with`` when they are in different groups: the
  others are left out and logged). Else the group is ``cg#<slug>`` with the slug of the model, which must be
  ``[a-z0-9][a-z0-9-]*`` (``fullmatch``), at most 40 characters and not used in the ledger or by an earlier rule of the
  run (the slug is compulsory when ``conflicts_with`` is not empty: without one, the rule is born with no group). Every
  server rule that is not in the group yet gets a ``revise`` that adds it, ONE per rule and per run (a second
  rule of the run that names the same server rule sees it in the group of the first). A member that cannot be taken
  takes out only itself, a bad slug takes out the group: in both cases the rule of the client is born anyway, without
  a group if no member is left (the group is a proposal of the model that the person confirms with ``apply``).
  A rule whose statement (blanks collapsed, case ignored) and screens are those of a live rule of phase 4 that the ledger
  has already is not born again: ``already in the ledger as <id>``, so that the same result run again after ``apply`` makes
  nothing. The same holds for an earlier rule of the same result (``already proposed in this result as <id>``): of two equal
  rules the first is born, and one that was turned away for its citations or its screens does not count.
* ``states[]``, the names of the states of the screens: a ``design-recovery`` claim with ``status: inferred``, no
  ``behavior``, one screen in ``scope.screens`` and the statement ``"<name>: <description>"``. The name and the
  description follow the rules of phase 6 (``bridge_capabilities.check_name`` and ``MAX_DESCRIPTION_CHARS``). The name is
  stored as ``" ".join(name.split())``. A state that the ledger has already (same screen and same name, ignoring case)
  or that an earlier entry of the run has is not made twice.
* ``verdicts[]``, the judgements on declared claims, with the function of phase 6 (``verdict_revision``): ``refuted``
  always wins, a claim judged again with nothing new gets no revision. The scope of the claim is not touched (phase 6
  adds the capabilities that judged; here there is nothing to add: the claim was offered by its screens or its endpoints).
  ``Judged.capability`` is the slice.

A result may hold rules, states and verdicts of the slices that ``prepare`` sent and of none other. The proposals are in
the order: the claims created (rules, then states, in the order of the result), the ``revise`` of the server rules that
join a group (by id), the ``revise`` of the declared claims (by id).
"""
from __future__ import annotations

import re
from collections import defaultdict
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import bridge_capabilities
from .bridge_capabilities import (
    MAX_DESCRIPTION_CHARS, REASON_TEXT, VERDICTS, Judged, _clean, _encodable, _shown, check_name, checked_facts,
)
from .bridge_common import (
    VERDICT_CONFIDENCE, CitedSources, IngestResult, _confidence, _list_of, _text, log_cost, read_args, read_result,
    read_rows, split_slice, utc_now,
)
from .bridge_frontend import FRONTEND, JUDGED_STATUSES, PAYLOAD_LANGUAGE, PROMPT_VERSION, is_server_rule
from .fe_outputs import name_key, state_of
from .inventory import INVENTORY_PATH
from .scan import ScanEnvironmentError, _claims_last_rev, _settings, _targets
from .writer import Proposal, ledger_sha256, next_claim_id, revise, write_proposals

__all__ = ["IngestRun", "Judged", "STATE_CONFIDENCE", "ingest", "verdict_revision"]

IngestRun = IngestResult  # proposals_path, created, revised, rejected, rules_seen (DP04b-12)
STATE_CONFIDENCE = VERDICT_CONFIDENCE  # a state carries no confidence from the model: a fixed, middling one
MAX_SLUG_CHARS = 40
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")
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
REASON_ALREADY = "already in the ledger as {}"
REASON_SAME_RESULT = "already proposed in this result as {}"


def _same_statement(statement: str) -> str:
    """A statement as the ledger compares the rules of the client: blanks collapsed, case ignored."""
    return " ".join(statement.split()).casefold()


def _client_rule(claim: dict) -> tuple[str, tuple[str, ...]] | None:
    """``(statement, screens)`` of a live rule of this phase (``design-recovery``, not refuted, ``behavior.phase`` the one
    of the bridge) as ``_State.rule`` compares them, else ``None``."""
    behavior, scope, statement = claim.get("behavior"), claim.get("scope"), claim.get("statement")
    if claim.get("kind") != "design-recovery" or claim.get("status") == "refuted" or not isinstance(statement, str):
        return None
    if not isinstance(behavior, dict) or behavior.get("phase") != FRONTEND.phase:
        return None
    screens = scope.get("screens") if isinstance(scope, dict) else None
    found = {item.removeprefix("SC:") for item in screens if isinstance(item, str)} if isinstance(screens, list) else set()
    return _same_statement(statement), tuple(sorted(found))


def _by_key(items: Any, key: str) -> dict[str, dict]:
    """The objects of a list of ``args.json`` by their string ``key``; whatever else is in the list is left out."""
    return {
        item[key]: item for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and isinstance(item.get(key), str)
    }


# ---------------------------------------------------------------------------
# the verdicts
# ---------------------------------------------------------------------------


def _keep_scope(scope: dict, _judged: list[Judged]) -> dict:
    """The scope of a declared claim judged by the code of a slice is the one it had: it was offered by its screens or its
    endpoints, and nothing says who judged it but the summary and the facts (phase 6 adds the capabilities here)."""
    return scope


def verdict_revision(claim: dict, judged: list[Judged]) -> Proposal | None:
    """One revision of a declared claim from every verdict on it: ``bridge_capabilities.verdict_revision``, the function
    of phase 6 (``refuted`` always wins, a claim judged again with nothing new gets no revision, the notes of the
    refutation are written and read in one place), with the scope of the claim left alone and the summary naming the
    slices (``Judged.capability`` is the slice, and so is ``Judged.tree``)."""
    return bridge_capabilities.verdict_revision(claim, judged, scope_of=_keep_scope, judges="the code of")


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
        self.named = {key for key in map(state_of, claims.values()) if key is not None}
        self.client_rules: dict[tuple[str, tuple[str, ...]], str] = {}  # a live rule of phase 4 -> its id (the first one)
        for claim_id, claim in sorted(claims.items()):
            key = _client_rule(claim)
            if key is not None:
                self.client_rules.setdefault(key, claim_id)
        self.rejected: list[tuple[str, str]] = []
        self.created: list[Proposal] = []
        self.regrouped: dict[str, Proposal] = {}  # server rule id -> the revise that puts it in a group, one per run
        self.judged: dict[str, list[Judged]] = defaultdict(list)

    def reject(self, description: str, reason: str) -> None:
        self.rejected.append((_clean(description), _clean(reason)))

    def slice_of(self, name: Any) -> dict | None:
        """The entry of ``args["slices"]`` named ``name``; ``None`` unless it is a string that was sent (untrusted input)."""
        return self.slices.get(name) if isinstance(name, str) else None

    def facts(self, label: str, citations: Any, sent: set[str], confidence: float) -> list[dict] | None:
        """The valid facts, or ``None`` after rejecting ``label`` (the dropped citations are logged either way)."""
        return checked_facts(FRONTEND, label, citations, sent, self.sources, confidence, self.reject)

    def new_id(self, label: str, module: str) -> str | None:
        try:
            claim_id = next_claim_id(self.ids, FRONTEND.area_of(module))
        except ValueError as exc:
            self.reject(label, str(exc))
            return None
        self.ids.add(claim_id)
        return claim_id

    def screens(self, label: str, item: dict, value: Any) -> list[str] | None:
        """The screens of a rule: ids of the screens the slice reaches (``args.json``) with or without ``SC:``, sorted, no
        repeat; ``None`` after rejecting."""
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
        if not _encodable(statement, *parts):
            return self.reject(label, REASON_TEXT)
        item = self.slice_of(entry.get("slice"))
        if item is None:
            return self.reject(label, f"slice not sent to the model: {_shown(entry.get('slice'))}")
        screens = self.screens(label, item, entry.get("screens"))
        if screens is None:
            return
        same = (_same_statement(statement), tuple(screens))
        known = self.client_rules.get(same)
        if known is not None:
            return self.reject(label, (REASON_ALREADY if known in self.claims else REASON_SAME_RESULT).format(known))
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
        claim["behavior"] = {**dict(zip(("given", "when", "then"), parts)), "phase": FRONTEND.phase}
        self.created.append(Proposal(claim_id, "create", claim, tuple(facts), f"{claim_id}: client rule of {item['slice']}"))
        self.client_rules[same] = claim_id  # the next rule of the result with this statement and these screens is a copy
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
            elif not is_server_rule(self.claims.get(member)):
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
        if not _encodable(name, description):
            return self.reject(label, REASON_TEXT)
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
        if (screen, name_key(name)) in self.named:
            return self.reject(label, f"state already named for {screen}: {name}")
        facts = self.facts(label, entry.get("citations"), set(item.get("sources") or []), STATE_CONFIDENCE)
        if facts is None:
            return
        repo, module = split_slice(item["slice"])
        claim_id = self.new_id(label, module)
        if claim_id is None:
            return
        self.named.add((screen, name_key(name)))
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
        rationale = _text(entry.get("rationale")) or "see the cited code"
        if not _encodable(rationale):
            return self.reject(label, REASON_TEXT)
        facts = self.facts(label, entry.get("citations"), set(item.get("sources") or []), VERDICT_CONFIDENCE)
        if facts is None:
            return
        self.judged[claim_id].append(Judged(verdict, slice_name, slice_name, rationale, tuple(facts)))

    def revisions(self) -> list[Proposal]:
        """The ``revise`` of the server rules that joined a group (by id), then of the declared claims judged (by id)."""
        found = (verdict_revision(self.claims[claim_id], judged) for claim_id, judged in sorted(self.judged.items()))
        return [self.regrouped[member] for member in sorted(self.regrouped)] + [item for item in found if item is not None]


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------


def _cost_args(args: dict, names: list[str]) -> dict:
    """What ``log_cost`` reads of ``args.json``, as far as it is what ``prepare`` writes: the slices that the ingest took
    (the same ones as ``_State``) and, for each, the estimates that are whole numbers."""
    found = args.get("estimates")
    estimates = found if isinstance(found, dict) else {}
    kept = {}
    for name in names:
        item = estimates.get(name)
        item = item if isinstance(item, dict) else {}
        kept[name] = {
            key: item[key] for key in ("tokens_in", "tokens_out")
            if isinstance(item.get(key), int) and not isinstance(item.get(key), bool)
        }
    return {"slices": [{"slice": name} for name in names], "estimates": kept}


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
    log_cost(root, FRONTEND, _cost_args(args, list(state.slices)), document, clock)
    return IngestRun(path, len(state.created), len(revisions), state.rejected, len(rules) + len(states))
