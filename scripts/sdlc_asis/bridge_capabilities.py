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
from collections.abc import Iterable, Mapping
from contextlib import ExitStack
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

from .bridge import _selected_slices
from .bridge_common import PhaseBridge, read_rows, utc_now
from .capabilities import MAP_PATH, PROMPT_NAME, PROMPT_VERSION, MapRow, descendant_units, read_map, rule_claims
from .communities import parse_cap_id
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

WORK_DIR = "as-is/.work/capabilities"
ARGS_PATH = f"{WORK_DIR}/args.json"
PROPOSALS_PATH = f"{WORK_DIR}/proposals.json"
DECLARED_PROMPT = f"{PROMPT_NAME}:declared"  # the egress-log name of the declared statements
DECLARED_TOPICS = frozenset({"architecture", "risk", "history"})
JUDGED_STATUSES = frozenset({"declared", "confirmed", "refuted"})
AREA = "CAP"
AGENTS_PER_TREE = 1
USD_PLACES = 4
REASON_NOT_L1 = "not a level-1 capability of the map"
REASON_NO_FILE = "no file of a selected slice in a granted and pinned repo"
REASON_NOTHING = "nothing to name and no declared claim to judge"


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
        found.extend(sorted(children.get(cap, ())))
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
            cap for cap in sorted(_tree_members(tree, children), key=lambda c: (_level(c), c))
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
        for kid in sorted(children.get(cap, ())):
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
    non-empty ``scope.capabilities`` (its ``labels``). ``trees_reach`` is tree -> the ``(repo, module)`` of its purchased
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
        if not labels:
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
        for cap in sorted(_tree_members(tree, children), key=lambda c: (_level(c), c)):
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
