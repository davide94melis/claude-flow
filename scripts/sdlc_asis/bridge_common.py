"""The LLM bridge, the part that does not depend on the phase: what ``ingest`` does with the result of a workflow.

A phase that asks the model for rules builds a ``PhaseBridge`` (its names, its work folder, how it names the area of a
claim) and hands the parsed result to ``ingest_document``. Nothing else in this module knows which phase it serves, and
the prepare side (the payloads, the arguments of the workflow) and the render of the rules stay in the phase.

``ingest_document`` trusts nothing of the result. A citation counts only if (1) its ``source_file`` is a source of the
payload of the slice, (2) its locator is well formed, spans at most 60 lines and is inside the file at the pin, and (3) its
``quote`` has at least 8 non-space characters and, with whitespace collapsed and placeholders ``‹TYPE#n›`` normalized to
``‹TYPE›`` on both sides, occurs in the REDACTED text of the cited lines (the model never saw anything else, so a quote
with a personal datum cannot match). A rule or verdict without a valid citation is dropped; the rest become proposals in
``<work_dir>/proposals.json`` (the ledger is written only by ``apply``). On one claim ``refuted`` wins over ``confirmed``
and ``refuted_by`` holds the facts of both. One line goes to ``as-is/cost-log.jsonl``.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .egress import redact
from .inventory import INVENTORY_PATH
from .ledger import read_jsonl
from .repos import RepoError, RepoSnapshot
from .scan import ScanEnvironmentError, _claims_last_rev, _open, _settings, _Target, _targets
from .spans import parse_locator, span_sha256_of_text, split_repo_source
from .writer import Proposal, append_lines, ledger_sha256, make_fact, next_claim_id, revise, write_proposals

COST_LOG_PATH = "as-is/cost-log.jsonl"  # one file for every phase: not under a work folder
MIN_QUOTE_CHARS = 8  # non-space characters, placeholders not counted: a `}` or a `;` over a whole-file locator anchors nothing
MAX_SPAN_LINES = 60
VERDICT_CONFIDENCE = 0.8  # a verdict carries no confidence from the model: a fixed, middling one
_PLACEHOLDER_NUMBER = re.compile(r"‹([A-Z]+)#[0-9]+›")
_ANY_PLACEHOLDER = re.compile(r"‹[A-Z]+(?:#[0-9]+)?›")  # `‹EMAIL#1›` and `‹VALUES›`
_VERDICTS = ("confirmed", "refuted")


@dataclass(frozen=True)
class PhaseBridge:
    """What one phase tells the common part about itself. Every field is required: there is no default to inherit.

    ``work_dir`` is stored without a trailing slash (a contract may spell it with one). ``area_of`` maps the module of a
    slice to the area of the claim ids it gets (``AS-<AREA>-001``), the fallback included. ``prompt_name`` and
    ``rules_path`` are not read by ``ingest_document``: they are the phase's own, for its prepare and its render.
    """

    phase: str
    work_dir: str
    prompt_name: str
    prompt_version: str
    rules_path: str
    extractor: str
    extractor_version: str
    method: str
    area_of: Callable[[str], str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "work_dir", self.work_dir.rstrip("/"))

    @property
    def args_path(self) -> str:
        """Where the prepare of the phase leaves the arguments of the workflow, relative to the project root."""
        return f"{self.work_dir}/args.json"

    @property
    def proposals_path(self) -> str:
        """Where ``ingest_document`` writes the proposals, relative to the project root."""
        return f"{self.work_dir}/proposals.json"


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


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(root: Path, rel: str, hint: str) -> Any:
    path = root / rel
    if not path.is_file():
        raise ScanEnvironmentError(f"{rel} not found: {hint}")
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ScanEnvironmentError(f"{rel} cannot be read: {exc}") from exc


def read_rows(root: Path, rel: str, hint: str) -> list[dict]:
    path = root / rel
    if not path.is_file():
        raise ScanEnvironmentError(f"{rel} not found: {hint}")
    try:
        rows, _errors = read_jsonl(path)
    except (OSError, ValueError) as exc:
        raise ScanEnvironmentError(f"{rel} cannot be read: {exc}") from exc
    return [row.data for row in rows]


def split_slice(slice_name: str) -> tuple[str, str]:
    repo, _, module = slice_name.partition(":")
    return repo, module


def read_args(root: Path, bridge: PhaseBridge) -> dict:
    """The arguments the prepare of the phase left for the workflow (``<work_dir>/args.json``)."""
    return read_json(root, bridge.args_path, f"run `{bridge.phase}-prepare` first")


def read_result(result_path: Path | str) -> dict:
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


# ---------------------------------------------------------------------------
# checking the citations
# ---------------------------------------------------------------------------


def _normalized(text: str) -> str:
    """Placeholders as ``‹TYPE›`` (the numbering is per payload) and every run of whitespace as one space."""
    return " ".join(_PLACEHOLDER_NUMBER.sub(r"‹\1›", text).split())


class CitedSources:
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


def check_citation(
    bridge: PhaseBridge, citation: Any, sent: set[str], sources: CitedSources, confidence: float
) -> tuple[dict | None, str]:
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
        extractor=bridge.extractor, extractor_version=bridge.extractor_version, method=bridge.method,
        confidence=confidence,
    )
    return fact, ""


def _valid_facts(
    bridge: PhaseBridge, citations: Any, sent: set[str], sources: CitedSources, confidence: float
) -> tuple[list[dict], list[str]]:
    """The facts of the valid citations (no repeated fact) and the reason of every invalid one, in order."""
    facts: dict[str, dict] = {}
    reasons: list[str] = []
    for citation in citations if isinstance(citations, list) else []:
        fact, reason = check_citation(bridge, citation, sent, sources, confidence)
        if fact is None:
            reasons.append(reason)
        else:
            facts.setdefault(fact["fact_id"], fact)
    return list(facts.values()), reasons


# ---------------------------------------------------------------------------
# rules and verdicts to proposals
# ---------------------------------------------------------------------------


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

    bridge: PhaseBridge
    args: dict
    claims: dict[str, dict]
    sources: CitedSources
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
        facts, reasons = _valid_facts(self.bridge, rule.get("citations"), sent, self.sources, confidence)
        if not facts:
            return self.reject(label, "no valid citation" + (f" ({'; '.join(reasons)})" if reasons else ""))
        for number, reason in enumerate(reasons, start=1):
            self.reject(f"{label} (dropped citation {number})", reason)
        repo, module = split_slice(rule["slice"])
        try:
            claim_id = next_claim_id(self.ids, self.bridge.area_of(module))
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
        facts, reasons = _valid_facts(self.bridge, item.get("citations"), sent, self.sources, VERDICT_CONFIDENCE)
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


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------


def ingest_document(
    root: Path | str,
    bridge: PhaseBridge,
    document: dict,
    *,
    sdlc_local: Path | None = None,
    checkouts_dir: Path | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> IngestResult:
    """Check the parsed result of the workflow of ``bridge`` against the sources; write its ``proposals.json``.

    ``document`` comes from ``read_result``: the caller reads the result first, then this function reads the arguments,
    the settings, the targets, the inventory and the ledger, in that order. Also appends one line to the cost log. The
    ledger is not touched: ``apply`` does that.

    Raises:
        ScanRefused: a setting is invalid.
        ScanEnvironmentError: ``args.json`` cannot be read, the inventory is missing, a checkout is missing.
    """
    root = Path(root)
    args = read_args(root, bridge)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    targets = {target.id: target for target in _targets(root)[0]}
    languages = {(row["repo"], row["path"]): row["language"] for row in read_rows(root, INVENTORY_PATH, "run `scan` first")}
    claims = _claims_last_rev(root)
    rules = _list_of(document, "rules")
    with ExitStack() as stack:
        state = _Ingest(bridge, args, claims, CitedSources(stack, root, cfg, targets, languages), set(claims))
        for rule in rules:
            state.rule(rule)
        for verdict in _list_of(document, "verdicts"):
            state.verdict(verdict)
    revisions = state.verdict_proposals()
    path = root / bridge.proposals_path
    write_proposals(
        path, phase=bridge.phase, proposals=state.created + revisions, claims_sha256=ledger_sha256(root),
        extra={"prompt_version": bridge.prompt_version, "rejected": [list(item) for item in state.rejected]},
    )
    log_cost(root, bridge, args, document, clock)
    return IngestResult(path, len(state.created), len(revisions), state.rejected, len(rules))


def log_cost(root: Path, bridge: PhaseBridge, args: dict, document: dict, clock: Callable[[], datetime]) -> None:
    estimates = args.get("estimates", {})
    names = [item["slice"] for item in args.get("slices", [])]
    meta = document.get("meta_run")
    spent = meta.get("output_tokens") if isinstance(meta, dict) else None
    line = {
        "at": stamp(clock()), "phase": bridge.phase, "slices": names,
        "estimated_tokens_in": sum(estimates.get(name, {}).get("tokens_in", 0) for name in names),
        "estimated_tokens_out": sum(estimates.get(name, {}).get("tokens_out", 0) for name in names),
        "output_tokens": spent if isinstance(spent, int) and not isinstance(spent, bool) else 0,
    }
    append_lines(root / COST_LOG_PATH, [json.dumps(line, ensure_ascii=False)])
