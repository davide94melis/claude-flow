"""`capabilities-ingest`: a text of the model that cannot be written as UTF-8 (final wave of Part 2 of plan 04b).

A lone surrogate (what a JavaScript `slice` leaves of an emoji it cuts in two) in a name, a description, a rationale or in an id
of the result made `write_proposals` stop with a `UnicodeEncodeError`, and the proposals of the other entries were lost. Phase 4
has the answer (`not valid UTF-8 text`, one entry out, the line of the report written with a `?`); the two functions are in
`bridge_capabilities` and phase 4 imports them. The helpers are those of `test_ctx_capabilities_ingest.py`.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from phase6_helpers import capability_of, copy_project, synthetic_result
from sdlc_asis import bridge_capabilities as bc
from sdlc_asis import bridge_frontend_ingest as bi
from test_ctx_capabilities_ingest import (  # noqa: F401  (built6 is a fixture)
    SENTENCE, VALIDATOR, _args, _entries, _name, _verdict, _verdict_targets, built6,
)

AT = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
LONE = "\ud800"


def test_the_two_functions_are_the_ones_phase_4_uses():
    assert bi._encodable is bc._encodable and bi._clean is bc._clean
    assert bc._encodable("a", 3, None, ["x"]) is True and bc._encodable("a", LONE) is False and bc._encodable(f"x{LONE}") is False
    assert bc._clean(f"a{LONE}b") == "a?b" and bc._clean("già ‹SECRET#1›") == "già ‹SECRET#1›"
    assert bc.REASON_TEXT == bi.REASON_TEXT == "not valid UTF-8 text"


def test_a_lone_surrogate_costs_the_entry_and_not_the_other_proposals(built6, tmp_path):
    root = copy_project(built6, tmp_path)
    bc.prepare(root, now=lambda: AT)
    args = _args(root)
    good = capability_of(root, "F:@of-legacy/" + VALIDATOR, 3)
    _tree, cap = _entries(args)[good]
    source = next(s for s in cap["sources"] if s.endswith("OrderValidator.java"))
    claim_id = next(iter(_verdict_targets(args)))
    names = [
        _name(good, source, name=f"Validate {LONE} orders"),
        _name(good, source, description=f"It checks {LONE} an order."),
        _name(f"CAP-{LONE}", source),
        _name(good, source, name="Validate customer orders"),
    ]
    verdicts = [
        _verdict(args, claim_id, "refuted", rationale=f"the {LONE} limit is wrong"),
        {**_verdict(args, claim_id, "refuted"), "claim_id": f"{claim_id}{LONE}"},
    ]
    path = root / "result.json"
    path.write_text(json.dumps(synthetic_result(root, names, verdicts)), "utf-8")
    outcome = bc.ingest(root, path, now=lambda: AT)
    reasons = [reason for _what, reason in outcome.rejected]
    assert (outcome.created, outcome.revised) == (1, 0)
    assert reasons[:2] == ["not valid UTF-8 text"] * 2  # the name, the description
    assert reasons[2].startswith("capability not offered for naming in this tree: CAP-?")
    assert reasons[3] == "not valid UTF-8 text"  # the rationale of the verdict
    assert reasons[4] == "claim not sent to the model for this tree"
    assert len(reasons) == 5
    for what, reason in outcome.rejected:
        what.encode("utf-8"), reason.encode("utf-8")  # every line of the report can be written
    proposals = json.loads((root / bc.PROPOSALS_PATH).read_bytes().decode("utf-8"))
    assert [item["claim"]["statement"] for item in proposals["proposals"]] == [f"Validate customer orders: {SENTENCE}"]
    assert proposals["extra"]["rejected"][0] == ["name of " + good, "not valid UTF-8 text"]


def test_accented_text_is_not_touched(built6, tmp_path):
    root = copy_project(built6, tmp_path)
    bc.prepare(root, now=lambda: AT)
    good = capability_of(root, "F:@of-legacy/" + VALIDATOR, 3)
    source = next(s for s in _entries(_args(root))[good][1]["sources"] if s.endswith("OrderValidator.java"))
    entry = _name(good, source, name="Verifica degli ordini già pagati", description="Controlla l'ordine: città e quantità.")
    path = root / "result.json"
    path.write_text(json.dumps(synthetic_result(root, [entry], [])), "utf-8")
    outcome = bc.ingest(root, path, now=lambda: AT)
    assert outcome.created == 1 and outcome.rejected == []
