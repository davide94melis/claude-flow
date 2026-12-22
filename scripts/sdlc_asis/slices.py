"""Phase-1 slices: metrics, the two rankings, churn verdicts and the cost estimate (plan decisions DP11-DP14).

Everything here is a pure function of its arguments, in exact arithmetic (``fractions.Fraction``, never a
float), so the same project gives the same ranking on every machine. The one read of the disk is the
front matter of an interview transcript (:func:`session_contamination`).

- A **slice** is a module of a repo (``<repo>:<module>``); it is *purchasable* when at least one of its
  files has role ``code``. Only purchasable slices are ranked and only they can be hot spots.
- **Ranking A** is measured only: the product of the mid-rank percentiles of churn, complexity and
  coupling, taken over the purchasable slices. **Ranking B** is ``A x (1 + weight x criticality)``, where
  the criticality of a slice is the highest one declared on it (DP13). The two differ exactly where the
  declared mental model and the measure diverge.
- A claim whose interview was shown measured data is left out of B (the blind-interview rule, spec 4.2b).
- **Verdicts** (DP14) are *proposals* on the declared criticality-3 claims: the churn either backs them or
  not. They enter the ledger only through ``apply``.
"""
from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

from .graph import Edge, file_node_id
from .inventory import EXTRACTOR, EXTRACTOR_VERSION
from .spans import normalize_text, span_sha256_of_text
from .writer import Proposal, make_fact, revise

METRICS_HEADER = "module\tfiles\tloc\tcomplexity\tchurn_90d\tfan_in\tfan_out\tpurchasable"
PASSES = 2
OUTPUT_RATIO = Fraction(1, 4)
# The fixed context of ONE agent call (system prompt, tools, instructions), mostly cached input: calibrated on the
# pilot, 858,996 tokens over 8 agents against a payload estimate of 37,800 + 9,452, (858,996 - 47,252) / 8 = about 101k.
# A slice of the deep mode runs 2 agents (extract, critique). It is a term of the cost gate, apart from the USD estimate.
AGENT_CONTEXT_TOKENS = 100_000
AGENTS_PER_SLICE = 2
_CHARS_PER_TOKEN = 4
_MILLION = 10**6
_CRITICALITY_LEVELS = range(0, 4)
_VERDICT_CRITICALITY = 3
_STAR = "*"
_SEGMENT_SPLIT = re.compile(r"[./]")
_UNQUOTED_STAR = re.compile(r"contaminated:\s*\[\s*\*")
_LITERAL_STAR = re.compile(r"^contaminated:\s*\[\s*\*\s*\]\s*$")  # the spec's own spelling, a YAML alias error
_INTERVIEWS_LABEL = "as-is/discovery/interviews"
_DISCOVERY_LABEL = "as-is/discovery"

STATUS_OK = "ok"
STATUS_NONE_DECLARED = "none-declared"
STATUS_CONTAMINATED = "contaminated"


def slice_id(repo: str, module: str) -> str:
    """The id of a slice: ``<repo>:<module>`` (a repo id never holds a colon)."""
    return f"{repo}:{module}"


# ---------------------------------------------------------------------------
# metrics per slice
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SliceMetrics:
    """What the scan measures on one slice.

    ``churn_90d`` counts the distinct commits that touch at least one file of the slice in the window;
    ``fan_in`` and ``fan_out`` count distinct OTHER slices that import it or are imported by it;
    ``coupling`` is the size of the union of the two sets.
    """

    slice_id: str
    repo: str
    module: str
    files: int
    loc: int
    complexity: int
    churn_90d: int
    fan_in: int
    fan_out: int
    coupling: int
    purchasable: bool


def slice_metrics(
    rows: Iterable[Mapping[str, Any]],
    edges: Iterable[Edge],
    commits_by_path_per_repo: Mapping[str, Mapping[str, frozenset[str]]],
) -> list[SliceMetrics]:
    """The metrics of every slice of the inventory ``rows``, ordered by slice id.

    ``loc`` and ``complexity`` of a file that has none (not text) count as 0. Only ``IMPORTS`` edges
    between two known file nodes of different slices make coupling; the others are not dependencies.
    ``commits_by_path_per_repo[repo][path]`` are the commits of the window on that path; a file the map
    does not list, or a repo it does not know, has none.
    """
    members: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    slice_of_file: dict[str, str] = {}
    for row in rows:
        key = slice_id(row["repo"], row["module"])
        members[key].append(row)
        slice_of_file[file_node_id(row["repo"], row["path"])] = key
    importers: dict[str, set[str]] = defaultdict(set)
    imported: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        source, target = slice_of_file.get(edge.src), slice_of_file.get(edge.dst)
        if edge.rel != "IMPORTS" or source is None or target is None or source == target:
            continue
        imported[source].add(target)
        importers[target].add(source)
    return [
        _metrics_of(key, members[key], importers[key], imported[key], commits_by_path_per_repo)
        for key in sorted(members)
    ]


def _metrics_of(
    key: str,
    files: Sequence[Mapping[str, Any]],
    importers: set[str],
    imported: set[str],
    commits_by_path_per_repo: Mapping[str, Mapping[str, frozenset[str]]],
) -> SliceMetrics:
    repo, module = files[0]["repo"], files[0]["module"]
    history = commits_by_path_per_repo.get(repo, {})
    commits: set[str] = set()
    for row in files:
        commits |= history.get(row["path"], frozenset())
    return SliceMetrics(
        slice_id=key,
        repo=repo,
        module=module,
        files=len(files),
        loc=sum(row.get("loc") or 0 for row in files),
        complexity=sum(row.get("complexity") or 0 for row in files),
        churn_90d=len(commits),
        fan_in=len(importers),
        fan_out=len(imported),
        coupling=len(importers | imported),
        purchasable=any(row.get("role") == "code" for row in files),
    )


# ---------------------------------------------------------------------------
# the measurement file of a pin (DP10)
# ---------------------------------------------------------------------------


def metrics_path(repo_id: str, commit_pin: str) -> str:
    """Path (relative to the project root) of the immutable metrics file of ``repo_id`` at ``commit_pin``."""
    return f"as-is/scan/{repo_id}/{commit_pin}-{EXTRACTOR_VERSION}.tsv"


def metrics_tsv(metrics_of_one_repo: Sequence[SliceMetrics]) -> str:
    """The metrics file: the header and one line per slice ordered by module; LF, final newline.

    Raises:
        ValueError: the slices belong to more than one repo, or a module holds a tab or a line break
            (the line would no longer be one record).
    """
    if len({item.repo for item in metrics_of_one_repo}) > 1:
        raise ValueError("a metrics file holds the slices of one repo: found more than one repo")
    lines = [METRICS_HEADER]
    for item in sorted(metrics_of_one_repo, key=lambda one: one.module):
        if any(char in item.module for char in "\t\r\n"):
            raise ValueError(f"module {item.module!r} holds a tab or a line break: it cannot be a tsv field")
        lines.append("\t".join((
            item.module, str(item.files), str(item.loc), str(item.complexity), str(item.churn_90d),
            str(item.fan_in), str(item.fan_out), "yes" if item.purchasable else "no",
        )))
    return "\n".join(lines) + "\n"


def metrics_line_of(module: str, tsv: str) -> str:
    """The locator ``L<n>`` of the line of ``module`` in a metrics file (the header is line 1).

    Raises:
        ValueError: the file has no line for the module.
    """
    for number, line in enumerate(tsv.removesuffix("\n").split("\n"), start=1):
        if number > 1 and line.split("\t", 1)[0] == module:
            return f"L{number}"
    raise ValueError(f"the metrics file has no line for module {module!r}")


# ---------------------------------------------------------------------------
# ranking A (measured)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Ranked:
    """A slice with its score and its 1-based position (decreasing score, then increasing id)."""

    slice_id: str
    score: Fraction
    rank: int


def midrank_percentiles(values: Mapping[str, int]) -> dict[str, Fraction]:
    """Percentile of each value: mid-rank over ``n``, with mid-rank = ``L + (E + 1) / 2`` (DP12).

    ``L`` values are smaller, ``E`` are equal (the value itself included), so ties share a percentile and
    the largest value of ``n`` distinct ones gets 1.
    """
    ordered = sorted(values.values())
    percentiles = {}
    for key, value in values.items():
        smaller = bisect_left(ordered, value)
        equal = bisect_right(ordered, value) - smaller
        percentiles[key] = (smaller + Fraction(equal + 1, 2)) / len(ordered)
    return percentiles


def _ordered(scores: Mapping[str, Fraction]) -> list[Ranked]:
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [Ranked(key, score, rank) for rank, (key, score) in enumerate(ranked, start=1)]


def ranking_a(metrics: Iterable[SliceMetrics]) -> list[Ranked]:
    """Ranking A: ``churn x complexity x coupling``, each as a percentile over the purchasable slices.

    A slice with no code is not ranked, and does not count as a term of the percentiles either.
    """
    buyable = [item for item in metrics if item.purchasable]
    churn = midrank_percentiles({item.slice_id: item.churn_90d for item in buyable})
    complexity = midrank_percentiles({item.slice_id: item.complexity for item in buyable})
    coupling = midrank_percentiles({item.slice_id: item.coupling for item in buyable})
    return _ordered({
        item.slice_id: churn[item.slice_id] * complexity[item.slice_id] * coupling[item.slice_id]
        for item in buyable
    })


# ---------------------------------------------------------------------------
# declared criticality (DP13) and the blind-interview rule
# ---------------------------------------------------------------------------


def _strings(scope: Mapping[str, Any], key: str) -> list[str]:
    """The non-blank strings of ``scope[key]``, stripped; ``[]`` when it is not a list."""
    value = scope.get(key)
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def scope_intersects(scope: Mapping[str, Any], repo: str, module: str) -> bool:
    """Whether a claim ``scope`` reaches the slice of ``module`` in ``repo``.

    It does when ``scope.repos`` holds the repo, or an entry of ``scope.modules`` equals, ignoring case,
    the module or its last segment (separators ``.`` and ``/``). Tables, endpoints, screens and
    capabilities do not decide membership of a slice.
    """
    if not isinstance(scope, Mapping):
        return False
    if repo in _strings(scope, "repos"):
        return True
    wanted = {module.casefold(), _SEGMENT_SPLIT.split(module)[-1].casefold()} - {""}
    return any(entry.casefold() in wanted for entry in _strings(scope, "modules"))


@dataclass(frozen=True)
class Criticality:
    """The declared criticality of each slice (0 to 3) and what was left out of it.

    ``status``: ``ok`` (the claims count), ``none-declared`` (there is no criticality claim) or
    ``contaminated`` (every criticality claim comes from a session shown measured data on ``*``).
    ``excluded`` are ``(claim id, reason)`` pairs.
    """

    by_slice: dict[str, int]
    status: str
    excluded: list[tuple[str, str]]


def _no_transcript(session: Any, looked_for: str) -> tuple[None, str]:
    return None, f"transcript of session {session} not found ({looked_for})"


def _plain_session(session: str) -> bool:
    """A session names a file under ``as-is/discovery``: no drive, no backslash, no ``..``, nothing absolute."""
    return (
        "\\" not in session and ":" not in session and "\x00" not in session
        and all(segment not in ("", ".", "..") for segment in session.split("/"))  # "" also: empty or absolute
    )


def _quote_literal_star(line: str) -> str:
    """The spec writes ``contaminated: [*]`` (4.2b), which is not YAML (``*`` starts an alias): read that exact
    line as ``contaminated: ["*"]`` (ruling R33). Every other line is returned unchanged.
    """
    return _LITERAL_STAR.sub('contaminated: ["*"]', line)


def _front_matter_areas(text: str, session: str, label: str) -> tuple[list[str] | None, str]:
    """``(areas, label)`` from the YAML front matter of ``text``; ``(None, reason)`` when it is malformed.

    No front matter, or none that names ``contaminated``, is a clean interview: ``[]``.
    """
    lines = text.split("\n")
    if lines[0].rstrip() != "---":
        return [], label  # no front matter: nothing is declared contaminated
    closing = next((index for index, line in enumerate(lines[1:], start=1) if line.rstrip() == "---"), None)
    if closing is None:
        return None, f"session {session}: front matter of {label} is not closed by a second '---' line"
    body = "\n".join(_quote_literal_star(line) for line in lines[1:closing])
    try:
        data = yaml.safe_load(body)
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        hint = ' (write the star in quotes: contaminated: ["*"])' if _UNQUOTED_STAR.search(body) else ""
        detail = " ".join(str(exc).split())
        return None, f"session {session}: front matter of {label} is not valid YAML: {detail}{hint}"
    if data is not None and not isinstance(data, dict):
        return None, f"session {session}: front matter of {label} must be a mapping"
    declared = data.get("contaminated") if data is not None else None
    if declared is None:
        return [], label
    if not isinstance(declared, list) or not all(isinstance(item, str) for item in declared):
        return None, f"session {session}: front matter of {label}: 'contaminated' must be a list of area names"
    return [item.strip() for item in declared if item.strip()], label


def _read_session(asis_dir: Path, session: Any) -> tuple[list[str] | None, str]:
    looked_for = f"looked for {_INTERVIEWS_LABEL}/{session}.md and {_DISCOVERY_LABEL}/{session}"
    if not isinstance(session, str) or not _plain_session(session):
        return _no_transcript(session, "a session is a plain name under as-is/discovery")
    candidates = (
        (asis_dir / "discovery" / "interviews" / f"{session}.md", f"{_INTERVIEWS_LABEL}/{session}.md"),
        (asis_dir / "discovery" / session, f"{_DISCOVERY_LABEL}/{session}"),
    )
    for path, label in candidates:
        try:
            if not path.is_file():
                continue
            text = normalize_text(path.read_bytes())
        except (OSError, ValueError) as exc:  # ValueError: not UTF-8
            return None, f"session {session}: transcript {label} cannot be read: {getattr(exc, 'reason', exc)}"
        return _front_matter_areas(text, session, label)
    return _no_transcript(session, looked_for)


def session_contamination(asis_dir: Path, claim: Mapping[str, Any]) -> tuple[list[str] | None, str]:
    """The areas on which the interview of ``claim`` was shown measured data, and where they were read.

    The transcript is ``<asis_dir>/discovery/interviews/<session>.md`` or, failing that,
    ``<asis_dir>/discovery/<session>``; its YAML front matter key ``contaminated`` lists the areas
    (``[]`` when absent, ``*`` for everything). Returns ``(areas, path)``; ``(None, reason)`` when the
    transcript is missing, unreadable or its front matter is malformed: the claim cannot be trusted
    to be blind. A claim not declared by a person has no interview, hence ``([], reason)``.
    """
    declared_by = claim.get("declared_by")
    if not isinstance(declared_by, Mapping) or declared_by.get("kind") != "person":
        return [], "no interview session (the claim is not declared by a person)"
    return _read_session(Path(asis_dir), declared_by.get("session"))


def _claim_areas(scope: Any) -> set[str]:
    """The areas of a claim a contaminated session can name, lower-cased: its ``scope.modules`` and ``scope.repos``.

    DP13 names the modules; the repos are added on purpose (ruling R34): a person shown the measure of a
    whole repo cannot then be blind on a claim about it. Tables, endpoints and the like do not count.
    """
    if not isinstance(scope, Mapping):
        return set()
    return {entry.casefold() for key in ("repos", "modules") for entry in _strings(scope, key)}


def _exclusion(asis_dir: Path, claim: Mapping[str, Any]) -> tuple[str, bool] | None:
    """``(reason, because of the star)`` when the claim must be left out of B, else ``None``."""
    areas, where = session_contamination(asis_dir, claim)
    if areas is None:
        return where, False
    session = (claim.get("declared_by") or {}).get("session")
    if _STAR in areas:
        return f"session {session} is contaminated (contaminated: [*]), see {where}", True
    claim_areas = _claim_areas(claim.get("scope"))
    hit = next((area for area in areas if area.casefold() in claim_areas), None)
    if hit is not None:
        return f"session {session} is contaminated on {hit}, see {where}", False
    return None


def _is_criticality_claim(claim: Mapping[str, Any]) -> bool:
    return claim.get("kind") == "declared" and claim.get("topic") == "criticality"


def slice_criticality(
    metrics: Iterable[SliceMetrics], claims_last_rev: Mapping[str, Mapping[str, Any]], asis_dir: Path
) -> Criticality:
    """The criticality of every slice: the highest one declared on it, whatever the claim's status (DP13).

    A refuted claim still weighs on B: dropping it would erase the very divergence B is there to show.
    A claim is left out (and listed in ``excluded`` with the reason) when its criticality is not an
    integer from 0 to 3, when its interview transcript cannot be found or read, or when the session was
    contaminated on ``*`` or on one of its modules or repos. A slice no claim reaches is 0.
    """
    asis_path = Path(asis_dir)
    claims = {key: claim for key, claim in sorted(claims_last_rev.items()) if _is_criticality_claim(claim)}
    kept: list[tuple[Mapping[str, Any], int]] = []
    excluded: list[tuple[str, str]] = []
    star_excluded = 0
    for claim_id, claim in claims.items():
        level = claim.get("criticality")
        if not isinstance(level, int) or isinstance(level, bool) or level not in _CRITICALITY_LEVELS:
            excluded.append((claim_id, f"criticality {level!r} is not an integer from 0 to 3"))
            continue
        exclusion = _exclusion(asis_path, claim)
        if exclusion is None:
            kept.append((claim, level))
            continue
        excluded.append((claim_id, exclusion[0]))
        star_excluded += exclusion[1]
    if not claims:
        status = STATUS_NONE_DECLARED
    elif star_excluded == len(claims):
        status = STATUS_CONTAMINATED
    else:
        status = STATUS_OK
    by_slice = {
        item.slice_id: max(
            (level for claim, level in kept if scope_intersects(claim.get("scope"), item.repo, item.module)),
            default=0,
        )
        for item in metrics
    }
    return Criticality(by_slice=by_slice, status=status, excluded=excluded)


# ---------------------------------------------------------------------------
# ranking B (weighted) and the shift between the two
# ---------------------------------------------------------------------------


def ranking_b(ranked_a: Sequence[Ranked], criticality: Criticality, weight: Fraction) -> list[Ranked]:
    """Ranking B: ``score A x (1 + weight x criticality)``, ordered like A. Identical to A unless ``status`` is ``ok``.

    Raises:
        ValueError: ``weight`` is negative.
    """
    if weight < 0:
        raise ValueError(f"the criticality weight cannot be negative: {weight}")
    if criticality.status != STATUS_OK:
        return list(ranked_a)
    return _ordered({
        item.slice_id: item.score * (1 + weight * criticality.by_slice.get(item.slice_id, 0))
        for item in ranked_a
    })


def delta_ranks(ranked_a: Sequence[Ranked], ranked_b: Sequence[Ranked]) -> dict[str, int]:
    """Per slice, ``rank in A - rank in B``: positive when the slice climbs in B, negative when it falls.

    Raises:
        ValueError: the two rankings do not list the same slices.
    """
    position_b = {item.slice_id: item.rank for item in ranked_b}
    if {item.slice_id for item in ranked_a} != set(position_b):
        raise ValueError("the two rankings must list the same slices")
    return {item.slice_id: item.rank - position_b[item.slice_id] for item in ranked_a}


# ---------------------------------------------------------------------------
# verdicts on declared criticality (DP14)
# ---------------------------------------------------------------------------


def hot_spots(metrics: Iterable[SliceMetrics]) -> list[str]:
    """Ids of the purchasable slices with the highest churn, ties included, ordered.

    With no commit in the window there is no hot spot: a measure of zero is no signal to judge a claim on.
    """
    buyable = [item for item in metrics if item.purchasable]
    peak = max((item.churn_90d for item in buyable), default=0)
    return sorted(item.slice_id for item in buyable if item.churn_90d == peak) if peak > 0 else []


def _row_fact(item: SliceMetrics, metrics_files: Mapping[str, tuple[str, str]]) -> dict:
    """The fact anchored on the line of ``item`` in the metrics file of its repo."""
    if item.repo not in metrics_files:
        raise ValueError(f"no metrics file for repo {item.repo}: cannot anchor a verdict on {item.slice_id}")
    path, text = metrics_files[item.repo]
    locator = metrics_line_of(item.module, text)
    return make_fact(
        path, locator, span_sha256_of_text(text, locator),
        extractor=EXTRACTOR, extractor_version=EXTRACTOR_VERSION, method="static-read", confidence=1.0,
    )


def _is_open_top_claim(claim: Mapping[str, Any]) -> bool:
    return (
        _is_criticality_claim(claim)
        and claim.get("criticality") == _VERDICT_CRITICALITY
        and claim.get("status") == "declared"
    )


def verdict_proposals(
    metrics: Sequence[SliceMetrics],
    claims_last_rev: Mapping[str, Mapping[str, Any]],
    criticality: Criticality,
    metrics_files: Mapping[str, tuple[str, str]],
) -> list[Proposal]:
    """Proposed verdicts on the declared criticality-3 claims that nobody has judged yet (DP14).

    A claim is judged on the purchasable slices its scope reaches: if one of them is a hot spot the claim
    is ``confirmed`` (the fact of that slice's line joins ``evidence``); otherwise it is ``refuted``, on
    the facts of the line of its busiest slice and of the first hot spot, with the exact ``refutation``
    ``churn 90d of <slice> = <n> commits; measured hot spot is <hot> (<m> commits)``. No proposal for a
    claim left out of B, one that reaches no slice, or when the window holds no commit at all.
    ``metrics_files`` maps a repo to ``(path of its metrics file, its text)``; the proposal id is the claim id.

    Raises:
        ValueError: a verdict needs the metrics file of a repo that ``metrics_files`` does not hold.
    """
    hot_ids = hot_spots(metrics)
    if not hot_ids:
        return []
    hot = next(item for item in metrics if item.slice_id == hot_ids[0])
    left_out = {claim_id for claim_id, _reason in criticality.excluded}
    proposals = []
    for claim_id, claim in sorted(claims_last_rev.items()):
        if claim_id in left_out or not _is_open_top_claim(claim):
            continue
        scope = claim.get("scope")
        reached = sorted(
            (item for item in metrics if item.purchasable and scope_intersects(scope, item.repo, item.module)),
            key=lambda item: item.slice_id,
        )
        if not reached:
            continue
        backing = next((item for item in reached if item.slice_id in hot_ids), None)
        if backing is not None:
            fact = _row_fact(backing, metrics_files)
            evidence = list(claim.get("evidence") or [])
            if fact["fact_id"] not in evidence:
                evidence.append(fact["fact_id"])
            revised, facts, verdict = revise(claim, status="confirmed", evidence=evidence), (fact,), "confirmed"
        else:
            busiest = min(reached, key=lambda item: (-item.churn_90d, item.slice_id))
            facts = (_row_fact(busiest, metrics_files), _row_fact(hot, metrics_files))
            revised = revise(
                claim, status="refuted", refuted_by=[fact["fact_id"] for fact in facts],
                refutation=(
                    f"churn 90d of {busiest.slice_id} = {busiest.churn_90d} commits; "
                    f"measured hot spot is {hot.slice_id} ({hot.churn_90d} commits)"
                ),
            )
            verdict = "refuted"
        proposals.append(Proposal(claim_id, "revise", revised, facts, f"{claim_id}: {verdict} by churn"))
    return proposals


# ---------------------------------------------------------------------------
# cost estimate
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Estimate:
    """Estimated tokens and cost of reading one slice; ``usd`` is exact (a ``Fraction``)."""

    tokens_in: int
    tokens_out: int
    usd: Fraction


def tokens_with_agent_context(estimate: Estimate, agents: int = AGENTS_PER_SLICE) -> int:
    """The payload tokens (in and out) of ``estimate`` plus the fixed context of ``agents`` agent calls."""
    return estimate.tokens_in + estimate.tokens_out + agents * AGENT_CONTEXT_TOKENS


def estimate_cost(chars_by_slice: Mapping[str, int], usd_in: Fraction, usd_out: Fraction) -> dict[str, Estimate]:
    """Estimate per slice: ``PASSES`` reads of ``chars / 4`` tokens (rounded up), output a quarter of the input.

    ``usd_in`` and ``usd_out`` are dollars per million tokens. It is an indication, never a quote.

    Raises:
        ValueError: a size is negative.
    """
    estimates = {}
    for key in sorted(chars_by_slice):
        chars = chars_by_slice[key]
        if chars < 0:
            raise ValueError(f"{key}: the size in characters cannot be negative, found {chars}")
        tokens_in = -(-chars // _CHARS_PER_TOKEN) * PASSES
        tokens_out = math.ceil(tokens_in * OUTPUT_RATIO)
        usd = Fraction(tokens_in, _MILLION) * Fraction(usd_in) + Fraction(tokens_out, _MILLION) * Fraction(usd_out)
        estimates[key] = Estimate(tokens_in=tokens_in, tokens_out=tokens_out, usd=usd)
    return estimates
