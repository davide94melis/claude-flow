"""Comparison of the rules extracted by the model with the traps planted in the demo (plan decision DP21).

The deterministic outputs of phases 1 and 3 are compared byte for byte with ``expected/golden/``. The rules
written by the model are not deterministic: they are a *candidate set*, and this module checks it against the
phase 3 traps of ``expected/traps.yaml``. A rule that matches no trap is not a false positive, it is
``unlisted``: precision needs a human label, and counting the rule as an error would falsify it.

A trap is *hit* by a rule when the rule cites the same file with a line range that overlaps the trap span:

* the trap file ``code/<x>`` (relative to the dataset) corresponds to the code anchor ``@<repo>/<x>``;
* the trap span is the span of ``re.search(pattern, text, re.M)`` in the normalized text of that file. A match
  of width 0 **at offset 0** (a pattern that is only ``\\A(?= ... )`` lookaheads, the usual form of the Java traps)
  has no extent of its own and stands for the **whole file**: a hit on such a trap means "the rule cites that
  file", a weaker claim than a hit on a trap with a real span (the report calls these *file-level*, an upper
  bound). A zero-width match anywhere else is the point span of the line that holds it.
  ``CompareReport.trap_spans`` records which is which.

Only traps with ``phase: 3`` and ``expect.kind`` in ``ELIGIBLE_KINDS`` count; the others are ignored.

Known simplifications (the demo has one repo whose root is ``code/``): the repo id of a rule's anchor is not
compared with anything, and the paths are compared as written, without normalization (``be/../be/X`` is not
``be/X``). With several repos, or paths written with ``..``, filter or normalize before comparing.

A rule line of ``as-is/be/rules.jsonl`` cites its code through ``evidence``, a list of *fact ids*: the anchor
(``source_file`` and ``locator``) lives in ``as-is/evidence.ndjson``. ``load_rules`` resolves the ids; ``compare_rules``
takes the resolved form (``evidence`` is a list of fact objects).

The dataset folder is only read, never written.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import yaml

from .bridge import RULES_PATH
from .ledger import read_jsonl
from .rules import EVIDENCE_PATH
from .spans import normalize_text, parse_locator, split_repo_source

TRAP_PHASE = 3
ELIGIBLE_KINDS = frozenset({"business-rule", "state-machine", "transaction-boundary", "failure-mode"})
CODE_PREFIX = "code/"
WHOLE_FILE = "whole file"


@dataclass(frozen=True)
class CompareReport:
    """Outcome of ``compare_rules``; every list is sorted.

    ``hits`` are ``(trap id, claim id)`` pairs, ``misses`` the counted traps that no rule hit and ``unlisted`` the
    claim ids of the rules that hit no counted trap. ``trap_spans`` maps every counted trap to the span it was
    compared on: ``L<a>-L<b>``, ``L<n>`` or ``whole file``.
    """

    hits: list[tuple[str, str]]
    misses: list[str]
    unlisted: list[str]
    trap_spans: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _TrapSpan:
    path: str  # path of the trap file relative to ``code/`` (the ``<x>`` of ``@<repo>/<x>``)
    start: int
    end: int
    whole_file: bool

    def label(self) -> str:
        if self.whole_file:
            return WHOLE_FILE
        return f"L{self.start}" if self.start == self.end else f"L{self.start}-L{self.end}"

    def overlaps(self, path: str, start: int, end: int) -> bool:
        if path != self.path:
            return False
        return self.whole_file or (start <= self.end and self.start <= end)


def _counts(trap: dict) -> bool:
    expect = trap.get("expect")
    kind = expect.get("kind") if isinstance(expect, dict) else None
    return trap.get("phase") == TRAP_PHASE and kind in ELIGIBLE_KINDS and not trap.get("absent", False)


def _trap_id(trap: dict) -> str:
    trap_id = trap.get("id")
    if not isinstance(trap_id, str) or not trap_id:
        raise ValueError(f"a trap has no id: {trap!r}")
    return trap_id


def _check_unique_ids(traps: list[dict]) -> None:
    seen: set[str] = set()
    for trap in traps:
        trap_id = trap.get("id")
        if not isinstance(trap_id, str):
            continue
        if trap_id in seen:
            raise ValueError(f"duplicate trap id {trap_id}")
        seen.add(trap_id)


def _trap_span(trap: dict, dataset_root: Path) -> _TrapSpan:
    trap_id = _trap_id(trap)
    rel, pattern = trap.get("file"), trap.get("pattern")
    if not isinstance(rel, str) or not rel.startswith(CODE_PREFIX) or rel == CODE_PREFIX:
        raise ValueError(f"trap {trap_id}: file {rel!r} is not under {CODE_PREFIX}, so no rule can anchor on it")
    if not isinstance(pattern, str):
        raise ValueError(f"trap {trap_id}: the pattern must be a string")
    try:
        text = normalize_text((dataset_root / rel).read_bytes())
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"trap {trap_id}: cannot read {rel}: {exc}") from exc
    try:
        match = re.search(pattern, text, re.M)
    except re.error as exc:
        raise ValueError(f"trap {trap_id}: invalid pattern: {exc}") from exc
    if match is None:
        raise ValueError(f"trap {trap_id}: the pattern does not match {rel} (dataset error)")
    path = rel[len(CODE_PREFIX):]
    if match.end() == match.start():
        if match.start() == 0:
            return _TrapSpan(path, 1, 1, whole_file=True)  # `\A(?= ... )`: no extent of its own, stands for the file
        line = _line_at(text, match.start())
        return _TrapSpan(path, line, line, whole_file=False)
    return _TrapSpan(path, _line_at(text, match.start()), _line_at(text, match.end() - 1), whole_file=False)


def _line_at(text: str, offset: int) -> int:
    """1-based line holding the character at ``offset``; an offset past a final LF is the last line."""
    if offset >= len(text) and text.endswith("\n"):
        offset = len(text) - 1
    return text.count("\n", 0, offset) + 1


def _citations(rule: dict) -> tuple[str, list[tuple[str, int, int]]]:
    """``(claim id, [(path in the repo, first line, last line)])`` of the code anchors of a rule."""
    rule_id = rule.get("id")
    if not isinstance(rule_id, str) or not rule_id:
        raise ValueError(f"a rule has no id: {rule!r}")
    evidence = rule.get("evidence", [])
    if not isinstance(evidence, list):
        raise ValueError(f"rule {rule_id}: evidence must be a list of facts, not {type(evidence).__name__}")
    cited: list[tuple[str, int, int]] = []
    for item in evidence:
        if not isinstance(item, dict):
            raise ValueError(
                f"rule {rule_id}: evidence {item!r} is an unresolved fact id; resolve the ids with load_rules"
            )
        located = split_repo_source(item.get("source_file"))
        if located is None:
            continue  # a project-relative source (an interview, a document) cannot hit a code trap
        try:
            start, end = parse_locator(item.get("locator"))
        except ValueError as exc:
            raise ValueError(f"rule {rule_id}: {exc}") from exc
        cited.append((located[1], start, end))
    return rule_id, cited


def compare_rules(traps: list[dict], rules: list[dict], *, dataset_root: Path) -> CompareReport:
    """Match the counted traps against the extracted rules.

    Args:
        traps: the entries of ``expected/traps.yaml`` (see ``load_traps``).
        rules: rule claims whose ``evidence`` is a list of fact objects with ``source_file`` and ``locator``
            (see ``load_rules``).
        dataset_root: the dataset folder; the trap files are read from it, as normalized text.

    Raises:
        ValueError: two traps share an id, or a counted trap does not match its file (dataset errors, the message
            names the trap); a rule has no id, has an ``evidence`` that is not a list, cites an unresolved fact id
            or has a malformed locator.
    """
    root = Path(dataset_root)
    _check_unique_ids(traps)
    spans = {_trap_id(trap): _trap_span(trap, root) for trap in traps if _counts(trap)}
    cited = [_citations(rule) for rule in rules]

    hits: set[tuple[str, str]] = set()
    hit_rules: set[str] = set()
    for trap_id, span in spans.items():
        for rule_id, anchors in cited:
            if any(span.overlaps(*anchor) for anchor in anchors):
                hits.add((trap_id, rule_id))
                hit_rules.add(rule_id)
    hit_traps = {trap_id for trap_id, _ in hits}
    return CompareReport(
        hits=sorted(hits),
        misses=sorted(set(spans) - hit_traps),
        unlisted=sorted({rule_id for rule_id, _ in cited} - hit_rules),
        trap_spans={trap_id: spans[trap_id].label() for trap_id in sorted(spans)},
    )


def load_traps(path: Path) -> list[dict]:
    """The entries of a ``traps.yaml``.

    Raises:
        ValueError: the document is not a list of mappings.
    """
    document = yaml.safe_load(Path(path).read_text("utf-8"))
    if not isinstance(document, list) or not all(isinstance(trap, dict) for trap in document):
        raise ValueError(f"{path} must be a list of traps (mappings)")
    return document


def load_rules(project_root: Path) -> list[dict]:
    """The lines of ``as-is/be/rules.jsonl`` with each fact id of ``evidence`` replaced by its fact object.

    The fact objects come from ``as-is/evidence.ndjson``; a rule keeps the order of its ids.

    Raises:
        FileNotFoundError: the project has no ``rules.jsonl`` or no ``evidence.ndjson``.
        ValueError: a file has an unreadable line, or a rule cites a fact that is not in the ledger.
    """
    root = Path(project_root)
    rule_rows = _read_rows(root / RULES_PATH)
    facts = {row["fact_id"]: row for row in _read_rows(root / EVIDENCE_PATH) if isinstance(row.get("fact_id"), str)}
    resolved: list[dict] = []
    for rule in rule_rows:
        listed = rule.get("evidence", [])
        if not isinstance(listed, list):
            raise ValueError(f"rule {rule.get('id')}: evidence must be a list, not {type(listed).__name__}")
        evidence = []
        for item in listed:
            if isinstance(item, str):
                if item not in facts:
                    raise ValueError(f"rule {rule.get('id')}: fact {item} is not in {EVIDENCE_PATH}")
                item = facts[item]
            evidence.append(item)
        resolved.append({**rule, "evidence": evidence})
    return resolved


def _read_rows(path: Path) -> list[dict]:
    rows, errors = read_jsonl(path)
    if errors:
        line, message = errors[0]
        raise ValueError(f"{path}:{line}: {message}")
    return [row.data for row in rows]


def _counted(report: CompareReport) -> set[str]:
    return {trap_id for trap_id, _ in report.hits} | set(report.misses)


def recall(report: CompareReport, trap_ids: Iterable[str] | None = None) -> tuple[int, int]:
    """``(hit traps, counted traps)`` of a report, optionally restricted to ``trap_ids``.

    A trap hit by several rules counts once. Restricting to an id that is not a counted trap of the report is an
    error: it would shrink the denominator without anyone noticing.

    Raises:
        ValueError: ``trap_ids`` names a trap that is not among the counted traps of the report.
    """
    hit = {trap_id for trap_id, _ in report.hits}
    counted = _counted(report)
    if trap_ids is not None:
        wanted = set(trap_ids)
        unknown = sorted(wanted - counted)
        if unknown:
            raise ValueError(f"not counted traps of this report: {', '.join(unknown)}")
        counted &= wanted
    return len(hit & counted), len(counted)


def _ratio(hit: int, total: int) -> str:
    return f"{hit}/{total}"


def _span_note(report: CompareReport, trap_id: str) -> str:
    span = report.trap_spans.get(trap_id)
    return f" ({span})" if span else ""


def render_compare(report: CompareReport, focus: Sequence[str] | None = None) -> str:
    """Markdown of a comparison: recall on the counted traps, the hits, the misses and the unlisted rules.

    Recall is ``hit traps / counted traps``; a trap hit by several rules counts once. Under the overall figure it
    is split with ``report.trap_spans``: *span-level* traps (compared on a line range) and *file-level* traps
    (compared on the whole file, so a hit only means the rule cites the file: an upper bound). A trap with no
    entry in ``trap_spans`` is file-level, the cautious reading. With ``focus`` (trap ids), one more line gives
    the recall on those traps.

    Raises:
        ValueError: ``focus`` names a trap that is not among the counted traps of the report.
    """
    hit_traps = {trap_id for trap_id, _ in report.hits}
    counted = _counted(report)
    file_level = {trap_id for trap_id in counted if report.trap_spans.get(trap_id, WHOLE_FILE) == WHOLE_FILE}
    span_level = counted - file_level
    overall = _ratio(*recall(report)) + (f" ({100 * len(hit_traps) / len(counted):.0f}%)" if counted else "")
    lines = [
        "# Phase 3 rules against the planted traps",
        "",
        f"Recall on the traps: **{overall}**",
        "",
        f"- span-level traps: {_ratio(len(hit_traps & span_level), len(span_level))}",
        "- file-level traps (upper bound — a hit only means the rule cites the file): "
        f"{_ratio(len(hit_traps & file_level), len(file_level))}",
    ]
    if focus is not None:
        lines.append(f"- focus traps ({', '.join(focus)}): {_ratio(*recall(report, focus))}")
    lines += [
        "",
        "Counted traps: `phase: 3` with `expect.kind` in " + ", ".join(sorted(ELIGIBLE_KINDS)) + ". A rule hits a trap "
        "when it cites the same file with a line range that overlaps the trap span; a trap whose pattern matches "
        f"with width 0 at the start of the file is compared on the `{WHOLE_FILE}`, so a hit there only says that "
        "the rule cites the file.",
        "",
        "## Hits",
        "",
    ]
    if report.hits:
        lines += ["| Trap | Rule | Trap span |", "| --- | --- | --- |"]
        lines += [f"| {trap_id} | {rule_id} | {report.trap_spans.get(trap_id, '')} |" for trap_id, rule_id in report.hits]
    else:
        lines.append("No trap was hit.")
    lines += ["", "## Misses", ""]
    lines += [f"- {trap_id}{_span_note(report, trap_id)}" for trap_id in report.misses] if report.misses else ["None."]
    lines += [
        "",
        "## unlisted — needs human verdict",
        "",
        "Rules that hit no counted trap. They are neither false positives nor confirmed finds: precision cannot be "
        "computed without a human label (plan decision DP21).",
        "",
    ]
    lines += [f"- {rule_id}" for rule_id in report.unlisted] if report.unlisted else ["None."]
    return "\n".join(lines) + "\n"
