"""Task 8 (plan 02) - phase 1 end to end: ``scan``, ``slice-plan.md``, ``repos`` and ``select``.

A scan costs ~5 s here (git spawns), so a module-scoped fixture scans the project ONCE and the tests copy
the result; only the tests that need a different starting point scan again. The rendering of the slice
plan is also tested on its own, on in-memory inputs, where a scan would add nothing.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import pytest

from sdlc_asis import scan as scan_module
from sdlc_asis.__main__ import main
from sdlc_asis.render_slices import APPLY_COMMAND, PerimeterRepo, render_slice_plan
from sdlc_asis.rules import check_project_report
from sdlc_asis.scan import ScanEnvironmentError, ScanRefused, ScanResult, repo_status, scan, select
from sdlc_asis.slices import Criticality, Estimate, Ranked, SliceMetrics
from sdlc_asis.repos import RepoError
from sdlc_asis.writer import apply_proposals, ledger_sha256, load_proposals

LAUNCHER = Path(__file__).resolve().parents[2] / "sdlc-asis.py"
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")

INVENTORY = "as-is/inventory.jsonl"
PLAN = "as-is/slice-plan.md"
PROPOSALS = "as-is/.work/scan/proposals.json"
SELECTION = "as-is/slice-selection.json"
CLAIMS = "as-is/claims.jsonl"
LANDSCAPE = "as-is/discovery/landscape.yaml"
BACK_END = "ba-back-end"
SLICE_A = "ba-back-end:it.demo.a"
SLICE_B = "ba-back-end:it.demo.b"
SLICE_APP = "app:it.demo.app"
SLICE_DOCS = "app:src"
NO_CRITICALITY = "Not computable — no declared criticality."
HEADINGS = [
    "# Slice plan",
    "## Perimeter",
    "## Ranking A — measured",
    "## Ranking B — weighted by declared criticality",
    "## Divergence — declared vs measured",
    "### Refuted declared claims",
    "### Largest rank shifts",
    "### Proposed verdicts",
    "## Not purchasable",
    "## Skeleton coverage",
]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _tree(root: Path) -> dict[str, bytes]:
    """Every file under ``root`` (the git checkouts included) with its bytes."""
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def _text(root: Path, rel: str) -> str:
    return (root / rel).read_bytes().decode("utf-8")


def _section(plan: str, heading: str) -> str:
    """The text under ``heading``, up to the next heading of the same or a higher level."""
    level = len(heading.split(" ", 1)[0])
    lines = plan.split("\n")
    start = lines.index(heading) + 1
    end = next(
        (number for number in range(start, len(lines))
         if lines[number].startswith("#") and len(lines[number].split(" ", 1)[0]) <= level),
        len(lines),
    )
    return "\n".join(lines[start:end]).strip("\n")


def _cells(section: str) -> list[list[str]]:
    """The body rows of the first table of ``section``, each as a list of stripped cells."""
    table = [line for line in section.split("\n") if line.startswith("|")]
    return [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in table[2:]]


def _tables(section: str) -> list[list[list[str]]]:
    """Every table of ``section`` (blocks of lines that start with ``|``), as in ``_cells``."""
    blocks, current = [], []
    for line in [*section.split("\n"), ""]:
        if line.startswith("|"):
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    return [[[cell.strip() for cell in line.strip().strip("|").split("|")] for line in block[2:]] for block in blocks]


def _header(section: str) -> list[str]:
    first = next(line for line in section.split("\n") if line.startswith("|"))
    return [cell.strip() for cell in first.strip().strip("|").split("|")]


def _run_cli(*args: str | Path) -> subprocess.CompletedProcess:
    """The launcher as documented (no ``-I``), from a temp folder, without PYTHON* overrides."""
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), *map(str, args)], capture_output=True, env=env, cwd=scratch, check=False
        )


def _pin(root: Path, repo_id: str) -> str:
    match = re.search(rf"- id: {repo_id}\n(?:      .*\n)*?      commit_pin: ([0-9a-f]+)\n", _text(root, LANDSCAPE))
    assert match, f"no pin for {repo_id}"
    return match.group(1)


@pytest.fixture(scope="module")
def scanned(tmp_path_factory, build_scan_project) -> tuple[Path, ScanResult]:
    """A scan project, scanned once. Read-only: the tests that write take ``scanned_copy``."""
    root = build_scan_project(tmp_path_factory.mktemp("scanned") / "project")
    return root, scan(root)


@pytest.fixture
def scanned_copy(scanned, tmp_path) -> Path:
    root = tmp_path / "project"
    shutil.copytree(scanned[0], root)
    return root


# ---------------------------------------------------------------------------
# the fixture itself
# ---------------------------------------------------------------------------


def test_the_scan_project_is_valid_before_any_scan(make_scan_project):
    assert check_project_report(make_scan_project).violations == []


# ---------------------------------------------------------------------------
# scan: artifacts, idempotence, refusals
# ---------------------------------------------------------------------------


def test_scan_writes_the_phase1_artifacts(scanned, app_repo_template, scan_repo_template):
    root, result = scanned
    back_end_pin, app_pin = scan_repo_template[1], app_repo_template[1]
    back_end_tsv = f"as-is/scan/{BACK_END}/{back_end_pin}-1.0.tsv"
    app_tsv = f"as-is/scan/app/{app_pin}-1.0.tsv"
    artifacts = [
        INVENTORY, "as-is/graph/layers/scan.nodes.csv", "as-is/graph/layers/scan.edges.csv",
        "as-is/graph/nodes.csv", "as-is/graph/edges.csv", back_end_tsv, app_tsv, PLAN, PROPOSALS,
        "as-is/manifest.json", "as-is/.gitignore",
    ]
    for rel in artifacts:
        assert (root / rel).is_file(), rel
        assert rel in result.written
    assert (result.slices, result.proposals, result.warnings) == (4, 2, [])
    assert check_project_report(root).violations == []  # validate OK

    # the measurement file of a pin: the numbers follow from the fixture (A: 9 lines, 3 decision points, 5 commits)
    header = "module\tfiles\tloc\tcomplexity\tchurn_90d\tfan_in\tfan_out\tpurchasable\n"
    assert _text(root, back_end_tsv) == header + "it.demo.a\t1\t9\t3\t5\t0\t1\tyes\nit.demo.b\t1\t4\t1\t1\t1\t0\tyes\n"
    assert _text(root, app_tsv) == header + "it.demo.app\t2\t7\t0\t1\t0\t0\tyes\nsrc\t1\t0\t0\t1\t0\t0\tno\n"

    inventory = _text(root, INVENTORY)
    assert len(inventory.splitlines()) == 5
    manifest = json.loads(_text(root, "as-is/manifest.json"))
    assert manifest["inventory_sha256"] == hashlib.sha256(inventory.encode("utf-8")).hexdigest()
    assert manifest["extractor_versions"] == {"import-graph": "1.0", "inventory": "1.0"}
    assert _text(root, "as-is/.gitignore") == ".checkouts/\n.work/\nindex.duckdb\n"
    edges = _text(root, "as-is/graph/edges.csv")
    assert "F:@ba-back-end/src/main/java/it/demo/a/A.java,F:@ba-back-end/src/main/java/it/demo/b/B.java,IMPORTS,1.0," in edges


def test_scan_is_idempotent(scanned_copy, capsys):
    """A second scan changes no byte; a measurement file whose line ends turned CRLF is not "changed" either."""
    root = scanned_copy
    tsv = next((root / "as-is/scan/app").glob("*.tsv"))
    tsv.write_bytes(tsv.read_bytes().replace(b"\n", b"\r\n"))  # a checkout that turned LF into CRLF is not a change
    before = _tree(root)

    assert main(["scan", str(root)]) == 0

    assert _tree(root) == before  # every file, the checkouts included, byte for byte
    output = capsys.readouterr()
    assert "scanned 4 slice(s), 2 proposal(s)" in output.out
    assert "wrote as-is/slice-plan.md" in output.out
    assert output.err == ""


def _assert_refused_at(root: Path, where: str, capsys) -> None:
    """``scan`` refuses with a message that names ``where``, in Python and on the command line, and writes nothing."""
    before = _tree(root)
    with pytest.raises(ScanRefused) as refused:
        scan(root)
    assert where in str(refused.value)
    assert _tree(root) == before

    assert main(["scan", str(root)]) == 1
    assert where in capsys.readouterr().err
    assert _tree(root) == before


def test_scan_refuses_an_invalid_landscape_and_writes_nothing(make_scan_project, capsys):
    root = make_scan_project
    landscape = _text(root, LANDSCAPE).replace("  discovery_mode: interview\n", "")
    (root / LANDSCAPE).write_bytes(landscape.encode("utf-8"))
    _assert_refused_at(root, LANDSCAPE, capsys)


def test_scan_refuses_a_repo_set_that_differs_from_sdlc_local_and_writes_nothing(make_scan_project, capsys):
    root = make_scan_project
    (root / ".sdlc-local.json").write_bytes(b'{"asis_repos": "somewhere-else"}\n')
    _assert_refused_at(root, ".sdlc-local.json", capsys)


def test_scan_missing_checkout_writes_nothing(make_scan_project, tmp_path):
    root = make_scan_project
    partial = tmp_path / "partial-checkouts"  # `ba-back-end` is there, `app` is not
    shutil.copytree(root / "as-is/.checkouts/ba-back-end", partial / BACK_END)
    before = _tree(root)

    with pytest.raises(ScanEnvironmentError) as missing:
        scan(root, checkouts_dir=partial)
    message = str(missing.value)
    assert "app" in message
    assert f"git clone --no-checkout https://git.example.com/ba/app.git {(partial / 'app').as_posix()}" in message
    assert _tree(root) == before

    done = _run_cli("scan", root, "--checkouts-dir", partial)
    assert done.returncode == 2
    assert "git clone --no-checkout" in done.stderr.decode("utf-8")
    assert _tree(root) == before


def test_scan_refuses_a_changed_measurement_file(scanned_copy):
    root = scanned_copy
    tsv = next((root / "as-is/scan" / BACK_END).glob("*.tsv"))
    tsv.write_bytes(tsv.read_bytes().replace(b"it.demo.a\t1\t9", b"it.demo.a\t1\t8"))
    before = _tree(root)

    with pytest.raises(ScanRefused, match="measurement file changed for the same pin and extractor version") as refused:
        scan(root)
    assert tsv.relative_to(root).as_posix() in str(refused.value)
    assert _tree(root) == before


def test_scan_refuses_an_invalid_setting_and_writes_nothing(make_scan_project):
    root = make_scan_project
    (root / ".sdlc-local.json").write_bytes(b'{"asis_criticality_weight": "heavy"}\n')
    before = _tree(root)

    with pytest.raises(ScanRefused, match="asis_criticality_weight"):
        scan(root)
    assert _tree(root) == before


def test_scan_refuses_an_unreadable_manifest_before_reading_the_code(make_scan_project):
    root = make_scan_project
    (root / "as-is/manifest.json").write_bytes(b"{not json")
    before = _tree(root)

    with pytest.raises(ScanRefused, match="manifest.json"):
        scan(root)
    assert _tree(root) == before


# ---------------------------------------------------------------------------
# the slice plan
# ---------------------------------------------------------------------------


def test_slice_plan_sections_and_divergence(scanned):
    root, _result = scanned
    plan = _text(root, PLAN)

    assert [line for line in plan.split("\n") if line.startswith("#")] == HEADINGS
    assert plan.endswith("\n") and not plan.endswith("\n\n") and "\r" not in plan

    perimeter = _section(plan, "## Perimeter")
    assert _header(perimeter) == ["Repo", "Pin", "Commit date"]
    assert [(cells[0], cells[2]) for cells in _cells(perimeter)] == [(BACK_END, "2026-11-10"), ("app", "2026-11-01")]

    ranking_a = _section(plan, "## Ranking A — measured")
    assert _header(ranking_a) == [
        "Rank", "Slice", "Files", "LOC", "Complexity", "Churn 90d", "Coupling", "Score", "Est. tokens in/out", "Est. USD",
    ]
    rows_a = _cells(ranking_a)
    assert [row[:8] for row in rows_a] == [
        ["1", SLICE_A, "1", "9", "3", "5", "1", "0.8333"],
        ["2", SLICE_B, "1", "4", "1", "1", "1", "0.2778"],
        ["3", SLICE_APP, "2", "7", "0", "1", "0", "0.0556"],
    ]
    assert all(re.fullmatch(r"[0-9,]+ / [0-9,]+", row[8]) and re.fullmatch(r"[0-9]+\.[0-9]{2}", row[9]) for row in rows_a)
    assert "indicative" in ranking_a.lower()

    ranking_b = _section(plan, "## Ranking B — weighted by declared criticality")
    assert _header(ranking_b) == ["Rank B", "Slice", "Criticality", "Score B", "Rank A", "Δ rank"]
    assert _cells(ranking_b) == [
        ["1", SLICE_A, "3", "2.0833", "1", "0"],
        ["2", SLICE_B, "3", "0.6944", "2", "0"],
        ["3", SLICE_APP, "0", "0.0556", "3", "0"],
    ]

    divergence = _section(plan, "## Divergence — declared vs measured")
    assert _section(divergence, "### Refuted declared claims") == "None."
    assert _section(divergence, "### Largest rank shifts") == "None."
    verdicts = _section(divergence, "### Proposed verdicts")
    assert "AS-CRIT-001" in verdicts and "confirmed" in verdicts
    assert "AS-CRIT-002" in verdicts and "refuted" in verdicts
    assert f"churn 90d of {SLICE_B} = 1 commits; measured hot spot is {SLICE_A} (5 commits)" in verdicts
    assert verdicts.split("\n")[-1].strip("` ") == APPLY_COMMAND
    assert APPLY_COMMAND == "sdlc-asis.py apply <root> --proposals as-is/.work/scan/proposals.json --by <name>"

    not_purchasable = _section(plan, "## Not purchasable")
    assert [row[0] for row in _cells(not_purchasable)] == [SLICE_DOCS]

    coverage = _section(plan, "## Skeleton coverage")
    by_role, by_language = _tables(coverage)
    assert by_role == [["code", "4"], ["doc", "1"]]
    assert by_language == [["java", "4"], ["text", "1"]]
    assert "Dangling edge targets: 0" in coverage

    # the proposals file is the machine form of the "Proposed verdicts" section
    proposal_set = load_proposals(root / PROPOSALS)
    assert proposal_set.phase == "scan"
    assert proposal_set.claims_sha256 == ledger_sha256(root)
    by_id = {proposal.id: proposal.claim for proposal in proposal_set.proposals}
    assert by_id["AS-CRIT-001"]["status"] == "confirmed"
    assert by_id["AS-CRIT-002"]["status"] == "refuted"


def test_after_apply_the_refuted_claim_is_listed_and_not_proposed(scanned_copy):
    root = scanned_copy
    tsv = next((root / "as-is/scan" / BACK_END).glob("*.tsv"))
    measured = tsv.read_bytes()

    apply_proposals(root, root / PROPOSALS, accept=None, decided_by="Test", date="2026-12-21")
    assert check_project_report(root).violations == []
    result = scan(root)

    plan = _text(root, PLAN)
    refuted = _section(plan, "### Refuted declared claims")
    assert "AS-CRIT-002" in refuted and "AS-CRIT-001" not in refuted
    assert f"churn 90d of {SLICE_B} = 1 commits" in refuted
    assert "AS-CRIT-" not in _section(plan, "### Proposed verdicts")
    assert result.proposals == 0
    assert load_proposals(root / PROPOSALS).proposals == ()
    assert tsv.read_bytes() == measured  # the fact that cites a measurement file keeps its anchor
    assert check_project_report(root).violations == []


def test_slice_plan_says_why_b_is_missing(scanned_copy, capsys):
    root = scanned_copy
    first_claim = _text(root, CLAIMS).split("\n")[0] + "\n"
    (root / CLAIMS).write_bytes(first_claim.encode("utf-8"))  # no criticality claim; the manifest still counts 3

    assert main(["scan", str(root)]) == 0  # a stale manifest is a warning, not a refusal

    output = capsys.readouterr()
    assert "0 proposal(s)" in output.out
    warnings = [line for line in output.err.splitlines() if line.startswith("warning: ")]
    assert warnings and all(line.startswith("warning: DECLARED_COUNT_MISMATCH ") for line in warnings)
    ranking_b = _section(_text(root, PLAN), "## Ranking B — weighted by declared criticality")
    assert NO_CRITICALITY in ranking_b.split("\n")
    assert "|" not in ranking_b
    assert check_project_report(root).violations == []  # the scan refreshed the manifest


def test_the_slice_plan_text_for_a_contaminated_interview():
    metrics = [_metrics("r", "x", churn=3), _metrics("r", "y", churn=1)]
    ranked = [Ranked("r:x", Fraction(1), 1), Ranked("r:y", Fraction(1, 2), 2)]
    claims = {
        "AS-CRIT-001": {"declared_by": {"kind": "person", "session": "2026-11-20-architetto-neri"}},
        "AS-CRIT-002": {"declared_by": {"kind": "person", "session": "2026-11-21-tech-lead-galli"}},
    }
    criticality = Criticality(
        by_slice={"r:x": 0, "r:y": 0},
        status="contaminated",
        excluded=[
            ("AS-CRIT-001", "session 2026-11-20-architetto-neri is contaminated (contaminated: [*]), see a.md"),
            ("AS-CRIT-002", "session 2026-11-21-tech-lead-galli is contaminated (contaminated: [*]), see b.md"),
        ],
    )

    plan = _render(metrics, ranked, ranked, criticality, claims=claims)

    section = _section(plan, "## Ranking B — weighted by declared criticality")
    assert (
        "Not computable — the interview is contaminated (contaminated: [*]): "
        "2026-11-20-architetto-neri, 2026-11-21-tech-lead-galli."
    ) in section.split("\n")
    assert "- AS-CRIT-001: session 2026-11-20-architetto-neri is contaminated" in section
    assert "|" not in section


def test_the_slice_plan_lists_the_five_largest_rank_shifts_and_skips_the_zero_ones():
    ids = ["r:a", "r:b", "r:c", "r:d", "r:e", "r:f", "r:g", "r:h"]
    metrics = [_metrics("r", item.split(":")[1], churn=10 - number) for number, item in enumerate(ids)]
    ranked_a = [Ranked(item, Fraction(8 - number, 8), number + 1) for number, item in enumerate(ids)]
    # B: g jumps from 7 to 1 (+6), h from 8 to 2 (+6), c falls 3 -> 8 (-5), a falls 1 -> 3 (-2), b falls 2 -> 4 (-2)
    order_b = ["r:g", "r:h", "r:a", "r:b", "r:d", "r:e", "r:f", "r:c"]
    ranked_b = [Ranked(item, Fraction(8 - number, 8), number + 1) for number, item in enumerate(order_b)]
    criticality = Criticality(by_slice={item: 0 for item in ids}, status="ok", excluded=[])

    plan = _render(metrics, ranked_a, ranked_b, criticality)

    shifts = _section(plan, "### Largest rank shifts")
    assert _header(shifts) == ["Slice", "Rank A", "Rank B", "Δ rank"]
    assert _cells(shifts) == [
        ["r:g", "7", "1", "+6"],
        ["r:h", "8", "2", "+6"],
        ["r:c", "3", "8", "-5"],
        ["r:a", "1", "3", "-2"],
        ["r:b", "2", "4", "-2"],
    ]
    ranking_b = _section(plan, "## Ranking B — weighted by declared criticality")
    assert _cells(ranking_b)[0] == ["1", "r:g", "0", "1.0000", "7", "+6"]
    assert [row[-1] for row in _cells(ranking_b)] == ["+6", "+6", "-2", "-2", "-1", "-1", "-1", "-5"]


def test_the_estimate_columns_use_the_given_tariffs():
    metrics = [_metrics("r", "x", churn=3)]
    ranked = [Ranked("r:x", Fraction(1), 1)]
    criticality = Criticality(by_slice={"r:x": 0}, status="none-declared", excluded=[])
    estimates = {"r:x": Estimate(tokens_in=2_000_000, tokens_out=500_000, usd=Fraction(13545, 1000))}

    plan = _render(metrics, ranked, ranked, criticality, estimates=estimates)

    row = _cells(_section(plan, "## Ranking A — measured"))[0]
    assert row[8:] == ["2,000,000 / 500,000", "13.55"]  # 13.545: half up, not to even
    assert "3 USD (input) and 15 USD (output) per million tokens" in plan  # the tariffs are on the page


def _metrics(repo: str, module: str, *, churn: int) -> SliceMetrics:
    return SliceMetrics(
        slice_id=f"{repo}:{module}", repo=repo, module=module, files=1, loc=10, complexity=1, churn_90d=churn,
        fan_in=0, fan_out=0, coupling=0, purchasable=True,
    )


def _render(metrics, ranked_a, ranked_b, criticality, *, claims=None, estimates=None, proposals=()) -> str:
    return render_slice_plan(
        perimeter=[PerimeterRepo("r", "abc1234", "2026-11-01")],
        metrics=metrics,
        ranked_a=ranked_a,
        ranked_b=ranked_b,
        criticality=criticality,
        estimates=estimates or {item.slice_id: Estimate(4, 1, Fraction(1, 100)) for item in metrics},
        claims=claims or {},
        proposals=list(proposals),
        rows=[],
        dangling=0,
        weight=Fraction(1, 2),
        usd_per_mtok=(Fraction(3), Fraction(15)),
    )


# ---------------------------------------------------------------------------
# repos
# ---------------------------------------------------------------------------


def test_repos_reports_status(make_scan_project, tmp_path, monkeypatch):
    root = make_scan_project
    pending = "    - id: pending-repo\n      url: https://git.example.com/ba/pending.git\n      access: pending\n"
    with (root / LANDSCAPE).open("ab") as handle:
        handle.write(pending.encode("utf-8"))  # not granted, no pin: nobody may clone it

    rows = repo_status(root)
    assert [(row[0], row[4]) for row in rows] == [(BACK_END, "ok"), ("app", "ok")]
    back_end = rows[0]
    assert back_end[1] == "https://git.example.com/ba/ba-back-end.git"
    assert back_end[2] == _pin(root, BACK_END)
    assert Path(back_end[3]) == root / "as-is/.checkouts/ba-back-end"
    assert all(len(row) == 5 for row in rows)
    assert scan_module._targets(root)[1] == [
        "repo pending-repo: access is 'pending' or it has no commit_pin: not scanned"
    ]

    # a missing checkout, a commit the clone does not hold, an empty folder that is no repo
    other = tmp_path / "other"
    shutil.copytree(root / "as-is/.checkouts/ba-back-end", other / BACK_END)
    (other / "app").mkdir()
    (root / LANDSCAPE).write_bytes(_text(root, LANDSCAPE).replace(_pin(root, BACK_END), "deadbee").encode("utf-8"))
    assert [(row[0], row[2], row[4]) for row in repo_status(root, checkouts_dir=other)] == [
        (BACK_END, "deadbee", "commit-missing"),
        ("app", _pin(root, "app"), "missing"),
    ]
    assert [row[4] for row in repo_status(root, checkouts_dir=tmp_path / "nowhere")] == ["missing", "missing"]

    monkeypatch.setattr(scan_module.shutil, "which", lambda _name: None)
    assert [row[4] for row in repo_status(root)] == ["git-missing", "git-missing"]


def test_a_missing_git_is_not_cured_by_a_clone():
    target = scan_module._Target("r", "https://example.invalid/r.git", "abc1234")
    missing = scan_module._environment_message(target, Path("/x/r"), RepoError("git executable not found: install git"))
    absent = scan_module._environment_message(target, Path("/x/r"), RepoError("checkout /x/r is not a folder"))
    assert "git clone" not in missing and "install git" in missing
    assert "git clone --no-checkout https://example.invalid/r.git" in absent


def test_repos_cli_prints_one_tsv_line_per_repo_and_exits_zero(make_scan_project, tmp_path):
    root = make_scan_project
    done = _run_cli("repos", root, "--checkouts-dir", tmp_path / "nowhere")  # nothing is cloned: still exit 0
    assert done.returncode == 0, done.stderr.decode("utf-8")
    lines = done.stdout.decode("utf-8").splitlines()
    assert [line.split("\t")[0] for line in lines] == [BACK_END, "app"]
    assert all(len(line.split("\t")) == 5 and line.endswith("\tmissing") for line in lines)

    again = _run_cli("repos", root)
    assert again.returncode == 0
    assert [line.rsplit("\t", 1)[1] for line in again.stdout.decode("utf-8").splitlines()] == ["ok", "ok"]


# ---------------------------------------------------------------------------
# select
# ---------------------------------------------------------------------------


def test_select_validates_slices(scanned_copy, capsys):
    root = scanned_copy
    for bad, message in (
        (["ba-back-end:no.such.module"], "unknown slice"),
        ([SLICE_DOCS], "not purchasable"),
        ([], "no slice"),
    ):
        with pytest.raises(ValueError, match=message):
            select(root, bad, decided_by="Rossi", ranking="A", date="2026-12-21")
    with pytest.raises(ValueError, match="ranking"):
        select(root, [SLICE_A], decided_by="Rossi", ranking="C", date="2026-12-21")
    with pytest.raises(ValueError, match="date"):
        select(root, [SLICE_A], decided_by="Rossi", ranking="A", date="21/12/2026")
    assert not (root / SELECTION).exists()

    path = select(root, [SLICE_A, SLICE_B, SLICE_A], decided_by="Rossi", ranking="B", date="2026-12-21")
    assert path == root / SELECTION
    assert json.loads(_text(root, SELECTION)) == {
        "slices": [SLICE_A, SLICE_B],
        "ranking": "B",
        "decided_by": "Rossi",
        "date": "2026-12-21",
        "metrics": [next((root / "as-is/scan" / BACK_END).glob("*.tsv")).relative_to(root).as_posix()],
    }

    (root / SELECTION).unlink()
    capsys.readouterr()
    assert main(["select", str(root), "--slices", f"{SLICE_A},{SLICE_DOCS}", "--by", "Rossi"]) == 1
    assert "not purchasable" in capsys.readouterr().err
    assert not (root / SELECTION).exists()
    assert main(["select", str(root), "--slices", SLICE_APP, "--by", "Rossi", "--ranking", "B", "--date", "2026-12-22"]) == 0
    assert json.loads(_text(root, SELECTION))["slices"] == [SLICE_APP]


def test_select_before_any_scan_says_to_scan_first(make_scan_project):
    with pytest.raises(ValueError, match="scan"):
        select(make_scan_project, [SLICE_A], decided_by="Rossi", ranking="A", date="2026-12-21")


def test_select_without_a_landscape_is_a_refusal_not_a_crash(make_scan_project, capsys):
    root = make_scan_project
    (root / LANDSCAPE).unlink()
    assert main(["select", str(root), "--slices", SLICE_A, "--by", "Rossi"]) == 1
    assert "landscape.yaml" in capsys.readouterr().err
