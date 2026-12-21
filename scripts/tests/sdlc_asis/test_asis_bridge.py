"""Task 14 (plan 02) - the LLM bridge of phase 3: ``backend-prepare``, ``backend-ingest`` and the render of the rules.

ONE project is built once per module (ruling R29: a git call costs ~0.4 s): the churn repo plus one commit that adds
a Java job with an e-mail constant, its crontab (with an e-mail too) and the shell script the crontab runs; then
``scan``, ``apply`` of everything, ``select`` of the job slice and ``backend-extract``. Every test copies that project.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from sdlc_asis import bridge
from sdlc_asis.__main__ import main
from sdlc_asis.backend import backend_extract
from sdlc_asis.config import read_sdlc_local, usd_per_mtok
from sdlc_asis.egress import EgressBlocked
from sdlc_asis.ledger import project_last_rev, read_jsonl
from sdlc_asis.render_slices import _fixed
from sdlc_asis.rules import check_project_report
from sdlc_asis.scan import scan, select
from sdlc_asis.slices import estimate_cost
from sdlc_asis.spans import span_sha256_of_text
from sdlc_asis.writer import CLAIM_KEY_ORDER, append_lines, apply_proposals, card_hash, dumps_line, refresh_manifest

LAUNCHER = Path(__file__).resolve().parents[2] / "sdlc-asis.py"
PLUGIN_ROOT = Path(__file__).resolve().parents[3]
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")
REPO = "ba-back-end"
SLICE = "ba-back-end:it.demo.job"
JAVA_PATH = "src/main/java/it/demo/job/NightlyBilling.java"
JAVA = f"@{REPO}/{JAVA_PATH}"
CRONTAB = f"@{REPO}/ops/crontab"
SCRIPT = f"@{REPO}/ops/run-nightly.sh"
OTHER_JAVA = f"@{REPO}/src/main/java/it/demo/a/A.java"
EMAIL = "ops-alerts@example.com"
CRON_EMAIL = "cron-owner@example.com"
WORK = "as-is/.work/backend"
ARGS = f"{WORK}/args.json"
RULES = "as-is/be/rules.jsonl"
AT = datetime(2026, 12, 2, 9, 30, tzinfo=timezone.utc)

JAVA_SRC = (
    "// Rif. ultima modifica: TKT-100\n"
    "package it.demo.job;\n"
    "\n"
    "public class NightlyBilling {\n"
    f'    private static final String ALERT_TO = "{EMAIL}";\n'
    "    private static final long DAILY_LIMIT = 5000;\n"
    "\n"
    "    public static void main(String[] args) {\n"
    "        long amount = Long.parseLong(args[0]);\n"
    "        if (amount > DAILY_LIMIT) {\n"
    '            throw new IllegalStateException("amount above the daily limit");\n'
    "        }\n"
    '        System.out.println("billed " + amount + " to " + ALERT_TO);\n'
    "    }\n"
    "}\n"
)
CRONTAB_SRC = (
    "# Rif. ultima modifica: TKT-100\n"
    f"MAILTO={CRON_EMAIL}\n"
    "0 23 * * * /opt/app/ops/run-nightly.sh\n"
)
SCRIPT_SRC = (
    "# Rif. ultima modifica: TKT-100\n"
    "#!/bin/sh\n"
    'exec java it.demo.job.NightlyBilling "$1"\n'
)
LIMIT_QUOTE = 'if (amount > DAILY_LIMIT) { throw new IllegalStateException("amount above the daily limit"); }'


@pytest.fixture(scope="module")
def scan_repo_template(scan_repo_template, tmp_path_factory, git_run):
    """The churn repo of conftest plus one commit with the job files (overrides the fixture of the same name)."""
    base, _head = scan_repo_template
    repo = tmp_path_factory.mktemp("bridge-template")
    shutil.copytree(base, repo, dirs_exist_ok=True)
    git_run(repo, "reset", "-q", "--hard", "HEAD")  # the template was built by fast-import: its working tree is empty
    for rel, text in ((JAVA_PATH, JAVA_SRC), ("ops/crontab", CRONTAB_SRC), ("ops/run-nightly.sh", SCRIPT_SRC)):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    git_run(repo, "add", "-A", date="2026-11-12T10:00:00")
    git_run(repo, "commit", "-q", "-m", "jobs", date="2026-11-12T10:00:00")
    return repo, git_run(repo, "rev-parse", "HEAD")


def _declared(claim_id: str, topic: str, scope: dict, *, status: str = "declared") -> dict:
    return {
        "id": claim_id, "rev": 1, "statement": f"Declared {claim_id}.", "kind": "declared", "status": status,
        "evidence": [], "scope": scope, "topic": topic,
        "declared_by": {"kind": "person", "role": "solution-architect", "name": "Neri", "date": "2026-11-20",
                        "session": "2026-11-20-architetto-neri"},
    }


@pytest.fixture(scope="module")
def built_backend_project(tmp_path_factory, build_scan_project) -> Path:
    root = build_scan_project(tmp_path_factory.mktemp("bridge-project") / "project")
    scan(root)
    apply_proposals(root, root / "as-is/.work/scan/proposals.json", accept=None, decided_by="tester", date="2026-12-01")
    select(root, [SLICE], decided_by="tester", ranking="A", date="2026-12-01")
    backend_extract(root)
    interview_fact = json.loads((root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()[0])["fact_id"]
    claims = [
        _declared("AS-RISK-001", "risk", {"modules": ["it.demo.job"]}),
        _declared("AS-ARCH-003", "architecture", {"repos": [REPO]}),
        _declared("AS-HIST-001", "history", {"tables": ["FATTURE"]}),  # tables decide nothing
        _declared("AS-PERI-001", "perimeter", {"repos": [REPO]}),  # not a topic of phase 3
        _declared("AS-RISK-002", "risk", {"modules": ["it.demo.job"]}, status="confirmed"),  # already judged
        _declared("AS-GAP-001", "risk", {"modules": ["it.demo.job"]}, status="gap"),  # phase 7
        _declared("AS-RISK-003", "risk", {"modules": ["ordini"]}),  # another module
        {**_declared("AS-RISK-004", "risk", {"modules": ["it.demo.job"]}), "statement": f"Contact {EMAIL} before a change."},
    ]
    for claim in claims:
        claim["evidence"] = [interview_fact]
    append_lines(root / "as-is/claims.jsonl", [dumps_line(claim, CLAIM_KEY_ORDER) for claim in claims])
    refresh_manifest(root)
    return root


@pytest.fixture
def make_backend_project(built_backend_project, tmp_path) -> Path:
    destination = tmp_path / "project"
    shutil.copytree(built_backend_project, destination)
    return destination


def _args(root: Path) -> dict:
    return json.loads((root / ARGS).read_text("utf-8"))


def _cite(source: str, locator: str, quote: str) -> dict:
    return {"source_file": source, "locator": locator, "quote": quote}


def _rule(statement: str, citations: list[dict], *, confidence: float = 0.9, slice_id: str = SLICE) -> dict:
    return {
        "slice": slice_id, "statement": statement, "given": "a billing run", "when": "the amount is above the limit",
        "then": "the run fails", "confidence": confidence, "citations": citations,
    }


def _verdict(claim_id: str, verdict: str, citations: list[dict], rationale: str = "see the code") -> dict:
    return {"slice": SLICE, "claim_id": claim_id, "verdict": verdict, "rationale": rationale, "citations": citations}


def _write_result(root: Path, *, rules=(), verdicts=(), output_tokens: int = 1234) -> Path:
    path = root / WORK / "result.json"
    path.write_text(
        json.dumps({
            "partial": True, "prompt_version": "1.0", "rules": list(rules), "dropped": [], "verdicts": list(verdicts),
            "meta_run": {"slices": 1, "failed": [], "extracted": len(rules), "kept": len(rules), "output_tokens": output_tokens},
        }),
        encoding="utf-8",
    )
    return path


def _proposals(root: Path) -> dict:
    return json.loads((root / WORK / "proposals.json").read_text("utf-8"))


def _run(*args) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), *map(str, args)], capture_output=True, env=env, cwd=scratch, check=False
        )


# -- backend-prepare -------------------------------------------------------------------------------------


def test_prepare_builds_payloads_for_java_slices_only(make_backend_project):
    root = make_backend_project
    path = bridge.prepare(root, slices=[SLICE, "ba-back-end:ops", "ba-back-end:nowhere"], now=lambda: AT)
    assert path == root / ARGS
    args = _args(root)
    assert [item["slice"] for item in args["slices"]] == [SLICE]
    item = args["slices"][0]
    payload = root / item["payload_path"]
    assert item["payload_path"] == f"{WORK}/ba-back-end_it.demo.job.payload.md" and payload.is_file()
    assert item["payload_sha256"] == hashlib.sha256(payload.read_bytes()).hexdigest()
    assert item["sources"][0] == JAVA
    assert payload.read_text("utf-8").startswith(f"=== {JAVA} ===\n1| // Rif. ultima modifica: TKT-100\n")
    skipped = {entry["slice"]: entry["reason"] for entry in args["skipped"]}
    assert set(skipped) == {"ba-back-end:ops", "ba-back-end:nowhere"} and "Java" in skipped["ba-back-end:ops"]
    assert bridge.prepare(root, now=lambda: AT) == path  # without --slices: the selection
    assert [entry["slice"] for entry in _args(root)["slices"]] == [SLICE] and _args(root)["skipped"] == []


def test_prepare_payload_has_no_personal_data_and_logs(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    item = _args(root)["slices"][0]
    text = (root / item["payload_path"]).read_text("utf-8")
    assert EMAIL not in text and CRON_EMAIL not in text
    assert 'ALERT_TO = "‹EMAIL#1›";' in text and "MAILTO=‹EMAIL#2›" in text
    log = (root / "as-is/egress-log.jsonl").read_text("utf-8")
    assert EMAIL not in log and CRON_EMAIL not in log
    entry = json.loads(log.splitlines()[-1])
    assert entry["at"] == "2026-12-02T09:30:00Z" and entry["prompt"] == "backend-rules" and entry["prompt_version"] == "1.0"
    assert entry["payload_sha256"] == item["payload_sha256"] and entry["blocked"] is False
    assert entry["redactions"] == {"EMAIL": 2} and entry["sources"] == item["sources"]


def test_prepare_adds_the_scheduler_files_of_launched_jobs(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, slices=[SLICE, "ba-back-end:it.demo.a"], now=lambda: AT)
    by_slice = {item["slice"]: item for item in _args(root)["slices"]}
    assert by_slice[SLICE]["sources"] == [JAVA, CRONTAB, SCRIPT]  # Java first, then the scheduler files
    payload = (root / by_slice[SLICE]["payload_path"]).read_text("utf-8")
    assert f"=== {CRONTAB} ===" in payload and f"=== {SCRIPT} ===" in payload
    assert "ba-back-end:it.demo.a" in by_slice, _args(root)["skipped"]
    assert by_slice["ba-back-end:it.demo.a"]["sources"] == [OTHER_JAVA]  # no job launches a type of this slice


def test_prepare_filters_declared_claims(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    declared = {item["id"]: item for item in _args(root)["declared"]}
    # criticality (AS-CRIT-*), the other topics, tables-only, already judged, gap and other modules are out
    assert set(declared) == {"AS-ARCH-003", "AS-RISK-001", "AS-RISK-004"}
    assert declared["AS-RISK-001"] == {"id": "AS-RISK-001", "statement": "Declared AS-RISK-001.", "slices": [SLICE]}
    assert declared["AS-ARCH-003"]["slices"] == [SLICE]
    assert declared["AS-RISK-004"]["statement"] == "Contact ‹EMAIL#1› before a change."  # the prompt gets it redacted
    assert EMAIL not in (root / ARGS).read_text("utf-8")


def test_prepare_estimates_use_the_characters_of_the_sources_before_redaction(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    usd_in, usd_out = usd_per_mtok(read_sdlc_local(root))
    chars = len(JAVA_SRC) + len(CRONTAB_SRC) + len(SCRIPT_SRC)
    expected = estimate_cost({SLICE: chars}, usd_in, usd_out)[SLICE]
    got = _args(root)["estimates"][SLICE]
    assert (got["tokens_in"], got["tokens_out"]) == (expected.tokens_in, expected.tokens_out)
    assert got["usd"] == _fixed(expected.usd, 4)


def test_args_match_the_workflow_contract(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, slices=[SLICE, "ba-back-end:ops"], now=lambda: AT)
    args = _args(root)
    contract = {"prompt_version", "language", "model", "slices", "declared"}
    assert contract <= set(args) and set(args) - contract == {"skipped", "estimates"}  # ruling R22
    assert args["prompt_version"] == "1.0" and args["language"] == "it" and args["model"] is None
    assert all(set(item) == {"slice", "payload_path", "payload_sha256", "sources"} for item in args["slices"])
    assert all(set(item) == {"id", "statement", "slices"} for item in args["declared"])
    assert all(set(item) == {"slice", "reason"} for item in args["skipped"])
    script = (PLUGIN_ROOT / "workflows/sdlc-asis-backend-rules.js").read_text("utf-8")
    for key in sorted(contract):
        assert f"A.{key}" in script, key
    for name in ("payload_path", "payload_sha256", "sources", "slice"):
        assert f"s.{name}" in script, name
    for name in ("id", "statement", "slices"):
        assert f"d.{name}" in script, name


def test_prepare_blocked_payload_stops_everything(make_backend_project, monkeypatch, capsys):
    root = make_backend_project

    def blocked(*_args, **_kwargs):
        raise EgressBlocked({"EMAIL": 1})

    monkeypatch.setattr(bridge, "build_payload", blocked)
    assert main(["backend-prepare", str(root)]) == 1
    assert "payload blocked" in capsys.readouterr().err
    assert not (root / WORK).exists() or not list((root / WORK).glob("*.payload.md"))


def test_prepare_without_a_selection_is_an_environment_error(make_backend_project, capsys):
    root = make_backend_project
    (root / "as-is/slice-selection.json").unlink()
    assert main(["backend-prepare", str(root)]) == 2
    assert "select" in capsys.readouterr().err
    assert main(["backend-prepare", str(root), "--slices", SLICE]) == 0  # an explicit list needs no selection


def test_prepare_cli_prints_the_path_the_estimate_and_the_skipped_slices(make_backend_project):
    root = make_backend_project
    done = _run("backend-prepare", root, "--slices", f"{SLICE},ba-back-end:ops")
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    stdout = done.stdout.decode("utf-8")
    assert f"wrote {ARGS}" in stdout and "estimate" in stdout and "skipped ba-back-end:ops" in stdout


# -- backend-ingest --------------------------------------------------------------------------------------


def test_ingest_turns_a_valid_rule_into_a_create_proposal(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    rule = _rule("WHEN the amount is above the limit THE SYSTEM SHALL fail", [_cite(JAVA, "L10-L12", LIMIT_QUOTE)], confidence=0.84567)
    result = bridge.ingest(root, _write_result(root, rules=[rule]), now=lambda: AT)
    assert (result.created, result.revised, result.rejected) == (1, 0, [])
    assert result.proposals_path == root / WORK / "proposals.json"
    document = _proposals(root)
    assert document["phase"] == "backend"
    assert document["claims_sha256"] == hashlib.sha256((root / "as-is/claims.jsonl").read_bytes()).hexdigest()
    (proposal,) = document["proposals"]
    claim, (fact,) = proposal["claim"], proposal["facts"]
    assert proposal["id"] == claim["id"] == "AS-JOB-001" and proposal["action"] == "create"
    assert claim["rev"] == 1 and claim["kind"] == "design-recovery" and claim["status"] == "inferred"
    assert claim["statement"] == rule["statement"]
    assert claim["behavior"] == {"given": "a billing run", "when": "the amount is above the limit", "then": "the run fails"}
    assert claim["scope"] == {"repos": [REPO], "modules": ["it.demo.job"]} and claim["evidence"] == [fact["fact_id"]]
    assert fact["source_file"] == JAVA and fact["locator"] == "L10-L12"
    assert fact["span_sha256"] == span_sha256_of_text(JAVA_SRC, "L10-L12")
    assert (fact["extractor"], fact["extractor_version"], fact["method"]) == ("regex+llm", "1.0", "static-read")
    assert fact["confidence"] == 0.85 and fact["human_verified"] is False


def test_ingest_rejects_each_bad_citation_with_reason(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    good = _cite(JAVA, "L10-L12", LIMIT_QUOTE)
    rules = [
        _rule("outside the slice", [_cite(OTHER_JAVA, "L1", "package it.demo.a;")]),
        _rule("beyond the end", [_cite(JAVA, "L90", "}")]),
        _rule("malformed locator", [_cite(JAVA, "L0", "}")]),
        _rule("quote missing", [_cite(JAVA, "L10-L12", "this text is nowhere in the file")]),
        _rule("raw personal data", [_cite(JAVA, "L5", f'ALERT_TO = "{EMAIL}"')]),  # the model never saw it
        _rule("no citation", []),
        _rule("not sent", [good], slice_id="ba-back-end:it.demo.a"),
        _rule("the good one", [good]),
        _rule("one good, one bad", [good, _cite(JAVA, "L90", "}")]),
    ]
    verdicts = [
        _verdict("AS-ARCH-001", "confirmed", [good]),  # exists, but was not sent
        _verdict("AS-RISK-001", "confirmed", [_cite(OTHER_JAVA, "L1", "package it.demo.a;")]),
    ]
    result = bridge.ingest(root, _write_result(root, rules=rules, verdicts=verdicts), now=lambda: AT)
    why = {description: reason for description, reason in result.rejected}
    assert "not in the payload" in why["outside the slice"]
    assert "out of range" in why["beyond the end"]
    assert "malformed locator" in why["malformed locator"]
    assert "quote" in why["quote missing"] and "quote" in why["raw personal data"]
    assert why["no citation"].startswith("no valid citation")
    assert "not sent" in why["not sent"]
    assert "the good one" not in why
    assert any("one good, one bad" in description and "out of range" in reason for description, reason in result.rejected)
    assert "not sent" in why["verdict confirmed on AS-ARCH-001 (" + SLICE + ")"]
    assert "not in the payload" in why["verdict confirmed on AS-RISK-001 (" + SLICE + ")"]
    assert (result.created, result.revised) == (2, 0)
    assert [item["claim"]["statement"] for item in _proposals(root)["proposals"]] == ["the good one", "one good, one bad"]


def test_quote_matches_across_placeholder_numbering(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    quotes = ['ALERT_TO   =\n  "‹EMAIL#9›";', 'ALERT_TO = "‹EMAIL›";']  # another number, other whitespace, no number
    rules = [_rule(f"numbering {number}", [_cite(JAVA, "L5", quote)]) for number, quote in enumerate(quotes)]
    result = bridge.ingest(root, _write_result(root, rules=rules), now=lambda: AT)
    assert (result.created, result.rejected) == (2, [])


def test_conflicting_verdicts_refuted_wins_with_both_fact_sets(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    limit, constant = _cite(JAVA, "L10-L12", LIMIT_QUOTE), _cite(JAVA, "L6", "DAILY_LIMIT = 5000;")
    verdicts = [
        _verdict("AS-RISK-001", "confirmed", [constant], "the limit is a constant"),
        _verdict("AS-RISK-001", "refuted", [limit], "the run fails above the limit"),
        _verdict("AS-ARCH-003", "confirmed", [constant]),
    ]
    result = bridge.ingest(root, _write_result(root, verdicts=verdicts), now=lambda: AT)
    assert (result.created, result.revised, result.rejected) == (0, 2, [])
    by_id = {item["id"]: item for item in _proposals(root)["proposals"]}
    risk, arch = by_id["AS-RISK-001"], by_id["AS-ARCH-003"]
    assert risk["action"] == "revise" and risk["claim"]["rev"] == 2 and risk["claim"]["status"] == "refuted"
    facts = {fact["locator"]: fact["fact_id"] for fact in risk["facts"]}
    assert set(facts) == {"L6", "L10-L12"}
    assert sorted(risk["claim"]["refuted_by"]) == sorted(facts.values())  # both fact sets
    assert "the run fails above the limit" in risk["claim"]["refutation"]
    assert arch["claim"]["status"] == "confirmed" and arch["claim"]["rev"] == 2
    assert arch["claim"]["evidence"][-1] == arch["facts"][0]["fact_id"]
    assert "refuted_by" not in arch["claim"]


def test_ingest_writes_a_cost_log_line(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    estimate = _args(root)["estimates"][SLICE]
    bridge.ingest(root, _write_result(root, output_tokens=777), now=lambda: AT)
    line = json.loads((root / "as-is/cost-log.jsonl").read_text("utf-8").splitlines()[-1])
    assert line == {
        "at": "2026-12-02T09:30:00Z", "phase": "backend", "slices": [SLICE],
        "estimated_tokens_in": estimate["tokens_in"], "estimated_tokens_out": estimate["tokens_out"], "output_tokens": 777,
    }


def test_ingest_cli_exit_codes(make_backend_project, capsys):
    root = make_backend_project
    assert main(["backend-prepare", str(root)]) == 0
    bad = _rule("bad", [_cite(JAVA, "L90", "}")])
    assert main(["backend-ingest", str(root), "--result", str(_write_result(root, rules=[bad]))]) == 1  # all rules discarded
    assert "out of range" in capsys.readouterr().out
    good = _rule("good", [_cite(JAVA, "L10-L12", LIMIT_QUOTE)])
    assert main(["backend-ingest", str(root), "--result", str(_write_result(root, rules=[bad, good]))]) == 0
    assert main(["backend-ingest", str(root), "--result", str(root / "missing.json")]) == 2


# -- apply, then the render of the rules -----------------------------------------------------------------


def test_apply_then_render_rules_and_card_hash(make_backend_project):
    root = make_backend_project
    # a rule that is already in the ledger: it must come first in the render (ordered by id), and a claim that
    # is not a rule (no behavior.given, AS-ARCH-002 of the base project) must stay out
    fact = json.loads((root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()[2])["fact_id"]
    old = {"id": "AS-AAA-001", "rev": 1, "statement": "An older rule.", "kind": "design-recovery", "status": "inferred",
           "evidence": [fact], "behavior": {"given": "g", "when": "w", "then": "t"}}
    append_lines(root / "as-is/claims.jsonl", [dumps_line(old, CLAIM_KEY_ORDER)])
    refresh_manifest(root)
    assert bridge.prepare(root, now=lambda: AT).is_file()
    rules = [
        _rule("WHEN a run exceeds the limit THE SYSTEM SHALL fail", [_cite(JAVA, "L10-L12", LIMIT_QUOTE)]),
        _rule("WHEN a run starts THE SYSTEM SHALL read the amount", [_cite(JAVA, "L9", "long amount = Long.parseLong(args[0]);")]),
    ]
    verdicts = [_verdict("AS-RISK-001", "confirmed", [_cite(JAVA, "L6", "DAILY_LIMIT = 5000;")])]
    bridge.ingest(root, _write_result(root, rules=rules, verdicts=verdicts), now=lambda: AT)
    done = _run("apply", root, "--proposals", f"{WORK}/proposals.json", "--by", "tester", "--date", "2026-12-02")
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert f"wrote {RULES}" in done.stdout.decode("utf-8")
    checked = _run("validate", root)
    assert checked.returncode == 0, checked.stdout.decode("utf-8", "replace")
    rendered = [json.loads(line) for line in (root / RULES).read_text("utf-8").splitlines()]
    assert [row["id"] for row in rendered] == ["AS-AAA-001", "AS-JOB-001", "AS-JOB-002"]
    rows, _errors = read_jsonl(root / "as-is/claims.jsonl")
    last = project_last_rev(rows)
    expected = sorted(
        (claim for claim in last.values() if claim.get("kind") == "design-recovery" and "given" in (claim.get("behavior") or {})),
        key=lambda claim: claim["id"],
    )
    assert rendered == expected
    manifest = json.loads((root / "as-is/manifest.json").read_text("utf-8"))
    assert manifest["card_hashes"][RULES] == card_hash(expected, "1.0")
    assert manifest["prompt_versions"]["backend-rules"] == "1.0"
    assert last["AS-RISK-001"]["status"] == "confirmed"
    assert bridge.render_rules(root) == 3 and check_project_report(root).violations == []
    first = (root / RULES).read_bytes()
    assert bridge.render_rules(root) == 3 and (root / RULES).read_bytes() == first  # deterministic
