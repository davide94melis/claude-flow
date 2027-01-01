"""Phase 3, the LLM bridge: ``prepare`` (egress-guarded payloads and the arguments of the workflow), ``ingest``
(every citation of the workflow result checked against the source, then proposals) and ``render_rules``.

The model reads payloads and nothing else (DP20). ``prepare`` builds, for each slice that holds Java files, one payload
of those files plus the scheduling files (the crontab and its script) of the jobs of ``be/jobs.json`` that launch a type
of the slice, redacted and logged by ``egress.build_payload``, and writes ``as-is/.work/backend/args.json``: the contract
keys of ``workflows/sdlc-asis-backend-rules.js`` (``prompt_version``, ``language``, ``model``, ``slices``, ``declared``)
plus ``skipped`` and ``estimates`` (ruling R22). ``declared`` holds the ledger claims the model may confirm or refute:
last revision, ``kind: declared``, ``status: declared``, ``topic`` architecture, risk or history, with a scope that
reaches a sent slice by repo or module. ``payload_path`` is absolute (ruling R53: the subagents do not run in the project
root). The statements of the declared claims enter the prompt, so they go through the egress builder as well: one payload
of role ``doc`` sources ``as-is/claims.jsonl#<id>``, one egress-log line (``prompt`` ``backend-rules:declared``, counts only).

``ingest`` trusts nothing of the result; the checks themselves are in ``bridge_common``, parametrized by this phase's
``BACKEND``. A citation counts only if (1) its ``source_file`` is a source of the payload of the slice, (2) its locator is
well formed, spans at most 60 lines and is inside the file at the pin, and (3) its ``quote`` has at least 8 non-space
characters and, with whitespace collapsed and placeholders ``‹TYPE#n›`` normalized to ``‹TYPE›`` on both sides, occurs in
the REDACTED text of the cited lines (the model never saw anything else, so a quote with a personal datum cannot match). A
rule or verdict without a valid citation is dropped; the rest become proposals in ``as-is/.work/backend/proposals.json``
(the ledger is written only by ``apply``). On one claim ``refuted`` wins over ``confirmed`` and ``refuted_by`` holds the
facts of both.

``render_rules`` writes ``as-is/be/rules.jsonl`` (the last-revision ``design-recovery`` claims that hold
``behavior.given``, ordered by id) and records its ``card_hash`` in the manifest; ``apply`` calls it for phase ``backend``.
It skips the claims whose ``behavior.phase`` is a string other than ``backend``: they are the rules of another phase
(DP04b-11 of plan 04b).
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from contextlib import ExitStack
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

from .backend import JOBS_PATH, SYMBOLS_PATH
# COST_LOG_PATH and IngestResult stay importable from here, and the helpers keep the private names prepare uses.
from .bridge_common import (
    COST_LOG_PATH, IngestResult, PhaseBridge, ingest_document, read_result,
    read_json as _read_json, read_rows as _read_rows, split_slice as _split_slice, utc_now as _utc_now,
)
from .config import interaction_language, usd_per_mtok
from .egress import EGRESS_LOG, PayloadSource, ValueNumbering, build_payload, redact
from .inventory import INVENTORY_PATH
from .render_slices import _fixed
from .repos import RepoError, RepoSnapshot
from .rules import CLAIMS_PATH
from .scan import (
    SELECTION_PATH, ScanEnvironmentError, ScanRefused, _claims_last_rev, _gate, _open, _settings, _Target, _targets,
)
from .slices import AGENTS_PER_SLICE, estimate_cost, scope_intersects, slice_id, tokens_with_agent_context
from .spans import repo_source, split_repo_source
from .writer import CLAIM_KEY_ORDER, card_hash, dumps_line, refresh_manifest

PROMPT_NAME = "backend-rules"
PROMPT_VERSION = "1.1"
WORK_DIR = "as-is/.work/backend"
ARGS_PATH = f"{WORK_DIR}/args.json"
PROPOSALS_PATH = f"{WORK_DIR}/proposals.json"
RULES_PATH = "as-is/be/rules.jsonl"
PHASE = "backend"
EXTRACTOR = "regex+llm"
EXTRACTOR_VERSION = "1.0"
METHOD = "static-read"
DECLARED_PROMPT = f"{PROMPT_NAME}:declared"  # the egress-log name of the declared statements
DECLARED_TOPICS = frozenset({"architecture", "risk", "history"})
FALLBACK_AREA = "BE"
MAX_AREA_LENGTH = 12
USD_PLACES = 4
_NOT_AREA = re.compile(r"[^A-Z0-9]")
_SEGMENT = re.compile(r"[./]")


# ---------------------------------------------------------------------------
# reading the project
# ---------------------------------------------------------------------------


def _selected_slices(root: Path) -> list[str]:
    selection = _read_json(root, SELECTION_PATH, "run `select` to choose the slices first")
    chosen = selection.get("slices") if isinstance(selection, dict) else None
    if not isinstance(chosen, list) or not all(isinstance(item, str) for item in chosen) or not chosen:
        raise ScanEnvironmentError(f"{SELECTION_PATH} holds no slice: run `select` to choose the slices first")
    return list(dict.fromkeys(chosen))


def _scheduler_files(root: Path, inventory: list[dict]) -> dict[str, list[str]]:
    """Slice id -> the ``@repo/path`` of the crontabs and scripts of the jobs that launch a type of the slice."""
    jobs = _read_json(root, JOBS_PATH, "run `backend-extract` first")
    symbols = _read_rows(root, SYMBOLS_PATH, "run `backend-extract` first")
    module_of = {(row["repo"], row["path"]): row["module"] for row in inventory}
    type_path = {(row["repo"], row["id"][2:]): row["path"] for row in symbols if row.get("kind") == "type"}
    found: dict[str, set[str]] = defaultdict(set)
    for job in jobs.get("jobs", []) if isinstance(jobs, dict) else []:
        source = split_repo_source(job.get("source") or "")
        if source is None:
            continue
        files = [name for name in (job.get("source"), job.get("script")) if isinstance(name, str)]
        for fqn in job.get("launches", []):
            path = type_path.get((source[0], fqn))
            module = module_of.get((source[0], path)) if path else None
            if module is not None:
                found[slice_id(source[0], module)].update(files)
    return {name: sorted(files) for name, files in found.items()}


def _java_rows(inventory: list[dict], repo: str, module: str) -> list[dict]:
    rows = (
        row for row in inventory
        if row["repo"] == repo and row["module"] == module and row["language"] == "java"
        and row["role"] == "code" and row["content"] == "text"
    )
    return sorted(rows, key=lambda row: row["path"])


# ---------------------------------------------------------------------------
# prepare
# ---------------------------------------------------------------------------


def _declared_for(root: Path, sent: list[str]) -> list[dict]:
    """The declared claims the model may judge (DP20), each with the sent slices its scope reaches."""
    declared = []
    for claim_id, claim in sorted(_claims_last_rev(root).items()):
        if claim.get("kind") != "declared" or claim.get("status") != "declared":
            continue
        if claim.get("topic") not in DECLARED_TOPICS:
            continue
        reached = [name for name in sent if scope_intersects(claim.get("scope"), *_split_slice(name))]
        if reached:
            declared.append({"id": claim_id, "statement": claim["statement"], "slices": reached})
    return declared


def _guarded_declared(root: Path, declared: list[dict], clock: Callable[[], datetime]) -> list[dict]:
    """The declared claims with their statements through the egress builder, as the code of the payloads goes.

    A statement enters the prompt, so it is a payload source (role ``doc``, source name ``as-is/claims.jsonl#<id>``):
    ``build_payload`` redacts it, refuses a residual personal datum (``EgressBlocked``) and appends ONE line to the egress
    log for all the statements of the run (``prompt`` ``backend-rules:declared``, counts only). The text that goes into
    ``args.json`` is the same redaction, numbered in the same order as in that payload.
    """
    if not declared:
        return []
    sources = [PayloadSource(f"{CLAIMS_PATH}#{item['id']}", item["statement"], "doc", None) for item in declared]
    build_payload(sources, prompt=DECLARED_PROMPT, prompt_version=PROMPT_VERSION, log_path=root / EGRESS_LOG, now=clock)
    numbering = ValueNumbering()
    return [{**item, "statement": redact(item["statement"], numbering=numbering).text} for item in declared]


def _sources_of(snapshot: RepoSnapshot, repo: str, rows: list[dict]) -> list[PayloadSource]:
    sources = []
    for row in rows:
        text = snapshot.read_text(row["path"])
        if text is not None:
            sources.append(PayloadSource(repo_source(repo, row["path"]), text, row["role"], row["language"]))
    return sources


def _slice_rows(
    name: str, inventory: list[dict], scheduler: dict[str, list[str]], readable: set[str]
) -> tuple[list[dict] | None, str]:
    """The inventory rows that enter the payload of a slice (Java first, then the scheduling files), or why not."""
    repo, module = _split_slice(name)
    java = _java_rows(inventory, repo, module)
    if not java:
        return None, "no Java file in the slice: nothing for the model to read"
    if repo not in readable:
        return None, f"repo {repo} is not granted and pinned in the landscape"
    by_path = {(row["repo"], row["path"]): row for row in inventory}
    extra = []
    for source_file in scheduler.get(name, []):
        located = split_repo_source(source_file)
        row = by_path.get(located) if located else None
        if row is not None and row["content"] == "text" and row not in java:
            extra.append(row)
    return java + extra, ""


def _estimate_lines(estimates: dict[str, Any]) -> dict[str, dict]:
    return {
        name: {
            "tokens_in": item.tokens_in, "tokens_out": item.tokens_out, "usd": _fixed(item.usd, USD_PLACES),
            "agents": AGENTS_PER_SLICE, "tokens_with_agent_context": tokens_with_agent_context(item),
        }
        for name, item in estimates.items()
    }


def prepare(
    project_root: Path | str,
    *,
    slices: list[str] | None = None,
    sdlc_local: Path | None = None,
    checkouts_dir: Path | None = None,
    now: Callable[[], datetime] | None = None,
) -> Path:
    """Build the payloads and ``args.json`` of the workflow ``sdlc-asis-backend-rules``; return the path of ``args.json``.

    The slices are ``slices`` or the ones of ``as-is/slice-selection.json``. Only the slices with Java files are sent;
    the others are listed under ``skipped`` with the reason. Every payload is built (and logged) before any file is
    written, so a blocked payload leaves no payload on disk.

    Raises:
        ScanRefused: the project fails the gate, or a setting is invalid.
        ScanEnvironmentError: no selection (and no ``slices``), phase 1 or 3 not run, a checkout missing.
        egress.EgressBlocked, egress.EgressRefused: a payload may not leave; the message holds counts only.
    """
    root = Path(project_root)
    clock = now or _utc_now
    _gate(root, sdlc_local, checkouts_dir)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    try:
        usd_in, usd_out = usd_per_mtok(cfg)
        language = interaction_language(cfg)
    except ValueError as exc:
        raise ScanRefused(f"invalid setting: {exc}") from exc
    wanted = list(dict.fromkeys(slices)) if slices else _selected_slices(root)
    inventory = _read_rows(root, INVENTORY_PATH, "run `scan` first")
    scheduler = _scheduler_files(root, inventory)
    targets = {target.id: target for target in _targets(root)[0]}
    plans: dict[str, list[dict]] = {}
    skipped: list[dict] = []
    for name in wanted:
        rows, reason = _slice_rows(name, inventory, scheduler, set(targets))
        if rows is None:
            skipped.append({"slice": name, "reason": reason})
        else:
            plans[name] = rows
    built, chars = _build_payloads(root, cfg, targets, plans, clock)
    declared = _guarded_declared(root, _declared_for(root, list(built)), clock)  # before any file is written
    entries = _write_payloads(root, built)
    document = {
        "prompt_version": PROMPT_VERSION, "language": language, "model": None, "slices": entries,
        "declared": declared, "skipped": skipped,
        "estimates": _estimate_lines(estimate_cost(chars, usd_in, usd_out)),
    }
    path = root / ARGS_PATH
    path.write_bytes((json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return path


def payload_file_name(slice_name: str) -> str:
    """``<slice with ':' and '/' replaced by '_'>-<8 hex of sha256(slice)>.payload.md``: the hash keeps ``repo:a/b`` and ``repo:a_b`` apart."""
    readable = slice_name.replace(":", "_").replace("/", "_")
    return f"{readable}-{hashlib.sha256(slice_name.encode('utf-8')).hexdigest()[:8]}.payload.md"


def _write_payloads(root: Path, built: dict[str, Any]) -> list[dict]:
    """Write ``<WORK_DIR>/<payload_file_name(slice)>`` for each payload; the ``slices`` of args.

    ``payload_path`` is ABSOLUTE (ruling R53): the subagents of the workflow read it as it is and do not run in the
    project root.
    """
    (root / WORK_DIR).mkdir(parents=True, exist_ok=True)
    entries = []
    for name, payload in built.items():
        target = root / WORK_DIR / payload_file_name(name)
        target.write_bytes(payload.text.encode("utf-8"))
        entries.append({
            "slice": name, "payload_path": target.resolve().as_posix(), "payload_sha256": payload.sha256,
            "sources": list(payload.sources),
        })
    return entries


def _build_payloads(
    root: Path, cfg: dict[str, str], targets: dict[str, _Target], plans: dict[str, list[dict]],
    clock: Callable[[], datetime],
) -> tuple[dict[str, Any], dict[str, int]]:
    """``(payload by slice, characters by slice)``; the characters (ruling R25) are those of the sources before redaction."""
    built: dict[str, Any] = {}
    chars: dict[str, int] = {}
    with ExitStack() as stack:
        snapshots: dict[str, RepoSnapshot] = {}
        for name, rows in plans.items():
            repo = _split_slice(name)[0]
            if repo not in snapshots:
                snapshots[repo] = _open(stack, root, cfg, targets[repo])
            try:
                sources = _sources_of(snapshots[repo], repo, rows)
            except RepoError as exc:
                raise ScanEnvironmentError(f"cannot read {name} at the pin: {exc}") from exc
            chars[name] = sum(len(source.text) for source in sources)
            built[name] = build_payload(
                sources, prompt=PROMPT_NAME, prompt_version=PROMPT_VERSION, log_path=root / EGRESS_LOG, now=clock
            )
    return built, chars


def summary_lines(args: dict) -> list[str]:
    """The lines the command prints after ``prepare``: the payload estimate (tokens and USD) of the slices sent, the same
    with the fixed context of the agents (tokens only: it is mostly cached input), and the slices skipped."""
    estimates = args.get("estimates", {})
    tokens_in = sum(item["tokens_in"] for item in estimates.values())
    tokens_out = sum(item["tokens_out"] for item in estimates.values())
    usd = _fixed(sum((Fraction(item["usd"]) for item in estimates.values()), Fraction(0)), 2)
    with_context = sum(item["tokens_with_agent_context"] for item in estimates.values())
    lines = [
        f"estimate: {len(args.get('slices', []))} slice(s), {tokens_in:,} tokens in / {tokens_out:,} out, about {usd} USD",
        f"with agent context: about {with_context:,} tokens (mostly cached input; payload-only USD above)",
    ]
    lines += [f"skipped {item['slice']}: {item['reason']}" for item in args.get("skipped", [])]
    return lines


# ---------------------------------------------------------------------------
# ingest: the checks and the proposals are in bridge_common
# ---------------------------------------------------------------------------


def _area(module: str) -> str:
    """Last segment of the module, upper case, ``A-Z0-9`` only, at most 12, starting with a letter."""
    segment = _NOT_AREA.sub("", _SEGMENT.split(module)[-1].upper())[:MAX_AREA_LENGTH].lstrip("0123456789")
    return segment or FALLBACK_AREA


# Built once, from the constants above: patching one of them after the import does not change BACKEND (patch BACKEND).
BACKEND = PhaseBridge(
    phase=PHASE, work_dir=WORK_DIR, prompt_name=PROMPT_NAME, prompt_version=PROMPT_VERSION, rules_path=RULES_PATH,
    extractor=EXTRACTOR, extractor_version=EXTRACTOR_VERSION, method=METHOD, area_of=_area,
)


def ingest(
    project_root: Path | str,
    result_path: Path | str,
    *,
    sdlc_local: Path | None = None,
    checkouts_dir: Path | None = None,
    now: Callable[[], datetime] | None = None,
) -> IngestResult:
    """Check the result of the workflow against the sources and write ``proposals.json`` (phase ``backend``).

    Also appends one line to ``as-is/cost-log.jsonl``. The ledger is not touched: ``apply`` does that.

    Raises:
        ScanRefused: a setting is invalid.
        ScanEnvironmentError: the result or ``args.json`` cannot be read, a checkout is missing.
    """
    root = Path(project_root)
    clock = now or _utc_now
    document = read_result(result_path)
    return ingest_document(root, BACKEND, document, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir, clock=clock)


# ---------------------------------------------------------------------------
# the render
# ---------------------------------------------------------------------------


def render_rules(project_root: Path | str) -> int:
    """Write ``as-is/be/rules.jsonl`` and record its ``card_hash`` in the manifest; return the number of rules.

    The rules are the last-revision claims of ``kind: design-recovery`` with a ``behavior.given``, ordered by id, except
    those whose ``behavior.phase`` is a string other than ``backend`` (DP04b-11): a phase that writes rules of its own
    marks them with its name there (the client's rules of the frontend phase carry ``frontend``), and phase 3 does not
    render them. A claim with no ``phase``, or with a ``phase`` that is not a string, is a rule of phase 3.

    Raises:
        ScanRefused: the ledger or the manifest cannot be read or refreshed.
    """
    root = Path(project_root)
    rules = sorted(
        (
            claim for claim in _claims_last_rev(root).values()
            if claim.get("kind") == "design-recovery" and isinstance(claim.get("behavior"), dict)
            and isinstance(claim["behavior"].get("given"), str)
            and not (isinstance(claim["behavior"].get("phase"), str) and claim["behavior"]["phase"] != PHASE)
        ),
        key=lambda claim: claim["id"],
    )
    target = root / RULES_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes("".join(dumps_line(claim, CLAIM_KEY_ORDER) + "\n" for claim in rules).encode("utf-8"))
    try:
        refresh_manifest(
            root, prompt_versions={PROMPT_NAME: PROMPT_VERSION}, card_hashes={RULES_PATH: card_hash(rules, PROMPT_VERSION)}
        )
    except ValueError as exc:
        raise ScanRefused(f"as-is/manifest.json cannot be refreshed: {exc}") from exc
    return len(rules)
