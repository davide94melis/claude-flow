"""Task 11 (plan 04b) - ``frontend-ingest``: what ``bridge_frontend.ingest`` makes of the result of the workflow.

The project is ``make_backend_project`` (conftest.py): a code repo at a pin with one Java file, a ledger and a landscape. The
``args.json`` that ``frontend-prepare`` would leave is written by hand (``_write_args``) so that the checks of ``ingest`` are
tried one by one, with results in memory: the Java file stands for a page or a script, because ``ingest`` does not look at
the language of a source, only at whether the citation is in the list ``sources`` of the slice. Three rules of the server
(``AS-JOB-001..003``) are added to the ledger. The demo, with the real pages and the real client limits, is in
``tests/context/test_ctx_frontend_ingest.py``.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from backend_data import JAVA, OTHER_JAVA, REPO, SLICE

from sdlc_asis import bridge_frontend as bf
from sdlc_asis.scan import ScanEnvironmentError
from sdlc_asis.writer import CLAIM_KEY_ORDER, append_lines, dumps_line

AT = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
WORK = "as-is/.work/frontend"
ARGS = f"{WORK}/args.json"
PROPOSALS = f"{WORK}/proposals.json"
CLAIMS = "as-is/claims.jsonl"
MODULE = "it.demo.job"
PAGE = f"@{REPO}/web/ordini.jsp"  # the ids of the screens are only strings for ingest: nothing opens them
PAGE2 = f"@{REPO}/web/fatture.jsp"
SERVER = ["AS-JOB-001", "AS-JOB-002", "AS-JOB-003"]
LIMIT_LINE = ("L6", "private static final long DAILY_LIMIT = 5000;")  # a line of the Java file with no personal datum
IF_LINE = ("L10", "if (amount > DAILY_LIMIT) {")
THROW_LINE = ("L11", 'throw new IllegalStateException("amount above the daily limit");')
SENTENCE = "The list is shown with the orders of the customer."
SLUG_TOO_LONG = "a" * 41
RULE_ENTRY = "malformed rule: statement, given, when, then and a numeric confidence are required"
STATE_ENTRY = "malformed state entry: slice, screen, name and description are required"
STATE_NAME = "malformed state name: at least two words, at most 80 characters, no colon, line break or control character"
SLUG = (
    "invalid conflict group slug: lower-case letters, digits and hyphens, starting with a letter or a digit, "
    "at most 40 characters"
)
NO_SCREEN = "malformed rule: at least one screen of the slice is required"


def _cite(line: tuple[str, str] = LIMIT_LINE, source: str = JAVA) -> dict:
    return {"source_file": source, "locator": line[0], "quote": line[1]}


def _rule(**more) -> dict:
    entry = {
        "slice": SLICE, "screens": [PAGE], "statement": "WHEN the quantity of a row is above 5000 THE SYSTEM SHALL block the form",
        "given": "a row of the order form", "when": "the quantity is above 5000", "then": "the form is not sent",
        "confidence": 0.85, "citations": [_cite()], "conflicts_with": [], "conflict_group": None,
    }
    entry.update(more)
    return entry


def _state(**more) -> dict:
    entry = {
        "slice": SLICE, "screen": PAGE, "name": "Order list shown", "description": SENTENCE, "citations": [_cite()],
    }
    entry.update(more)
    return entry


def _verdict(claim_id: str = "AS-ARCH-003", verdict: str = "confirmed", **more) -> dict:
    entry = {
        "claim_id": claim_id, "verdict": verdict, "slice": SLICE, "citations": [_cite()], "rationale": "the code says so",
    }
    entry.update(more)
    return entry


def _server_rule(claim_id: str, **more) -> dict:
    claim = {
        "id": claim_id, "rev": 1, "statement": f"WHEN the job runs THE SYSTEM SHALL apply {claim_id}", "kind": "design-recovery",
        "status": "inferred", "evidence": ["f#00000000"], "scope": {"repos": [REPO], "modules": [MODULE]},
        "behavior": {"given": "a billing run", "when": "the amount is high", "then": "the run stops"},
    }
    claim.update(more)
    return claim


def _declared(claim_id: str) -> dict:
    return {
        "id": claim_id, "rev": 1, "statement": "Declared.", "kind": "declared", "status": "declared", "evidence": ["f#00000000"],
        "scope": {"repos": [REPO]}, "topic": "risk",
    }


def _append_claims(root: Path, claims: list[dict]) -> None:
    append_lines(root / CLAIMS, [dumps_line(claim, CLAIM_KEY_ORDER) for claim in claims])


def _write_args(root: Path, **more) -> None:
    args = {
        "prompt_version": "1.0", "language": "it", "model": None,
        "slices": [{
            "slice": SLICE, "payload_path": "unused", "payload_sha256": "0" * 64, "sources": [JAVA],
            "screens": [PAGE, PAGE2], "server_rules": SERVER,
        }],
        "declared": [{"id": "AS-ARCH-003", "statement": "Declared AS-ARCH-003.", "slices": [SLICE]}],
        "skipped": [], "estimates": {SLICE: {"tokens_in": 100, "tokens_out": 50}},
    }
    args.update(more)
    path = root / ARGS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(args), "utf-8")


TOUCHED = (CLAIMS, ARGS, PROPOSALS, f"{WORK}/result.json", "as-is/inventory.jsonl", "as-is/cost-log.jsonl")


@pytest.fixture(scope="module")
def fe_base(built_backend_project, tmp_path_factory) -> Path:
    """One copy of the backend project for the module, with three rules of the server in the ledger and the args."""
    root = tmp_path_factory.mktemp("frontend-ingest") / "project"
    shutil.copytree(built_backend_project, root)
    _append_claims(root, [_server_rule(claim_id) for claim_id in SERVER])
    _write_args(root)
    return root


@pytest.fixture
def fe(fe_base) -> Path:
    """`fe_base` for one test: the files a test (or `ingest`) writes are put back as they were when it ends. A copy of
    the project for each test costs more than the whole ingest."""
    saved = {rel: (fe_base / rel).read_bytes() if (fe_base / rel).is_file() else None for rel in TOUCHED}
    yield fe_base
    for rel, data in saved.items():
        if data is None:
            (fe_base / rel).unlink(missing_ok=True)
        else:
            (fe_base / rel).write_bytes(data)


def _ingest(root: Path, *, rules=(), states=(), verdicts=(), tokens: int = 1234):
    """``(outcome, proposals.json parsed)`` of one ingest of a result made of the given entries."""
    result = root / WORK / "result.json"
    result.write_text(
        json.dumps({
            "rules": list(rules), "states": list(states), "verdicts": list(verdicts),
            "meta_run": {"slices": 1, "output_tokens": tokens},
        }),
        "utf-8",
    )
    outcome = bf.ingest(root, result, now=lambda: AT)
    return outcome, json.loads((root / PROPOSALS).read_text("utf-8"))


def _by_action(proposals: dict, action: str) -> list[dict]:
    return [item for item in proposals["proposals"] if item["action"] == action]


def _reasons(outcome) -> list[str]:
    return [reason for _what, reason in outcome.rejected]


# -- the rules of the client ------------------------------------------------------------------------------


def test_a_valid_rule_becomes_a_create_proposal_of_the_frontend(fe):
    outcome, proposals = _ingest(fe, rules=[_rule()])
    assert (outcome.created, outcome.revised, outcome.rejected, outcome.rules_seen) == (1, 0, [], 1)
    assert outcome.proposals_path == fe / PROPOSALS and proposals["phase"] == "frontend"
    [created] = _by_action(proposals, "create")
    claim = created["claim"]
    assert claim["id"] == "AS-JOB-004" and created["id"] == "AS-JOB-004"  # the area of the module, after the three of the server
    assert claim["rev"] == 1 and claim["kind"] == "design-recovery" and claim["status"] == "inferred"
    assert claim["statement"].startswith("WHEN the quantity of a row")
    assert claim["behavior"] == {
        "given": "a row of the order form", "when": "the quantity is above 5000", "then": "the form is not sent",
        "phase": "frontend",
    }
    assert claim["scope"] == {"repos": [REPO], "modules": [MODULE], "screens": [PAGE]}
    assert "conflict_group" not in claim
    assert claim["evidence"] == [fact["fact_id"] for fact in created["facts"]] and len(created["facts"]) == 1
    fact = created["facts"][0]
    assert (fact["source_file"], fact["locator"], fact["confidence"]) == (JAVA, "L6", 0.85)
    assert (fact["extractor"], fact["method"]) == ("regex+llm", "static-read")
    assert created["summary"] == f"AS-JOB-004: client rule of {SLICE}"
    assert _by_action(proposals, "revise") == []


def test_a_citation_outside_the_sent_sources_is_rejected_with_its_line(fe):
    outside = _rule(citations=[_cite(source=OTHER_JAVA)])
    nowhere = _rule(citations=[{**_cite(), "quote": "this text is nowhere in the file at all"}])
    short = _rule(citations=[{**_cite(), "quote": "int x"}])
    outcome, proposals = _ingest(fe, rules=[outside, nowhere, short])
    assert outcome.created == 0 and proposals["proposals"] == [] and outcome.rules_seen == 3
    statement = outside["statement"]
    assert outcome.rejected[0] == (statement, f"no valid citation (source not in the payload of the slice: {OTHER_JAVA})")
    assert _reasons(outcome)[1].startswith("no valid citation (quote not found in the redacted lines L6 of")
    assert _reasons(outcome)[2].startswith("no valid citation (quote too short: 4 non-space character(s)")
    assert proposals["extra"]["rejected"] == [list(item) for item in outcome.rejected]


def test_a_rule_keeps_its_valid_citations_and_reports_the_dropped_one(fe):
    entry = _rule(citations=[_cite(), _cite(IF_LINE, OTHER_JAVA), _cite(IF_LINE)])
    outcome, proposals = _ingest(fe, rules=[entry])
    [created] = _by_action(proposals, "create")
    assert [fact["locator"] for fact in created["facts"]] == ["L6", "L10"] and outcome.created == 1
    [(what, reason)] = outcome.rejected
    assert what == f"{entry['statement']} (dropped citation 1)" and reason.startswith("source not in the payload of the slice")


def test_a_malformed_rule_is_rejected(fe):
    cases = [
        ({"statement": "  "}, RULE_ENTRY),
        ({"given": None}, RULE_ENTRY),
        ({"confidence": "high"}, RULE_ENTRY),
        ({"slice": "ba-back-end:other"}, "slice not sent to the model: ba-back-end:other"),
        ({"slice": ["x"]}, 'slice not sent to the model: ["x"]'),
    ]
    outcome, proposals = _ingest(fe, rules=[_rule(**change) for change, _reason in cases])
    assert _reasons(outcome) == [reason for _change, reason in cases] and proposals["proposals"] == []


def test_not_a_rule_at_all_does_not_stop_the_ingest(fe):
    outcome, _proposals = _ingest(fe, rules=["text", 7, None, _rule()])
    assert outcome.created == 1 and outcome.rules_seen == 4
    assert _reasons(outcome)[:3] == [RULE_ENTRY] * 3


def test_the_screens_of_a_rule_must_be_screens_of_the_slice(fe):
    other = f"@{REPO}/web/other.jsp"
    cases = [
        ([other], f"screen not in this slice: {other}"),
        ([PAGE, other], f"screen not in this slice: {other}"),
        ([], NO_SCREEN),
        ("web/ordini.jsp", "malformed rule: screens must be a list of the screens of the slice"),
        ([7], "screen not in this slice: 7"),
    ]
    outcome, proposals = _ingest(fe, rules=[_rule(screens=screens) for screens, _reason in cases])
    assert _reasons(outcome) == [reason for _screens, reason in cases] and proposals["proposals"] == []


def test_screens_are_taken_with_or_without_sc_sorted_and_without_repeats(fe):
    _outcome, proposals = _ingest(fe, rules=[_rule(screens=["SC:" + PAGE2, PAGE, PAGE2])])
    assert _by_action(proposals, "create")[0]["claim"]["scope"]["screens"] == [PAGE2, PAGE]


def test_a_slice_without_screens_takes_a_rule_without_screens(fe):
    args = json.loads((fe / ARGS).read_text("utf-8"))
    args["slices"][0]["screens"] = []
    (fe / ARGS).write_text(json.dumps(args), "utf-8")
    outcome, proposals = _ingest(fe, rules=[_rule(screens=[]), _rule(screens=[PAGE])])
    claim = _by_action(proposals, "create")[0]["claim"]
    assert outcome.created == 1 and "screens" not in claim["scope"] and claim["scope"]["modules"] == [MODULE]
    assert _reasons(outcome) == [f"screen not in this slice: {PAGE}"]


# -- the conflict groups ----------------------------------------------------------------------------------


def test_conflicts_with_gives_a_revise_for_every_server_rule_with_the_same_group(fe):
    entry = _rule(conflicts_with=["AS-JOB-001", "AS-JOB-002"], conflict_group="quantity-limit")
    outcome, proposals = _ingest(fe, rules=[entry])
    [created] = _by_action(proposals, "create")
    assert created["claim"]["conflict_group"] == "cg#quantity-limit"
    revisions = _by_action(proposals, "revise")
    assert [item["id"] for item in revisions] == ["AS-JOB-001", "AS-JOB-002"]
    assert (outcome.created, outcome.revised, outcome.rejected) == (1, 2, [])
    assert [item["claim"]["conflict_group"] for item in revisions] == ["cg#quantity-limit"] * 2
    first = revisions[0]
    assert first["claim"]["rev"] == 2 and first["facts"] == [] and first["claim"]["evidence"] == ["f#00000000"]
    assert first["claim"]["statement"] == _server_rule("AS-JOB-001")["statement"]
    assert first["summary"] == "AS-JOB-001: conflict group cg#quantity-limit with AS-JOB-004"
    assert [item["action"] for item in proposals["proposals"]] == ["create", "revise", "revise"]  # the create comes first


def test_a_server_rule_already_in_a_group_gives_its_group_to_the_client_rule(fe):
    _append_claims(fe, [_server_rule("AS-JOB-001", rev=2, conflict_group="cg#existing")])
    entry = _rule(conflicts_with=["AS-JOB-001", "AS-JOB-002"], conflict_group="mine")
    outcome, proposals = _ingest(fe, rules=[entry])
    assert _by_action(proposals, "create")[0]["claim"]["conflict_group"] == "cg#existing"
    revisions = _by_action(proposals, "revise")  # AS-JOB-001 is in the group already: no revision for it
    assert [(item["id"], item["claim"]["conflict_group"]) for item in revisions] == [("AS-JOB-002", "cg#existing")]
    assert outcome.rejected == [] and (outcome.created, outcome.revised) == (1, 1)


def test_a_server_rule_of_another_group_is_left_out_and_logged(fe):
    _append_claims(fe, [
        _server_rule("AS-JOB-001", rev=2, conflict_group="cg#first"),
        _server_rule("AS-JOB-003", rev=2, conflict_group="cg#second"),
    ])
    entry = _rule(conflicts_with=["AS-JOB-001", "AS-JOB-003", "AS-JOB-002"], conflict_group="mine")
    outcome, proposals = _ingest(fe, rules=[entry])
    assert _by_action(proposals, "create")[0]["claim"]["conflict_group"] == "cg#first"  # the first one that has a group
    assert [item["id"] for item in _by_action(proposals, "revise")] == ["AS-JOB-002"]
    assert outcome.rejected == [(f"{entry['statement']} (conflicts_with AS-JOB-003)", "already in the group cg#second")]


def test_a_second_rule_of_the_run_joins_the_group_the_first_one_made(fe):
    first = _rule(conflicts_with=["AS-JOB-001"], conflict_group="shared")
    second = _rule(
        statement="WHEN the quantity is empty THE SYSTEM SHALL block the form", citations=[_cite(IF_LINE)],
        conflicts_with=["AS-JOB-001", "AS-JOB-002"], conflict_group="other-name",
    )
    outcome, proposals = _ingest(fe, rules=[first, second])
    created = _by_action(proposals, "create")
    assert [item["claim"]["conflict_group"] for item in created] == ["cg#shared", "cg#shared"]
    revisions = _by_action(proposals, "revise")  # one for each server rule and run, whoever asked first
    assert [(item["id"], item["claim"]["rev"], item["claim"]["conflict_group"]) for item in revisions] == [
        ("AS-JOB-001", 2, "cg#shared"), ("AS-JOB-002", 2, "cg#shared"),
    ]
    assert outcome.rejected == [] and (outcome.created, outcome.revised) == (2, 2)


def test_an_invalid_slug_is_rejected_and_the_rule_is_born_without_a_group(fe):
    slugs = ["Limit", "-limit", "quantity limit", "limit_a", SLUG_TOO_LONG, "limit\n", "", None, 7, ["limit"], "cg#limit"]
    rules = [
        _rule(statement=f"WHEN case {number} THE SYSTEM SHALL block", conflicts_with=["AS-JOB-001"], conflict_group=slug)
        for number, slug in enumerate(slugs)
    ]
    outcome, proposals = _ingest(fe, rules=rules)
    created = _by_action(proposals, "create")
    assert len(created) == len(slugs) and all("conflict_group" not in item["claim"] for item in created)
    assert _by_action(proposals, "revise") == [] and (outcome.created, outcome.revised) == (len(slugs), 0)
    assert outcome.rejected == [(f"{rule['statement']} (conflict group)", SLUG) for rule in rules]


def test_a_slug_of_forty_characters_is_valid(fe):
    slug = "a" + "-b" * 19 + "c"
    assert len(slug) == 40
    _outcome, proposals = _ingest(fe, rules=[_rule(conflicts_with=["AS-JOB-001"], conflict_group=slug)])
    assert _by_action(proposals, "create")[0]["claim"]["conflict_group"] == f"cg#{slug}"


def test_a_slug_already_in_the_ledger_is_rejected(fe):
    _append_claims(fe, [_server_rule("AS-JOB-003", rev=2, conflict_group="cg#taken")])
    entry = _rule(conflicts_with=["AS-JOB-001"], conflict_group="taken")
    outcome, proposals = _ingest(fe, rules=[entry])
    assert "conflict_group" not in _by_action(proposals, "create")[0]["claim"] and _by_action(proposals, "revise") == []
    assert outcome.rejected == [(f"{entry['statement']} (conflict group)", "conflict group already used: cg#taken")]


def test_a_slug_used_by_an_earlier_rule_of_the_run_is_rejected(fe):
    first = _rule(conflicts_with=["AS-JOB-001"], conflict_group="same")
    second = _rule(statement="WHEN another THE SYSTEM SHALL do", conflicts_with=["AS-JOB-002"], conflict_group="same")
    outcome, proposals = _ingest(fe, rules=[first, second])
    created = _by_action(proposals, "create")
    assert ["conflict_group" in item["claim"] for item in created] == [True, False]
    assert [item["id"] for item in _by_action(proposals, "revise")] == ["AS-JOB-001"]
    assert _reasons(outcome) == ["conflict group already used: cg#same"]


def test_if_no_server_member_survives_the_rule_is_born_without_a_group(fe):
    _append_claims(fe, [
        _server_rule("AS-JOB-003", rev=2, status="refuted", refuted_by=["f#00000000"], refutation="no longer true"),
    ])
    entry = _rule(conflicts_with=["AS-JOB-777", "AS-JOB-003", 5, "AS-JOB-001"], conflict_group="nothing")
    args = json.loads((fe / ARGS).read_text("utf-8"))
    args["slices"][0]["server_rules"] = ["AS-JOB-003"]  # AS-JOB-001 was not sent to the model for this slice
    (fe / ARGS).write_text(json.dumps(args), "utf-8")
    outcome, proposals = _ingest(fe, rules=[entry])
    assert "conflict_group" not in _by_action(proposals, "create")[0]["claim"] and _by_action(proposals, "revise") == []
    assert [item for item in outcome.rejected] == [
        (f"{entry['statement']} (conflicts_with AS-JOB-777)", "not a rule of the server sent for this slice"),
        (f"{entry['statement']} (conflicts_with AS-JOB-003)", "not a live rule of the server in the ledger"),
        (f"{entry['statement']} (conflicts_with 5)", "not a rule of the server sent for this slice"),
        (f"{entry['statement']} (conflicts_with AS-JOB-001)", "not a rule of the server sent for this slice"),
    ]
    assert (outcome.created, outcome.revised) == (1, 0)


def test_a_rejected_member_takes_out_only_itself(fe):
    entry = _rule(conflicts_with=["AS-JOB-001", "AS-JOB-777", "AS-JOB-001"], conflict_group="kept")
    outcome, proposals = _ingest(fe, rules=[entry])
    assert _by_action(proposals, "create")[0]["claim"]["conflict_group"] == "cg#kept"
    assert [item["id"] for item in _by_action(proposals, "revise")] == ["AS-JOB-001"]  # a repeated id counts once
    assert _reasons(outcome) == ["not a rule of the server sent for this slice"]


def test_a_rule_of_the_client_is_not_a_member_of_the_server(fe):
    _append_claims(fe, [_server_rule("AS-JOB-002", rev=2, behavior={
        "given": "g", "when": "w", "then": "t", "phase": "frontend",
    })])
    outcome, proposals = _ingest(fe, rules=[_rule(conflicts_with=["AS-JOB-002"], conflict_group="mix")])
    assert _by_action(proposals, "revise") == [] and _reasons(outcome) == ["not a live rule of the server in the ledger"]


def test_conflicts_with_that_is_not_a_list_is_logged_and_ignored(fe):
    entry = _rule(conflicts_with="AS-JOB-001", conflict_group="x1")
    outcome, proposals = _ingest(fe, rules=[entry])
    assert outcome.created == 1 and outcome.revised == 0 and "conflict_group" not in proposals["proposals"][0]["claim"]
    assert outcome.rejected == [(f"{entry['statement']} (conflicts_with)", "malformed conflicts_with: a list of rule ids is required")]


def test_a_slug_without_members_is_ignored_in_silence(fe):
    outcome, proposals = _ingest(fe, rules=[_rule(conflict_group="alone"), _rule(conflicts_with=[], conflict_group="alone")])
    assert outcome.rejected == [] and all("conflict_group" not in item["claim"] for item in proposals["proposals"])


# -- the states of the screens ----------------------------------------------------------------------------


def test_a_state_with_a_valid_name_becomes_a_claim_without_behavior(fe):
    outcome, proposals = _ingest(fe, states=[_state(name="Order  list   shown", description="  The list  is shown. ")])
    [created] = _by_action(proposals, "create")
    claim = created["claim"]
    assert (outcome.created, outcome.revised, outcome.rejected, outcome.rules_seen) == (1, 0, [], 1)
    assert claim["id"] == "AS-JOB-004" and claim["rev"] == 1 and claim["kind"] == "design-recovery"
    assert claim["status"] == "inferred" and "behavior" not in claim and "conflict_group" not in claim
    assert claim["statement"] == "Order list shown: The list is shown."
    assert claim["scope"] == {"repos": [REPO], "modules": [MODULE], "screens": [PAGE]}
    assert claim["evidence"] == [fact["fact_id"] for fact in created["facts"]]
    assert created["facts"][0]["confidence"] == 0.8 and created["summary"] == f"AS-JOB-004: state of {PAGE}"


def test_the_screen_of_a_state_is_taken_with_or_without_sc(fe):
    _outcome, proposals = _ingest(fe, states=[_state(screen="SC:" + PAGE2)])
    assert _by_action(proposals, "create")[0]["claim"]["scope"]["screens"] == [PAGE2]


def test_a_malformed_state_is_rejected_with_its_reason(fe):
    other = f"@{REPO}/web/other.jsp"
    cases = [
        ({"name": "Order: list shown"}, STATE_NAME),
        ({"name": "Shown"}, STATE_NAME),
        ({"name": "Order\nlist"}, STATE_NAME),
        ({"name": "x " * 41}, STATE_NAME),
        ({"name": 7}, STATE_ENTRY),
        ({"description": None}, STATE_ENTRY),
        ({"description": "  "}, "malformed description: one sentence of at most 300 characters"),
        ({"description": "word " * 61}, "malformed description: one sentence of at most 300 characters"),
        ({"screen": other}, f"screen not in this slice: {other}"),
        ({"screen": None}, STATE_ENTRY),
        ({"slice": "ba-back-end:other"}, "slice not sent to the model: ba-back-end:other"),
        ({"citations": [_cite(source=OTHER_JAVA)]}, f"no valid citation (source not in the payload of the slice: {OTHER_JAVA})"),
    ]
    outcome, proposals = _ingest(fe, states=[_state(**change) for change, _reason in cases])
    assert _reasons(outcome) == [reason for _change, reason in cases] and proposals["proposals"] == []
    assert outcome.rules_seen == len(cases)


def test_a_description_of_three_hundred_characters_is_valid(fe):
    outcome, _proposals = _ingest(fe, states=[_state(description="a" * 300), _state(name="Other list shown", description="a" * 301)])
    assert outcome.created == 1 and _reasons(outcome) == ["malformed description: one sentence of at most 300 characters"]


def test_the_same_state_twice_is_taken_once_and_a_state_of_the_ledger_is_not_taken_again(fe):
    outcome, proposals = _ingest(fe, states=[_state(), _state(name="order LIST shown"), _state(screen=PAGE2)])
    assert outcome.created == 2
    assert _reasons(outcome) == [f"state already named for {PAGE}: order LIST shown"]
    ledger_state = _by_action(proposals, "create")[0]["claim"]
    _append_claims(fe, [ledger_state])
    again, _proposals = _ingest(fe, states=[_state()])
    assert again.created == 0 and _reasons(again) == [f"state already named for {PAGE}: Order list shown"]
    refuted = {**ledger_state, "rev": 2, "status": "refuted", "refuted_by": ["f#00000000"], "refutation": "wrong"}
    _append_claims(fe, [refuted])
    last, _proposals = _ingest(fe, states=[_state()])
    assert last.created == 1  # a state that was refuted can be named again


# -- the verdicts -----------------------------------------------------------------------------------------


def test_a_confirmed_verdict_revises_the_declared_claim_with_the_new_facts(fe):
    outcome, proposals = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "confirmed", citations=[_cite(IF_LINE)])])
    [revision] = _by_action(proposals, "revise")
    claim = revision["claim"]
    assert (outcome.created, outcome.revised, outcome.rejected, outcome.rules_seen) == (0, 1, [], 0)
    assert revision["id"] == "AS-ARCH-003" and claim["rev"] == 2 and claim["status"] == "confirmed"
    assert claim["evidence"][1:] == [fact["fact_id"] for fact in revision["facts"]] and len(claim["evidence"]) == 2
    assert revision["facts"][0]["confidence"] == 0.8 and "refuted_by" not in claim and "scope" in claim
    assert claim["scope"] == {"repos": [REPO]}  # the scope is not touched: no label of the judge is added to it
    assert revision["summary"] == f"AS-ARCH-003: confirmed by the code of {SLICE}"


def test_a_refuted_verdict_revises_with_the_refutation(fe):
    _outcome, proposals = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "refuted", rationale="the limit is 5000, not 9999")])
    [revision] = _by_action(proposals, "revise")
    claim = revision["claim"]
    assert claim["status"] == "refuted" and claim["refutation"] == "the limit is 5000, not 9999"
    assert claim["refuted_by"] == [fact["fact_id"] for fact in revision["facts"]]
    assert revision["summary"] == f"AS-ARCH-003: refuted by the code of {SLICE}"


def test_refuted_wins_over_confirmed_on_the_same_claim(fe):
    verdicts = [
        _verdict("AS-ARCH-003", "confirmed", citations=[_cite(IF_LINE)], rationale="the check is there"),
        _verdict("AS-ARCH-003", "refuted", citations=[_cite(THROW_LINE)], rationale="the limit is not the declared one"),
        _verdict("AS-ARCH-003", "refuted", rationale="the limit is not the declared one"),
    ]
    outcome, proposals = _ingest(fe, verdicts=verdicts)
    [revision] = _by_action(proposals, "revise")  # one revision for the claim, whatever the number of verdicts
    claim = revision["claim"]
    assert outcome.revised == 1 and claim["status"] == "refuted"
    assert claim["refutation"] == (
        f"the limit is not the declared one [conflicting verdict: confirmed on {SLICE}; refuted wins]"
    )
    assert len(revision["facts"]) == 3 and set(claim["refuted_by"]) == {fact["fact_id"] for fact in revision["facts"]}


def test_a_verdict_without_a_rationale_says_see_the_cited_code(fe):
    _outcome, proposals = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "refuted", rationale=None)])
    assert _by_action(proposals, "revise")[0]["claim"]["refutation"] == "see the cited code"


def test_a_claim_judged_again_with_nothing_new_gets_no_revision(fe):
    _outcome, proposals = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "confirmed")])
    _append_claims(fe, [_by_action(proposals, "revise")[0]["claim"]])
    outcome, again = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "confirmed")])
    assert again["proposals"] == [] and (outcome.created, outcome.revised, outcome.rejected) == (0, 0, [])
    refuted, one = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "refuted", citations=[_cite(IF_LINE)])])
    claim = _by_action(one, "revise")[0]["claim"]
    assert refuted.revised == 1 and claim["status"] == "refuted" and claim["refutation"].endswith(" [previously confirmed]")
    _append_claims(fe, [claim])
    last, none = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "refuted", citations=[_cite(IF_LINE)])])
    assert none["proposals"] == [] and last.revised == 0


def test_a_confirmation_of_a_refuted_claim_keeps_it_refuted_and_says_so(fe):
    _outcome, proposals = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "refuted", rationale="no")])
    _append_claims(fe, [_by_action(proposals, "revise")[0]["claim"]])
    _outcome, again = _ingest(fe, verdicts=[_verdict("AS-ARCH-003", "confirmed", citations=[_cite(IF_LINE)])])
    claim = _by_action(again, "revise")[0]["claim"]
    assert claim["status"] == "refuted" and claim["rev"] == 3  # rev 2 refuted, then rev 3 with the note
    assert claim["refutation"] == f"no [conflicting verdict: confirmed on {SLICE}; refuted wins]"
    assert len(claim["refuted_by"]) == 2


def test_a_verdict_that_cannot_be_taken_is_rejected_with_its_reason(fe):
    _append_claims(fe, [
        {**_declared("AS-GAP-9"), "status": "gap"},
        {**_declared("AS-DECL-9"), "kind": "design-recovery"},
    ])
    args = json.loads((fe / ARGS).read_text("utf-8"))
    for claim_id in ("AS-GAP-9", "AS-DECL-9"):
        args["declared"].append({"id": claim_id, "statement": "x", "slices": [SLICE]})
    args["declared"].append({"id": "AS-RISK-001", "statement": "x", "slices": ["ba-back-end:other"]})
    (fe / ARGS).write_text(json.dumps(args), "utf-8")
    verdicts = [
        _verdict("AS-BE-001"),  # not offered
        _verdict("AS-RISK-001"),  # offered for another slice
        _verdict("AS-ARCH-003", slice="ba-back-end:other"),  # a slice that was not sent
        _verdict("AS-ARCH-003", verdict="maybe"),
        _verdict(None),
        _verdict("AS-ARCH-003", citations=[_cite(source=OTHER_JAVA)]),
        _verdict("AS-GAP-9"),
        _verdict("AS-DECL-9"),
        "not a verdict",
    ]
    outcome, proposals = _ingest(fe, verdicts=verdicts)
    assert _reasons(outcome) == [
        "claim not sent to the model for this slice",
        "claim not sent to the model for this slice",
        "claim not sent to the model for this slice",
        "malformed verdict: claim_id and verdict (confirmed or refuted) are required",
        "malformed verdict: claim_id and verdict (confirmed or refuted) are required",
        f"no valid citation (source not in the payload of the slice: {OTHER_JAVA})",
        "the claim can no longer be judged (status gap)",
        "the claim is not a declared claim",
        "malformed verdict: claim_id and verdict (confirmed or refuted) are required",
    ]
    assert proposals["proposals"] == [] and outcome.rules_seen == 0



# -- the proposals file, the cost and the errors ----------------------------------------------------------


def test_a_result_with_rules_states_and_verdicts_writes_one_file_and_one_cost_line(fe):
    rules = [_rule(conflicts_with=["AS-JOB-001"], conflict_group="mixed"), _rule(statement="No citation", citations=[])]
    outcome, proposals = _ingest(fe, rules=rules, states=[_state()], verdicts=[_verdict("AS-ARCH-003", "confirmed")], tokens=777)
    assert [(item["id"], item["action"]) for item in proposals["proposals"]] == [
        ("AS-JOB-004", "create"), ("AS-JOB-005", "create"), ("AS-JOB-001", "revise"), ("AS-ARCH-003", "revise"),
    ]
    assert (outcome.created, outcome.revised, len(outcome.rejected), outcome.rules_seen) == (2, 2, 1, 3)
    assert proposals["phase"] == "frontend" and len(proposals["claims_sha256"]) == 64
    assert proposals["extra"]["prompt_version"] == bf.PROMPT_VERSION == "1.0"
    rows = [json.loads(line) for line in (fe / "as-is/cost-log.jsonl").read_text("utf-8").splitlines()]
    [mine] = [row for row in rows if row["phase"] == "frontend"]
    assert mine["slices"] == [SLICE] and mine["output_tokens"] == 777 and mine["at"] == "2026-12-31T09:00:00Z"
    assert (mine["estimated_tokens_in"], mine["estimated_tokens_out"]) == (100, 50)


def test_the_same_result_gives_the_same_bytes(fe):
    rules = [_rule(conflicts_with=["AS-JOB-002", "AS-JOB-001"], conflict_group="same-bytes")]
    _ingest(fe, rules=rules, states=[_state()])
    first = (fe / PROPOSALS).read_bytes()
    _ingest(fe, rules=rules, states=[_state()])
    assert (fe / PROPOSALS).read_bytes() == first and first.endswith(b"\n") and b"\r" not in first


def test_ingest_leaves_the_ledger_alone(fe):
    before = (fe / CLAIMS).read_bytes()
    _ingest(fe, rules=[_rule(conflicts_with=["AS-JOB-001"], conflict_group="untouched")], states=[_state()])
    assert (fe / CLAIMS).read_bytes() == before


def test_the_entries_that_are_not_lists_are_ignored(fe):
    result = fe / WORK / "result.json"
    result.write_text(json.dumps({"rules": "x", "states": {"a": 1}, "verdicts": 3}), "utf-8")
    outcome = bf.ingest(fe, result, now=lambda: AT)
    assert (outcome.created, outcome.revised, outcome.rejected, outcome.rules_seen) == (0, 0, [], 0)


def test_ingest_without_args_is_an_environment_error(make_backend_project):
    root = make_backend_project
    result = root / "result.json"
    result.write_text(json.dumps({"rules": []}), "utf-8")
    with pytest.raises(ScanEnvironmentError, match="frontend-prepare"):
        bf.ingest(root, result, now=lambda: AT)
    assert not (root / PROPOSALS).exists()


def test_ingest_with_an_unreadable_result_is_an_environment_error(fe):
    with pytest.raises(ScanEnvironmentError, match="cannot read the workflow result"):
        bf.ingest(fe, fe / "missing.json", now=lambda: AT)
    (fe / "result.json").write_text("[1]", "utf-8")
    with pytest.raises(ScanEnvironmentError, match="is not a JSON object"):
        bf.ingest(fe, fe / "result.json", now=lambda: AT)


def test_ingest_with_args_that_are_not_an_object_is_an_environment_error(fe):
    (fe / ARGS).write_text("[]", "utf-8")
    (fe / "result.json").write_text("{}", "utf-8")
    with pytest.raises(ScanEnvironmentError, match="is not a document of frontend-prepare"):
        bf.ingest(fe, fe / "result.json", now=lambda: AT)


def test_a_citation_is_read_with_the_language_the_payload_was_redacted_in(fe, monkeypatch):
    """`prepare` gives the egress filter `jsp` for a page the inventory calls `html` (`bf.PAYLOAD_LANGUAGE`); the quote
    of the model is from that text, so `ingest` reads the cited file in the same language."""
    from sdlc_asis import bridge_frontend_ingest as bi

    row = {
        "repo": REPO, "path": "web/storico.html", "module": "web", "language": "html", "role": "code", "content": "text",
        "blob_sha": "0" * 40, "loc": 1, "complexity": 0, "churn_90d": 0,
    }
    append_lines(fe / "as-is/inventory.jsonl", [json.dumps(row)])
    seen = []

    class Recorder(bi.CitedSources):
        def __init__(self, stack, root, cfg, targets, languages):
            seen.append(languages)
            super().__init__(stack, root, cfg, targets, languages)

    monkeypatch.setattr(bi, "CitedSources", Recorder)
    _ingest(fe, rules=[_rule()])
    [languages] = seen
    assert languages[(REPO, "web/storico.html")] == bf.PAYLOAD_LANGUAGE["html"] == "jsp"
    assert languages[(REPO, "src/main/java/it/demo/job/NightlyBilling.java")] == "java"


def test_ingest_is_reachable_from_the_prepare_module(fe):
    from sdlc_asis import bridge_frontend_ingest as bi

    assert bf.ingest is bi.ingest and bf.IngestRun is bi.IngestRun and {"ingest", "IngestRun"} <= set(bf.__all__)
    with pytest.raises(AttributeError):
        bf.not_a_name  # noqa: B018
