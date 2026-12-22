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

``ingest`` trusts nothing of the result. A citation counts only if (1) its ``source_file`` is a source of the payload of
the slice, (2) its locator is well formed, spans at most 60 lines and is inside the file at the pin, and (3) its ``quote``
has at least 8 non-space characters and, with whitespace collapsed and placeholders ``‹TYPE#n›`` normalized to ``‹TYPE›``
on both sides, occurs in the REDACTED text of the cited
lines (the model never saw anything else, so a quote with a personal datum cannot match). A rule or verdict without a
valid citation is dropped; the rest become proposals in ``as-is/.work/backend/proposals.json`` (the ledger is written
only by ``apply``). On one claim ``refuted`` wins over ``confirmed`` and ``refuted_by`` holds the facts of both.

``render_rules`` writes ``as-is/be/rules.jsonl`` (the last-revision ``design-recovery`` claims that hold
``behavior.given``, ordered by id) and records its ``card_hash`` in the manifest; ``apply`` calls it for phase ``backend``.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

from .backend import JOBS_PATH, SYMBOLS_PATH
from .config import interaction_language, usd_per_mtok
from .egress import EGRESS_LOG, PayloadSource, ValueNumbering, build_payload, redact
from .inventory import INVENTORY_PATH
from .ledger import read_jsonl
from .render_slices import _fixed
from .repos import RepoError, RepoSnapshot
from .rules import CLAIMS_PATH
from .scan import (
    SELECTION_PATH, ScanEnvironmentError, ScanRefused, _claims_last_rev, _gate, _open, _settings, _Target, _targets,
)
from .slices import AGENTS_PER_SLICE, estimate_cost, scope_intersects, slice_id, tokens_with_agent_context
from .spans import parse_locator, repo_source, span_sha256_of_text, split_repo_source
from .writer import (
    CLAIM_KEY_ORDER, Proposal, append_lines, card_hash, dumps_line, ledger_sha256, make_fact, next_claim_id,
    refresh_manifest, revise, write_proposals,
)

PROMPT_NAME = "backend-rules"
PROMPT_VERSION = "1.1"
WORK_DIR = "as-is/.work/backend"
ARGS_PATH = f"{WORK_DIR}/args.json"
PROPOSALS_PATH = f"{WORK_DIR}/proposals.json"
RULES_PATH = "as-is/be/rules.jsonl"
COST_LOG_PATH = "as-is/cost-log.jsonl"
PHASE = "backend"
EXTRACTOR = "regex+llm"
EXTRACTOR_VERSION = "1.0"
METHOD = "static-read"
DECLARED_PROMPT = f"{PROMPT_NAME}:declared"  # the egress-log name of the declared statements
MIN_QUOTE_CHARS = 8  # non-space characters, placeholders not counted: a `}` or a `;` over a whole-file locator anchors nothing
MAX_SPAN_LINES = 60
VERDICT_CONFIDENCE = 0.8  # a verdict carries no confidence from the model: a fixed, middling one
DECLARED_TOPICS = frozenset({"architecture", "risk", "history"})
FALLBACK_AREA = "BE"
MAX_AREA_LENGTH = 12
USD_PLACES = 4
_PLACEHOLDER_NUMBER = re.compile(r"‹([A-Z]+)#[0-9]+›")
_ANY_PLACEHOLDER = re.compile(r"‹[A-Z]+(?:#[0-9]+)?›")  # `‹EMAIL#1›` and `‹VALUES›`
_NOT_AREA = re.compile(r"[^A-Z0-9]")
_SEGMENT = re.compile(r"[./]")
_VERDICTS = ("confirmed", "refuted")


@dataclass
class IngestResult:
    """What ``ingest`` produced: the proposals file, how many claims it creates and revises, and what it dropped.

    ``rejected`` holds ``(description, reason)``. ``rules_seen`` is the number of rules the result held.
    """

    proposals_path: Path
    created: int
    revised: int
    rejected: list[tuple[str, str]]
    rules_seen: int = 0


# ---------------------------------------------------------------------------
# reading the project
# ---------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(root: Path, rel: str, hint: str) -> Any:
    path = root / rel
    if not path.is_file():
        raise ScanEnvironmentError(f"{rel} not found: {hint}")
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ScanEnvironmentError(f"{rel} cannot be read: {exc}") from exc


def _read_rows(root: Path, rel: str, hint: str) -> list[dict]:
    path = root / rel
    if not path.is_file():
        raise ScanEnvironmentError(f"{rel} not found: {hint}")
    try:
        rows, _errors = read_jsonl(path)
    except (OSError, ValueError) as exc:
        raise ScanEnvironmentError(f"{rel} cannot be read: {exc}") from exc
    return [row.data for row in rows]


def _split_slice(slice_name: str) -> tuple[str, str]:
    repo, _, module = slice_name.partition(":")
    return repo, module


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
# ingest: checking the citations
# ---------------------------------------------------------------------------


def _normalized(text: str) -> str:
    """Placeholders as ``‹TYPE›`` (the numbering is per payload) and every run of whitespace as one space."""
    return " ".join(_PLACEHOLDER_NUMBER.sub(r"‹\1›", text).split())


class _Sources:
    """The sources cited by the result, read at the pins: original text for the hash, redacted text for the quote."""

    def __init__(
        self, stack: ExitStack, root: Path, cfg: dict[str, str], targets: dict[str, _Target], languages: dict[tuple, str]
    ) -> None:
        self._stack, self._root, self._cfg, self._targets, self._languages = stack, root, cfg, targets, languages
        self._snapshots: dict[str, RepoSnapshot] = {}
        self._cache: dict[str, tuple[str, list[str]] | None] = {}

    def read(self, source_file: str) -> tuple[str, list[str]] | None:
        """``(original text, redacted lines)`` of ``source_file`` (``@repo/path``), or ``None`` if it is not readable text."""
        if source_file not in self._cache:
            self._cache[source_file] = self._load(source_file)
        return self._cache[source_file]

    def _load(self, source_file: str) -> tuple[str, list[str]] | None:
        located = split_repo_source(source_file)
        if located is None or located[0] not in self._targets:
            return None
        repo, path = located
        if repo not in self._snapshots:
            self._snapshots[repo] = _open(self._stack, self._root, self._cfg, self._targets[repo])
        try:
            text = self._snapshots[repo].read_text(path)
        except (KeyError, RepoError):
            return None
        if text is None:
            return None
        redacted = redact(text, language=self._languages.get((repo, path))).text
        return text, (redacted.removesuffix("\n").split("\n") if redacted else [])


def _check_citation(citation: Any, sent: set[str], sources: _Sources, confidence: float) -> tuple[dict | None, str]:
    """``(fact, "")`` for a valid citation, ``(None, reason)`` otherwise (DP20)."""
    if not isinstance(citation, dict):
        return None, "malformed citation: not an object"
    source, locator, quote = (citation.get(key) for key in ("source_file", "locator", "quote"))
    if not all(isinstance(value, str) for value in (source, locator, quote)):
        return None, "malformed citation: source_file, locator and quote must be strings"
    if source not in sent:
        return None, f"source not in the payload of the slice: {source}"
    try:
        start, end = parse_locator(locator)
    except ValueError:
        return None, f"malformed locator: {locator!r}"
    if end - start + 1 > MAX_SPAN_LINES:
        return None, f"cited span too long: {end - start + 1} lines (at most {MAX_SPAN_LINES} anchor a rule)"
    loaded = sources.read(source)
    if loaded is None:
        return None, f"{source} cannot be read as text at the pin"
    text, lines = loaded
    if end > len(lines):
        return None, f"locator out of range: {locator} (the file has {len(lines)} line(s))"
    significant = len("".join(_ANY_PLACEHOLDER.sub("", quote).split()))  # a placeholder anchors nothing
    if significant < MIN_QUOTE_CHARS:
        return None, f"quote too short: {significant} non-space character(s) (at least {MIN_QUOTE_CHARS} anchor a rule)"
    wanted = _normalized(quote)
    if not wanted or wanted not in _normalized("\n".join(lines[start - 1:end])):
        return None, f"quote not found in the redacted lines {locator} of {source}"
    fact = make_fact(
        source, locator, span_sha256_of_text(text, locator),
        extractor=EXTRACTOR, extractor_version=EXTRACTOR_VERSION, method=METHOD, confidence=confidence,
    )
    return fact, ""


def _valid_facts(
    citations: Any, sent: set[str], sources: _Sources, confidence: float
) -> tuple[list[dict], list[str]]:
    """The facts of the valid citations (no repeated fact) and the reason of every invalid one, in order."""
    facts: dict[str, dict] = {}
    reasons: list[str] = []
    for citation in citations if isinstance(citations, list) else []:
        fact, reason = _check_citation(citation, sent, sources, confidence)
        if fact is None:
            reasons.append(reason)
        else:
            facts.setdefault(fact["fact_id"], fact)
    return list(facts.values()), reasons


def _area(module: str) -> str:
    """Last segment of the module, upper case, ``A-Z0-9`` only, at most 12, starting with a letter."""
    segment = _NOT_AREA.sub("", _SEGMENT.split(module)[-1].upper())[:MAX_AREA_LENGTH].lstrip("0123456789")
    return segment or FALLBACK_AREA


def _confidence(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return round(min(1.0, max(0.0, float(value))), 2)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


@dataclass
class _Judged:
    verdict: str
    slice: str
    rationale: str
    facts: list[dict]


@dataclass
class _Ingest:
    """State of one ingest: ids in use, what was rejected, the proposals made so far."""

    args: dict
    claims: dict[str, dict]
    sources: _Sources
    ids: set[str]
    rejected: list[tuple[str, str]] = field(default_factory=list)
    created: list[Proposal] = field(default_factory=list)
    judged: dict[str, list[_Judged]] = field(default_factory=lambda: defaultdict(list))

    def sent_sources(self, slice_name: Any) -> set[str] | None:
        for item in self.args.get("slices", []):
            if item.get("slice") == slice_name:
                return set(item.get("sources", []))
        return None

    def reject(self, description: str, reason: str) -> None:
        self.rejected.append((description, reason))

    def rule(self, rule: Any) -> None:
        statement = _text(rule.get("statement")) if isinstance(rule, dict) else None
        label = statement or "<malformed rule>"
        confidence = _confidence(rule.get("confidence")) if isinstance(rule, dict) else None
        parts = [_text(rule.get(key)) for key in ("given", "when", "then")] if isinstance(rule, dict) else [None]
        if statement is None or confidence is None or None in parts:
            return self.reject(label, "malformed rule: statement, given, when, then and a numeric confidence are required")
        sent = self.sent_sources(rule.get("slice"))
        if sent is None:
            return self.reject(label, f"slice not sent to the model: {rule.get('slice')!r}")
        facts, reasons = _valid_facts(rule.get("citations"), sent, self.sources, confidence)
        if not facts:
            return self.reject(label, "no valid citation" + (f" ({'; '.join(reasons)})" if reasons else ""))
        for number, reason in enumerate(reasons, start=1):
            self.reject(f"{label} (dropped citation {number})", reason)
        repo, module = _split_slice(rule["slice"])
        try:
            claim_id = next_claim_id(self.ids, _area(module))
        except ValueError as exc:
            return self.reject(label, str(exc))
        self.ids.add(claim_id)
        claim = {
            "id": claim_id, "rev": 1, "statement": statement, "kind": "design-recovery", "status": "inferred",
            "evidence": [fact["fact_id"] for fact in facts], "scope": {"repos": [repo], "modules": [module]},
            "behavior": dict(zip(("given", "when", "then"), parts)),
        }
        self.created.append(Proposal(claim_id, "create", claim, tuple(facts), f"{claim_id}: rule of {rule['slice']}"))

    def verdict(self, item: Any) -> None:
        item = item if isinstance(item, dict) else {}
        claim_id, verdict, slice_name = item.get("claim_id"), item.get("verdict"), item.get("slice")
        label = f"verdict {verdict} on {claim_id} ({slice_name})"
        if verdict not in _VERDICTS or not isinstance(claim_id, str):
            return self.reject(label, "malformed verdict: claim_id and verdict (confirmed or refuted) are required")
        sent = self.sent_sources(slice_name)
        offered = next((d for d in self.args.get("declared", []) if d.get("id") == claim_id), None)
        if sent is None or offered is None or slice_name not in offered.get("slices", []):
            return self.reject(label, "claim not sent to the model for this slice")
        status = self.claims.get(claim_id, {}).get("status")
        if status != "declared":
            return self.reject(label, f"the claim is no longer declared (status {status})")
        facts, reasons = _valid_facts(item.get("citations"), sent, self.sources, VERDICT_CONFIDENCE)
        if not facts:
            return self.reject(label, "no valid citation" + (f" ({'; '.join(reasons)})" if reasons else ""))
        rationale = _text(item.get("rationale")) or "see the cited code"
        self.judged[claim_id].append(_Judged(verdict, slice_name, rationale, facts))

    def verdict_proposals(self) -> list[Proposal]:
        return [_verdict_proposal(self.claims[claim_id], judged) for claim_id, judged in sorted(self.judged.items())]


def _verdict_proposal(claim: dict, judged: list[_Judged]) -> Proposal:
    """One revision of a declared claim: ``refuted`` wins, and ``refuted_by`` joins the facts of every verdict."""
    refuting = [item for item in judged if item.verdict == "refuted"]
    ordered = refuting + [item for item in judged if item.verdict == "confirmed"]
    facts = list({fact["fact_id"]: fact for item in ordered for fact in item.facts}.values())
    fact_ids = [fact["fact_id"] for fact in facts]
    if refuting:
        reasons = "; ".join(dict.fromkeys(item.rationale for item in refuting))
        confirming = [item.slice for item in judged if item.verdict == "confirmed"]
        if confirming:
            reasons += f" [conflicting verdict: confirmed on {', '.join(confirming)}; refuted wins]"
        revised = revise(claim, status="refuted", refuted_by=fact_ids, refutation=reasons)
    else:
        evidence = list(claim.get("evidence") or [])
        revised = revise(claim, status="confirmed", evidence=evidence + [fid for fid in fact_ids if fid not in evidence])
    summary = f"{claim['id']}: {revised['status']} by the code of {', '.join(sorted({item.slice for item in judged}))}"
    return Proposal(claim["id"], "revise", revised, tuple(facts), summary)


def _read_result(result_path: Path | str) -> dict:
    try:
        document = json.loads(Path(result_path).read_bytes().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ScanEnvironmentError(f"cannot read the workflow result {result_path}: {exc}") from exc
    if not isinstance(document, dict):
        raise ScanEnvironmentError(f"the workflow result {result_path} is not a JSON object")
    return document


def _list_of(document: dict, key: str) -> list:
    value = document.get(key)
    return value if isinstance(value, list) else []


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
    document = _read_result(result_path)
    args = _read_json(root, ARGS_PATH, "run `backend-prepare` first")
    cfg = _settings(root, sdlc_local, checkouts_dir)
    targets = {target.id: target for target in _targets(root)[0]}
    languages = {(row["repo"], row["path"]): row["language"] for row in _read_rows(root, INVENTORY_PATH, "run `scan` first")}
    claims = _claims_last_rev(root)
    rules = _list_of(document, "rules")
    with ExitStack() as stack:
        state = _Ingest(args, claims, _Sources(stack, root, cfg, targets, languages), set(claims))
        for rule in rules:
            state.rule(rule)
        for verdict in _list_of(document, "verdicts"):
            state.verdict(verdict)
    revisions = state.verdict_proposals()
    path = root / PROPOSALS_PATH
    write_proposals(
        path, phase=PHASE, proposals=state.created + revisions, claims_sha256=ledger_sha256(root),
        extra={"prompt_version": PROMPT_VERSION, "rejected": [list(item) for item in state.rejected]},
    )
    _log_cost(root, args, document, clock)
    return IngestResult(path, len(state.created), len(revisions), state.rejected, len(rules))


def _log_cost(root: Path, args: dict, document: dict, clock: Callable[[], datetime]) -> None:
    estimates = args.get("estimates", {})
    names = [item["slice"] for item in args.get("slices", [])]
    meta = document.get("meta_run")
    spent = meta.get("output_tokens") if isinstance(meta, dict) else None
    line = {
        "at": _stamp(clock()), "phase": PHASE, "slices": names,
        "estimated_tokens_in": sum(estimates.get(name, {}).get("tokens_in", 0) for name in names),
        "estimated_tokens_out": sum(estimates.get(name, {}).get("tokens_out", 0) for name in names),
        "output_tokens": spent if isinstance(spent, int) and not isinstance(spent, bool) else 0,
    }
    append_lines(root / COST_LOG_PATH, [json.dumps(line, ensure_ascii=False)])


# ---------------------------------------------------------------------------
# the render
# ---------------------------------------------------------------------------


def render_rules(project_root: Path | str) -> int:
    """Write ``as-is/be/rules.jsonl`` and record its ``card_hash`` in the manifest; return the number of rules.

    The rules are the last-revision claims of ``kind: design-recovery`` with a ``behavior.given``, ordered by id.

    Raises:
        ScanRefused: the ledger or the manifest cannot be read or refreshed.
    """
    root = Path(project_root)
    rules = sorted(
        (
            claim for claim in _claims_last_rev(root).values()
            if claim.get("kind") == "design-recovery" and isinstance(claim.get("behavior"), dict)
            and isinstance(claim["behavior"].get("given"), str)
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
