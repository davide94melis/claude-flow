"""Phase 6, the LLM half: ``prepare`` builds one egress-guarded payload per level-1 capability tree (plan 04d).

The model names capabilities and judges declared claims, and it reads payloads and nothing else (invariants 3 and 7).
The payload of a tree is a ``doc`` source ``as-is/capability-map.csv#<tree>`` (the outline of the tree, its units and its
rules as text: it is not citable, ``check_citation`` reads only ``@repo/path``) followed by the code of the purchased
files of the tree: the ``code`` text files of the slices of ``as-is/slice-selection.json``, in a repo that is granted and
pinned. Every payload goes through ``egress.build_payload`` (redacted, refused if a personal datum is left, logged), and
all of them are built before any file is written, so a blocked payload leaves nothing on disk.

``prepare`` writes ``as-is/.work/capabilities/args.json`` (the contract keys of the workflow, plus ``skipped`` and
``estimates``). A tree is sent when it has a capability to name or a declared claim to judge. ``payload_path`` is
absolute (ruling R53). The statements of the declared claims enter the prompt, so they go through the egress builder as
one payload of ``doc`` sources ``as-is/claims.jsonl#<id>`` (``prompt`` ``capabilities-names:declared``, counts only).
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

from .bridge import _selected_slices
from .bridge_common import (
    VERDICT_CONFIDENCE, CitedSources, IngestResult, PhaseBridge, _confidence, _list_of, _text, _valid_facts, log_cost,
    read_args, read_result, read_rows, utc_now,
)
from .capabilities import MAP_PATH, PROMPT_NAME, PROMPT_VERSION, MapRow, descendant_units, read_map, rule_claims
from .communities import cap_key, parse_cap_id
from .config import interaction_language, usd_per_mtok
from .egress import EGRESS_LOG, PayloadSource, ValueNumbering, build_payload, redact
from .inventory import INVENTORY_PATH
from .render_capabilities import name_claims
from .render_slices import _fixed
from .repos import RepoError, RepoSnapshot
from .rules import CLAIMS_PATH
from .scan import ScanEnvironmentError, ScanRefused, _claims_last_rev, _gate, _open, _settings, _targets
from .slices import estimate_cost, scope_intersects, slice_id, tokens_with_agent_context
from .spans import file_sha256, repo_source
from .writer import Proposal, ledger_sha256, next_claim_id, revise, write_proposals

WORK_DIR = "as-is/.work/capabilities"
ARGS_PATH = f"{WORK_DIR}/args.json"
PROPOSALS_PATH = f"{WORK_DIR}/proposals.json"
DECLARED_PROMPT = f"{PROMPT_NAME}:declared"  # the egress-log name of the declared statements
DECLARED_TOPICS = frozenset({"architecture", "risk", "history"})
JUDGED_STATUSES = frozenset({"declared", "confirmed", "refuted"})
AREA = "CAP"
MAX_NAME_CHARS = 80
MAX_DESCRIPTION_CHARS = 300
VERDICTS = ("confirmed", "refuted")
REASON_NAME = "malformed name: a verb and an object, at most 80 characters, no colon or line break"
REASON_NAME_ENTRY = "malformed name entry: capability, name, description and a numeric confidence are required"
REASON_DESCRIPTION = "malformed description: one sentence of at most 300 characters"
REASON_VERDICT = "malformed verdict: claim_id, capability and verdict (confirmed or refuted) are required"
AGENTS_PER_TREE = 1
USD_PLACES = 4
REASON_NOT_L1 = "not a level-1 capability of the map"
REASON_NO_FILE = "no file of a selected slice in a granted and pinned repo"
REASON_NOTHING = "nothing to name and no declared claim to judge"
REASON_TEXT = "not valid UTF-8 text"


def _area(module: str) -> str:
    """Every claim of the phase has the area ``CAP``, whatever the module."""
    return AREA


CAPABILITIES = PhaseBridge(
    phase="capabilities", work_dir=WORK_DIR, prompt_name=PROMPT_NAME, prompt_version=PROMPT_VERSION,
    rules_path="as-is/capabilities.yaml", extractor="regex+llm", extractor_version="1.0", method="static-read",
    area_of=_area,
)


# ---------------------------------------------------------------------------
# pure functions
# ---------------------------------------------------------------------------


def bought_units(inventory: list[dict], selection: list[str], readable: set[str]) -> dict[str, tuple[str, str]]:
    """``F:@repo/path`` -> ``(repo, module)`` of the ``code`` text files of the selected slices, in the repos read."""
    chosen = set(selection)
    return {
        "F:" + repo_source(row["repo"], row["path"]): (row["repo"], row["module"])
        for row in inventory
        if row["role"] == "code" and row["content"] == "text" and row["repo"] in readable
        and slice_id(row["repo"], row["module"]) in chosen
    }


def _structure(rows: Iterable[MapRow]) -> tuple[dict[str, list[str]], dict[str, str]]:
    """``(children, parent)`` among the capabilities of the map."""
    children: dict[str, list[str]] = {}
    parent: dict[str, str] = {}
    for row in rows:
        if row.member_kind == "capability":
            kids = children.setdefault(row.capability, [])
            if row.member not in kids:
                kids.append(row.member)
            parent[row.member] = row.capability
    return children, parent


def _tree_members(tree: str, children: Mapping[str, list[str]]) -> list[str]:
    found = [tree]
    for cap in found:
        found.extend(sorted(children.get(cap, ()), key=cap_key))
    return found


def _level(cap: str) -> int:
    parsed = parse_cap_id(cap)
    return parsed[0] if parsed else 0


def l1_trees(rows: Iterable[MapRow]) -> list[str]:
    """The level-1 capabilities of the map, in order."""
    return sorted({row.capability for row in rows if row.level == 1}, key=lambda cap: (parse_cap_id(cap) or (0, 0))[1])


def to_name(rows: Iterable[MapRow], bought: Mapping[str, tuple[str, str]], named: set[str]) -> dict[str, list[str]]:
    """Tree (level 1) -> the capabilities the model has to name (DP04d-9); trees with none are left out.

    A capability is named when it is on level 3 or has more than one child, holds at least one purchased file among
    its descendant units, and has no name in the ledger yet (``named``).
    """
    rows = list(rows)
    children, _parent = _structure(rows)
    units = descendant_units(rows)
    result: dict[str, list[str]] = {}
    for tree in l1_trees(rows):
        found = [
            cap for cap in sorted(_tree_members(tree, children), key=cap_key)
            if (_level(cap) == 3 or len(children.get(cap, ())) > 1)
            and any(unit in bought for unit in units.get(cap, ()))
            and cap not in named
        ]
        if found:
            result[tree] = found
    return result


def tree_outline(tree: str, rows: Iterable[MapRow], to_name: set[str], rules: Mapping[str, str]) -> str:
    """The text of the ``doc`` source of a tree: capabilities, units and rules, indented by level."""
    rows = list(rows)
    children, _parent = _structure(rows)
    members: dict[str, list[MapRow]] = {}
    for row in rows:
        if row.member_kind != "capability":
            members.setdefault(row.capability, []).append(row)
    lines = [f"capability tree {tree}"]

    def walk(cap: str) -> None:
        level = _level(cap)
        mark = " [to name]" if cap in to_name else ""
        lines.append(f"{'  ' * (level - 1)}{cap} level {level}{mark}")
        for kid in sorted(children.get(cap, ()), key=cap_key):
            walk(kid)
        pad = "  " * level
        own = sorted(members.get(cap, ()), key=lambda r: (r.member_kind == "rule", r.member))
        for row in own:
            if row.member_kind == "rule":
                claim_id = row.member[len("RULE:"):]
                text = " ".join(str(rules.get(claim_id, "")).split())
                lines.append(f"{pad}rule {claim_id}: {text}" if text else f"{pad}rule {claim_id}")
            else:
                lines.append(f"{pad}unit {row.member}")

    walk(tree)
    return "\n".join(lines) + "\n"


def _strings(scope: Mapping[str, Any], key: str) -> list[str]:
    value = scope.get(key)
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def declared_for(claims: Mapping[str, dict], trees_reach: Mapping[str, set[tuple[str, str]]]) -> list[dict]:
    """The declared claims the model may judge (DP04d-11): ``{id, statement, labels, trees}``, by claim id.

    Last revision, ``kind: declared``, a ``topic`` of ``DECLARED_TOPICS``, a ``status`` of ``JUDGED_STATUSES`` and a
    non-empty ``scope.capabilities`` (its ``labels``). A claim with ``scope.interfaces`` or ``scope.jobs`` is not offered:
    the contracts (section 7) leave the interface claims to phase 5 and the job claims to phase 3. ``trees_reach`` is tree -> the ``(repo, module)`` of its purchased
    files: a claim goes to the trees its scope reaches (``scope_intersects``), to all of them when the scope has neither
    ``repos`` nor ``modules``. A tree with no purchased file gets none.
    """
    offered = []
    for claim_id, claim in sorted(claims.items()):
        if claim.get("kind") != "declared" or claim.get("status") not in JUDGED_STATUSES:
            continue
        if claim.get("topic") not in DECLARED_TOPICS:
            continue
        scope = claim.get("scope")
        labels = _strings(scope, "capabilities") if isinstance(scope, Mapping) else []
        if not labels or isinstance(scope, Mapping) and (_strings(scope, "interfaces") or _strings(scope, "jobs")):
            continue
        open_scope = not _strings(scope, "repos") and not _strings(scope, "modules")
        reached = [
            tree for tree, reach in sorted(trees_reach.items())
            if reach and (open_scope or any(scope_intersects(scope, repo, module) for repo, module in reach))
        ]
        if reached:
            offered.append({"id": claim_id, "statement": claim["statement"], "labels": labels, "trees": reached})
    return offered


def payload_file_name(tree: str) -> str:
    return f"{tree}.payload.md"


# ---------------------------------------------------------------------------
# prepare
# ---------------------------------------------------------------------------


def _guarded_declared(root: Path, declared: list[dict], clock: Callable[[], datetime]) -> list[dict]:
    """The declared claims with their statements through the egress builder (one log line for all of them).

    Rewritten here, not imported from ``bridge``, because it carries the name and the version of the prompt of this
    phase. ``test_guarded_declared_copy_redacts_like_the_phase_3_original`` keeps it equal to the original.
    The text that goes into ``args.json`` is the redaction numbered in the same order as in the payload.
    """
    if not declared:
        return []
    sources = [PayloadSource(f"{CLAIMS_PATH}#{item['id']}", item["statement"], "doc", None) for item in declared]
    build_payload(sources, prompt=DECLARED_PROMPT, prompt_version=PROMPT_VERSION, log_path=root / EGRESS_LOG, now=clock)
    numbering = ValueNumbering()
    return [{**item, "statement": redact(item["statement"], numbering=numbering).text} for item in declared]


def _estimate_lines(estimates: dict[str, Any]) -> dict[str, dict]:
    """One agent per tree (``AGENTS_PER_TREE``): phase 3 counts two per slice, so ``bridge`` has its own copy."""
    return {
        name: {
            "tokens_in": item.tokens_in, "tokens_out": item.tokens_out, "usd": _fixed(item.usd, USD_PLACES),
            "agents": AGENTS_PER_TREE,
            "tokens_with_agent_context": tokens_with_agent_context(item, agents=AGENTS_PER_TREE),
        }
        for name, item in estimates.items()
    }


def _sources_of_tree(
    snapshots: dict[str, RepoSnapshot], files: list[str], rows_by_unit: Mapping[str, dict]
) -> list[PayloadSource]:
    sources = []
    for unit in files:
        row = rows_by_unit[unit]
        text = snapshots[row["repo"]].read_text(row["path"])
        if text is not None:
            sources.append(PayloadSource(unit[2:], text, row["role"], row["language"]))
    return sources


def prepare(
    project_root: Path | str,
    *,
    trees: list[str] | None = None,
    sdlc_local: Path | None = None,
    checkouts_dir: Path | None = None,
    now: Callable[[], datetime] | None = None,
) -> Path:
    """Build the payloads and ``args.json`` of the workflow ``sdlc-asis-capabilities-names``; return the path of ``args.json``.

    The trees are ``trees`` or every level-1 capability of ``as-is/capability-map.csv``. Every payload is built (and
    logged) before any file is written.

    Raises:
        ScanRefused: the project fails the gate, a setting is invalid, or the map is malformed.
        ScanEnvironmentError: the map or the selection is missing, phase 1 not run, a checkout missing.
        egress.EgressBlocked, egress.EgressRefused: a payload may not leave; the message holds counts only.
    """
    root = Path(project_root)
    clock = now or utc_now
    _gate(root, sdlc_local, checkouts_dir)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    try:
        usd_in, usd_out = usd_per_mtok(cfg)
        language = interaction_language(cfg)
    except ValueError as exc:
        raise ScanRefused(f"invalid setting: {exc}") from exc
    rows = read_map(root)
    if rows is None:
        raise ScanEnvironmentError(f"{MAP_PATH} not found: run `capabilities-build` first")
    selection = _selected_slices(root)
    inventory = read_rows(root, INVENTORY_PATH, "run `scan` first")
    targets = {target.id: target for target in _targets(root)[0]}
    bought = bought_units(inventory, selection, set(targets))
    rows_by_unit = {"F:" + repo_source(row["repo"], row["path"]): row for row in inventory}
    claims = _claims_last_rev(root)
    named = set(name_claims(claims))
    todo = to_name(rows, bought, named)
    units = descendant_units(rows)
    children, parent = _structure(rows)
    existing = l1_trees(rows)
    wanted = list(dict.fromkeys(trees)) if trees else existing
    skipped: list[dict] = []
    candidates: list[str] = []
    for tree in wanted:
        if tree not in existing:
            skipped.append({"tree": tree, "reason": REASON_NOT_L1})
        elif not any(unit in bought for unit in units.get(tree, ())):
            skipped.append({"tree": tree, "reason": REASON_NO_FILE})
        else:
            candidates.append(tree)
    reach = {
        tree: {bought[unit] for unit in units.get(tree, ()) if unit in bought} for tree in candidates
    }
    offered = declared_for(claims, reach)
    judged = {tree for item in offered for tree in item["trees"]}
    rules = {rule["id"]: rule["statement"] for rule in rule_claims(claims)}
    plans: dict[str, list[str]] = {}
    for tree in candidates:
        if todo.get(tree) or tree in judged:
            plans[tree] = sorted(unit for unit in units[tree] if unit in bought)
        else:
            skipped.append({"tree": tree, "reason": REASON_NOTHING})
    built: dict[str, Any] = {}
    chars: dict[str, int] = {}
    code_sources: dict[str, list[str]] = {}
    with ExitStack() as stack:
        snapshots: dict[str, RepoSnapshot] = {}
        for tree, files in plans.items():
            for repo in sorted({bought[unit][0] for unit in files} - set(snapshots)):
                snapshots[repo] = _open(stack, root, cfg, targets[repo])
            try:
                code = _sources_of_tree(snapshots, files, rows_by_unit)
            except RepoError as exc:
                raise ScanEnvironmentError(f"cannot read tree {tree} at the pin: {exc}") from exc
            outline = PayloadSource(
                f"{MAP_PATH}#{tree}", tree_outline(tree, rows, set(todo.get(tree, ())), rules), "doc", None
            )
            sources = [outline, *code]
            chars[tree] = sum(len(source.text) for source in sources)
            code_sources[tree] = [source.source_file for source in code]
            built[tree] = build_payload(
                sources, prompt=PROMPT_NAME, prompt_version=PROMPT_VERSION, log_path=root / EGRESS_LOG, now=clock
            )
    sent = set(built)
    declared = _guarded_declared(
        root, [{**item, "trees": [t for t in item["trees"] if t in sent]} for item in offered if sent & set(item["trees"])],
        clock,
    )  # before any file is written
    entries = _write_payloads(root, built, code_sources, rows, units, todo, children, parent)
    document = {
        "prompt_version": PROMPT_VERSION, "language": language, "model": None,
        "capability_map_sha256": file_sha256(root / MAP_PATH), "trees": entries, "declared": declared,
        "skipped": skipped, "estimates": _estimate_lines(estimate_cost(chars, usd_in, usd_out)),
    }
    path = root / ARGS_PATH
    path.write_bytes((json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return path


def _write_payloads(
    root: Path, built: dict[str, Any], code_sources: Mapping[str, list[str]], rows: list[MapRow],
    units: Mapping[str, frozenset[str]], todo: Mapping[str, list[str]], children: Mapping[str, list[str]],
    parent: Mapping[str, str],
) -> list[dict]:
    """Write ``<WORK_DIR>/<payload_file_name(tree)>`` for each payload; the ``trees`` of args (``payload_path`` absolute)."""
    (root / WORK_DIR).mkdir(parents=True, exist_ok=True)
    entries = []
    for tree, payload in built.items():
        target = root / WORK_DIR / payload_file_name(tree)
        target.write_bytes(payload.text.encode("utf-8"))
        files = set(code_sources[tree])
        capabilities = []
        for cap in sorted(_tree_members(tree, children), key=cap_key):
            own = sorted(unit[2:] for unit in units.get(cap, ()) if unit[2:] in files)
            capabilities.append({
                "id": cap, "level": _level(cap), "parent": parent.get(cap), "to_name": cap in todo.get(tree, ()),
                "sources": own,
            })
        entries.append({
            "tree": tree, "payload_path": target.resolve().as_posix(), "payload_sha256": payload.sha256,
            "sources": code_sources[tree], "capabilities": capabilities,
        })
    return entries


def summary_lines(args: dict) -> list[str]:
    """The lines the command prints after ``prepare``: the payload estimate of the trees sent, the same with the fixed
    context of the agents, and the trees skipped.

    The same three forms as ``bridge.summary_lines`` with ``tree(s)`` for ``slice(s)``; rewritten here because phase 3
    counts two agents per slice and phase 6 one per tree (``estimates`` already carries the count).
    """
    estimates = args.get("estimates", {})
    tokens_in = sum(item["tokens_in"] for item in estimates.values())
    tokens_out = sum(item["tokens_out"] for item in estimates.values())
    usd = _fixed(sum((Fraction(item["usd"]) for item in estimates.values()), Fraction(0)), 2)
    with_context = sum(item["tokens_with_agent_context"] for item in estimates.values())
    lines = [
        f"estimate: {len(args.get('trees', []))} tree(s), {tokens_in:,} tokens in / {tokens_out:,} out, about {usd} USD",
        f"with agent context: about {with_context:,} tokens (mostly cached input; payload-only USD above)",
    ]
    lines += [f"skipped {item['tree']}: {item['reason']}" for item in args.get("skipped", [])]
    return lines


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------


def check_name(name: Any) -> str:
    """``""`` when ``name`` is a capability name (DP04d-10), otherwise the reason it is not.

    At least two words, at most ``MAX_NAME_CHARS`` characters (spaces counted once), no colon, no line break of any kind
    (``str.splitlines``: ``\\n``, ``\\r``, U+2028, U+0085, VT, FF...) and no control character (Unicode category ``Cc``,
    tab included). The name is stored as ``" ".join(name.split())``.
    """
    if not isinstance(name, str) or ":" in name or len(name.splitlines()) > 1:
        return REASON_NAME
    if any(unicodedata.category(ch) == "Cc" for ch in name):
        return REASON_NAME
    words = name.split()
    if len(words) < 2 or len(" ".join(words)) > MAX_NAME_CHARS:
        return REASON_NAME
    return ""


def _shown(value: Any) -> str:
    """A string as it is, anything else as one line of JSON (for a message about an untrusted value)."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=repr)


def _unique(items: Iterable[Any]) -> list[Any]:
    return list(dict.fromkeys(items))


def _encodable(*values: Any) -> bool:
    """Whether every string of ``values`` can be written as UTF-8: a lone surrogate (an emoji that a JavaScript ``slice``
    cut in two) cannot, and ``write_proposals`` would stop on it and lose the proposals of the other entries. Phase 4 calls
    it too (``bridge_frontend_ingest``)."""
    try:
        for value in values:
            if isinstance(value, str):
                value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _clean(text: str) -> str:
    """``text`` with what cannot be written as UTF-8 replaced by ``?``: a line of the report is made of the words of the
    model (an id that it made up, a name)."""
    return text.encode("utf-8", "replace").decode("utf-8")


def checked_facts(
    bridge: PhaseBridge, label: str, citations: Any, sent: set[str], sources: CitedSources, confidence: float,
    reject: Callable[[str, str], None],
) -> list[dict] | None:
    """The valid facts of the citations of the entry ``label`` of a result, or ``None`` after rejecting the entry.

    A citation that is not valid is reported with ``reject`` as ``<label> (dropped citation N)`` and the entry keeps the
    others; with none valid the entry is rejected with ``no valid citation`` and the reason of each. One function for
    phase 6 and phase 4 (``bridge_frontend_ingest``), so that the lines of the report read the same.
    """
    facts, reasons = _valid_facts(bridge, citations, sent, sources, confidence)
    if not facts:
        reject(label, "no valid citation" + (f" ({'; '.join(reasons)})" if reasons else ""))
        return None
    for number, reason in enumerate(reasons, start=1):
        reject(f"{label} (dropped citation {number})", reason)
    return facts


@dataclass(frozen=True)
class Judged:
    """One valid verdict of the model on a declared claim, from the capability ``capability`` of the tree ``tree``.

    ``capability`` is the label of whoever judged: the capability here, and the slice in phase 4, that calls
    ``verdict_revision`` too (``bridge_frontend_ingest``) with the slice as ``capability`` and as ``tree``.
    """

    verdict: str
    capability: str
    tree: str
    rationale: str
    facts: tuple[dict, ...]


_MARKERS_RE = re.compile(r" \[(?:conflicting verdict: [^\]]*|previously confirmed)\]")


def _judges(judged: list[Judged]) -> list[str]:
    """The labels of whoever judged, once each, in a fixed order: by capability number, then by name (a label that is not
    a capability id, as the slice of phase 4, has no number)."""
    return sorted({j.capability for j in judged}, key=lambda cap: (parse_cap_id(cap) or (0, 0), cap))


def capability_scope(scope: dict, judged: list[Judged]) -> dict:
    """The scope of a verdict revision of phase 6 (DP04d-11): the labels the claim has, then the capabilities that judged."""
    labels = list(scope.get("capabilities") or [])
    return {**scope, "capabilities": labels + [c for c in _judges(judged) if c not in labels]}


def verdict_revision(
    claim: dict, judged: list[Judged], *, scope_of: Callable[[dict, list[Judged]], dict] = capability_scope,
    judges: str = "the capabilities of",
) -> Proposal | None:
    """One revision of a declared claim from every verdict on it (DP04d-11): ``refuted`` always wins.

    ``None`` when the revision would be equal to the last one (same ``status``, ``scope``, ``evidence``, ``refuted_by``
    and ``refutation``): a claim judged again with nothing new gets no new revision. A rationale is added to the
    refutation only when it is not already one of its parts (the text between ``"; "``), and the conflict note is not
    repeated for the same capabilities.

    The capabilities that judged it are appended to ``scope.capabilities`` after the labels (``scope_of``, which gets the
    scope of the claim and the verdicts and returns the new scope; phase 4 passes a function that leaves it alone, and a
    claim with no scope does not get an empty one). ``judges`` is how the summary names them. With opposite verdicts, or
    a confirmation of a claim already refuted, ``refuted_by`` holds the facts of both sides and the refutation says so.
    The text of the refutation (the notes ``[conflicting verdict: ...]`` and ``[previously confirmed]``) is written
    here and read back by ``_MARKERS_RE`` here: the one place, for every phase that judges a declared claim.
    """
    refuting = [j for j in judged if j.verdict == "refuted"]
    confirming = [j for j in judged if j.verdict == "confirmed"]
    facts = list({f["fact_id"]: f for j in refuting + confirming for f in j.facts}.values())
    scope = scope_of(dict(claim.get("scope") or {}), judged)
    caps = _judges(judged)
    keep = {"scope": scope} if "scope" in claim or scope else {}
    if refuting or claim["status"] == "refuted":
        refuted_by = _unique(list(claim.get("refuted_by") or []) + [f["fact_id"] for f in facts])
        old = (claim.get("refutation") or "") if claim["status"] == "refuted" else ""
        parts = _MARKERS_RE.sub("", old).split("; ") if old else []
        reasons = ([old] if old else []) + [r for r in _unique(j.rationale for j in refuting) if r not in parts]
        text = "; ".join(reasons)
        if confirming:
            note = f" [conflicting verdict: confirmed on {', '.join(_judges(confirming))}; refuted wins]"
            if note not in old:
                text += note
        if claim["status"] == "confirmed":
            text += " [previously confirmed]"
        revised = revise(claim, status="refuted", **keep, refuted_by=refuted_by, refutation=text)
    else:
        evidence = list(claim["evidence"])
        evidence += [f["fact_id"] for f in facts if f["fact_id"] not in evidence]
        revised = revise(claim, status="confirmed", **keep, evidence=evidence)
    fields = ("status", "scope", "evidence", "refuted_by", "refutation")
    if all(revised.get(f) == claim.get(f) for f in fields):
        return None
    summary = f"{claim['id']}: {revised['status']} by {judges} {', '.join(caps)}"
    return Proposal(claim["id"], "revise", revised, tuple(facts), summary)


class _State:
    """State of one ingest: the trees sent, the ids in use, the proposals made, what was rejected."""

    def __init__(self, args: dict, claims: dict[str, dict], sources: CitedSources) -> None:
        self.trees = {item["tree"]: item for item in args.get("trees", [])}
        self.declared = {item["id"]: item for item in args.get("declared", [])}
        self.claims, self.sources, self.ids = claims, sources, set(claims)
        self.rejected: list[tuple[str, str]] = []
        self.created: list[Proposal] = []
        self.named: set[str] = set()
        self.judged: dict[str, list[Judged]] = defaultdict(list)

    def reject(self, description: str, reason: str) -> None:
        self.rejected.append((_clean(description), _clean(reason)))

    def tree_of(self, tree: Any) -> dict | None:
        """The entry of ``args["trees"]`` named ``tree``; ``None`` unless it is a string that was sent (untrusted input)."""
        return self.trees.get(tree) if isinstance(tree, str) else None

    def facts(self, label: str, citations: Any, sent: set[str], confidence: float) -> list[dict] | None:
        """The valid facts, or ``None`` after rejecting ``label`` (the dropped citations are logged either way)."""
        return checked_facts(CAPABILITIES, label, citations, sent, self.sources, confidence, self.reject)

    def name(self, entry: Any) -> None:
        entry = entry if isinstance(entry, dict) else {}
        cap, name, description = entry.get("capability"), entry.get("name"), entry.get("description")
        confidence = _confidence(entry.get("confidence"))
        label = f"name of {cap}" if isinstance(cap, str) else "<malformed name entry>"
        if not isinstance(cap, str) or confidence is None or not isinstance(description, str):
            return self.reject(label, REASON_NAME_ENTRY)
        if not _encodable(name, description):
            return self.reject(label, REASON_TEXT)
        tree = self.tree_of(entry.get("tree"))
        if tree is None:
            return self.reject(label, f"tree not sent to the model: {_shown(entry.get('tree'))}")
        capability = next((c for c in tree["capabilities"] if c["id"] == cap and c["to_name"]), None)
        if capability is None:
            return self.reject(label, f"capability not offered for naming in this tree: {cap}")
        if cap in self.named:
            return self.reject(label, f"capability already named in this result: {cap}")
        if check_name(name):
            return self.reject(label, REASON_NAME)
        description = " ".join(description.split())
        if not description or len(description) > MAX_DESCRIPTION_CHARS:
            return self.reject(label, REASON_DESCRIPTION)
        facts = self.facts(label, entry.get("citations"), set(capability["sources"]), confidence)
        if facts is None:
            return
        try:
            claim_id = next_claim_id(self.ids, AREA)
        except ValueError as exc:
            return self.reject(label, str(exc))
        self.ids.add(claim_id)
        self.named.add(cap)
        claim = {
            "id": claim_id, "rev": 1, "statement": f"{' '.join(name.split())}: {description}", "kind": "design-recovery",
            "status": "inferred", "evidence": [fact["fact_id"] for fact in facts], "scope": {"capabilities": [cap]},
        }
        self.created.append(Proposal(claim_id, "create", claim, tuple(facts), f"{claim_id}: name of {cap}"))

    def verdict(self, item: Any) -> None:
        item = item if isinstance(item, dict) else {}
        claim_id, cap, verdict = item.get("claim_id"), item.get("capability"), item.get("verdict")
        label = f"verdict {verdict} on {claim_id} ({cap})"
        if verdict not in VERDICTS or not isinstance(claim_id, str) or not isinstance(cap, str):
            return self.reject(label, REASON_VERDICT)
        tree = self.tree_of(item.get("tree"))
        if tree is None:
            return self.reject(label, f"tree not sent to the model: {_shown(item.get('tree'))}")
        offered = self.declared.get(claim_id)
        if offered is None or tree["tree"] not in offered["trees"]:
            return self.reject(label, "claim not sent to the model for this tree")
        if cap not in {c["id"] for c in tree["capabilities"]}:
            return self.reject(label, f"capability not in this tree: {cap}")
        status = self.claims.get(claim_id, {}).get("status")
        if status not in JUDGED_STATUSES:
            return self.reject(label, f"the claim can no longer be judged (status {status})")
        rationale = _text(item.get("rationale")) or "see the cited code"
        if not _encodable(rationale):
            return self.reject(label, REASON_TEXT)
        facts = self.facts(label, item.get("citations"), set(tree["sources"]), VERDICT_CONFIDENCE)
        if facts is None:
            return
        self.judged[claim_id].append(Judged(verdict, cap, tree["tree"], rationale, tuple(facts)))

    def revisions(self) -> list[Proposal]:
        found = (verdict_revision(self.claims[cid], judged) for cid, judged in sorted(self.judged.items()))
        return [proposal for proposal in found if proposal is not None]


def ingest(
    project_root: Path | str,
    result_path: Path | str,
    *,
    sdlc_local: Path | None = None,
    checkouts_dir: Path | None = None,
    now: Callable[[], datetime] | None = None,
) -> IngestResult:
    """Check the result of the workflow ``sdlc-asis-capabilities-names`` against the code at the pin; write the proposals.

    A name becomes the creation of an ``AS-CAP-NNN`` claim (DP04d-10, built here, never by ``ingest_document``) when it
    is well formed and cites the code of its own capability; a verdict on a declared claim becomes a revision
    (DP04d-11). Nothing in the result is trusted. The ledger is not touched (``apply`` does that); one line goes to
    ``as-is/cost-log.jsonl``. ``rules_seen`` is the number of names of the result.

    Raises:
        ScanRefused: a setting is invalid, or the map changed after ``prepare`` (nothing is written).
        ScanEnvironmentError: the result or ``args.json`` cannot be read, the inventory is missing, a checkout is missing.
    """
    root = Path(project_root)
    clock = now or utc_now
    document = read_result(result_path)
    args = read_args(root, CAPABILITIES)
    map_file = root / MAP_PATH
    if not map_file.is_file() or file_sha256(map_file) != args.get("capability_map_sha256"):
        raise ScanRefused(f"{MAP_PATH} changed after capabilities-prepare: run capabilities-prepare again")
    cfg = _settings(root, sdlc_local, checkouts_dir)
    targets = {target.id: target for target in _targets(root)[0]}
    languages = {
        (row["repo"], row["path"]): row["language"] for row in read_rows(root, INVENTORY_PATH, "run `scan` first")
    }
    names = _list_of(document, "names")
    with ExitStack() as stack:
        state = _State(args, _claims_last_rev(root), CitedSources(stack, root, cfg, targets, languages))
        for entry in names:
            state.name(entry)
        for item in _list_of(document, "verdicts"):
            state.verdict(item)
    revisions = state.revisions()
    path = root / PROPOSALS_PATH
    write_proposals(
        path, phase=CAPABILITIES.phase, proposals=state.created + revisions, claims_sha256=ledger_sha256(root),
        extra={
            "prompt_version": PROMPT_VERSION, "capability_map_sha256": args["capability_map_sha256"],
            "rejected": [list(item) for item in state.rejected],
        },
    )
    cost_args = {
        "slices": [{"slice": item["tree"]} for item in args.get("trees", [])], "estimates": args.get("estimates", {}),
    }
    log_cost(root, CAPABILITIES, cost_args, document, clock)
    return IngestResult(path, len(state.created), len(revisions), state.rejected, len(names))
