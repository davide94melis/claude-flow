"""Plan 04b, the final wave of Part 2 - ``frontend-ingest`` run again on a result the ledger already holds.

A rule of the client whose statement (blanks collapsed, case ignored) is the statement of a live rule of phase 4 in the ledger,
with the same screens, is not born twice: its line in the report is ``already in the ledger as <id>``. The same holds inside
one result: of two such rules the first is born and the second is ``already proposed in this result as <id>``. The states
already had this check (the same screen and the same name). The helpers and the fixtures are in ``frontend_ingest_data.py``.
"""
from __future__ import annotations

from frontend_ingest_data import (  # noqa: F401  (fe and fe_base are fixtures)
    PAGE, PAGE2, append_claims as _append_claims, by_action as _by_action, cite, fe, fe_base, reasons as _reasons,
    rule as _rule, run_ingest as _ingest, server_rule as _server_rule,
)

ALREADY = "already in the ledger as AS-JOB-004"


def _first_run(fe, **more) -> dict:
    """Ingest of one rule, and the created claim put in the ledger as ``apply`` would."""
    _outcome, proposals = _ingest(fe, rules=[_rule(**more)])
    [created] = _by_action(proposals, "create")
    _append_claims(fe, [created["claim"]])
    return created["claim"]


def test_the_same_result_run_again_after_apply_makes_no_second_rule(fe):
    claim = _first_run(fe)
    assert claim["id"] == "AS-JOB-004" and claim["behavior"]["phase"] == "frontend"
    outcome, proposals = _ingest(fe, rules=[_rule()])
    assert (outcome.created, outcome.revised, outcome.rules_seen) == (0, 0, 1) and proposals["proposals"] == []
    assert outcome.rejected == [(claim["statement"], ALREADY)]


def test_the_statement_is_compared_with_blanks_collapsed_and_case_ignored(fe):
    _first_run(fe)
    spaced = "  WHEN the quantity   of a row\nis ABOVE 5000 THE SYSTEM SHALL block the form "
    outcome, proposals = _ingest(fe, rules=[_rule(statement=spaced)])
    assert outcome.created == 0 and _reasons(outcome) == [ALREADY] and proposals["proposals"] == []


def test_a_rule_with_other_screens_is_a_new_rule(fe):
    _first_run(fe)
    for screens in ([PAGE2], [PAGE, PAGE2], ["SC:" + PAGE2]):
        outcome, _proposals = _ingest(fe, rules=[_rule(screens=screens)])
        assert outcome.created == 1 and outcome.rejected == [], screens


def test_the_screens_are_compared_with_or_without_sc_and_in_any_order(fe):
    _first_run(fe, screens=[PAGE2, PAGE])
    for screens in ([PAGE, PAGE2], ["SC:" + PAGE, PAGE2, PAGE2]):
        outcome, _proposals = _ingest(fe, rules=[_rule(screens=screens)])
        assert outcome.created == 0 and _reasons(outcome) == [ALREADY], screens


def test_a_refuted_rule_does_not_stop_the_same_statement_from_being_born_again(fe):
    claim = _first_run(fe)
    _append_claims(fe, [{**claim, "rev": 2, "status": "refuted", "refuted_by": claim["evidence"], "refutation": "no"}])
    outcome, _proposals = _ingest(fe, rules=[_rule()])
    assert outcome.created == 1 and outcome.rejected == []


def test_only_a_rule_of_phase_4_counts(fe):
    statement = _rule()["statement"]
    _append_claims(fe, [
        _server_rule("AS-JOB-004", statement=statement, scope={"repos": ["r"], "modules": ["m"], "screens": [PAGE]}),
        _server_rule("AS-JOB-005", statement=statement, behavior={
            "given": "g", "when": "w", "then": "t", "phase": "backend"}, scope={"screens": [PAGE]}),
    ])
    outcome, _proposals = _ingest(fe, rules=[_rule()])
    assert outcome.created == 1 and outcome.rejected == []


def test_the_rule_is_rejected_before_it_takes_a_claim_id_or_a_group(fe):
    _first_run(fe)
    outcome, proposals = _ingest(
        fe, rules=[_rule(conflicts_with=["AS-JOB-001"], conflict_group="again"), _rule(statement="WHEN another THE SYSTEM SHALL block")]
    )
    assert _reasons(outcome) == [ALREADY]
    [created] = _by_action(proposals, "create")
    assert created["id"] == "AS-JOB-005" and _by_action(proposals, "revise") == []  # no revise for the rejected rule


def test_two_equal_rules_in_one_result_are_born_once(fe):
    outcome, proposals = _ingest(fe, rules=[_rule(), _rule()])
    [created] = _by_action(proposals, "create")
    assert created["id"] == "AS-JOB-004" and (outcome.created, outcome.rules_seen) == (1, 2)
    assert outcome.rejected == [(created["claim"]["statement"], "already proposed in this result as AS-JOB-004")]


def test_two_rules_of_one_result_are_equal_with_blanks_collapsed_case_ignored_and_the_screens_in_any_order(fe):
    spaced = "  WHEN the quantity   of a row\nis ABOVE 5000 THE SYSTEM SHALL block the form "
    outcome, proposals = _ingest(fe, rules=[
        _rule(screens=[PAGE2, PAGE]), _rule(statement=spaced, screens=["SC:" + PAGE, PAGE2, PAGE2]),
    ])
    assert outcome.created == 1 and len(_by_action(proposals, "create")) == 1
    assert _reasons(outcome) == ["already proposed in this result as AS-JOB-004"]


def test_two_rules_of_one_result_with_other_screens_or_another_statement_are_both_born(fe):
    outcome, proposals = _ingest(fe, rules=[
        _rule(), _rule(screens=[PAGE2]), _rule(screens=[PAGE, PAGE2]), _rule(statement="WHEN another THE SYSTEM SHALL block"),
    ])
    assert outcome.created == 4 and outcome.rejected == []
    assert [item["id"] for item in _by_action(proposals, "create")] == ["AS-JOB-004", "AS-JOB-005", "AS-JOB-006", "AS-JOB-007"]


def test_a_rule_turned_away_for_its_citations_does_not_hide_the_equal_one_that_follows(fe):
    bad = _rule(citations=[{**cite(), "quote": "this text is nowhere in the file at all"}])
    outcome, proposals = _ingest(fe, rules=[bad, _rule()])
    assert outcome.created == 1 and len(outcome.rejected) == 1 and "already" not in _reasons(outcome)[0]
    assert [item["id"] for item in _by_action(proposals, "create")] == ["AS-JOB-004"]


def test_the_second_equal_rule_of_a_result_makes_no_group_and_no_revise(fe):
    first = _rule(conflicts_with=["AS-JOB-001"], conflict_group="same-limit")
    outcome, proposals = _ingest(fe, rules=[first, _rule(conflicts_with=["AS-JOB-002"], conflict_group="other-limit")])
    [created] = _by_action(proposals, "create")
    assert created["claim"]["conflict_group"] == "cg#same-limit" and outcome.created == 1
    assert [item["id"] for item in _by_action(proposals, "revise")] == ["AS-JOB-001"]  # none for AS-JOB-002
