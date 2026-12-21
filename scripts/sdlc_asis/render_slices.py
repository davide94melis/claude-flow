"""Rendering of ``as-is/slice-plan.md``: the document the human reads at the phase-1 gate.

A pure function of its arguments, so the same scan gives the same bytes: English, LF, a final newline, no
timestamp, no float (scores and prices are ``Fraction`` rounded half up). The headings and the fixed lines
below are part of the contract with the skill that quotes them to the person who decides.

``## Perimeter`` also declares the repos of the landscape that this scan did NOT read (access not granted, no pin),
with their access and blocker: the gap in the skeleton's coverage is stated in the artifact, not only on stderr.
``## Ranking B`` is a table, or one of two exact lines that say why it cannot be computed; the excluded
claims are listed under it. ``## Divergence`` is the point of the document: the declared claims that the
measure has already refuted (a query on the CURRENT ledger), the slices that climb or fall most between
the two rankings (``Not computable`` when B is), and the verdicts this scan proposes (``apply`` is the only
way they enter the ledger).
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from .slices import (
    PASSES,
    STATUS_CONTAMINATED,
    STATUS_NONE_DECLARED,
    STATUS_OK,
    Criticality,
    Estimate,
    Ranked,
    SliceMetrics,
    delta_ranks,
)
from .writer import Proposal

APPLY_COMMAND = "sdlc-asis.py apply <root> --proposals as-is/.work/scan/proposals.json --by <name>"
NO_CRITICALITY_LINE = "Not computable — no declared criticality."
LARGEST_SHIFTS = 5
_NONE = "None."
SHIFTS_NOT_COMPUTABLE = "Not computable — see Ranking B."
ALL_SCANNED = "All declared repos were scanned."
_NO_BLOCKER = "-"
_CONTAMINATED_PREFIX = "Not computable — the interview is contaminated (contaminated: [*]): "
_SCORE_PLACES = 4
_USD_PLACES = 2
_PLAIN_PLACES = 6


@dataclass(frozen=True)
class PerimeterRepo:
    """A repo of the perimeter as the scan read it: its id, the pin of the landscape and the commit date (UTC)."""

    repo: str
    pin: str
    commit_date: str


@dataclass(frozen=True)
class UnscannedRepo:
    """A repo of the landscape that the scan did not read: ``blocker`` is ``""`` when the landscape names none."""

    repo: str
    access: str
    blocker: str
    reason: str


# ---------------------------------------------------------------------------
# small formatting helpers
# ---------------------------------------------------------------------------


def _one_line(text: Any) -> str:
    return " ".join(str(text).split())


def _fixed(value: Fraction, places: int) -> str:
    """``value`` (not negative) with ``places`` decimals, rounded half up; exact, no float."""
    scaled = math.floor(value * 10**places + Fraction(1, 2))
    whole, fraction = divmod(scaled, 10**places)
    return f"{whole}.{fraction:0{places}d}"


def _plain(value: Fraction) -> str:
    """A tariff or a weight as a person writes it: ``3``, ``0.5``, ``2.25``."""
    if value.denominator == 1:
        return str(value.numerator)
    return _fixed(value, _PLAIN_PLACES).rstrip("0").rstrip(".")


def _signed(delta: int) -> str:
    return f"{delta:+d}" if delta else "0"


def _cell(text: Any) -> str:
    return _one_line(text).replace("|", "\\|")


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]], *, right: Sequence[int] = ()) -> str:
    """A Markdown table whose columns are padded to the widest cell, so that it also reads as plain text."""
    body = [[_cell(value) for value in row] for row in rows]
    widths = [max(len(header), *(len(row[number]) for row in body), 3) for number, header in enumerate(headers)]

    def line(cells: Sequence[str]) -> str:
        padded = [
            cell.rjust(widths[number]) if number in right else cell.ljust(widths[number])
            for number, cell in enumerate(cells)
        ]
        return "| " + " | ".join(padded) + " |"

    rule = [("-" * (width - 1) + ":") if number in right else "-" * width for number, width in enumerate(widths)]
    return "\n".join([line(list(headers)), line(rule), *(line(row) for row in body)])


# ---------------------------------------------------------------------------
# sections
# ---------------------------------------------------------------------------


def _perimeter_section(perimeter: Sequence[PerimeterRepo], unscanned: Sequence[UnscannedRepo]) -> str:
    table = _table(["Repo", "Pin", "Commit date"], [(item.repo, item.pin, item.commit_date) for item in perimeter])
    if not unscanned:
        return f"## Perimeter\n\n{table}\n\n{ALL_SCANNED}"
    gap = _table(
        ["Repo", "Access", "Blocker", "Not scanned because"],
        [(item.repo, item.access, item.blocker or _NO_BLOCKER, item.reason) for item in unscanned],
    )
    return (
        f"## Perimeter\n\n{table}\n\n"
        "These repos of the landscape were NOT read: the skeleton, the metrics and the rankings below do not "
        f"cover them.\n\n{gap}"
    )


def _ranking_a_section(
    metrics: Sequence[SliceMetrics],
    ranked_a: Sequence[Ranked],
    estimates: Mapping[str, Estimate],
    usd_per_mtok: tuple[Fraction, Fraction],
) -> str:
    heading = "## Ranking A — measured"
    if not ranked_a:
        return f"{heading}\n\nNo purchasable slice: no slice of the perimeter has a file with role code."
    by_id = {item.slice_id: item for item in metrics}
    rows = []
    for ranked in ranked_a:
        item, estimate = by_id[ranked.slice_id], estimates[ranked.slice_id]
        rows.append((
            ranked.rank, item.slice_id, item.files, item.loc, item.complexity, item.churn_90d, item.coupling,
            _fixed(ranked.score, _SCORE_PLACES),
            f"{estimate.tokens_in:,} / {estimate.tokens_out:,}", _fixed(estimate.usd, _USD_PLACES),
        ))
    table = _table(
        ["Rank", "Slice", "Files", "LOC", "Complexity", "Churn 90d", "Coupling", "Score", "Est. tokens in/out",
         "Est. USD"],
        rows,
        right=(0, 2, 3, 4, 5, 6, 7, 8, 9),
    )
    usd_in, usd_out = usd_per_mtok
    return (
        f"{heading}\n\n"
        "Score A is the product of the percentiles of churn (commits of the last 90 days), complexity and "
        "coupling, taken over the purchasable slices.\n\n"
        f"{table}\n\n"
        f"*The estimate is indicative, not a quote: {PASSES} reading passes over the code files of the slice at "
        f"4 characters per token, the output a quarter of the input, at {_plain(usd_in)} USD (input) and "
        f"{_plain(usd_out)} USD (output) per million tokens.*"
    )


def _contaminated_sessions(criticality: Criticality, claims: Mapping[str, Mapping[str, Any]]) -> str:
    sessions = set()
    for claim_id, _reason in criticality.excluded:
        declared_by = claims.get(claim_id, {}).get("declared_by")
        session = declared_by.get("session") if isinstance(declared_by, Mapping) else None
        sessions.add(session if isinstance(session, str) and session else claim_id)
    return ", ".join(sorted(sessions))


def _ranking_b_section(
    metrics: Sequence[SliceMetrics],
    ranked_a: Sequence[Ranked],
    ranked_b: Sequence[Ranked],
    criticality: Criticality,
    claims: Mapping[str, Mapping[str, Any]],
    weight: Fraction,
) -> str:
    heading = "## Ranking B — weighted by declared criticality"
    deltas = delta_ranks(ranked_a, ranked_b)
    rank_a = {item.slice_id: item.rank for item in ranked_a}
    if criticality.status == STATUS_NONE_DECLARED:
        body = NO_CRITICALITY_LINE
    elif criticality.status == STATUS_CONTAMINATED:
        body = f"{_CONTAMINATED_PREFIX}{_contaminated_sessions(criticality, claims)}."
    elif not ranked_b:
        body = "No purchasable slice to rank."
    else:
        table = _table(
            ["Rank B", "Slice", "Criticality", "Score B", "Rank A", "Δ rank"],
            [
                (
                    item.rank, item.slice_id, criticality.by_slice.get(item.slice_id, 0),
                    _fixed(item.score, _SCORE_PLACES), rank_a[item.slice_id], _signed(deltas[item.slice_id]),
                )
                for item in ranked_b
            ],
            right=(0, 2, 3, 4, 5),
        )
        body = (
            f"Score B is score A × (1 + w × criticality), with w = {_plain(weight)} and the criticality "
            f"(0 to 3) that a person declared on the slice.\n\n{table}"
        )
    excluded = [f"- {claim_id}: {_one_line(reason)}" for claim_id, reason in criticality.excluded]
    left_out = "Criticality claims left out of ranking B:\n\n" + "\n".join(excluded) if excluded else ""
    return "\n\n".join(part for part in (heading, body, left_out) if part)


def _refuted_claims(claims: Mapping[str, Mapping[str, Any]]) -> str:
    refuted = [
        (claim_id, claim) for claim_id, claim in sorted(claims.items())
        if claim.get("kind") == "declared" and claim.get("status") == "refuted"
    ]
    if not refuted:
        return _NONE
    lines = []
    for claim_id, claim in refuted:
        lines.append(f"- {claim_id}: {_one_line(claim.get('statement', ''))}")
        lines.append(f"  Refutation: {_one_line(claim.get('refutation', ''))}")
    return "\n".join(lines)


def _rank_shifts(ranked_a: Sequence[Ranked], ranked_b: Sequence[Ranked], criticality: Criticality) -> str:
    if criticality.status != STATUS_OK:  # B is A: "None." would read as "computed, and nothing moved"
        return SHIFTS_NOT_COMPUTABLE
    deltas = delta_ranks(ranked_a, ranked_b)
    rank_a = {item.slice_id: item.rank for item in ranked_a}
    rank_b = {item.slice_id: item.rank for item in ranked_b}
    moved = sorted((key for key, delta in deltas.items() if delta), key=lambda key: (-abs(deltas[key]), key))
    if not moved:
        return _NONE
    return _table(
        ["Slice", "Rank A", "Rank B", "Δ rank"],
        [(key, rank_a[key], rank_b[key], _signed(deltas[key])) for key in moved[:LARGEST_SHIFTS]],
        right=(1, 2, 3),
    )


def _proposed_verdicts(proposals: Sequence[Proposal]) -> str:
    lines = []
    for proposal in proposals:
        claim = proposal.claim
        lines.append(f"- {proposal.id}: {claim.get('status')}. {_one_line(claim.get('statement', ''))}")
        basis = claim.get("refutation") or "its scope reaches a measured hot spot (the highest churn 90d of the perimeter)"
        lines.append(f"  Basis: {_one_line(basis)}")
    listing = "\n".join(lines) if lines else "No verdict is proposed."
    return f"{listing}\n\n`{APPLY_COMMAND}`"


def _divergence_section(
    ranked_a: Sequence[Ranked],
    ranked_b: Sequence[Ranked],
    criticality: Criticality,
    claims: Mapping[str, Mapping[str, Any]],
    proposals: Sequence[Proposal],
) -> str:
    return "\n\n".join((
        "## Divergence — declared vs measured",
        f"### Refuted declared claims\n\n{_refuted_claims(claims)}",
        f"### Largest rank shifts\n\n{_rank_shifts(ranked_a, ranked_b, criticality)}",
        f"### Proposed verdicts\n\n{_proposed_verdicts(proposals)}",
    ))


def _roles(rows: Sequence[Mapping[str, Any]], slice_key: str) -> str:
    counts = Counter(row["role"] for row in rows if f"{row['repo']}:{row['module']}" == slice_key)
    return ", ".join(f"{role}: {count}" for role, count in sorted(counts.items()))


def _not_purchasable_section(metrics: Sequence[SliceMetrics], rows: Sequence[Mapping[str, Any]]) -> str:
    heading = "## Not purchasable"
    idle = [item for item in metrics if not item.purchasable]
    if not idle:
        return f"{heading}\n\n{_NONE}"
    intro = "These slices have no file with role code: they are not ranked and cannot be selected."
    table = _table(["Slice", "Files", "Roles"], [(item.slice_id, item.files, _roles(rows, item.slice_id)) for item in idle], right=(1,))
    return f"{heading}\n\n{intro}\n\n{table}"


def _counts(rows: Sequence[Mapping[str, Any]], key: str, label: str) -> str:
    counted = Counter((row[key] or "(none)") for row in rows)
    ordered = sorted(counted.items(), key=lambda item: (-item[1], item[0]))
    return _table([label, "Files"], ordered, right=(1,))


def _coverage_section(rows: Sequence[Mapping[str, Any]], dangling: int) -> str:
    return (
        "## Skeleton coverage\n\n"
        f"{_counts(rows, 'role', 'Role')}\n\n"
        f"{_counts(rows, 'language', 'Language')}\n\n"
        f"Dangling edge targets: {dangling}"
    )


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def render_slice_plan(
    *,
    perimeter: Sequence[PerimeterRepo],
    unscanned: Sequence[UnscannedRepo],
    metrics: Sequence[SliceMetrics],
    ranked_a: Sequence[Ranked],
    ranked_b: Sequence[Ranked],
    criticality: Criticality,
    estimates: Mapping[str, Estimate],
    claims: Mapping[str, Mapping[str, Any]],
    proposals: Sequence[Proposal],
    rows: Sequence[Mapping[str, Any]],
    dangling: int,
    weight: Fraction,
    usd_per_mtok: tuple[Fraction, Fraction],
) -> str:
    """The text of ``as-is/slice-plan.md``.

    ``perimeter`` are the repos the scan read and ``unscanned`` the ones it did not (declared under ``## Perimeter``).
    ``ranked_a`` and ``ranked_b`` list the same purchasable slices; ``estimates`` has one entry for each of
    them. ``claims`` are the last revisions of the ledger (the refuted ones are listed; the sessions of the
    excluded criticality claims are named from them). ``rows`` are the inventory rows (the roles and
    languages of the coverage tables) and ``dangling`` the number of edge ends without a node.
    """
    blocks = (
        "# Slice plan\n\n"
        "Phase 1 of the as-is map: the measured skeleton of the perimeter and the two rankings on which a person "
        "chooses the slices to buy. Written by `sdlc-asis.py scan`; do not edit.",
        _perimeter_section(perimeter, unscanned),
        _ranking_a_section(metrics, ranked_a, estimates, usd_per_mtok),
        _ranking_b_section(metrics, ranked_a, ranked_b, criticality, claims, weight),
        _divergence_section(ranked_a, ranked_b, criticality, claims, proposals),
        _not_purchasable_section(metrics, rows),
        _coverage_section(rows, dangling),
    )
    return "\n\n".join(blocks) + "\n"
