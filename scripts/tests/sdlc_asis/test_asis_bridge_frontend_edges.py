"""Task 11 (plan 04b), the round of fixes: what ``test_asis_bridge_frontend.py`` does not pin.

The verdicts are the ones of phase 6 (the same function, with the scope of the claim left alone), there is one predicate
of the rule of the server for ``prepare`` and for ``ingest``, the phase of a rule of the client is the phase of the bridge,
and a text of the model that cannot be written, or an ``args.json`` that is not what ``prepare`` writes, costs one entry
or one field of the cost line and not the whole ingest. The helpers and the fixtures are in ``frontend_ingest_data.py``.
"""
from __future__ import annotations

import dataclasses
import json

import pytest
from backend_data import REPO, SLICE

from frontend_ingest_data import (  # noqa: F401  (fe and fe_base are fixtures)
    ARGS, IF_LINE, PROPOSALS,
    append_claims as _append_claims, by_action as _by_action, cite as _cite, declared as _declared, fe, fe_base,
    reasons as _reasons, rule as _rule, run_ingest as _ingest, server_rule as _server_rule, state as _state,
    verdict as _verdict,
)
from sdlc_asis import bridge_capabilities as bc
from sdlc_asis import bridge_frontend as bf
from sdlc_asis import bridge_frontend_ingest as bi

NOT_UTF8 = "not valid UTF-8 text"
LONE = "\ud800"  # a surrogate with no pair: what a JavaScript `slice` leaves of an emoji it cuts in two
FIELDS = ("status", "evidence", "refuted_by", "refutation")


# -- the verdicts are the ones of phase 6 -------------------------------------------------------------------


def _claim(status: str = "declared", **more) -> dict:
    claim = {
        "id": "AS-ARCH-003", "rev": 1, "statement": "Declared.", "kind": "declared", "status": status,
        "evidence": ["f#0"], "scope": {"repos": ["r"]}, "topic": "architecture",
    }
    if status == "refuted":
        claim.update(refuted_by=["f#0"], refutation="the first reason")
    claim.update(more)
    return claim


def _judged(verdict: str, rationale: str = "why", facts: tuple[str, ...] = ("f#1",), judge: str = "J-1") -> bc.Judged:
    return bc.Judged(verdict, judge, judge, rationale, tuple({"fact_id": fact} for fact in facts))


def test_the_verdicts_of_phase_4_are_the_ones_of_phase_6_with_the_scope_left_alone():
    assert bi.Judged is bc.Judged
    scenarios = {
        "a confirmation": (_claim(), [_judged("confirmed", facts=("f#1", "f#0"))]),
        "refuted wins": (_claim(), [
            _judged("confirmed", facts=("f#1",), judge="J-1"), _judged("refuted", "no", ("f#2",), "J-2"),
            _judged("refuted", "no", ("f#3",), "J-2"),
        ]),
        "a confirmation of a refuted claim": (_claim("refuted"), [_judged("confirmed", facts=("f#3",))]),
        "a refutation of a confirmed claim": (_claim("confirmed"), [_judged("refuted", "wrong", ("f#4",))]),
        "a rationale that is already there": (
            _claim("refuted"), [_judged("refuted", "the first reason"), _judged("refuted", "a second one")],
        ),
    }
    for name, (claim, judged) in scenarios.items():
        six, four = bc.verdict_revision(claim, judged), bi.verdict_revision(claim, judged)
        assert six is not None and four is not None, name
        assert {key: four.claim.get(key) for key in FIELDS} == {key: six.claim.get(key) for key in FIELDS}, name
        assert four.facts == six.facts and four.id == six.id and four.action == "revise", name
        assert four.claim["scope"] == claim["scope"], name  # phase 6 adds the capabilities that judged: here nothing
        assert six.claim["scope"]["capabilities"] == sorted({j.capability for j in judged}), name
        assert four.summary.startswith(f"AS-ARCH-003: {four.claim['status']} by the code of J-"), name
        # judged again with nothing new: no revision, in both
        assert bc.verdict_revision(six.claim, judged) is None and bi.verdict_revision(four.claim, judged) is None, name


def test_the_scope_and_the_summary_of_a_verdict_revision_can_be_chosen_and_the_default_is_phase_6():
    claim = _claim()
    judged = [_judged("confirmed", judge="CAP-L3-02"), _judged("confirmed", facts=("f#2",), judge="CAP-L3-01")]
    default = bc.verdict_revision(claim, judged)
    assert default.claim["scope"] == {"repos": ["r"], "capabilities": ["CAP-L3-01", "CAP-L3-02"]}
    assert default.summary == "AS-ARCH-003: confirmed by the capabilities of CAP-L3-01, CAP-L3-02"
    kept = bc.verdict_revision(claim, judged, scope_of=lambda scope, _judged: scope, judges="the code of")
    assert kept.claim["scope"] == {"repos": ["r"]}
    assert kept.summary == "AS-ARCH-003: confirmed by the code of CAP-L3-01, CAP-L3-02"
    bare = bc.verdict_revision({k: v for k, v in claim.items() if k != "scope"}, judged, scope_of=lambda scope, _j: scope)
    assert "scope" not in bare.claim  # a claim with no scope does not get an empty one
    names = [_judged("confirmed", judge="slice-b"), _judged("confirmed", facts=("f#2",), judge="slice-a")]
    assert bc.verdict_revision(claim, names, judges="x").summary.endswith("by x slice-a, slice-b")  # a fixed order


def test_the_conflict_note_names_who_confirmed_once_each_and_in_a_fixed_order():
    claim = _claim()
    refuting = _judged("refuted", "no", ("f#9",), "J-9")
    one = [_judged("confirmed", facts=("f#1",), judge="J-3"), _judged("confirmed", facts=("f#2",), judge="J-1"), refuting]
    two = [refuting, _judged("confirmed", facts=("f#2",), judge="J-1"), _judged("confirmed", facts=("f#2",), judge="J-1"),
           _judged("confirmed", facts=("f#1",), judge="J-3")]
    first, second = bc.verdict_revision(claim, one), bc.verdict_revision(claim, two)
    note = " [conflicting verdict: confirmed on J-1, J-3; refuted wins]"
    assert first.claim["refutation"] == "no" + note
    assert second.claim["refutation"] == first.claim["refutation"]  # two J-1 are one, and the order is not the note's
    # the same judgements in another order are nothing new: no revision (the note was already there)
    assert bc.verdict_revision(first.claim, two) is None and bc.verdict_revision(first.claim, list(reversed(one))) is None
    assert bi.verdict_revision(claim, one).claim["refutation"] == first.claim["refutation"]


# -- one predicate of the rule of the server -----------------------------------------------------------------


@pytest.mark.parametrize("change, expected", [
    ({}, True),
    ({"behavior": {"given": "g", "when": "w", "then": "t", "phase": "backend"}}, True),
    ({"behavior": {"given": "g", "when": "w", "then": "t", "phase": "frontend"}}, False),
    ({"behavior": {"given": "g", "phase": 5}}, True),  # a phase that is not a string is not one of another phase (DP04b-11)
    ({"behavior": {"given": "g", "phase": None}}, True),
    ({"status": "refuted"}, False),
    ({"behavior": {"when": "w"}}, False),
    ({"behavior": "text"}, False),
    ({"kind": "declared"}, False),
])
def test_is_server_rule(change, expected):
    claim = {
        "id": "AS-JOB-001", "rev": 1, "kind": "design-recovery", "status": "inferred", "statement": "s",
        "behavior": {"given": "g", "when": "w", "then": "t"},
    }
    claim.update(change)
    assert bf.is_server_rule(claim) is expected
    assert bf.is_server_rule(None) is False


def test_prepare_and_ingest_use_the_same_predicate(fe, monkeypatch):
    claims = {"AS-JOB-001": _server_rule("AS-JOB-001")}
    facts = {"f#00000000": {"source_file": f"@{REPO}/src/A.java"}}
    module_of = {(REPO, "src/A.java"): "it.demo.job"}
    imported = {(REPO, "it.demo.job")}
    assert [rule["id"] for rule in bf.server_rules(claims, facts, module_of, imported)] == ["AS-JOB-001"]
    monkeypatch.setattr(bf, "is_server_rule", lambda claim: False)
    assert bf.server_rules(claims, facts, module_of, imported) == []
    monkeypatch.setattr(bi, "is_server_rule", lambda claim: False)
    outcome, proposals = _ingest(fe, rules=[_rule(conflicts_with=["AS-JOB-001"], conflict_group="one")])
    assert _by_action(proposals, "revise") == [] and _reasons(outcome) == ["not a live rule of the server in the ledger"]


def test_a_rule_of_the_server_of_the_backend_phase_or_with_a_phase_that_is_not_a_string_can_be_a_member(fe):
    _append_claims(fe, [
        _server_rule("AS-JOB-002", rev=2, behavior={"given": "g", "when": "w", "then": "t", "phase": "backend"}),
        _server_rule("AS-JOB-003", rev=2, behavior={"given": "g", "when": "w", "then": "t", "phase": 5}),
    ])
    outcome, proposals = _ingest(fe, rules=[_rule(conflicts_with=["AS-JOB-002", "AS-JOB-003"], conflict_group="both")])
    assert [item["id"] for item in _by_action(proposals, "revise")] == ["AS-JOB-002", "AS-JOB-003"]
    assert outcome.rejected == []


# -- the phase is the phase of the bridge -------------------------------------------------------------------


def test_the_phase_of_the_behavior_is_the_phase_of_the_bridge(fe, monkeypatch):
    monkeypatch.setattr(bi, "FRONTEND", dataclasses.replace(bf.FRONTEND, phase="front-x"))
    _outcome, proposals = _ingest(fe, rules=[_rule()])
    assert proposals["phase"] == "front-x"
    assert _by_action(proposals, "create")[0]["claim"]["behavior"]["phase"] == "front-x"


# -- a text that cannot be written ----------------------------------------------------------------------------


def test_a_lone_surrogate_rejects_the_entry_with_its_line_and_not_the_other_entries(fe):
    rules = [
        _rule(statement=f"WHEN a {LONE} row THE SYSTEM SHALL block"),
        _rule(given=f"a {LONE} row"),
        _rule(when=f"{LONE}"),
        _rule(then=f"the {LONE} form is not sent"),
        _rule(statement="WHEN another THE SYSTEM SHALL block", citations=[_cite(source=f"@{REPO}/{LONE}.java")]),
        _rule(slice=f"x{LONE}"),
        _rule(statement="WHEN the good one THE SYSTEM SHALL block"),
    ]
    states = [_state(name=f"Order {LONE} list"), _state(name="Other list shown", description=f"The {LONE} list."), _state()]
    verdicts = [_verdict(rationale=f"the {LONE} limit", verdict="refuted"), _verdict(claim_id=f"AS-ARCH-003{LONE}")]
    outcome, proposals = _ingest(fe, rules=rules, states=states, verdicts=verdicts)
    assert (outcome.created, outcome.revised) == (2, 0)  # the good rule and the good state
    assert [item["claim"]["statement"] for item in proposals["proposals"]][0] == "WHEN the good one THE SYSTEM SHALL block"
    for what, reason in outcome.rejected:
        what.encode("utf-8"), reason.encode("utf-8")  # every line of the report can be written
    assert [reason for _what, reason in outcome.rejected][:4] == [NOT_UTF8] * 4  # the four texts of a rule
    assert outcome.rejected[0] == ("WHEN a ? row THE SYSTEM SHALL block", NOT_UTF8)
    assert outcome.rejected[4][1].startswith(
        "no valid citation (source not in the payload of the slice: @ba-back-end/?.java"
    )
    assert outcome.rejected[5][1] == "slice not sent to the model: x?"
    assert [reason for _what, reason in outcome.rejected[6:]] == [
        NOT_UTF8, NOT_UTF8, NOT_UTF8, "claim not sent to the model for this slice",
    ]  # the two states, the rationale of a verdict, and a verdict on a claim that was not sent
    assert len(outcome.rejected) == 10
    (fe / PROPOSALS).read_bytes().decode("utf-8")
    rows = [json.loads(line) for line in (fe / "as-is/cost-log.jsonl").read_text("utf-8").splitlines()]
    assert rows[-1]["phase"] == "frontend"  # the cost line is there: the ingest ended


# -- an args.json that is not what prepare writes -----------------------------------------------------------


def _set_args(root, **more) -> None:
    path = root / ARGS
    args = json.loads(path.read_text("utf-8"))
    args.update(more)
    path.write_text(json.dumps(args), "utf-8")


def _last_cost(root) -> dict:
    return json.loads((root / "as-is/cost-log.jsonl").read_text("utf-8").splitlines()[-1])


def test_a_malformed_args_json_does_not_stop_the_cost_line(fe):
    good = json.loads((fe / ARGS).read_text("utf-8"))["slices"]
    _set_args(fe, slices=[*good, {}, {"slice": 5}, "text", None])
    _ingest(fe, rules=[_rule()])
    assert _last_cost(fe)["slices"] == [SLICE] and _last_cost(fe)["estimated_tokens_in"] == 100
    variants = ("nope", [1], {SLICE: "x"}, {SLICE: {"tokens_in": "many", "tokens_out": True}}, {SLICE: {"tokens_in": 7}})
    for estimates in variants:
        _set_args(fe, estimates=estimates)
        outcome, _proposals = _ingest(fe, rules=[_rule()])
        cost = _last_cost(fe)
        assert outcome.created == 1 and cost["slices"] == [SLICE] and cost["output_tokens"] == 1234, estimates
    assert (cost["estimated_tokens_in"], cost["estimated_tokens_out"]) == (7, 0)
    _set_args(fe, slices="x", declared=3)
    assert _ingest(fe, rules=[_rule()])[0].created == 0 and _last_cost(fe)["slices"] == []


# -- the choices of the groups -------------------------------------------------------------------------------


def test_with_members_in_different_groups_the_first_of_conflicts_with_wins_not_the_first_by_name(fe):
    _append_claims(fe, [
        _server_rule("AS-JOB-001", rev=2, conflict_group="cg#zeta"),
        _server_rule("AS-JOB-003", rev=2, conflict_group="cg#alpha"),
    ])
    forward = _rule(conflicts_with=["AS-JOB-001", "AS-JOB-003"], conflict_group="mine")
    backward = _rule(statement="WHEN the other way THE SYSTEM SHALL block", conflicts_with=["AS-JOB-003", "AS-JOB-001"])
    outcome, proposals = _ingest(fe, rules=[forward, backward])
    assert [item["claim"]["conflict_group"] for item in _by_action(proposals, "create")] == ["cg#zeta", "cg#alpha"]
    assert outcome.rejected == [
        (f"{forward['statement']} (conflicts_with AS-JOB-003)", "already in the group cg#alpha"),
        (f"{backward['statement']} (conflicts_with AS-JOB-001)", "already in the group cg#zeta"),
    ]


def test_the_groups_the_run_made_count_for_the_rules_after_them_even_when_they_are_two(fe):
    first = _rule(statement="WHEN the first THE SYSTEM SHALL block", conflicts_with=["AS-JOB-001"], conflict_group="made-a")
    second = _rule(statement="WHEN the second THE SYSTEM SHALL block", conflicts_with=["AS-JOB-002"], conflict_group="made-b")
    third = _rule(
        statement="WHEN the third THE SYSTEM SHALL block", conflicts_with=["AS-JOB-002", "AS-JOB-001", "AS-JOB-003"]
    )
    outcome, proposals = _ingest(fe, rules=[first, second, third])
    assert [item["claim"].get("conflict_group") for item in _by_action(proposals, "create")] == [
        "cg#made-a", "cg#made-b", "cg#made-b",
    ]
    assert [(item["id"], item["claim"]["conflict_group"]) for item in _by_action(proposals, "revise")] == [
        ("AS-JOB-001", "cg#made-a"), ("AS-JOB-002", "cg#made-b"), ("AS-JOB-003", "cg#made-b"),
    ]  # one revise for each server rule, the third one only for the rule that had no group
    assert outcome.rejected == [(f"{third['statement']} (conflicts_with AS-JOB-001)", "already in the group cg#made-a")]


# -- an area that is full ----------------------------------------------------------------------------------


def test_a_full_area_rejects_the_rules_and_the_states_with_the_reason_and_keeps_the_verdicts(fe):
    _append_claims(fe, [_declared("AS-JOB-999")])
    outcome, proposals = _ingest(fe, rules=[_rule()], states=[_state()], verdicts=[_verdict(citations=[_cite(IF_LINE)])])
    full = "area JOB is full: there is no claim id after AS-JOB-999"
    assert _reasons(outcome) == [full, full]
    assert [(item["id"], item["action"]) for item in proposals["proposals"]] == [("AS-ARCH-003", "revise")]
    assert (outcome.created, outcome.revised, outcome.rules_seen) == (0, 1, 2)
