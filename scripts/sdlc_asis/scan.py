"""Phase 1 of the as-is map: ``scan``, ``repos`` and ``select``.

``scan`` reads the WHOLE perimeter at the commit pins of ``landscape.yaml``, through git objects only (never
a working tree), and leaves, under ``as-is/``: the inventory, the layer ``scan`` of the graph and its render,
one immutable measurement file per repo and pin, ``slice-plan.md`` (the document the human reads at the gate),
``.work/scan/proposals.json`` (the churn verdicts, to be applied with ``apply``) and a refreshed manifest.

It computes everything in memory first and writes only at the end, so a refusal
(:class:`ScanRefused`: the perimeter does not pass the gate, a measurement file would change, the manifest
cannot be refreshed) or an environment error (:class:`ScanEnvironmentError`: a checkout or git is missing)
leaves ``as-is/`` byte for byte as it was. The same project gives the same bytes on a second scan.

``repos`` tells which checkouts are ready; the clone itself is made by the skill, never by this package.
``select`` records the slices a person chose (``as-is/slice-selection.json``, the one output that carries a
decision and a date).
"""
from __future__ import annotations

import json
import shutil
import tempfile
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any

from .config import (
    CHECKOUTS_DIR_KEY,
    checkouts_dir as checkouts_folder,
    criticality_weight,
    read_sdlc_local,
    usd_per_mtok,
)
from .graph import Edge, Node, dangling_targets, merge_layers, write_layer
from .importgraph import EXTRACTOR as GRAPH_EXTRACTOR, EXTRACTOR_VERSION as GRAPH_EXTRACTOR_VERSION, raw_graph
from .inventory import (
    EXTRACTOR as INVENTORY_EXTRACTOR,
    EXTRACTOR_VERSION as INVENTORY_EXTRACTOR_VERSION,
    INVENTORY_PATH,
    inventory_rows,
    write_inventory,
)
from .ledger import project_last_rev, read_jsonl
from .render_slices import PerimeterRepo, UnscannedRepo, render_slice_plan
from .repos import (
    KIND_COMMIT_MISSING,
    KIND_GIT_MISSING,
    KIND_MISSING,
    KIND_NOT_A_REPO,
    KIND_OTHER,
    KIND_SHALLOW,
    RepoError,
    RepoSnapshot,
    snapshot_for,
)
from .rules import (
    CLAIMS_PATH,
    LANDSCAPE_PATH,
    MANIFEST_PATH,
    SDLC_LOCAL_NAME,
    Violation,
    _Layout,
    _UNREADABLE,
    _items,
    _load_landscape,
    _perimeter,
    check_project_report,
)
from .slices import (
    Criticality,
    SliceMetrics,
    estimate_cost,
    metrics_path,
    metrics_tsv,
    ranking_a,
    ranking_b,
    slice_criticality,
    slice_id,
    slice_metrics,
    verdict_proposals,
)
from .spans import normalize_text
from .writer import Proposal, ledger_sha256, refresh_manifest, validate_date, write_proposals

__all__ = [
    "ScanEnvironmentError",
    "ScanRefused",
    "ScanResult",
    "render_slice_plan",
    "repo_status",
    "scan",
    "select",
]

SLICE_PLAN_PATH = "as-is/slice-plan.md"
PROPOSALS_PATH = "as-is/.work/scan/proposals.json"
SELECTION_PATH = "as-is/slice-selection.json"
GITIGNORE_PATH = "as-is/.gitignore"
GITIGNORE_LINES = (".checkouts/", ".work/", "index.duckdb")
SCAN_PHASE = "scan"
CHURN_WINDOW_DAYS = 90
RANKINGS = ("A", "B")

STATUS_OK = "ok"
STATUS_MISSING = "missing"  # no checkout folder: clone it
STATUS_NOT_A_REPO = "not-a-repo"  # a folder is there but it is no git repo: not a place to clone into blindly
STATUS_COMMIT_MISSING = "commit-missing"  # the clone lacks the pinned commit: fetch
STATUS_SHALLOW = "shallow"  # a shallow clone, which is refused: fetch the full history
STATUS_GIT_MISSING = "git-missing"  # git is not installed
STATUS_ERROR = "error"  # git refused the repo for another reason: `scan` or `validate` give the message
_STATUS_OF_KIND = {
    KIND_MISSING: STATUS_MISSING,
    KIND_NOT_A_REPO: STATUS_NOT_A_REPO,
    KIND_COMMIT_MISSING: STATUS_COMMIT_MISSING,
    KIND_SHALLOW: STATUS_SHALLOW,
    KIND_GIT_MISSING: STATUS_GIT_MISSING,
    KIND_OTHER: STATUS_ERROR,
}
# A fresh clone is the way out for these; for git-missing and for an unclassified failure it is not.
_KINDS_CURED_BY_A_CLONE = frozenset({KIND_MISSING, KIND_NOT_A_REPO, KIND_COMMIT_MISSING, KIND_SHALLOW})

_PLACEHOLDER_SHA = "0" * 64
_ACCESS_GRANTED = "granted"


class ScanRefused(Exception):
    """The scan does not run: the perimeter fails the gate, a measurement file would change, a setting is invalid."""


class ScanEnvironmentError(Exception):
    """The machine cannot serve the scan: a checkout is missing or unreadable, or git is not installed."""


@dataclass
class ScanResult:
    """What a scan did.

    ``written`` are the paths (relative to the project root, POSIX) the scan wrote: a measurement file that
    already exists unchanged is left alone and not listed, and neither is a ``.gitignore`` that already
    exists. ``slices`` is the number of slices measured, purchasable or not; ``proposals`` the number of churn
    verdicts proposed; ``warnings`` the violations of the project that do not stop the scan (``CODE where:
    message``) and the repos that were not scanned.
    """

    written: list[str]
    slices: int
    proposals: int
    warnings: list[str]


@dataclass(frozen=True)
class _Target:
    """A repo of the perimeter that can be read: granted, with a pin."""

    id: str
    url: str
    pin: str


@dataclass(frozen=True)
class _Measured:
    """Everything the scan reads from the code, in memory."""

    perimeter: list[PerimeterRepo]
    rows: list[dict]
    nodes: list[Node]
    edges: list[Edge]
    commits: dict[str, dict[str, frozenset[str]]]
    chars: dict[str, int]


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _format_violation(violation: Violation) -> str:
    return f"{violation.code} {violation.where}: {_one_line(violation.message)}"


# ---------------------------------------------------------------------------
# the perimeter and the settings
# ---------------------------------------------------------------------------


def _blocks_the_scan(violation: Violation) -> bool:
    """The gate of the perimeter: a broken landscape or ``.sdlc-local.json`` (its repo set included)."""
    return violation.where == LANDSCAPE_PATH or violation.where.endswith(SDLC_LOCAL_NAME)


def _gate(project_root: Path, sdlc_local: Path | None, checkouts_dir: Path | None) -> list[str]:
    """Validate the project; refuse on a broken perimeter, return the other violations as warnings."""
    report = check_project_report(project_root, sdlc_local, checkouts_dir)
    blocking = [violation for violation in report.violations if _blocks_the_scan(violation)]
    if blocking:
        listing = "\n".join(f"  {_format_violation(violation)}" for violation in blocking)
        raise ScanRefused(f"the perimeter does not pass the gate ({len(blocking)} violation(s)):\n{listing}")
    return [_format_violation(violation) for violation in report.violations]


def _settings(project_root: Path, sdlc_local: Path | None, checkouts_dir: Path | None) -> dict[str, str]:
    """The flat keys of ``.sdlc-local.json``; ``checkouts_dir`` (as the caller wrote it) wins over its key."""
    try:
        cfg = read_sdlc_local(project_root, sdlc_local)
        if checkouts_dir is not None:
            cfg[CHECKOUTS_DIR_KEY] = str(Path(checkouts_dir).absolute())
        checkouts_folder(project_root, cfg)  # a blank key fails here, with its name
    except ValueError as exc:
        raise ScanRefused(f"invalid setting: {exc}") from exc
    return cfg


def _scan_settings(cfg: dict[str, str]) -> tuple[Fraction, tuple[Fraction, Fraction]]:
    """``(criticality weight, (USD per million tokens in, out))``, checked before anything is read."""
    try:
        return criticality_weight(cfg), usd_per_mtok(cfg)
    except ValueError as exc:
        raise ScanRefused(f"invalid setting: {exc}") from exc


def _unscanned_reason(access: object, pin: object) -> str:
    """Why a repo of the landscape is not read: its access is not ``granted``, and/or it has no ``commit_pin``."""
    reasons = []
    if access != _ACCESS_GRANTED:
        reasons.append(f"access is {access}: only granted repos are read")
    if not isinstance(pin, str) or not pin:
        reasons.append("no commit_pin: the landscape pins no commit to read")
    return "; ".join(reasons)


def _unscanned_warning(item: UnscannedRepo) -> str:
    blocker = f"; blocker: {_one_line(item.blocker)}" if item.blocker else ""
    return f"repo {item.repo}: not scanned ({item.reason}){blocker}"


def _targets(project_root: Path) -> tuple[list[_Target], list[UnscannedRepo]]:
    """The repos of ``perimeter.repos`` that can be read, in landscape order, and the ones that cannot.

    A repo is read only when its access is ``granted`` and it has a ``commit_pin``: nothing is cloned or
    scanned without the authorization, whatever else the landscape says about it. The others come back
    with their access, their blocker and the reason, so that the slice plan can declare the gap.
    """
    landscape, problems = _load_landscape(_Layout.of(project_root))
    if landscape is _UNREADABLE:
        raise ScanRefused("; ".join(_format_violation(violation) for violation in problems))
    targets: list[_Target] = []
    unscanned: list[UnscannedRepo] = []
    for item in _items(_perimeter(landscape), "repos"):
        repo_id, pin = item.get("id"), item.get("commit_pin")
        if not isinstance(repo_id, str):
            continue
        reason = _unscanned_reason(item.get("access"), pin)
        if reason:
            blocker = item.get("blocker")
            unscanned.append(UnscannedRepo(
                repo_id, str(item.get("access")), blocker if isinstance(blocker, str) else "", reason
            ))
            continue
        url = item.get("url") if isinstance(item.get("url"), str) else ""
        targets.append(_Target(repo_id, url, pin))
    return targets, unscanned


def _checkout_of(project_root: Path, cfg: dict[str, str], target: _Target) -> Path:
    return checkouts_folder(project_root, cfg) / target.id


# ---------------------------------------------------------------------------
# repos
# ---------------------------------------------------------------------------


def repo_status(
    project_root: Path | str, *, sdlc_local: Path | None = None, checkouts_dir: Path | None = None
) -> list[tuple[str, str, str, str, str]]:
    """``(id, url, commit_pin, checkout path, status)`` for each repo to clone, in landscape order.

    ``status`` is ``ok`` (the checkout holds the pinned commit and is not shallow), ``missing`` (no folder),
    ``not-a-repo`` (a folder that is no git repo of its own), ``commit-missing`` (the pin is not in the clone),
    ``shallow`` (a shallow clone, which is refused), ``git-missing`` (git is not installed) or ``error`` (git
    refused the repo for another reason; ``scan`` gives the message). The status comes from the ``kind`` of the
    ``RepoError``, never from its message. A repo that is not ``granted`` or has no pin is not listed.

    Raises:
        ScanRefused: the landscape or ``.sdlc-local.json`` cannot be read.
    """
    root = Path(project_root)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    targets, _unscanned = _targets(root)
    git_installed = shutil.which("git") is not None
    rows = []
    for target in targets:
        checkout = _checkout_of(root, cfg, target)
        rows.append((
            target.id, target.url, target.pin, checkout.absolute().as_posix(), _probe(target, checkout, git_installed)
        ))
    return rows


def _unsafe_url(url: str) -> bool:
    """A URL that ``git clone`` could read as an option (starts with ``-``) or that names a transport helper (``ext::``, ``fd::``)."""
    return url.startswith("-") or "::" in url


def _quoted(word: str) -> str:
    """``word`` as one single-quoted shell word."""
    return "'" + word.replace("'", "'\"'\"'") + "'"


def _probe(target: _Target, checkout: Path, git_installed: bool) -> str:
    if _unsafe_url(target.url):
        return STATUS_ERROR  # the clone the skill would propose is not safe: `scan` explains
    if not git_installed:
        return STATUS_GIT_MISSING
    if not checkout.is_dir():
        return STATUS_MISSING
    try:
        with RepoSnapshot(checkout, target.pin):
            return STATUS_OK
    except RepoError as exc:
        return _STATUS_OF_KIND.get(exc.kind, STATUS_ERROR)


# ---------------------------------------------------------------------------
# reading the code
# ---------------------------------------------------------------------------


def _environment_message(target: _Target, checkout: Path, error: Exception) -> str:
    reason = f"repo {target.id}: {_one_line(str(error))}"
    if not isinstance(error, RepoError) or error.kind not in _KINDS_CURED_BY_A_CLONE:
        return reason  # a clone would not help (git is missing, or the failure is of another kind)
    if _unsafe_url(target.url):
        return (
            f"{reason}. Its url in landscape.yaml starts with '-' or holds '::', which git would read as an option or "
            "a transport helper: correct landscape.yaml before cloning anything"
        )
    return (
        f"{reason}. To get it, clone it with its full history: "
        f"git clone --no-checkout -- {_quoted(target.url)} {_quoted(checkout.absolute().as_posix())}"
    )


def _open(stack: ExitStack, project_root: Path, cfg: dict[str, str], target: _Target) -> RepoSnapshot:
    checkout = _checkout_of(project_root, cfg, target)
    try:
        snapshot = stack.enter_context(snapshot_for(project_root, target.id, target.pin, cfg))
        snapshot.entries()  # a tree that cannot be listed (a non-UTF-8 path name...) is no use either
    except (RepoError, OSError) as exc:
        raise ScanEnvironmentError(_environment_message(target, checkout, exc)) from exc
    return snapshot


def _commit_date(snapshot: RepoSnapshot) -> str:
    return datetime.fromtimestamp(snapshot.commit_time, tz=timezone.utc).strftime("%Y-%m-%d")


def _code_chars(snapshot: RepoSnapshot, rows: list[dict]) -> dict[str, int]:
    """Characters of the normalized text of the ``role: code`` files, per slice (a file that is not text counts 0)."""
    chars: dict[str, int] = defaultdict(int)
    for row in rows:
        if row["role"] == "code":
            chars[slice_id(row["repo"], row["module"])] += len(snapshot.read_text(row["path"]) or "")
    return dict(chars)


def _measure(project_root: Path, cfg: dict[str, str], targets: list[_Target]) -> _Measured:
    """Inventory, raw graph, churn and size of every repo; every checkout is opened before any is read."""
    perimeter: list[PerimeterRepo] = []
    rows: list[dict] = []
    nodes: list[Node] = []
    edges: list[Edge] = []
    commits: dict[str, dict[str, frozenset[str]]] = {}
    chars: dict[str, int] = {}
    with ExitStack() as stack:
        snapshots = [(target, _open(stack, project_root, cfg, target)) for target in targets]
        for target, snapshot in snapshots:
            try:
                commits[target.id] = snapshot.commits_by_path(CHURN_WINDOW_DAYS)
                churn = {path: len(shas) for path, shas in commits[target.id].items()}
                repo_rows = inventory_rows(snapshot, target.id, churn)
                repo_nodes, repo_edges = raw_graph(snapshot, target.id, repo_rows)
                chars.update(_code_chars(snapshot, repo_rows))
            except RepoError as exc:
                checkout = _checkout_of(project_root, cfg, target)
                raise ScanEnvironmentError(_environment_message(target, checkout, exc)) from exc
            perimeter.append(PerimeterRepo(target.id, target.pin, _commit_date(snapshot)))
            rows += repo_rows
            nodes += repo_nodes
            edges += repo_edges
    return _Measured(perimeter, rows, nodes, edges, commits, chars)


def _claims_last_rev(project_root: Path) -> dict[str, dict]:
    path = project_root / CLAIMS_PATH
    if not path.exists():
        return {}
    try:
        rows, _errors = read_jsonl(path)  # a malformed line is a violation of the gate's report, not ours
    except (OSError, ValueError) as exc:
        raise ScanRefused(f"{CLAIMS_PATH} cannot be read: {exc}") from exc
    return project_last_rev(rows)


# ---------------------------------------------------------------------------
# the checks that come before any write
# ---------------------------------------------------------------------------


def _preflight_manifest(project_root: Path, repos: dict[str, str]) -> None:
    """Dry run of ``refresh_manifest`` on a scratch copy, so that a manifest that cannot be refreshed stops the scan first."""
    with tempfile.TemporaryDirectory() as scratch:
        scratch_root = Path(scratch)
        for rel in (MANIFEST_PATH, LANDSCAPE_PATH, CLAIMS_PATH):
            source = project_root / rel
            if source.is_file():
                (scratch_root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, scratch_root / rel)
        try:
            refresh_manifest(
                scratch_root,
                repos=repos,
                inventory_sha256=_PLACEHOLDER_SHA,
                extractor_versions=_extractor_versions(),
            )
        except ValueError as exc:
            raise ScanRefused(f"{MANIFEST_PATH} cannot be refreshed: {exc}") from exc


def _extractor_versions() -> dict[str, str]:
    return {INVENTORY_EXTRACTOR: INVENTORY_EXTRACTOR_VERSION, GRAPH_EXTRACTOR: GRAPH_EXTRACTOR_VERSION}


def _same_text(path: Path, text: str) -> bool:
    """Whether the file holds ``text``, line ends aside (a checkout that turned LF into CRLF changed nothing)."""
    try:
        return normalize_text(path.read_bytes()) == text
    except (OSError, ValueError):
        return False


def _changed_measurements(project_root: Path, files: dict[str, str]) -> list[str]:
    """The measurement files that exist and hold something else than what this scan measured."""
    return sorted(
        rel for rel, text in files.items()
        if (project_root / rel).is_file() and not _same_text(project_root / rel, text)
    )


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------


def _write_text(project_root: Path, rel: str, text: str) -> str:
    target = project_root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))  # bytes: no platform adds a CR
    return rel


def _write_gitignore(project_root: Path) -> list[str]:
    if (project_root / GITIGNORE_PATH).exists():
        return []
    return [_write_text(project_root, GITIGNORE_PATH, "".join(f"{line}\n" for line in GITIGNORE_LINES))]


def _by_repo(metrics: list[SliceMetrics]) -> dict[str, list[SliceMetrics]]:
    grouped: dict[str, list[SliceMetrics]] = defaultdict(list)
    for item in metrics:
        grouped[item.repo].append(item)
    return grouped


@dataclass(frozen=True)
class _Analysis:
    """What the scan has worked out in memory and is about to write."""

    measured: _Measured
    slices: int
    proposals: list[Proposal]
    measurement_files: dict[str, str]
    plan: str


def _analyse(
    claims: dict[str, dict],
    measured: _Measured,
    unscanned: list[UnscannedRepo],
    pins: dict[str, str],
    cfg: dict[str, str],
    asis_dir: Path,
) -> _Analysis:
    """Metrics, the two rankings, the verdicts, the cost estimate and the slice plan: all in memory."""
    weight, (usd_in, usd_out) = _scan_settings(cfg)
    metrics = slice_metrics(measured.rows, measured.edges, measured.commits)
    ranked_a = ranking_a(metrics)
    criticality: Criticality = slice_criticality(metrics, claims, asis_dir)
    ranked_b = ranking_b(ranked_a, criticality, weight)
    estimates = estimate_cost(
        {item.slice_id: measured.chars.get(item.slice_id, 0) for item in metrics if item.purchasable}, usd_in, usd_out
    )
    try:
        metrics_files = {
            repo: (metrics_path(repo, pins[repo]), metrics_tsv(items))
            for repo, items in sorted(_by_repo(metrics).items())
        }
        proposals = verdict_proposals(metrics, claims, criticality, metrics_files)
    except ValueError as exc:  # a module that cannot be a tsv field, a verdict that cannot be anchored
        raise ScanRefused(str(exc)) from exc
    plan = render_slice_plan(
        perimeter=measured.perimeter,
        unscanned=unscanned,
        metrics=metrics,
        ranked_a=ranked_a,
        ranked_b=ranked_b,
        criticality=criticality,
        estimates=estimates,
        claims=claims,
        proposals=proposals,
        rows=measured.rows,
        dangling=len(dangling_targets(measured.nodes, measured.edges)),
        weight=weight,
        usd_per_mtok=(usd_in, usd_out),
    )
    return _Analysis(measured, len(metrics), proposals, dict(metrics_files.values()), plan)


def _write_artifacts(root: Path, analysis: _Analysis, pins: dict[str, str]) -> list[str]:
    """Write what ``_analyse`` produced, in the order of the phase; return the paths written."""
    measured = analysis.measured
    written = [INVENTORY_PATH]
    inventory_sha = write_inventory(root, measured.rows)
    asis_dir = root / "as-is"
    write_layer(asis_dir, "scan", measured.nodes, measured.edges)
    merge_layers(asis_dir)
    written += [
        "as-is/graph/layers/scan.nodes.csv", "as-is/graph/layers/scan.edges.csv",
        "as-is/graph/nodes.csv", "as-is/graph/edges.csv",
    ]
    for rel, text in analysis.measurement_files.items():
        if not (root / rel).is_file():  # a measurement file is immutable: created once, never rewritten
            written.append(_write_text(root, rel, text))
    write_proposals(
        root / PROPOSALS_PATH, phase=SCAN_PHASE, proposals=analysis.proposals, claims_sha256=ledger_sha256(root)
    )
    written.append(PROPOSALS_PATH)
    written.append(_write_text(root, SLICE_PLAN_PATH, analysis.plan))
    manifest_before = (root / MANIFEST_PATH).read_bytes() if (root / MANIFEST_PATH).is_file() else None
    refresh_manifest(
        root, repos=pins, inventory_sha256=inventory_sha, extractor_versions=_extractor_versions()
    )
    if (root / MANIFEST_PATH).read_bytes() != manifest_before:
        written.append(MANIFEST_PATH)
    return written + _write_gitignore(root)


def scan(
    project_root: Path | str, *, sdlc_local: Path | None = None, checkouts_dir: Path | None = None
) -> ScanResult:
    """Run phase 1 on the project under ``project_root`` and write its artifacts (see the module docstring).

    ``sdlc_local`` and ``checkouts_dir`` are as for ``check_project_report``: the ``.sdlc-local.json`` to read
    and, when given, the folder of the clones (it wins over ``asis_checkouts_dir``).

    Raises:
        ScanRefused: the landscape or ``.sdlc-local.json`` fails the gate; a setting is invalid; no repo can be
            scanned; the ledger or the manifest cannot be read; a measurement file of the same pin and
            extractor version would change. Nothing is written.
        ScanEnvironmentError: git is missing, or the checkout of a repo is missing or does not hold its pin.
            The message names the repo and the ``git clone --no-checkout`` command. Nothing is written.
    """
    root = Path(project_root)
    warnings = _gate(root, sdlc_local, checkouts_dir)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    _scan_settings(cfg)  # a bad weight or tariff stops the scan before the code is read
    targets, unscanned = _targets(root)
    if not targets:
        raise ScanRefused(f"no repo of perimeter.repos in {LANDSCAPE_PATH} is granted and pinned: nothing to scan")
    pins = {target.id: target.pin for target in targets}
    _preflight_manifest(root, pins)
    claims = _claims_last_rev(root)

    analysis = _analyse(claims, _measure(root, cfg, targets), unscanned, pins, cfg, root / "as-is")
    changed = _changed_measurements(root, analysis.measurement_files)
    if changed:
        raise ScanRefused("measurement file changed for the same pin and extractor version: " + ", ".join(changed))

    # Everything is known and checked: from here on the scan only writes.
    written = _write_artifacts(root, analysis, pins)
    return ScanResult(
        written=written, slices=analysis.slices, proposals=len(analysis.proposals), warnings=[*warnings, *map(_unscanned_warning, unscanned)]
    )


# ---------------------------------------------------------------------------
# select
# ---------------------------------------------------------------------------


def _measured_slices(project_root: Path) -> dict[str, tuple[bool, str]]:
    """Slice id -> ``(purchasable, path of its measurement file)``, read from the files of the landscape pins."""
    try:
        targets, _unscanned = _targets(project_root)
    except ScanRefused as exc:
        raise ValueError(str(exc)) from exc
    found: dict[str, tuple[bool, str]] = {}
    for target in targets:
        rel = metrics_path(target.id, target.pin)
        path = project_root / rel
        if not path.is_file():
            continue
        try:
            lines = normalize_text(path.read_bytes()).removesuffix("\n").split("\n")[1:]
            for line in lines:
                fields = line.split("\t")
                found[slice_id(target.id, fields[0])] = (fields[7] == "yes", rel)
        except (OSError, ValueError, IndexError) as exc:
            raise ValueError(f"{rel} is not a measurement file: {exc}") from exc
    if not found:
        raise ValueError(f"no measurement file under as-is/scan for the pins of {LANDSCAPE_PATH}: run scan first")
    return found


def select(project_root: Path | str, slices: list[str], *, decided_by: str, ranking: str, date: str) -> Path:
    """Record the slices a person chose in ``as-is/slice-selection.json`` and return its path.

    The file is ``{"slices", "ranking", "decided_by", "date", "metrics"}``: ``ranking`` is the ranking the choice
    was made on (``A`` or ``B``), ``metrics`` the measurement files of the repos of the chosen slices.
    Repeated slices are kept once, in the order given.

    Raises:
        ValueError: no slice is given, a slice was not measured by the last scan or is not purchasable
            (it has no file with role ``code``), ``ranking`` is not ``A`` or ``B``, ``decided_by`` is blank,
            ``date`` is not a ``YYYY-MM-DD`` date, or there is no scan to choose from.
    """
    root = Path(project_root)
    if ranking not in RANKINGS:
        raise ValueError(f"ranking must be one of {', '.join(RANKINGS)}, found {ranking!r}")
    if not isinstance(decided_by, str) or not decided_by.strip():
        raise ValueError("decided_by must not be blank")
    validate_date(date)
    chosen = list(dict.fromkeys(slices))
    if not chosen:
        raise ValueError("no slice given: name at least one slice, as <repo>:<module>")
    known = _measured_slices(root)
    for item in chosen:
        if item not in known:
            raise ValueError(
                f"unknown slice {item!r}: it is not in the measurement files of the last scan (see {SLICE_PLAN_PATH})"
            )
        if not known[item][0]:
            raise ValueError(f"slice {item!r} is not purchasable: it has no file with role code")
    document: dict[str, Any] = {
        "slices": chosen,
        "ranking": ranking,
        "decided_by": decided_by.strip(),
        "date": date,
        "metrics": sorted({known[item][1] for item in chosen}),
    }
    target = root / SELECTION_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return target
